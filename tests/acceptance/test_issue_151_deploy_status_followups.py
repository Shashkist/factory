"""Issue #151: deploy-status counts a Deploy only after its CI, missing workflows, fork runs.

Contract: decision D63 (it changes D50). Read it in docs/factory/DECISIONS.md.

1. A `workflow_run` Deploy counts for a commit only if the newest CI run on the default branch
   created before that Deploy is at that commit or a later one and completed green at or before
   the Deploy's `created_at`. Otherwise it does not count (pending, or an older decisive run).
   A Deploy whose deploy step was skipped (main moved on) still ends `success`: it proves nothing.
2. `actions/workflows` is read 100 per page; a configured CI or Deploy name that is not a
   workflow of the repository is exit 4 with `workflow <name> not found` (no verdict word).
3. Runs count only when `head_repository.full_name` is the asked repository (a fork's `main`,
   including its `workflow_run` runs, is ignored). Pull request runs stay ignored.
4. The skill's steps 3, 5 and 6 never wait on `gh pr checks ... --watch`: they poll, and run
   `factory-tools wait-budget` before each check.
5. Step 0: a red pending close keeps its entry, with the incident number.
6. docs/tools.md (deploy-status): pull request runs are ignored, a missing workflow answers
   exit 4, the scan stops after 10 pages of 100.

The two older #138 cases that D63 replaces are changed in test_issue_138_wait_budget.py.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest
from deploy_status_world import S1, S2, S3, World
from helpers import ROOT
from test_issue_138_wait_budget import expect, verdict

SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"
TOOLS = ROOT / "docs" / "tools.md"
FORK = "someone/factory"


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def no_verdict(r: subprocess.CompletedProcess[str], word_in_output: str | None = None) -> None:
    out = r.stdout + r.stderr
    assert verdict(r) not in ("green", "red", "pending"), out
    assert r.returncode == 4, out
    if word_in_output:
        assert word_in_output in out, out


# ------------------------------------ 1: a Deploy counts only after the CI that preceded it


@pytest.mark.parametrize("head", [S1, S2])
def test_a_deploy_created_before_its_own_ci_completed_is_pending(
    world: World, head: str
) -> None:
    world.run_on("CI", S1, created=1, completed=5)
    world.run_on("Deploy", head, event="workflow_run", created=2, completed=3)
    expect(world.status(S1), "pending", 3)


def test_a_deploy_created_at_the_completion_of_its_ci_counts(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=5)
    world.run_on("Deploy", S1, event="workflow_run", created=5, completed=7)
    expect(world.status(S1), "green", 0)


def test_a_skipped_deploy_while_a_newer_ci_runs_does_not_count(world: World) -> None:
    # Replay of 1a96a57 (Deploy 46335371948: its deploy step skipped because main had moved on).
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, created=2.5, completed=20)  # the newer commit's CI, still running
    world.run_on("Deploy", S1, event="workflow_run", created=3, completed=4)  # "success"
    expect(world.status(S1), "pending", 3)


def test_a_skipped_deploy_with_the_newer_ci_still_in_progress_does_not_count(
    world: World,
) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, status="in_progress", conclusion=None, created=2.5)
    world.run_on("Deploy", S1, event="workflow_run", created=3, completed=4)
    expect(world.status(S1), "pending", 3)


def test_the_later_deploy_created_after_the_newer_ci_went_green_counts(world: World) -> None:
    # The same history, once the shipping Deploy exists (46337317381 shipped the code).
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, created=2.5, completed=20)
    world.run_on("Deploy", S1, event="workflow_run", created=3, completed=4)  # skipped
    world.run_on("Deploy", S2, event="workflow_run", created=21, completed=25)
    expect(world.status(S1), "green", 0)


def test_the_later_deploy_that_failed_is_red_whatever_the_skipped_one_said(
    world: World,
) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, created=2.5, completed=20)
    world.run_on("Deploy", S1, event="workflow_run", created=3, completed=4)  # skipped
    world.run_on("Deploy", S2, event="workflow_run", conclusion="failure", created=21)
    expect(world.status(S1), "red", 1)


def test_a_deploy_counts_when_a_newer_ci_began_only_after_it(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("Deploy", S1, event="workflow_run", created=3, completed=4)
    world.run_on("CI", S2, created=5, completed=9)  # created after the Deploy: irrelevant to it
    expect(world.status(S1), "green", 0)


def test_the_second_replay_shape_is_pending_until_the_real_deploy(world: World) -> None:
    # Replay of 299acbe (Deploy 46315702940 skipped; shipped later by 46323083821).
    world.run_on("CI", S1, created=1, completed=3)
    world.run_on("CI", S3, created=2, completed=30)  # the newest CI before the Deploy below
    world.run_on("Deploy", S1, event="workflow_run", created=3.5, completed=4.5)
    expect(world.status(S1), "pending", 3)
    world.run_on("Deploy", S3, event="workflow_run", created=31, completed=36)
    expect(world.status(S1), "green", 0)


# -------------------------------------- 2: a missing workflow is exit 4; workflows 100 a page


def test_a_missing_deploy_workflow_is_exit_4_and_named(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\nship:\n  ci: CI\n  deploy: Ship it\n')
    w.green(S1, "CI")
    no_verdict(w.status(S1), "workflow Ship it not found")


def test_a_missing_ci_workflow_is_exit_4_and_named(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\nship:\n  ci: Main CI\n')
    w.green(S1, "Deploy")
    no_verdict(w.status(S1), "workflow Main CI not found")


def test_a_missing_workflow_is_exit_4_even_when_the_other_one_is_red(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\nship:\n  ci: CI\n  deploy: Ship it\n')
    w.failed("CI", S1)
    no_verdict(w.status(S1), "workflow Ship it not found")


def test_the_default_ci_name_missing_is_exit_4_too(tmp_path: Path) -> None:
    w = World(tmp_path, profile='methodology: "0.1"\n')
    w.repo["workflows"] = {"Lint": 301}
    no_verdict(w.status(S1), "workflow CI not found")


def test_a_workflow_with_no_runs_yet_is_pending_not_missing(world: World) -> None:
    world.green(S1, "CI")  # Deploy is a workflow of the repository (listed), with no run
    expect(world.status(S1), "pending", 3)


def test_a_workflow_beyond_the_first_thirty_is_found(world: World) -> None:
    world.workflows_listed(*["Filler " + str(i) for i in range(40)])
    world.green(S1, "CI", "Deploy")
    expect(world.status(S1), "green", 0)


def test_a_workflow_beyond_the_first_thirty_that_is_red_is_red(world: World) -> None:
    world.workflows_listed(*["Filler " + str(i) for i in range(40)])
    world.green(S1, "CI")
    world.failed("Deploy", S1)
    expect(world.status(S1), "red", 1)


def test_the_workflow_list_is_asked_100_to_a_page(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    expect(world.status(S1), "green", 0)
    calls = json.loads(world.state_path.read_text(encoding="utf-8"))["calls"]
    listing = [c for c in calls if any(a.split("?")[0].endswith("/actions/workflows") for a in c)]
    assert listing, calls
    for c in listing:
        assert "per_page=100" in " ".join(c) or "--paginate" in c, c


# ----------------------------------------------- 3: runs of a fork are not runs of this one


def test_green_runs_of_a_fork_s_main_are_not_green(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Deploy", S1, head_repo=FORK)
    expect(world.status(S1), "pending", 3)


def test_a_fork_s_workflow_run_deploy_is_not_a_deploy(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("Deploy", S1, event="workflow_run", created=3, completed=4, head_repo=FORK)
    expect(world.status(S1), "pending", 3)


def test_a_fork_s_green_ci_is_not_this_repository_s_ci(world: World) -> None:
    world.run_on("CI", S1, head_repo=FORK)
    world.run_on("Deploy", S1)
    expect(world.status(S1), "pending", 3)


def test_a_red_run_of_a_fork_s_main_does_not_make_the_line_red(world: World) -> None:
    world.green(S1, "CI", "Deploy")
    world.run_on("CI", S3, conclusion="failure", head_repo=FORK)
    expect(world.status(S1), "green", 0)


def test_a_fork_s_deploy_run_does_not_hide_the_repository_s_own_one(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Deploy", S1, conclusion="failure", head_repo=FORK)  # newest, but a fork's
    world.run_on("Deploy", S1, created=0.5)  # the repository's own, older
    expect(world.status(S1), "green", 0)


def test_pull_request_runs_stay_ignored(world: World) -> None:
    world.green(S1, "CI")
    world.run_on("Deploy", S1, event="pull_request")
    world.run_on("Deploy", S1, event="pull_request_target")
    expect(world.status(S1), "pending", 3)


# ------------------------------------------------------------------ skill text (steps 0, 3, 5, 6)


def skill() -> str:
    assert SKILL.is_file(), "missing " + str(SKILL.relative_to(ROOT))
    return SKILL.read_text(encoding="utf-8")


def step(number: int) -> str:
    m = re.search(rf"^## {number} - .*?(?=^## \d+ - |^## Never|\Z)", skill(), re.M | re.S)
    assert m, f"the skill has no step {number}"
    return m.group(0)


def has(text: str, *patterns: str) -> None:
    for p in patterns:
        assert re.search(p, text, re.I | re.S), "missing in the text: " + p


NEGATION = re.compile(r"\b(without|no|not|never|instead of|rather than|don't|do not)\b", re.I)


@pytest.mark.parametrize("number", [3, 5, 6])
def test_no_step_blocks_on_gh_pr_checks_watch(number: int) -> None:
    t = step(number)
    for m in re.finditer(r"--watch", t):
        before = t[max(0, m.start() - 80): m.start()]
        assert NEGATION.search(before), (
            f"step {number} still waits with --watch (poll instead): ..." + before + "--watch"
        )


@pytest.mark.parametrize("number", [3, 5])
def test_the_pr_ci_wait_polls_with_a_budget_check_before_each_check(number: int) -> None:
    t = step(number)
    has(t, r"gh pr checks", r"\bpoll", r"wait-budget")
    has(
        t,
        r"wait-budget.{0,250}(before each|each time|every|each (check|poll))"
        r"|(before each|each time|every|each (check|poll)).{0,250}wait-budget",
    )


def test_step_6_runs_the_budget_check_before_each_check() -> None:
    has(
        step(6),
        r"wait-budget.{0,250}(before each|each time|every|each (check|poll))"
        r"|(before each|each time|every|each (check|poll)).{0,250}wait-budget",
        r"factory-tools deploy-status",
    )


def test_the_red_pending_close_keeps_its_entry_with_the_incident_number() -> None:
    t = step(0)
    m = re.search(r"pending close", t, re.I)
    assert m, "step 0 has no 'pending closes' step"
    part = t[m.start():]
    bullet = re.search(r"^\s*- `red`.*?(?=^\s*- `|\Z)", part, re.M | re.S)
    assert bullet, "step 0 has no `red` bullet in the pending closes"
    text = bullet.group(0)
    has(text, r"incident.{0,40}step 1")
    has(text, r"\b(keep|kept|leave|left)\b.{0,80}(entry|list)|(entry|list).{0,80}\b(keep|kept)\b")
    has(text, r"incident (number|#)|number of the incident|incident.{0,30}\bnumber\b")


# ---------------------------------------------------------------------------- docs/tools.md


def deploy_status_docs() -> str:
    assert TOOLS.is_file(), "missing docs/tools.md"
    t = TOOLS.read_text(encoding="utf-8")
    m = re.search(r"^## `factory-tools deploy-status`.*?(?=^## |\Z)", t, re.M | re.S)
    assert m, "docs/tools.md has no deploy-status section"
    return m.group(0)


def test_tools_md_says_pull_request_runs_are_ignored() -> None:
    has(
        deploy_status_docs(),
        r"pull[ _-]request.{0,100}ignored|ignor.{0,100}pull[ _-]request",
    )


def test_tools_md_says_a_missing_workflow_answers_exit_4() -> None:
    t = deploy_status_docs()
    has(t, r"workflow[^.\n]{0,100}not found|not found[^.\n]{0,100}workflow")
    has(
        t,
        r"(workflow[^.\n]{0,100}not found|not found[^.\n]{0,100}workflow)"
        r"[^.\n]{0,100}\b4\b|\b4\b[^.\n]{0,100}"
        r"(workflow[^.\n]{0,100}not found|not found[^.\n]{0,100}workflow)",
    )


def test_tools_md_says_the_scan_stops_after_10_pages_of_100() -> None:
    has(deploy_status_docs(), r"10 pages of 100|10 pages.{0,40}\b100\b")
