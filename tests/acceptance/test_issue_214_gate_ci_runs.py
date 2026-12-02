"""Exam #214: the merge gate counts CI runs, not commits, as CI rounds.

NO NETWORK. The contract is decision D89 in docs/factory/DECISIONS.md. Driven as `factory-tools merge-gate 9 --session ...` against the fake `gh`
(fake_gh_merge_gate.py), as the older merge-gate exams do. Background: D80 (#212 held with
"ci round 6 is over the limit of 5" after one CI run, because its decision commits and code
commits were counted one by one).

The contract pinned here:

* A CI round is a run of the PR's CI workflow (named "CI", the default of the profile's
  `ship.ci`) on a distinct head SHA of the PR's branch. The fake serves the branch's runs both
  as `gh run list --branch <head> --workflow CI --json headSha,...` and as
  `gh api repos/<o>/<r>/actions/runs?branch=<head>`; the gate may use either. The branch name
  is the PR's `headRefName`. Runs of another workflow or of another branch never count.
* Re-runs of the same SHA are one round. A branch with 6 commits and 1 CI run is round 1;
  6 distinct SHAs with runs are "ci round 6 is over the limit of 5" (the message shape of the
  older exams, so they stay green).
* Exam-only SHAs never count (D89 item 2): a SHA whose commit is exam-only under the gate's exam
  globs (default `tests/acceptance/**`, or `--exam-paths`) is not a round even when it has a
  run. Without the option a nested exam commit is code and its run counts.
* A commit that changes only the decisions file never counts on its own: it is a round only if
  a CI run exists for its SHA, which falls out of the run rule and is pinned explicitly.
* The #212 shape (4 exam commits, 4 decision commits, 2 code commits, 1 run) gives no
  ci-round reason.
* Replaced PRs (D89 item 4): the rounds of a PR named in
  the body as "Replaces #n" are NOT counted. A "Replaces #n" body changes nothing. The review
  limit already follows rounds across PRs through the D-entries.
* If the runs cannot be read (gh fails) the gate holds with a reason naming the CI rounds;
  it never passes silently.
"""

from pathlib import Path

import pytest
from merge_gate_world import (
    CODE_FILE,
    EXAM_FILE,
    HEAD,
    OTHER,
    Gate,
    assert_single_hold,
    ci_run,
    code_commits,
)

NESTED_GLOB = "labs/*/tests/acceptance/**"
NESTED_EXAM = "labs/x/tests/acceptance/test_issue_5_x.py"

DECISIONS_FILE = "docs/factory/DECISIONS.md"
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


def _no_ci_round_reason(result: tuple[int, list[str]]) -> None:
    code, lines = result
    assert code == 0 and lines == ["MERGE"], result


def test_six_commits_with_one_ci_run_is_round_one(make):
    _no_ci_round_reason(_branch(make, 6, [5]).run())


def test_six_distinct_head_shas_with_runs_are_over_the_limit(make):
    result = _branch(make, 6, [0, 1, 2, 3, 4, 5]).run()
    assert_single_hold(result, LIMIT_MESSAGE)


def test_five_distinct_head_shas_with_runs_still_merge(make):
    _no_ci_round_reason(_branch(make, 6, [1, 2, 3, 4, 5]).run())


def test_reruns_of_the_same_sha_are_one_round(make):
    # Nine runs, but on three SHAs: three rounds.
    _no_ci_round_reason(_branch(make, 6, [3, 3, 3, 4, 4, 4, 5, 5, 5]).run())


def test_reruns_do_not_add_to_the_round_number(make):
    # Six SHAs, the last one run three times: round 6, not round 8.
    result = _branch(make, 6, [0, 1, 2, 3, 4, 5, 5, 5]).run()
    assert_single_hold(result, LIMIT_MESSAGE)


def test_decision_only_commits_without_a_run_are_not_rounds(make):
    oids, commits = code_commits(5)
    decisions = [format(200 + i, "040x") for i in range(3)]
    gh = make(commits=commits[:-1] + [{"oid": d} for d in decisions] + commits[-1:])
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.files.update({d: [DECISIONS_FILE] for d in decisions})
    gh.ci_runs = [ci_run(o, run_id=100 + i) for i, o in enumerate(oids)]
    # 8 commits that are not exam-only, 5 runs: five rounds.
    _no_ci_round_reason(gh.run())


