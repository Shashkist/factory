"""Issue #190: the merge gate holds a workflow change whose heavy check did not really run.

Ported from Learning Factory's retired exams: test_issue_608_gate_skipped_exam.py (the workflow
part), test_issue_611_gate_docker_rename.py and test_issue_645_gate_docker_per_repo.py.

Contract chosen here (the issue leaves the names open)
------------------------------------------------------
Two optional top-level keys of the project profile (`.factory/factory.yaml`), both non-empty
strings naming a check:

  heavy_check:    the check a `.github/workflows/` change needs ("docker" for Learning Factory).
                  A check belongs to it when its name is exactly that, or that name followed by
                  " (" (a matrix leg: "docker (heavy)"). "docker-image" is not "docker".
  changes_check:  the path-filter check ("changes"). A SKIPPED heavy check is only believed
                  when this check concluded SUCCESS.

`heavy_check` absent (or no profile file at all) means no rule: the gate behaves as before.

Where the gate reads the profile (decision D83)
-----------------------------------------------
Without `--profile`, `factory-tools merge-gate <pr> --repo <owner/name>` reads the profile of the
repository named by `--repo` at the PR's BASE branch, never the working directory's
`.factory/factory.yaml` and never the PR's head. The base branch is the PR's `baseRefName`
(`gh pr view --json baseRefName`); the call is exactly

    gh api repos/<owner/name>/contents/.factory/factory.yaml?ref=<baseRefName>

and answers GitHub's contents JSON: {"type": "file", "encoding": "base64", "content": "<base64,
may contain newlines>"}. (Without `--repo` the repository is the one the gate already reads the
PR from.)
  * Not found (gh exits non-zero with `HTTP 404` / `Not Found` on stderr) means no profile, so no
    rule: the gate behaves as before.
  * Any other failure holds the PR with a HOLD line that mentions the profile (fail closed): another
    non-zero gh exit, JSON that is not a file, content that is not decodable base64 (or not
    text), YAML that is broken, a profile that is invalid, a key that is not a non-empty string.
  * `--profile PATH` still wins: that file is read and the contents call is not needed. A
    `--profile` naming a missing or broken file holds (mentions the profile). `factory-tools
    profile render` has the same flag.
  * The working directory's profile is ignored without `--profile`.
  * The PR cannot drop its own rule: only the base ref is asked, never the head ref.
  * Per repository (ported from 645): `--repo OTHER` reads OTHER's profile, not the default
    repository's.
`factory-tools profile check` accepts both keys and rejects a non-string.

With `heavy_check` set:
  * a PR that changes any file under `.github/workflows/` (either side of a rename, in any
    commit) holds unless at least one check of that name exists and EVERY one of them (every
    matrix leg) concluded SUCCESS. SKIPPED, NEUTRAL, CANCELLED, missing, pending: HOLD, with a
    HOLD line naming the heavy check.
  * without a workflow change, a SKIPPED heavy check holds when `changes_check` did not conclude
    SUCCESS (missing, skipped or failed); with `changes_check` SUCCESS it still merges. A heavy
    check that is absent without a workflow change does not hold.

Also: `factory-tools ci-paths heavy <base> <head>` counts both sides of a rename.

Not ported: the 100-commit pagination cases of the 611 exam (the Gate reads `pr view` commits;
that is a separate concern) and the shipped repos.yaml cases (there is no repos.yaml here).

Observable behaviour only: the real commands against the fake gh of merge_gate_world and
throwaway git repositories.
"""

import subprocess
from pathlib import Path

import pytest
from helpers import run_module
from merge_gate_world import (
    CODE_FILE,
    EXAM_FILE,
    HEAD,
    HERE,
    OTHER,
    Gate,
    check,
    holds,
)

CI_YML = ".github/workflows/ci.yml"
DEPLOY_YML = ".github/workflows/deploy.yml"
PROFILE_REL = Path(".factory") / "factory.yaml"
KEYS = "heavy_check: docker\nchanges_check: changes\n"


def renamed(new, old):
    return {"status": "renamed", "filename": new, "previous_filename": old}


@pytest.fixture
def make(tmp_path):
    def build(profile=KEYS, rollup_extra=(), changes="SUCCESS", **over):
        # Rollup: the usual green checks, a path-filter check, then the case's own checks.
        extra = list(rollup_extra)
        if changes is not None:
            extra.insert(0, check("changes", changes))
        gh = Gate(tmp_path, statusCheckRollup=[check("unit"), check("exam-integrity"), *extra],
                  **over)
        if profile is not None:
            gh.serve_profile("methodology: '0.1'\n" + profile)
        return gh

    return build


