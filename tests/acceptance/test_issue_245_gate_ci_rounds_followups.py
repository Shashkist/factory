"""Exam #245: follow-ups of the CI-round rule of the merge gate (review of #240, D89).

NO NETWORK. Driven as `factory-tools merge-gate 9 --session ...` against the fake `gh` of
merge_gate_world.py, as the #214 exam does. The contract is D89 with its #245 amendment.

* Item 1: when no listed run of the `ship.ci` workflow has the PR's head SHA (`headRefOid`),
  the CI rounds cannot be told: the gate holds with "ci rounds cannot be read" instead of
  counting 0 rounds. This covers a `ship.ci` that no run carries, runs of another workflow
  only, and runs of the branch that all sit on other SHAs.
* Item 2: a runs answer that decodes no page (empty, or only white space) holds with the same
  reason.
* Item 3: the decisions path is read as a repository-relative POSIX path: `./docs/...`,
  backslashes and an absolute path inside the working directory all mean
  docs/factory/DECISIONS.md, so a decisions-only commit still never counts as a round. Under
  D131 a path outside the repository is only the file read for the decision entries; the
  repository path a decisions-only commit must touch comes from the base profile
  (owner_files.decisions, default docs/factory/DECISIONS.md), so a push touching only that path
  is not a round, and a push touching any other file still is.

Item 4 (runs on SHAs that left the PR's commit list are not counted) is documentation only.
The counter cases keep today's behaviour: a head with a run merges, and a decisions-only commit
with the plain path is not a round.
"""

from pathlib import Path

import pytest
from merge_gate_world import (
    CODE_FILE,
    HEAD,
    OTHER,
    Gate,
    assert_single_hold,
    ci_run,
    code_commits,
)

DECISIONS_FILE = "docs/factory/DECISIONS.md"
UNREADABLE = "ci rounds cannot be read"
LIMIT_MESSAGE = "ci round 6 is over the limit of 5"


@pytest.fixture
def make(tmp_path: Path):
    def build(**over):
        return Gate(tmp_path, **over)

    return build


def _branch(make, n: int, runs: list[int | str], **over) -> Gate:
    """n code commits, ending in HEAD; CI runs on the commits at these indexes (or full shas)."""
    oids, commits = code_commits(n)
    gh = make(commits=commits, **over)
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.ci_runs = [
        ci_run(oids[r] if isinstance(r, int) else r, run_id=100 + i) for i, r in enumerate(runs)
    ]
    return gh


def _decision_between(make) -> Gate:
    """4 code commits with runs, a decisions-only commit with its own run, then HEAD with a run.

    Six runs: only with the decisions commit counted as a round is this over the limit of 5.
    """
    oids, commits = code_commits(5)
    decision = format(200, "040x")
    gh = make(commits=commits[:-1] + [{"oid": decision}] + commits[-1:])
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.files[decision] = [DECISIONS_FILE]
    gh.ci_runs = [ci_run(o, run_id=100 + i) for i, o in enumerate(oids[:-1] + [decision, HEAD])]
    return gh


# ---- item 1: the head SHA has no run of the CI workflow ----


def test_item1_runs_of_the_ci_workflow_that_all_miss_the_head_hold(make):
    gh = _branch(make, 3, [0, 1])  # the head (index 2) has no run
    assert_single_hold(gh.run(), UNREADABLE)


def test_item1_a_head_without_a_run_holds_in_another_repository_too(make):
    gh = _branch(make, 3, [0, 1])
    assert_single_hold(gh.run("--repo", OTHER), UNREADABLE)


def test_item1_a_ci_workflow_name_no_run_carries_holds(make):
    # the profile of the base branch says ship.ci is "Build"; every run is of "CI"
    gh = _branch(make, 2, [1])
    gh.serve_profile("methodology: '0.1'\nship:\n  ci: Build\n")
    assert_single_hold(gh.run(), UNREADABLE)


def test_item1_runs_of_another_workflow_on_the_head_do_not_count(make):
    gh = _branch(make, 2, [])
    gh.ci_runs = [ci_run(HEAD, run_id=9, workflow="Deploy")]
    assert_single_hold(gh.run(), UNREADABLE)


def test_item1_no_run_at_all_holds(make):
    gh = _branch(make, 2, [])
    assert_single_hold(gh.run(), UNREADABLE)


def test_item1_a_run_of_the_head_on_another_branch_does_not_count(make):
    gh = _branch(make, 2, [])
    gh.ci_runs = [ci_run(HEAD, run_id=9, branch="f/6-other")]
    assert_single_hold(gh.run(), UNREADABLE)


def test_item1_runs_of_some_other_sha_do_not_stand_in_for_the_head(make):
    # a run on a SHA that is in the PR (not the head) and one on a SHA that left it
    gh = _branch(make, 3, [0, "f" * 40])
    assert_single_hold(gh.run(), UNREADABLE)


def test_item1_counter_a_head_with_a_run_still_merges(make):
    assert _branch(make, 2, [1]).run() == (0, ["MERGE"])


def test_item1_counter_a_head_with_a_run_of_the_profiles_ci_workflow_merges(make):
    gh = _branch(make, 2, [])
    gh.ci_runs = [ci_run(HEAD, run_id=9, workflow="Build")]
    gh.serve_profile("methodology: '0.1'\nship:\n  ci: Build\n")
    assert gh.run() == (0, ["MERGE"])


