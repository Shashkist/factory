"""Issue #138: no CI or Deploy wait past the time budget; close after deploy in the next orient.

Contract (chosen here; the tests only look at these observable things):

1. `factory-tools deploy-status <sha> [--repo OWNER/NAME] [--profile PATH]` (default profile
   `.factory/factory.yaml`, default repo the current checkout's). Reports whether the commit
   has shipped. First line of stdout is exactly `green`, `red` or `pending` (more lines of
   detail may follow). Exit code: green 0, red 1, pending 3, and 4 when no verdict can be
   given (the profile cannot be read, or `gh` fails): then stdout has none of the three words.
   (2 is argparse's usage error and is never a verdict.) Read-only: no `gh` write.
   Run here as `python -m factory_tools deploy-status ...` (same entry point).
   With no `--profile` and no `.factory/factory.yaml` in the working directory, the documented
   defaults apply (`ship.ci: CI`, no deploy: CI alone decides); an explicit `--profile` that
   cannot be read is exit 4. A `gh` that is not on PATH (or cannot start) is exit 4, no verdict.

   Profile key (new, optional): top-level `ship`, a mapping with the keys
       ci      the CI workflow's name, a non-empty string. Default `CI`.
       deploy  the Deploy workflow's name, a non-empty string. Default: none, meaning the
               repository ships without a deploy and CI alone decides.
   Any other key under `ship`, or a value that is not a non-empty string, is an error of
   `profile check` (exit 1). A profile without `ship` keeps working. docs/profile.md
   documents `ship`.

   Rules. A workflow here is the workflow's name (not the commit title, and not the RUN name:
   a run's `name` in the REST API is the run name, which `run-name: Deploy <sha>` makes differ
   from the workflow name, so runs are looked up per workflow: `actions/workflows` lists the
   workflows, then that workflow's runs on the default branch are read, page by page, until a
   decisive run is found; more than one page of runs must not hide it). Only the repository
   named by `--repo` is read, whatever the checkout is. A run is
   relevant for `<sha>` when its workflow is configured, it ran on the default branch, and its
   head commit is `<sha>` or a later commit of the default branch (`<sha>` is an ancestor of
   the head: the GitHub compare of `<sha>...<head>` is `identical` or `ahead`). A run whose
   head is a later commit (not `<sha>` itself) counts only if it was created at or after the
   completion (`updated_at`) of the CI run that made `<sha>` green: an older Deploy of a later
   head says nothing about the Deploy of `<sha>`. Per
   configured workflow, among relevant runs, ignoring cancelled and skipped runs (a
   cancelled run proves nothing: concurrency supersedes runs):
     - the newest COMPLETED run decides: success is green, failure or timed_out or
       startup_failure is red;
     - with no completed run, a queued or in-progress run (or no run at all yet) is pending.
   So a later green run fixes an earlier red one, a later red run breaks an earlier green one,
   and a later running run does not take back an earlier green. Overall: red if any
   configured workflow is red (fail fast), else green if all are green, else pending.
   The fake `gh` models the REST API: `api repos/<o>/<r>/actions/workflows`, the paged
   `.../actions/workflows/<id>/runs?branch=..&per_page=..&page=..` (and the generic
   `.../actions/runs`), `api .../compare/A...B`, the default branch and `run list` (see
   fake_gh_deploy_status.py); the command uses only those.

2. `factory-tools wait-budget --pass-start ISO --expected-minutes N [--now ISO]
   [--budget-minutes 75] [--run-limit-minutes 110]`. Timestamps are ISO 8601 UTC (`Z` or
   `+00:00`); `--now` defaults to the current time. `--expected-minutes` is the expected CI
   plus Deploy time. First line of stdout is `wait` (exit 0) or `stop` (exit 1); bad or
   missing input, and a non-finite `--expected-minutes` (nan, inf), exit 4 (or 2 for an
   argparse usage error) with neither word. Stop when
   elapsed >= budget minutes, or when the time left (run limit minus elapsed) is shorter than
   the expected minutes. Otherwise wait.

3. The skill `plugin/skills/factory/SKILL.md` carries the wait budget in steps 6 and 8 and a
   "pending closes" step in step 0, found by robust case-insensitive key phrases. Step 0
   passes `--profile` of the repository's clone to deploy-status and, on exit 4, keeps the
   entry with a note; step 6 waits with `deploy-status`; the PR CI waits (step 3 rebase,
   step 5 `gh pr checks --watch`) check `wait-budget` first; the expected minutes are the
   durations of the last green CI and Deploy runs.
"""