def in_workdir(tmp_path, text):
    """A profile file in the gate's working directory (which the gate must ignore)."""
    target = tmp_path / "work" / PROFILE_REL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("methodology: '0.1'\n" + text, encoding="utf-8")


def profile_calls(gh):
    """The gh arguments of every contents call for the profile, in order."""
    return [a for call in gh.calls() for a in call if "/contents/.factory/factory.yaml" in a]


def named(lines, word):
    return [ln for ln in holds(lines) if word in ln]


def commits(gh, *per_commit):
    """Set the changed files per commit (oldest first); the last commit is the head."""
    oids = [format(i + 1, "040x") for i in range(len(per_commit) - 1)] + [HEAD]
    gh.pr["commits"] = [{"oid": o} for o in oids]
    gh.files = dict(zip(oids, [list(c) for c in per_commit], strict=True))


# ---- criterion 1: a profile key names the check; absent means no rule ----------------------


def test_workflow_change_without_the_key_merges_without_a_heavy_check(make):
    gh = make(profile="")
    commits(gh, [EXAM_FILE], [CODE_FILE, CI_YML])
    assert gh.run() == (0, ["MERGE"])


def test_workflow_change_without_any_remote_profile_merges(make):
    gh = make(profile=None)
    commits(gh, [EXAM_FILE], [CODE_FILE, CI_YML])
    assert gh.run() == (0, ["MERGE"])


def test_skipped_docker_without_the_key_keeps_the_old_rule(make):
    gh = make(profile="", rollup_extra=[check("docker", "SKIPPED")])
    commits(gh, [EXAM_FILE], [CODE_FILE, CI_YML])
    assert gh.run() == (0, ["MERGE"])


def test_key_absent_in_one_repository_profile_does_not_hold_the_other(make, tmp_path):
    # per repository (ported from 645): the rule follows the profile that is given
    gh = make(profile=None)
    commits(gh, [CI_YML])
    other = tmp_path / "other.yaml"
    other.write_text("methodology: '0.1'\n", encoding="utf-8")
    assert gh.run("--repo", OTHER, "--profile", str(other)) == (0, ["MERGE"])


def test_key_set_in_the_given_profile_holds_for_the_other_repository(make, tmp_path):
    gh = make(profile=None)
    commits(gh, [CI_YML])
    keyed = tmp_path / "keyed.yaml"
    keyed.write_text("methodology: '0.1'\n" + KEYS, encoding="utf-8")
    code, lines = gh.run("--repo", OTHER, "--profile", str(keyed))
    assert code == 1 and named(lines, "docker"), lines


def test_profile_flag_wins_over_the_remote_profile(make, tmp_path):
    gh = make(profile=KEYS)
    commits(gh, [CI_YML])
    plain = tmp_path / "plain.yaml"
    plain.write_text("methodology: '0.1'\n", encoding="utf-8")
    assert gh.run("--profile", str(plain)) == (0, ["MERGE"])


# ---- D83: where the profile comes from ------------------------------------------------------

BASE = "release-1.2"
HEAD_REF = "f/5-x"
LONG_KEYS = (
    "".join("# a long comment line to make the base64 wrap\n" for _ in range(6)) + KEYS
)


def test_the_profile_is_read_by_one_contents_call_at_the_base_branch_of_repo(make):
    gh = make(baseRefName=BASE, headRefName=HEAD_REF)
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and named(lines, "docker"), lines
    want = "repos/" + HERE + "/contents/.factory/factory.yaml?ref=" + BASE
    assert want in profile_calls(gh), gh.calls()


def test_a_long_remote_profile_with_wrapped_base64_is_read(make):
    gh = make(profile=LONG_KEYS)
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and named(lines, "docker"), lines


@pytest.mark.parametrize(
    "answer",
    [
        {"__error__": "gh: Not Found (HTTP 404)"},
        {"__error__": "HTTP 404: Not Found (https://api.github.com/repos/o/r/contents/x)"},
    ],
)
def test_a_profile_that_is_not_found_means_no_rule(make, answer):
    gh = make(profile=None)
    gh.serve_profile(answer)
    commits(gh, [CI_YML])
    assert gh.run("--repo", HERE) == (0, ["MERGE"])