# ---- item 2: an empty answer decodes no page ----


@pytest.mark.parametrize("answer", ["", "\n", "  \n\n"])
def test_item2_an_empty_runs_answer_holds(make, answer):
    gh = _branch(make, 2, [1])
    gh.ci_runs_raw = answer
    assert_single_hold(gh.run(), UNREADABLE)


def test_item2_an_empty_answer_holds_in_another_repository_too(make):
    gh = _branch(make, 2, [1])
    gh.ci_runs_raw = ""
    assert_single_hold(gh.run("--repo", OTHER), UNREADABLE)


# ---- item 3: the decisions path is normalised ----


def _absolute(gh: Gate, *parts: str) -> str:
    return str(gh.base.resolve() / "work" / Path(*parts))


@pytest.mark.parametrize(
    "spelling",
    [
        "./docs/factory/DECISIONS.md",
        "docs\\factory\\DECISIONS.md",
        ".\\docs\\factory\\DECISIONS.md",
    ],
)
def test_item3_a_relative_spelling_of_the_decisions_path_is_the_same_path(make, spelling):
    gh = _decision_between(make)
    assert gh.run("--decisions", spelling) == (0, ["MERGE"])


def test_item3_an_absolute_path_inside_the_working_directory_is_the_same_path(make):
    gh = _decision_between(make)
    assert gh.run("--decisions", _absolute(gh, "docs", "factory", "DECISIONS.md")) == (
        0,
        ["MERGE"],
    )


def test_item3_an_absolute_path_with_forward_slashes_is_the_same_path(make):
    gh = _decision_between(make)
    path = _absolute(gh, "docs", "factory", "DECISIONS.md").replace("\\", "/")
    assert gh.run("--decisions", path) == (0, ["MERGE"])


def test_item3_counter_the_plain_path_still_merges(make):
    gh = _decision_between(make)
    assert gh.run("--decisions", DECISIONS_FILE) == (0, ["MERGE"])


def test_item3_counter_the_default_path_still_merges(make):
    assert _decision_between(make).run() == (0, ["MERGE"])


def test_item3_counter_another_decisions_value_never_becomes_the_repository_path(
    make, make_control
):
    # normalising must not widen the match (D131 amendment 1): with an inside
    # `--decisions ./docs/other.md`, a push touching only that file is still a round
    gh = _decision_between_touching(make, "docs/other.md")
    assert_single_hold(gh.run("--decisions", "./docs/other.md"), LIMIT_MESSAGE)
    # and a push touching only the profile's (default) decisions path is not a round
    gh = _decision_between(make_control)
    assert gh.run("--decisions", "./docs/other.md") == (0, ["MERGE"])


@pytest.fixture
def make_control(tmp_path: Path):
    """A second, separate world for the control half of a case."""
    control = tmp_path / "control"
    control.mkdir()

    def build(**over):
        return Gate(control, **over)

    return build


def _decision_between_touching(make, touched: str) -> Gate:
    """Like _decision_between, but the commit between the code commits touches only `touched`."""
    gh = _decision_between(make)
    decision = format(200, "040x")
    gh.files[decision] = [touched]
    return gh


# D131 item 5: `--decisions` only names the file read for D-entries; the repository path a
# decisions-only commit must touch is the base profile's owner_files.decisions (default
# docs/factory/DECISIONS.md). An outside `--decisions` therefore does not make that push a round.


def test_item3_a_path_outside_the_repository_is_only_the_file_read_so_the_commit_is_not_a_round(
    make, make_control
):
    gh = _decision_between(make)
    outside = str(gh.base.resolve() / "elsewhere" / "DECISIONS.md")
    assert gh.run("--decisions", outside) == (0, ["MERGE"])
    # control: a push that touches any other file is still a round
    gh = _decision_between_touching(make_control, "docs/other.md")
    assert_single_hold(gh.run("--decisions", outside), LIMIT_MESSAGE)


def test_item3_a_sibling_directory_sharing_the_root_prefix_is_only_the_file_read(
    make, make_control
):
    gh = _decision_between(make)
    sibling = str(gh.base.resolve() / "work-other" / "docs" / "factory" / "DECISIONS.md")
    assert gh.run("--decisions", sibling) == (0, ["MERGE"])
    # control: a push that touches any other file is still a round
    gh = _decision_between_touching(make_control, "docs/other.md")
    assert_single_hold(gh.run("--decisions", sibling), LIMIT_MESSAGE)


def test_item3_a_relative_path_that_leaves_the_repository_is_only_the_file_read(make, make_control):
    gh = _decision_between(make)
    assert gh.run("--decisions", "../DECISIONS.md") == (0, ["MERGE"])
    # control: a push that touches any other file is still a round
    gh = _decision_between_touching(make_control, "docs/other.md")
    assert_single_hold(gh.run("--decisions", "../DECISIONS.md"), LIMIT_MESSAGE)


def test_item3_counter_the_same_branch_with_the_plain_path_merges(make):
    gh = _decision_between(make)
    assert gh.run("--decisions", DECISIONS_FILE) == (0, ["MERGE"])