def test_a_decision_commit_adds_a_round_only_through_its_own_run(make):
    oids, commits = code_commits(5)
    decision = format(200, "040x")
    gh = make(commits=commits[:-1] + [{"oid": decision}] + commits[-1:])
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.files[decision] = [DECISIONS_FILE]
    gh.ci_runs = [ci_run(oids[-1], run_id=1)]
    _no_ci_round_reason(gh.run())


def test_the_212_shape_gives_no_ci_round_reason(make):
    exam = [format(100 + i, "040x") for i in range(4)]
    decisions = [format(200 + i, "040x") for i in range(4)]
    code = [format(300, "040x"), HEAD]
    gh = make(commits=[{"oid": o} for o in exam + decisions + code])
    gh.files = {o: [EXAM_FILE] for o in exam}
    gh.files.update({o: [DECISIONS_FILE] for o in decisions})
    gh.files.update({o: [CODE_FILE] for o in code})
    gh.ci_runs = [ci_run(HEAD, run_id=46716998249)]
    code_, lines = gh.run()
    assert not any("ci round" in ln.lower() for ln in lines), lines
    assert (code_, lines) == (0, ["MERGE"])


def test_runs_of_other_workflows_are_not_ci_rounds(make):
    gh = _branch(make, 6, [5])
    gh.ci_runs += [ci_run(format(i + 1, "040x"), run_id=500 + i, workflow="Deploy")
                   for i in range(5)]
    _no_ci_round_reason(gh.run())


def test_runs_of_other_branches_are_not_ci_rounds(make):
    gh = _branch(make, 6, [5])
    gh.ci_runs += [ci_run(format(i + 1, "040x"), run_id=600 + i, branch="f/6-other")
                   for i in range(5)]
    _no_ci_round_reason(gh.run())


def test_a_replaces_line_does_not_add_rounds(make):
    body = "What.\n\nCloses #5\n\nReplaces #3\n"
    _no_ci_round_reason(_branch(make, 6, [3, 4, 5], body=body).run())


def test_a_replaces_line_does_not_change_the_round_number(make):
    body = "What.\n\nCloses #5\n\nReplaces #3\n"
    result = _branch(make, 6, [0, 1, 2, 3, 4, 5], body=body).run()
    assert_single_hold(result, LIMIT_MESSAGE)


def test_unreadable_runs_hold_naming_the_ci_rounds(make):
    gh = _branch(make, 2, [1])
    gh.ci_runs_error = "HTTP 502: bad gateway"
    result = gh.run()
    assert_single_hold(result, "ci round")


def test_unreadable_runs_hold_in_another_repository_too(make):
    gh = _branch(make, 2, [1])
    gh.ci_runs_error = "HTTP 502: bad gateway"
    result = gh.run("--repo", OTHER)
    assert_single_hold(result, "ci round")


def _with_exam_commits(make, exam_file: str, n_exam: int, **over) -> Gate:
    """n_exam exam-only commits, each with a CI run, then 1 code commit (HEAD) with a run."""
    exam = [format(100 + i, "040x") for i in range(n_exam)]
    gh = make(commits=[{"oid": o} for o in exam] + [{"oid": HEAD}], **over)
    gh.files = {o: [exam_file] for o in exam}
    gh.files[HEAD] = [CODE_FILE]
    gh.ci_runs = [ci_run(o, run_id=100 + i) for i, o in enumerate(exam + [HEAD])]
    return gh


def test_an_exam_only_commit_with_a_run_does_not_count(make):
    # Six runs, five of them on exam-only commits: one round.
    _no_ci_round_reason(_with_exam_commits(make, EXAM_FILE, 5).run())


def test_many_exam_only_runs_never_reach_the_limit(make):
    _no_ci_round_reason(_with_exam_commits(make, EXAM_FILE, 8).run())


def test_a_nested_exam_only_commit_with_a_run_does_not_count_with_the_option(make):
    gh = _with_exam_commits(make, NESTED_EXAM, 5)
    _no_ci_round_reason(gh.run("--exam-paths", NESTED_GLOB))


def test_a_nested_exam_only_commit_with_a_run_counts_without_the_option(make):
    # The same six SHAs with runs, no option: the nested commits are code, round 6.
    result = _with_exam_commits(make, NESTED_EXAM, 5).run()
    assert_single_hold(result, LIMIT_MESSAGE)