NOT_FILE = {"type": "file", "encoding": "base64"}
BAD_ANSWERS = {
    "server_error": {"__error__": "gh: HTTP 500: Server Error"},
    "forbidden": {"__error__": "gh: HTTP 403: Resource not accessible", "__code__": 4},
    "directory_listing": {"__json__": [{"type": "file", "name": "factory.yaml"}]},
    "type_dir": {"__json__": {"type": "dir", "path": ".factory/factory.yaml"}},
    "type_submodule": {"__json__": {"type": "submodule"}},
    "base64_not_decodable": {"__json__": {**NOT_FILE, "content": "abcde"}},
    "content_missing": {"__json__": NOT_FILE},
    "content_not_text": {"__json__": {**NOT_FILE, "content": "//79"}},
    "answer_is_not_json_object": {"__json__": "hello"},
    "yaml_broken": "methodology: '0.1'\na: [b\n",
    "not_a_mapping": "- a\n- b\n",
    "key_a_list": "methodology: '0.1'\nheavy_check: [a, b]\n",
    "key_empty": "methodology: '0.1'\nheavy_check: ''\n",
    "key_a_number": "methodology: '0.1'\nheavy_check: 5\n",
    "changes_key_a_list": "methodology: '0.1'\nheavy_check: docker\nchanges_check: [a]\n",
}


@pytest.mark.parametrize("bad", BAD_ANSWERS)
def test_a_remote_profile_that_cannot_be_used_holds_mentioning_the_profile(make, bad):
    gh = make(profile=None)
    gh.serve_profile(BAD_ANSWERS[bad])
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "profile" in ln.lower()], lines


def test_a_failing_profile_call_holds_even_without_a_workflow_change(make):
    gh = make(profile=None)
    gh.serve_profile({"__error__": "gh: HTTP 500: Server Error"})
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "profile" in ln.lower()], lines


def test_a_profile_flag_naming_a_missing_file_holds_mentioning_the_profile(make, tmp_path):
    gh = make(profile=None)
    commits(gh, [CI_YML])
    code, lines = gh.run("--profile", str(tmp_path / "nope.yaml"))
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "profile" in ln.lower()], lines


def test_a_profile_flag_naming_a_broken_file_holds_mentioning_the_profile(make, tmp_path):
    gh = make(profile=KEYS)
    commits(gh, [CI_YML])
    broken = tmp_path / "broken.yaml"
    broken.write_text("a: [b\n", encoding="utf-8")
    code, lines = gh.run("--profile", str(broken))
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "profile" in ln.lower()], lines


def test_a_profile_flag_needs_no_remote_profile(make, tmp_path):
    gh = make(profile=None)
    commits(gh, [CI_YML])
    keyed = tmp_path / "keyed.yaml"
    keyed.write_text("methodology: '0.1'\n" + KEYS, encoding="utf-8")
    code, lines = gh.run("--profile", str(keyed))
    assert code == 1 and named(lines, "docker"), lines


def test_a_profile_flag_wins_over_a_failing_remote_profile(make, tmp_path):
    gh = make(profile=None)
    gh.serve_profile({"__error__": "gh: HTTP 500: Server Error"})
    commits(gh, [CI_YML])
    plain = tmp_path / "plain.yaml"
    plain.write_text("methodology: '0.1'\n", encoding="utf-8")
    assert gh.run("--profile", str(plain)) == (0, ["MERGE"])


def test_profile_flag_wins_over_the_working_directory_file(make, tmp_path):
    gh = make(profile=None)
    in_workdir(tmp_path, KEYS)
    commits(gh, [CI_YML])
    plain = tmp_path / "plain.yaml"
    plain.write_text("methodology: '0.1'\n", encoding="utf-8")
    assert gh.run("--profile", str(plain)) == (0, ["MERGE"])


# the working directory's profile is ignored without --profile


def test_a_keyed_working_directory_profile_is_ignored_without_the_flag(make, tmp_path):
    gh = make(profile=None)
    in_workdir(tmp_path, KEYS)
    commits(gh, [CI_YML])
    assert gh.run("--repo", HERE) == (0, ["MERGE"])


def test_a_broken_working_directory_profile_is_ignored_without_the_flag(make, tmp_path):
    gh = make(profile=None)
    in_workdir(tmp_path, "a: [b\n")
    commits(gh, [CI_YML])
    assert gh.run("--repo", HERE) == (0, ["MERGE"])