import re
import subprocess
from pathlib import Path

import pytest
from deploy_status_world import HERE, OTHER, S1, S2, S3, SIDE, World
from helpers import ROOT, run_module

SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"
START = "2026-11-29T08:00:00Z"
NL = chr(10)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def verdict(r: subprocess.CompletedProcess[str]) -> str:
    assert "invalid choice" not in r.stderr, "the command does not exist yet:\n" + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    lines = r.stdout.splitlines()
    return lines[0].strip() if lines else ""


def expect(r: subprocess.CompletedProcess[str], word: str, code: int) -> None:
    assert verdict(r) == word, "stdout: " + r.stdout + "\nstderr: " + r.stderr
    assert r.returncode == code, "exit code: " + str(r.returncode) + "\n" + r.stderr


# ---------------------------------------------------------------- criterion 3: deploy-status


def test_green_ci_and_green_deploy_on_the_commit_is_green(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    expect(world.status(S1), "green", 0)
    assert world.writes() == []


def test_green_ci_with_deploy_still_running_is_pending(world: World) -> None:
    world.green(S1, "CI")
    world.running("Deploy", S1)
    expect(world.status(S1), "pending", 3)


def test_green_ci_with_deploy_queued_is_pending(world: World) -> None:
    world.green(S1, "CI")
    world.running("Deploy", S1, status="queued")
    expect(world.status(S1), "pending", 3)


def test_green_ci_and_no_deploy_run_yet_is_pending(world: World) -> None:
    world.green(S1, "CI")
    expect(world.status(S1), "pending", 3)


def test_ci_still_running_is_pending(world: World) -> None:
    world.running("CI", S1)
    expect(world.status(S1), "pending", 3)


def test_no_run_at_all_is_pending(world: World) -> None:
    expect(world.status(S1), "pending", 3)


def test_failed_ci_is_red(world: World) -> None:
    world.failed("CI", S1)
    expect(world.status(S1), "red", 1)


def test_failed_deploy_after_green_ci_is_red(world: World) -> None:
    world.green(S1, "CI")
    world.failed("Deploy", S1)
    expect(world.status(S1), "red", 1)


@pytest.mark.parametrize("conclusion", ["timed_out", "startup_failure"])
def test_timed_out_or_failed_to_start_is_red(world: World, conclusion: str) -> None:
    world.failed("CI", S1, conclusion=conclusion)
    expect(world.status(S1), "red", 1)


def test_red_wins_over_pending(world: World) -> None:
    world.failed("CI", S1)
    world.running("Deploy", S1, status="queued")
    expect(world.status(S1), "red", 1)


def test_green_on_a_later_commit_counts_for_an_earlier_one(world: World) -> None:
    world.green(S2, "CI", "Deploy")
    expect(world.status(S1), "green", 0)


def test_run_on_an_earlier_commit_does_not_count_for_a_later_one(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    expect(world.status(S2), "pending", 3)


def test_run_on_a_commit_that_is_not_on_the_default_branch_is_ignored(world: World) -> None:
    world.green(SIDE, "CI", "Deploy")
    expect(world.status(S1), "pending", 3)


def test_runs_on_other_branches_are_ignored(world: World) -> None:
    world.run_on("CI", S1, branch="feature")
    world.run_on("Deploy", S1, branch="feature")
    expect(world.status(S1), "pending", 3)


def test_a_failure_on_another_branch_does_not_make_the_line_red(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    world.run_on("CI", S2, conclusion="failure", branch="feature")
    expect(world.status(S1), "green", 0)


def test_later_green_run_fixes_an_earlier_red_one(world: World) -> None:
    world.failed("CI", S1)
    world.green(S2, "CI", "Deploy")
    expect(world.status(S1), "green", 0)


def test_later_red_run_breaks_an_earlier_green_one(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    world.failed("CI", S2)
    expect(world.status(S1), "red", 1)


def test_later_running_run_does_not_take_back_an_earlier_green(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    world.running("CI", S2)
    expect(world.status(S1), "green", 0)


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped"])
def test_cancelled_or_skipped_run_alone_proves_nothing(world: World, conclusion: str) -> None:
    world.failed("CI", S1, conclusion=conclusion)
    expect(world.status(S1), "pending", 3)


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped"])
def test_cancelled_or_skipped_run_does_not_hide_a_green_one(world: World, conclusion: str) -> None:
    world.green(S1, "CI", "Deploy")
    world.failed("CI", S2, conclusion=conclusion)
    expect(world.status(S1), "green", 0)


def test_cancelled_run_is_not_a_failure(world: World) -> None:
    world.failed("CI", S1, conclusion="cancelled")
    world.green(S1, "CI", "Deploy")
    expect(world.status(S1), "green", 0)


def test_other_workflows_do_not_count(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    world.failed("Lint", S1)
    world.failed("Docs", S1)
    expect(world.status(S1), "green", 0)


def test_workflow_is_matched_by_name_not_by_commit_title(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Nightly", S1)
    world.state["repos"][HERE]["runs"][-1]["title"] = "Deploy"
    expect(world.status(S1), "pending", 3)


def test_repository_without_deploy_is_decided_by_ci_alone(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\nship:\n  ci: CI\n')
    w.green(S1, "CI")
    expect(w.status(S1), "green", 0)
    assert w.writes() == []


def test_without_a_ship_key_ci_is_named_ci_and_there_is_no_deploy(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\n')
    w.green(S1, "CI")
    w.failed("Deploy", S1)
    expect(w.status(S1), "green", 0)


def test_without_a_ship_key_red_ci_is_red(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\n')
    w.failed("CI", S1)
    expect(w.status(S1), "red", 1)


def test_workflow_names_come_from_the_profile(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\nship:\n  ci: Main CI\n  deploy: Ship it\n')
    w.green(S1, "CI", "Deploy")  # the default names mean nothing for this profile
    r = w.status(S1)  # D63 (#151): a name that is not a workflow of the repository is exit 4
    assert verdict(r) not in ("green", "red", "pending"), r.stdout
    assert r.returncode == 4, r.stdout + r.stderr
    w.workflows_listed("Main CI", "Ship it")  # the workflows exist, with no runs yet
    expect(w.status(S1), "pending", 3)
    w.green(S1, "Main CI", "Ship it")
    expect(w.status(S1), "green", 0)


def test_default_profile_path_is_the_factory_yaml_of_the_working_directory(tmp_path: Path) -> None:
    w = World(tmp_path)
    (tmp_path / "proj" / ".factory").mkdir(parents=True)
    (tmp_path / "proj" / ".factory" / "factory.yaml").write_text(
        'methodology: "0.1"\nship:\n  ci: Main CI\n', encoding="utf-8"
    )
    w.green(S1, "Main CI")
    r = w.command("deploy-status", S1, "--repo", HERE, cwd=tmp_path / "proj")
    expect(r, "green", 0)


def test_only_the_named_repository_is_read(world: World) -> None:
    world.green(S1, "CI", "Deploy", repo=OTHER)
    expect(world.status(S1), "pending", 3)


def test_unreadable_profile_gives_no_verdict(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    r = world.command("deploy-status", S1, "--repo", HERE, "--profile", str(world.base / "no.yaml"))
    assert verdict(r) not in ("green", "red", "pending"), r.stdout
    assert r.returncode == 4, r.stdout + r.stderr


def test_github_failure_gives_no_verdict_never_green(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    r = world.status(S1, fail_all=True)
    assert verdict(r) not in ("green", "red", "pending"), r.stdout
    assert r.returncode == 4, r.stdout + r.stderr


# ---------------------------------- runs are looked up per workflow, as the REST API has them


def test_deploy_run_named_apart_from_its_workflow_is_found(world: World) -> None:
    # Learning Factory's deploy.yml sets `run-name: Deploy <sha>`: the run's name is not "Deploy".
    world.green(S1, "CI")
    world.run_on("Deploy", S1, run_name="Deploy " + S1[:7])
    expect(world.status(S1), "green", 0)
    assert world.writes() == []


def test_deploy_run_with_its_own_name_still_running_is_pending(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Deploy", S1, status="in_progress", run_name="Deploy " + S1[:7])
    expect(world.status(S1), "pending", 3)


def test_deploy_run_with_its_own_name_that_failed_is_red(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Deploy", S1, conclusion="failure", run_name="Deploy " + S1[:7])
    expect(world.status(S1), "red", 1)


def test_a_run_is_told_by_its_workflow_not_by_a_name_that_looks_like_one(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Nightly", S1, run_name="Deploy " + S1[:7])  # not a run of the Deploy workflow
    world.run_on("CI", S1, run_name="Deploy")  # a CI run that is named Deploy
    expect(world.status(S1), "pending", 3)


@pytest.mark.parametrize("long", ["CI", "Deploy"])
def test_the_decisive_run_on_the_second_page_is_found(world: World, long: str) -> None:
    world.green(S1, "CI", "Deploy")
    for _ in range(105):  # newer runs that prove nothing, more than a page of 100
        world.run_on(long, S3, conclusion="cancelled")
    expect(world.status(S1), "green", 0)


def test_a_red_run_on_the_second_page_is_found(world: World) -> None:
    world.green(S1, "CI")
    world.failed("Deploy", S1)
    for _ in range(105):
        world.run_on("Deploy", S3, conclusion="cancelled")
    expect(world.status(S1), "red", 1)


# --------------------- a deploy of a later head counts only if it began after this commit's CI


@pytest.mark.parametrize("own", ["running", "none"])
def test_an_older_workflow_run_deploy_of_a_later_head_does_not_count(
    world: World, own: str
) -> None:
    world.run_on("CI", S1, created=1, completed=5)  # the CI that made S1 green ends at 5
    world.run_on("Deploy", S2, event="workflow_run", created=3, completed=4)  # began before it
    if own == "running":
        world.run_on("Deploy", S1, status="in_progress", event="workflow_run", created=6)
    expect(world.status(S1), "pending", 3)


@pytest.mark.parametrize("began", [5, 6])
def test_a_workflow_run_deploy_of_a_later_head_that_began_after_the_ci_counts(
    world: World, began: int
) -> None:
    world.run_on("CI", S1, created=1, completed=5)
    world.run_on("Deploy", S2, event="workflow_run", created=began, completed=began + 2)
    expect(world.status(S1), "green", 0)  # at the completion of the CI counts, too


def test_the_commits_own_deploy_counts_when_it_began_after_its_ci(world: World) -> None:
    # D63 (#151): the Deploy created before its own CI completed answers pending (see the #151
    # exam); one created at or after that completion counts.
    world.run_on("CI", S1, created=1, completed=5)
    world.run_on("Deploy", S1, event="workflow_run", created=6, completed=7)
    expect(world.status(S1), "green", 0)


# ------------------------------------------------------------------ the repository asked for


def test_green_runs_only_on_this_repository_are_pending_for_the_other_one(world: World) -> None:
    world.green(S1, "CI", "Deploy")  # on HERE only
    expect(world.status(S1, repo=OTHER), "pending", 3)


def test_green_runs_on_the_repository_asked_for_are_green(world: World) -> None:
    world.green(S1, "CI", "Deploy", repo=OTHER)
    expect(world.status(S1, repo=OTHER), "green", 0)
    world.failed("CI", S2)  # a red run on HERE does not touch the verdict for OTHER
    expect(world.status(S1, repo=OTHER), "green", 0)


# ----------------------------------------------------- no verdict without gh, and no profile


def test_gh_missing_from_the_path_gives_no_verdict_never_green(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    r = world.status(S1, no_gh=True)
    assert "Traceback" not in r.stderr, r.stderr
    assert verdict(r) not in ("green", "red", "pending"), r.stdout
    assert r.returncode == 4, r.stdout + r.stderr


def test_no_profile_flag_and_no_factory_yaml_means_ci_alone(world: World) -> None:
    bare = world.base / "bare"
    bare.mkdir()
    world.green(S1, "CI")
    world.failed("Deploy", S1)  # no deploy is configured by default: it means nothing
    expect(world.command("deploy-status", S1, "--repo", HERE, cwd=bare), "green", 0)


def test_no_profile_flag_and_no_factory_yaml_red_ci_is_red(world: World) -> None:
    bare = world.base / "bare"
    bare.mkdir()
    world.failed("CI", S1)
    expect(world.command("deploy-status", S1, "--repo", HERE, cwd=bare), "red", 1)


def test_no_profile_flag_and_no_factory_yaml_running_ci_is_pending(world: World) -> None:
    bare = world.base / "bare"
    bare.mkdir()
    world.running("CI", S1)
    expect(world.command("deploy-status", S1, "--repo", HERE, cwd=bare), "pending", 3)


def test_ship_key_is_valid_in_a_profile(tmp_path: Path) -> None:
    f = tmp_path / "factory.yaml"
    f.write_text(
        'methodology: "0.1"\nship:\n  ci: CI\n  deploy: Deploy\n', encoding="utf-8"
    )
    r = run_module("factory_tools", "profile", "check", str(f), cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "ship, path",
    [
        ("  bogus: x" + NL, "ship.bogus"),
        ("  ci: 5" + NL, "ship.ci"),
        ("  deploy: ''" + NL, "ship.deploy"),
        ("  ci: [CI]" + NL, "ship.ci"),
    ],
)
def test_bad_ship_key_is_a_profile_error(tmp_path: Path, ship: str, path: str) -> None:
    f = tmp_path / "factory.yaml"
    f.write_text('methodology: "0.1"\nship:\n' + ship, encoding="utf-8")
    r = run_module("factory_tools", "profile", "check", str(f), cwd=tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert path in r.stdout, r.stdout  # reported at the key, not as an unknown `ship`
    assert "ship: unknown key" not in r.stdout, r.stdout


def test_profile_docs_describe_the_ship_key() -> None:
    text = (ROOT / "docs" / "profile.md").read_text(encoding="utf-8")
    assert re.search(r"^#+ .*`ship`", text, re.M), "docs/profile.md has no `ship` section"


# ----------------------------------------------------------------- criterion 1: wait budget


def budget(
    start: str, now: str, expected: str, *extra: str
) -> subprocess.CompletedProcess[str]:
    return run_module(
        "factory_tools",
        "wait-budget",
        "--pass-start",
        start,
        "--now",
        now,
        "--expected-minutes",
        expected,
        *extra,
    )


def at(minutes: int) -> str:
    return f"2026-11-29T{8 + minutes // 60:02d}:{minutes % 60:02d}:00Z"


@pytest.mark.parametrize(
    "elapsed, expected, word, code",
    [
        (5, 40, "wait", 0),  # early pass, plenty of room
        (30, 40, "wait", 0),
        (74, 20, "wait", 0),  # just inside the 75-minute line, and 36 minutes left
        (75, 20, "stop", 1),  # on the line
        (90, 10, "stop", 1),  # past it, though time is left
        (65, 45, "wait", 0),  # exactly as much time left as expected: not shorter
        (66, 45, "stop", 1),  # 44 left, 45 expected: shorter, stop before the 75 line
        (70, 45, "stop", 1),
        (0, 111, "stop", 1),  # the expected time alone is longer than the whole run limit
    ],
)
def test_budget_check_decides_wait_or_stop(
    elapsed: int, expected: int, word: str, code: int
) -> None:
    expect(budget(START, at(elapsed), str(expected)), word, code)


def test_budget_stops_when_remaining_time_is_shorter_than_expected_ci_plus_deploy() -> None:
    expect(budget(START, at(60), "55"), "stop", 1)  # 50 left, 55 expected, 60 of 75 used


def test_budget_limits_can_be_changed() -> None:
    expect(budget(START, at(50), "10", "--budget-minutes", "45"), "stop", 1)
    expect(budget(START, at(50), "10", "--budget-minutes", "60"), "wait", 0)
    expect(budget(START, at(20), "45", "--run-limit-minutes", "60"), "stop", 1)
    expect(budget(START, at(10), "45", "--run-limit-minutes", "60"), "wait", 0)


def test_budget_accepts_an_explicit_offset_for_utc() -> None:
    r = budget("2026-11-29T08:00:00+00:00", "2026-11-29T09:20:00+00:00", "20")
    expect(r, "stop", 1)  # 80 minutes elapsed


def test_budget_now_defaults_to_the_current_time() -> None:
    r = run_module(
        "factory_tools",
        "wait-budget",
        "--pass-start",
        "2020-01-01T00:00:00Z",
        "--expected-minutes",
        "30",
    )
    expect(r, "stop", 1)  # a pass that started years ago is long past its budget


@pytest.mark.parametrize("expected", ["nan", "inf", "NaN", "infinity"])
def test_budget_non_finite_expected_minutes_gives_no_wait_or_stop(expected: str) -> None:
    r = budget(START, at(10), expected)
    assert "invalid choice" not in r.stderr, "the command does not exist yet:\n" + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert verdict(r) not in ("wait", "stop"), r.stdout
    assert r.returncode == 4, r.stdout + r.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["--pass-start", "not-a-time", "--now", "2026-11-29T09:00:00Z", "--expected-minutes", "30"],
        ["--pass-start", START, "--now", "2026-11-29T07:00:00Z", "--expected-minutes", "30"],
        ["--pass-start", START, "--now", "2026-11-29T09:00:00Z", "--expected-minutes", "abc"],
        ["--now", "2026-11-29T09:00:00Z", "--expected-minutes", "30"],
    ],
)
def test_budget_bad_input_gives_no_wait_or_stop(args: list[str]) -> None:
    r = run_module("factory_tools", "wait-budget", *args)
    assert "invalid choice" not in r.stderr, "the command does not exist yet:\n" + r.stderr
    assert verdict(r) not in ("wait", "stop"), r.stdout
    assert r.returncode in (2, 4), r.stdout + r.stderr


# --------------------------------------------------------------- criteria 1, 2: skill text


def skill() -> str:
    assert SKILL.is_file(), "missing " + str(SKILL.relative_to(ROOT))
    return SKILL.read_text(encoding="utf-8")


def step(number: int) -> str:
    m = re.search(
        rf"^## {number} - .*?(?=^## \d+ - |^## Never|\Z)", skill(), re.M | re.S
    )
    assert m, f"the skill has no step {number}"
    return m.group(0)


def has(text: str, *patterns: str) -> None:
    for p in patterns:
        assert re.search(p, text, re.I | re.S), "missing in the text: " + p


def pending_closes_part() -> str:
    t = step(0)
    m = re.search(r"pending close", t, re.I)
    assert m, "step 0 has no 'pending closes' step"
    return t[m.start():]


def test_step_6_sets_a_wait_budget() -> None:
    has(
        step(6),
        r"wait budget",
        r"75 minutes",
        r"remaining time.{0,80}(shorter|less) than.{0,60}expected.{0,40}CI",
        r"Deploy",
        r"factory-tools wait-budget",
    )


def test_step_6_records_pending_closes_in_the_state_file() -> None:
    t = step(6)
    has(t, r"pending close", r"state file|STATE\.md", r"merge commit", r"smoke")
    has(t, r"(does not|do not|never|no) (start|begin).{0,20}(new )?wait")


def test_step_6_ends_the_pass_cleanly_when_the_budget_is_spent() -> None:
    has(step(6), r"(end|ends|stop|stops) (the|this) pass( cleanly)?|pass ends cleanly")


def test_step_8_carries_the_wait_budget_too() -> None:
    t = step(8)
    has(t, r"wait budget|75 minutes", r"pending close", r"(end|ends|stop|stops).{0,30}clean")


def test_step_0_has_a_pending_closes_step() -> None:
    pending_closes_part()


def test_step_0_pending_close_is_judged_by_deploy_status() -> None:
    has(step(0), r"factory-tools deploy-status")


def test_step_0_green_pending_close_is_smoked_and_closed_with_evidence() -> None:
    part = pending_closes_part()
    has(part, r"green.{0,200}smoke.{0,200}clos.{0,120}evidence")
    has(part, r"commit or a later one|or a later (commit|one)")


def test_step_0_red_pending_close_opens_an_incident_as_in_step_1() -> None:
    has(pending_closes_part(), r"red.{0,200}incident.{0,120}step 1")


def test_step_0_running_pending_close_is_kept_for_later() -> None:
    part = pending_closes_part()
    has(part, r"(running|pending).{0,200}(keep|kept|leave|left).{0,100}(later|next)")


def near(text: str, a: str, b: str, window: int = 300) -> None:
    """`a` and `b` are both in the text, within `window` characters, in either order."""
    has(text, rf"(?:{a}).{{0,{window}}}(?:{b})|(?:{b}).{{0,{window}}}(?:{a})")


def test_step_0_passes_the_profile_of_the_repository_s_clone_to_deploy_status() -> None:
    part = pending_closes_part()
    has(part, r"factory-tools deploy-status[^\n]*--profile")
    near(part, r"--profile", r"clone", 200)


def test_step_0_exit_4_keeps_the_entry_and_notes_it() -> None:
    part = pending_closes_part()
    near(part, r"exit( code)? 4", r"\b(keep|kept)\b")
    near(part, r"exit( code)? 4", r"\bnote\b")


def test_step_6_waits_with_deploy_status() -> None:
    has(step(6), r"factory-tools deploy-status")


def test_step_5_checks_the_wait_budget_before_watching_pr_checks() -> None:
    t = step(5)
    has(t, r"gh pr checks", r"wait-budget")
    near(t, r"wait-budget", r"\b(first|before)\b", 150)


def test_step_3_checks_the_wait_budget_before_waiting_for_ci_after_a_rebase() -> None:
    t = step(3)
    has(t, r"rebase", r"wait-budget")
    near(t, r"wait-budget", r"\b(first|before)\b", 150)
    near(t, r"rebase", r"wait-budget", 250)


def test_the_expected_minutes_come_from_the_durations_of_the_last_green_runs() -> None:
    has(
        skill(),
        r"durations?.{0,200}(last|latest|previous|recent).{0,80}green.{0,150}(CI|Deploy)"
        r"|(last|latest|previous|recent).{0,80}green.{0,150}(CI|Deploy).{0,150}durations?",
    )