def test_an_unkeyed_working_directory_profile_does_not_drop_the_remote_rule(make, tmp_path):
    gh = make(profile=KEYS)
    in_workdir(tmp_path, "")
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and named(lines, "docker"), lines


def test_no_working_directory_profile_does_not_drop_the_remote_rule(make):
    gh = make(profile=KEYS)
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and named(lines, "docker"), lines


# the PR's own head cannot drop the rule: the rule comes from the base ref only


def test_a_pr_cannot_drop_the_rule_by_unkeying_the_profile_on_its_head(make):
    gh = make(profile=None, baseRefName=BASE, headRefName=HEAD_REF)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, ref=BASE)
    gh.serve_profile("methodology: '0.1'\n", ref=HEAD_REF)
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and named(lines, "docker"), lines
    asked = profile_calls(gh)
    assert asked and all(a.endswith("?ref=" + BASE) for a in asked), asked
    assert not [a for a in asked if HEAD_REF in a or "%2F" in a or HEAD in a], asked


def test_a_pr_cannot_add_a_rule_on_its_head_either(make):
    gh = make(profile=None, baseRefName=BASE, headRefName=HEAD_REF)
    gh.serve_profile("methodology: '0.1'\n", ref=BASE)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, ref=HEAD_REF)
    commits(gh, [CI_YML])
    assert gh.run("--repo", HERE) == (0, ["MERGE"])


def test_the_base_branch_comes_from_the_pr_not_from_main(make):
    gh = make(profile=None, baseRefName=BASE)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, ref="main")
    commits(gh, [CI_YML])
    assert gh.run("--repo", HERE) == (0, ["MERGE"])
    assert any(a.endswith("?ref=" + BASE) for a in profile_calls(gh)), gh.calls()


# per repository (ported from 645): --repo OTHER reads OTHER's profile


def test_repo_other_reads_the_profile_of_other_not_of_the_default_repository(make):
    gh = make(profile=None)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, repo=OTHER)
    gh.serve_profile("methodology: '0.1'\n", repo=HERE)
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", OTHER)
    assert code == 1 and named(lines, "docker"), lines
    assert "repos/" + OTHER + "/contents/.factory/factory.yaml?ref=main" in profile_calls(gh)


def test_a_keyed_profile_of_repo_a_does_not_hold_a_pr_of_repo_b(make):
    gh = make(profile=None)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, repo=HERE)
    gh.serve_profile("methodology: '0.1'\n", repo=OTHER)
    commits(gh, [CI_YML])
    assert gh.run("--repo", OTHER) == (0, ["MERGE"])


def test_a_keyed_profile_of_repo_a_does_not_hold_a_pr_of_repo_b_without_a_profile(make):
    gh = make(profile=None)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, repo=HERE)
    commits(gh, [CI_YML])
    assert gh.run("--repo", OTHER) == (0, ["MERGE"])


def test_repo_here_keeps_its_own_rule_when_the_other_has_none(make):
    gh = make(profile=None)
    gh.serve_profile("methodology: '0.1'\n" + KEYS, repo=HERE)
    commits(gh, [CI_YML])
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and named(lines, "docker"), lines


def test_profile_check_accepts_the_two_keys(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\n" + KEYS, encoding="utf-8")
    r = run_module("factory_tools", "profile", "check", str(f))
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("bad", ["heavy_check: 5", "heavy_check: ''", "changes_check: [a]"])
def test_profile_check_rejects_a_key_that_is_not_a_non_empty_string(tmp_path, bad):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\n" + bad + "\n", encoding="utf-8")
    r = run_module("factory_tools", "profile", "check", str(f))
    assert r.returncode != 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "text", ["heavy_check: [a, b]\n", "heavy_check: ''\n", "heavy_check: {x: 1}\n", "a: [b\n"]
)
def test_a_broken_profile_holds_instead_of_turning_into_no_rule(make, text):
    gh = make(profile=text)
    commits(gh, [CI_YML])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "profile" in ln.lower()], lines


# ---- criterion 2: SUCCESS on every leg, SKIPPED is not enough on a workflow change ---------

WORKFLOW_CHANGES = {
    "ci_yml_modified": [[CODE_FILE, CI_YML]],
    "another_workflow_file": [[CODE_FILE, DEPLOY_YML]],
    "only_in_an_early_commit": [[CI_YML], [CODE_FILE], ["scripts/a.py"]],
    "only_in_the_head_commit": [[EXAM_FILE], [CODE_FILE, DEPLOY_YML]],
}
BAD_DOCKER = {
    "missing": [],
    "skipped": [check("docker", "SKIPPED")],
    "neutral": [check("docker", "NEUTRAL")],
    "cancelled": [check("docker", "CANCELLED")],
    "failed": [check("docker", "FAILURE")],
    "pending": [check("docker", "", "IN_PROGRESS")],
    "lookalike_only": [check("docker-image"), check("dockerx"), check("x / docker")],
}


@pytest.mark.parametrize("docker", BAD_DOCKER)
@pytest.mark.parametrize("change", WORKFLOW_CHANGES)
def test_workflow_change_without_a_successful_heavy_check_holds_naming_it(make, change, docker):
    gh = make(rollup_extra=BAD_DOCKER[docker])
    commits(gh, *WORKFLOW_CHANGES[change])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert named(lines, "docker"), lines


def test_skipped_docker_with_the_path_filter_success_still_holds_on_a_workflow_change(make):
    # the corrected rule: a skipped docker job on a workflow PR may mean the PR changed the
    # heavy decision itself (the job's `if:`), so `changes` SUCCESS does not excuse it
    gh = make(rollup_extra=[check("docker", "SKIPPED")], changes="SUCCESS")
    commits(gh, [CODE_FILE, CI_YML])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


@pytest.mark.parametrize("change", WORKFLOW_CHANGES)
def test_workflow_change_with_docker_success_merges(make, change):
    gh = make(rollup_extra=[check("docker")])
    commits(gh, *WORKFLOW_CHANGES[change])
    assert gh.run() == (0, ["MERGE"])


def test_workflow_change_with_docker_success_merges_whatever_the_path_filter_says(make):
    gh = make(rollup_extra=[check("docker")], changes=None)
    commits(gh, [CODE_FILE, CI_YML])
    assert gh.run() == (0, ["MERGE"])


# matrix legs: every one must be SUCCESS


def test_every_matrix_leg_success_merges_on_a_workflow_change(make):
    gh = make(rollup_extra=[check("docker (heavy)"), check("docker (light)")])
    commits(gh, [CI_YML])
    assert gh.run() == (0, ["MERGE"])


@pytest.mark.parametrize("state", ["SKIPPED", "NEUTRAL", "CANCELLED", "FAILURE"])
def test_one_matrix_leg_not_success_holds_naming_docker_on_a_workflow_change(make, state):
    gh = make(rollup_extra=[check("docker (heavy)"), check("docker (light)", state)])
    commits(gh, [CI_YML])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


def test_one_matrix_leg_pending_holds_on_a_workflow_change(make):
    gh = make(rollup_extra=[check("docker (heavy)"), check("docker (light)", "", "QUEUED")])
    commits(gh, [CI_YML])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


def test_all_matrix_legs_skipped_holds_on_a_workflow_change(make):
    gh = make(rollup_extra=[check("docker (heavy)", "SKIPPED"), check("docker (light)", "SKIPPED")])
    commits(gh, [CI_YML])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


def test_a_lookalike_success_does_not_stand_in_for_a_failed_leg(make):
    gh = make(rollup_extra=[check("docker (heavy)", "FAILURE"), check("docker-image")])
    commits(gh, [CI_YML])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


def test_the_named_check_can_be_any_name_from_the_profile(make):
    gh = make(profile="heavy_check: browser exam\nchanges_check: changes\n")
    commits(gh, [CI_YML])
    code, lines = gh.run()
    assert code == 1 and named(lines, "browser exam"), lines
    gh.pr["statusCheckRollup"].append(check("browser exam"))
    assert gh.run() == (0, ["MERGE"])


# ---- the 608 cases: a skipped heavy check without a workflow change ----------------------


def test_skipped_docker_with_the_path_filter_success_and_no_workflow_change_merges(make):
    gh = make(rollup_extra=[check("docker", "SKIPPED")])
    assert gh.run() == (0, ["MERGE"])


def test_skipped_matrix_legs_with_the_path_filter_success_and_no_workflow_change_merge(make):
    gh = make(rollup_extra=[check("docker (heavy)", "SKIPPED"), check("docker (light)", "SKIPPED")])
    assert gh.run() == (0, ["MERGE"])


@pytest.mark.parametrize("changes", [None, "SKIPPED", "FAILURE", "CANCELLED"])
def test_skipped_docker_without_the_path_filter_success_holds_without_a_workflow_change(
    make, changes
):
    gh = make(rollup_extra=[check("docker", "SKIPPED")], changes=changes)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert named(lines, "docker"), lines


def test_no_workflow_change_and_no_docker_check_merges(make):
    assert make().run() == (0, ["MERGE"])


def test_no_workflow_change_and_docker_success_merges(make):
    gh = make(rollup_extra=[check("docker")], changes=None)
    assert gh.run() == (0, ["MERGE"])


def test_the_path_filter_name_comes_from_the_profile(make):
    gh = make(
        profile="heavy_check: docker\nchanges_check: paths\n",
        rollup_extra=[check("docker", "SKIPPED"), check("paths")],
        changes="FAILURE",
    )
    code, lines = gh.run()
    assert code == 1 and "ended in failure" in " ".join(lines), lines


def test_the_path_filter_name_comes_from_the_profile_when_it_is_missing(make):
    gh = make(
        profile="heavy_check: docker\nchanges_check: paths\n",
        rollup_extra=[check("docker", "SKIPPED"), check("paths")],
        changes=None,
    )
    assert gh.run() == (0, ["MERGE"])


# ---- criterion 3: a rename into or out of .github/workflows/ counts both sides -------------

RENAMES = {
    "workflow_renamed_to_another_workflow": renamed(".github/workflows/ci2.yml", CI_YML),
    "workflow_moved_out_of_workflows": renamed("x/ci.yml", CI_YML),
    "file_moved_into_workflows": renamed(".github/workflows/new.yml", "x/ci.yml"),
}


@pytest.mark.parametrize("rename", RENAMES)
def test_a_rename_across_the_workflows_folder_holds_without_a_heavy_success(make, rename):
    gh = make(rollup_extra=[check("docker", "SKIPPED")])
    commits(gh, [RENAMES[rename]])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


@pytest.mark.parametrize("rename", RENAMES)
def test_a_rename_across_the_workflows_folder_without_any_docker_check_holds(make, rename):
    gh = make()
    commits(gh, [RENAMES[rename]])
    code, lines = gh.run()
    assert code == 1 and named(lines, "docker"), lines


@pytest.mark.parametrize("rename", RENAMES)
def test_a_rename_across_the_workflows_folder_with_docker_success_merges(make, rename):
    gh = make(rollup_extra=[check("docker")])
    commits(gh, [RENAMES[rename]])
    assert gh.run() == (0, ["MERGE"])


def test_a_rename_between_light_folders_is_not_a_workflow_change(make):
    gh = make(rollup_extra=[check("docker", "SKIPPED")])
    commits(gh, [renamed("scripts/b.py", "scripts/a.py")])
    assert gh.run() == (0, ["MERGE"])



# ---- criterion 4 (scope addition): ci-paths heavy counts both sides of a rename ------------


def _git(cwd, *args):
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
           "-c", "commit.gpgsign=false", *args]
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _moved(tmp_path, src, dst):
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / src).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / src).write_text("".join(f"line {i}\n" for i in range(40)), encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "one")
    first = _git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / dst).parent.mkdir(parents=True, exist_ok=True)
    _git(tmp_path, "mv", src, dst)
    _git(tmp_path, "commit", "-q", "-m", "two")
    return first, _git(tmp_path, "rev-parse", "HEAD")


def _heavy(repo, base, head):
    r = run_module("factory_tools", "ci-paths", "heavy", base, head, cwd=repo)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.mark.parametrize(
    "src",
    [
        "labs/manager/app/thing.py",
        "labs/web/src/app.tsx",
        ".github/workflows/ci.yml",
        "labs/images/term/Dockerfile",
    ],
)
def test_moving_a_file_out_of_a_heavy_path_is_heavy(tmp_path, src):
    first, head = _moved(tmp_path, src, "docs/moved.txt")
    assert _heavy(tmp_path, first, head) == "true"


def test_moving_a_file_into_a_heavy_path_is_heavy(tmp_path):
    first, head = _moved(tmp_path, "docs/a.txt", "labs/manager/a.txt")
    assert _heavy(tmp_path, first, head) == "true"


def test_moving_a_file_between_light_folders_is_not_heavy(tmp_path):
    first, head = _moved(tmp_path, "docs/a.txt", "scripts/a.txt")
    assert _heavy(tmp_path, first, head) == "false"
