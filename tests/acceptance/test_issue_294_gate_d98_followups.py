"""Issue #294: follow-ups of D98 (review of #293), exam gaps and the profile's decisions path.

Observable behaviour only: `factory-tools merge-gate` against the fake `gh` of the merge gate
world, as in the #291 exam. Pull request #9 closes #5; the review-round limit is 2. The decision
log is a real file under the gate's working directory.

Readings of D98 pinned here (each one is the strict one where D98 is silent):

* A verdict at commit X covers the head only when EVERY commit after X touches the decisions
  file and nothing else. A rename INTO the decisions file names another path (its
  `previous_filename`), so that commit touches something else: it is not covered, the head has
  "no APPROVE verdict".
* Two APPROVEs of one round with the same rebase base count as one re-approval only when the
  second sits at a LATER commit of the PR's commit list than the first (D98 (2): "the second at
  a later commit"). A second verdict at an earlier commit, or at a commit that is no longer in
  the list (force-push), or a first verdict at such a commit, keeps the old strictness: "was not
  a CHANGES verdict, more followed". The assertions name that reason line, because the other
  holds those worlds may print also appear without the position check.
* An empty commit after the verdict (no files at all) is NOT decisions-only. D98 says the
  commits after X "touch only the decisions file"; D98 does not say that a commit touching
  nothing qualifies, and the strict reading is that it needs its own verdict.
* Without `--decisions`, the decisions path is the profile's `owner_files.decisions` at the
  PR's base branch (default `.factory/DECISIONS.md`): both the repository path a decisions-only
  commit must touch and the file the D-entries are read from. A file at
  `docs/factory/DECISIONS.md` in a project whose profile says otherwise is not exempt.
  (Without any profile, the older default of the #291 exam stays; that is not pinned here.)
* Each commit of the PR is fetched (`gh api .../commits/<oid>`) once per gate run.
"""

from pathlib import Path

import pytest
from merge_gate_world import BRANCH, CODE_FILE, HEAD, OLD, Gate, ci_run, code_commits, verdict

PROFILE_DEFAULT = ".factory/DECISIONS.md"
LEGACY = "docs/factory/DECISIONS.md"
A = OLD
B = "b" * 40
C = "c" * 40
D = "d" * 40
X = "e" * 40
GONE = "7" * 40  # a verdict at a commit a force-push removed from the PR's list
MORE_FOLLOWED = "was not a CHANGES verdict, more followed"
NO_VERDICT = "no APPROVE verdict for head"


def decides(n: int, *ks: int) -> str:
    marks = "".join("Decides: #9 round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " - a decision\n**Decision.** The reasons.\n" + marks + "\n"


def write_log(gh: Gate, where: str = LEGACY, *entries: str) -> None:
    path = gh.base / "work" / Path(where)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "# Decisions\n\nSome intro.\n\n" + "".join(entries or (decides(97, 3),))
    path.write_text(text, encoding="utf-8")


def posted(*items: tuple[str, str, int, str]) -> list[dict]:
    """Verdicts in posting order from (kind, sha, round, marker) tuples; marker is '' or a sha."""
    out = []
    for i, (kind, sha, k, old) in enumerate(items):
        tail = " (rebase of " + old + ")" if old else ""
        body = "Review round " + str(k) + ": " + kind + " at " + sha + tail
        out.append(verdict(body=body, at=f"2026-11-24T{8 + i:02d}:00:00Z"))
    return out


def world(
    tmp_path: Path,
    verdicts: list[tuple[str, str, int, str]],
    commits: list[tuple[str, list]],
    log_at: str | None = LEGACY,
) -> Gate:
    """A PR whose commits are (oid, files) in order, the last one the head; files may be
    file objects (renames). The round 3 D-entry is written at `log_at` (None: no log)."""
    gh = Gate(
        tmp_path,
        headRefOid=commits[-1][0],
        commits=[{"oid": o} for o, _ in commits],
        comments=posted(*verdicts),
    )
    gh.files.update({o: files for o, files in commits})
    if log_at:
        write_log(gh, log_at)
    return gh


def renamed(new: str, old: str) -> dict:
    return {"status": "renamed", "filename": new, "previous_filename": old}


RANGE = [(A, ["tests/acceptance/test_issue_5_x.py"]), (B, [CODE_FILE])]
EARLY = [("CHANGES", X, 1, ""), ("APPROVE", A, 2, "")]


def assert_merge(result: tuple[int, list[str]]) -> None:
    code, lines = result
    assert (code, lines[-1:]) == (0, ["MERGE"]), result


def assert_hold(result: tuple[int, list[str]], *words: str) -> None:
    code, lines = result
    assert code == 1, result
    assert "MERGE" not in lines, lines
    text = "\n".join(ln for ln in lines if ln.startswith("HOLD: ")).lower()
    assert text, lines
    for w in words:
        assert w.lower() in text, (w, lines)


# ---- criterion 1 (a): a rename into the decisions file is not decisions-only ----


def test_criterion_1_a_rename_into_the_decisions_file_after_the_verdict_is_not_covered(tmp_path):
    commits = [*RANGE, (C, [renamed(LEGACY, "docs/old-notes.md")])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), NO_VERDICT)


def test_criterion_1_a_decisions_only_edit_in_the_same_world_is_covered(tmp_path):
    # the control of the case above: the same shape with a plain edit merges
    commits = [*RANGE, (C, [LEGACY])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_merge(world(tmp_path, rounds, commits).run())


# ---- criterion 1 (b): the position check of a same-base re-approval ----


def test_criterion_1_b_second_same_base_approve_at_an_earlier_commit_holds(tmp_path):
    # the later-posted verdict names B, a commit BEFORE the first verdict's C
    commits = [*RANGE, (C, [LEGACY])]
    rounds = [*EARLY, ("APPROVE", C, 3, A), ("APPROVE", B, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), MORE_FOLLOWED)


def test_criterion_1_b_second_same_base_approve_at_a_force_pushed_commit_holds(tmp_path):
    commits = [*RANGE, (C, [LEGACY])]
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", GONE, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), MORE_FOLLOWED)


def test_criterion_1_b_first_same_base_approve_at_a_force_pushed_commit_holds(tmp_path):
    commits = [*RANGE, (C, [LEGACY])]
    rounds = [*EARLY, ("APPROVE", GONE, 3, A), ("APPROVE", C, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), MORE_FOLLOWED)


def test_criterion_1_b_the_in_order_pair_still_merges(tmp_path):
    # the control of the three cases above: B then C, both in the list, in order
    commits = [*RANGE, (C, [LEGACY])]
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, A)]
    assert_merge(world(tmp_path, rounds, commits).run())


# ---- criterion 1 (c): an empty commit after the verdict is not covered ----


@pytest.mark.parametrize("where", ["last", "between"])
def test_criterion_1_c_an_empty_commit_after_the_verdict_is_not_covered(tmp_path, where):
    empty = (D, [])
    commits = [*RANGE, empty] if where == "last" else [*RANGE, empty, (C, [LEGACY])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), NO_VERDICT)


# ---- criterion 2: the decisions path comes from the profile at the PR's base ----

SPLIT = [*RANGE, (C, [PROFILE_DEFAULT])]
LATE = [("APPROVE", B, 3, A)]


def profiled(tmp_path, commits, log_at, profile="", verdicts=None) -> Gate:
    gh = world(tmp_path, verdicts or [*EARLY, *LATE], commits, log_at=log_at)
    gh.serve_profile("methodology: '0.1'\n" + profile)
    return gh


def test_criterion_2_a_project_on_the_profile_default_path_merges(tmp_path):
    gh = profiled(tmp_path, SPLIT, log_at=PROFILE_DEFAULT)
    assert_merge(gh.run())


def test_criterion_2_the_profile_default_path_also_holds_the_d_entry_rule(tmp_path):
    # the log is read from the profile's path too: with no D-entry there, round 3 is undecided
    gh = profiled(tmp_path, SPLIT, log_at=None)
    write_log(gh, LEGACY)  # a decided log at the old default path must not count
    assert_hold(gh.run(), "review round 3 is over the limit", "no D-entry names it")


def test_criterion_2_an_owner_files_path_of_the_profile_is_used(tmp_path):
    custom = "ops/decision-log.md"
    commits = [*RANGE, (C, [custom])]
    profile = "owner_files:\n  decisions: " + custom + "\n"
    gh = profiled(tmp_path, commits, log_at=custom, profile=profile)
    assert_merge(gh.run())


def test_criterion_2_a_file_at_the_old_default_is_not_exempt_in_such_a_project(tmp_path):
    commits = [*RANGE, (C, [LEGACY])]
    gh = profiled(tmp_path, commits, log_at=PROFILE_DEFAULT)
    assert_hold(gh.run(), NO_VERDICT)


def test_criterion_2_the_profile_of_the_base_branch_is_the_one_read(tmp_path):
    # the decoy profile (decisions path: docs/factory) sits at the PR's head branch, at the head
    # SHA and at the other names a head can be read by; the base branch (main) says the default
    gh = profiled(tmp_path, SPLIT, log_at=PROFILE_DEFAULT)
    decoy = "methodology: '0.1'\nowner_files:\n  decisions: " + LEGACY + "\n"
    for ref in (BRANCH, C, "refs/heads/" + BRANCH, "HEAD", "refs/pull/9/head", "pull/9/head"):
        gh.serve_profile(decoy, ref=ref)
    assert_merge(gh.run())


def test_criterion_2_the_base_branch_is_the_pull_requests_own_not_main(tmp_path):
    # a PR into `release`: main's profile is the decoy, release's says the custom path
    custom = "ops/decision-log.md"
    gh = profiled(tmp_path, [*RANGE, (C, [custom])], log_at=custom)
    gh.pr["baseRefName"] = "release"
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + custom + "\n")
    gh.serve_profile("methodology: '0.1'\n", ref="main")
    assert_merge(gh.run())


# ---- criterion 3: each commit is fetched once per gate run ----


def fetches(gh: Gate, oid: str) -> int:
    return sum(1 for call in gh.calls() if any(a.endswith("/commits/" + oid) for a in call))


@pytest.mark.parametrize(
    "commits, rounds",
    [
        ([*RANGE, (C, [LEGACY])], [*EARLY, ("APPROVE", B, 3, A)]),
        ([*RANGE, (C, [LEGACY]), (D, [LEGACY])], [*EARLY, ("APPROVE", B, 3, A)]),
        ([*RANGE, (C, [CODE_FILE])], [*EARLY, ("APPROVE", C, 3, A)]),
    ],
    ids=["one decisions commit", "two decisions commits", "code head"],
)
def test_criterion_3_each_commit_is_fetched_once_per_gate_run(tmp_path, commits, rounds):
    gh = world(tmp_path, rounds, commits)
    gh.run()
    counts = {oid[:7]: fetches(gh, oid) for oid, _ in commits}
    assert counts == {oid[:7]: 1 for oid, _ in commits}, counts


# ---- review round 1, finding 1: --decisions names where the D-entries are read, not the path ----
# A decisions-only commit must touch: that comes from the base profile (default without one).
# NOTE (D131): the #245 exam agrees: an outside --decisions is only the file read, and the push
# touching the base profile's path (default docs/factory/DECISIONS.md) is not a round.

LIMIT_CI = "ci round 6 is over the limit of 5"
CI_ROUND = "ci round"
OUTSIDE = ["absolute", "relative"]


def fresh(tmp_path: Path, name: str) -> Path:
    """A second empty world folder in one test."""
    folder = tmp_path / name.replace("/", "_")
    folder.mkdir()
    return folder


def outside_log(gh: Gate, how: str, *entries: str) -> str:
    """A decision log outside the repository (the gate runs in base/work); its --decisions value."""
    folder = gh.base / "elsewhere"
    folder.mkdir(exist_ok=True)
    (folder / "DECISIONS.md").write_text(
        "# Decisions\n\n" + "".join(entries or (decides(97, 3),)), encoding="utf-8"
    )
    if how == "absolute":
        return str(folder.resolve() / "DECISIONS.md")
    return "../elsewhere/DECISIONS.md"


def after_verdict(tmp_path, files, how, profile="", entries=()):
    """APPROVE at the code commit B (round 3), then a head C touching `files`."""
    gh = world(tmp_path, [*EARLY, ("APPROVE", B, 3, A)], [*RANGE, (C, files)], log_at=None)
    if profile:
        gh.serve_profile("methodology: '0.1'\n" + profile)
    return gh, outside_log(gh, how, *entries)


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_outside_decisions_file_a_decisions_only_head_is_covered(tmp_path, how):
    gh, path = after_verdict(tmp_path, [LEGACY], how)
    assert_merge(gh.run("--decisions", path))


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_outside_decisions_file_with_a_profile_the_profiles_path_counts(
    tmp_path, how
):
    custom = "ops/decision-log.md"
    profile = "owner_files:\n  decisions: " + custom + "\n"
    gh, path = after_verdict(tmp_path, [custom], how, profile)
    assert_merge(gh.run("--decisions", path))


@pytest.mark.parametrize("how", OUTSIDE)
@pytest.mark.parametrize(
    "touched",
    [
        "docs/factory/NOTES.md",
        "DECISIONS.md",
        "elsewhere/DECISIONS.md",
        "other/docs/factory/DECISIONS.md",
        CODE_FILE,
    ],
)
def test_finding_1_control_outside_decisions_file_another_file_in_the_head_still_holds(
    tmp_path, how, touched
):
    gh, path = after_verdict(tmp_path, [touched], how)
    assert_hold(gh.run("--decisions", path), NO_VERDICT)


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_control_outside_decisions_file_with_a_profile_the_default_is_not_exempt(
    tmp_path, how
):
    profile = "owner_files:\n  decisions: ops/decision-log.md\n"
    for touched in (LEGACY, PROFILE_DEFAULT):
        gh, path = after_verdict(fresh(tmp_path, touched), [touched], how, profile)
        assert_hold(gh.run("--decisions", path), NO_VERDICT)


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_the_d_entries_are_read_from_the_outside_file(tmp_path, how):
    # the file holds no D-entry for round 3: the head is covered but round 3 is undecided
    gh, path = after_verdict(tmp_path, [LEGACY], how, entries=(decides(97, 7),))
    write_log(gh, LEGACY)  # a decided log inside the repository must not stand in for it
    assert_hold(gh.run("--decisions", path), "review round 3 is over the limit")


def decision_between(tmp_path, touched):
    """4 code commits with runs, a commit touching `touched` with its own run, then HEAD with a
    run: six runs, over the limit of 5 only when the middle commit is counted as a round."""
    oids, commits = code_commits(5)
    middle = format(200, "040x")
    gh = Gate(tmp_path, commits=commits[:-1] + [{"oid": middle}] + commits[-1:])
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.files[middle] = [touched]
    gh.ci_runs = [ci_run(o, run_id=100 + i) for i, o in enumerate(oids[:-1] + [middle, HEAD])]
    return gh


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_outside_decisions_file_the_decisions_push_is_not_a_ci_round(tmp_path, how):
    gh = decision_between(tmp_path, LEGACY)
    assert_merge(gh.run("--decisions", outside_log(gh, how)))


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_outside_decisions_file_with_a_profile_path_the_push_is_not_a_round(
    tmp_path, how
):
    custom = "ops/decision-log.md"
    gh = decision_between(tmp_path, custom)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + custom + "\n")
    assert_merge(gh.run("--decisions", outside_log(gh, how)))


@pytest.mark.parametrize("how", OUTSIDE)
def test_finding_1_control_outside_decisions_file_another_file_is_still_a_ci_round(tmp_path, how):
    gh = decision_between(tmp_path, "docs/factory/NOTES.md")
    assert_hold(gh.run("--decisions", outside_log(gh, how)), LIMIT_CI)


# ---- review round 1, finding 2: one spelling of the profile's path, one classification ----


def six_runs_decisions_head(tmp_path, where):
    """Five code commits with runs, APPROVE at the fifth, a decisions-only head with its own run:
    over the CI-round limit only when the head counts as code; uncovered only the same way."""
    oids, commits = code_commits(5, last=format(5, "040x"))
    head = format(300, "040x")
    gh = Gate(
        tmp_path,
        headRefOid=head,
        commits=commits + [{"oid": head}],
        comments=[verdict(sha=oids[-1])],
    )
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.files[head] = [where]
    gh.ci_runs = [ci_run(o, run_id=100 + i) for i, o in enumerate([*oids, head])]
    return gh


SPELLINGS = [
    "./.factory/DECISIONS.md",
    ".factory/./DECISIONS.md",
    "./docs/../.factory/DECISIONS.md",
]


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_finding_2_a_profile_spelling_of_the_path_covers_a_decisions_only_head(tmp_path, spelling):
    # the API names the file as the repository does; the profile spells it another way
    gh = profiled(tmp_path, SPLIT, log_at=PROFILE_DEFAULT)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + spelling + "\n")
    assert_merge(gh.run())


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_finding_2_the_ci_round_count_agrees_with_the_coverage(tmp_path, spelling):
    gh = six_runs_decisions_head(tmp_path, PROFILE_DEFAULT)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + spelling + "\n")
    assert_merge(gh.run())


def test_finding_2_a_backslash_spelling_is_one_path_in_both_places(tmp_path):
    spelling = ".factory\\DECISIONS.md"
    gh = profiled(tmp_path, SPLIT, log_at=PROFILE_DEFAULT)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + spelling + "\n")
    _, lines = gh.run()
    assert not [ln for ln in lines if NO_VERDICT in ln], lines
    gh = six_runs_decisions_head(fresh(tmp_path, "ci"), PROFILE_DEFAULT)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + spelling + "\n")
    code, lines = gh.run()
    assert not [ln for ln in lines if NO_VERDICT in ln or CI_ROUND in ln], lines


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_finding_2_control_a_spelling_of_another_path_is_not_the_decisions_file(
    tmp_path, spelling
):
    gh = profiled(tmp_path, [*RANGE, (C, [LEGACY])], log_at=PROFILE_DEFAULT)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + spelling + "\n")
    assert_hold(gh.run(), NO_VERDICT)
    gh = six_runs_decisions_head(fresh(tmp_path, "ci"), LEGACY)
    gh.serve_profile("methodology: '0.1'\nowner_files:\n  decisions: " + spelling + "\n")
    assert_hold(gh.run(), NO_VERDICT, LIMIT_CI)


# ---- owner comment 2026-12-03, items 1-2: parents decide whether a commit is linear ----

OTHER_PARENT = "9" * 40
LINEAR = [*RANGE, (C, [LEGACY])]
LATE_B = [*EARLY, ("APPROVE", B, 3, A)]


def with_parents(tmp_path, commits, parents):
    gh = world(tmp_path, LATE_B, commits)
    gh.parents.update(parents)
    return gh


def test_parents_control_a_linear_decisions_only_commit_is_covered(tmp_path):
    assert_merge(with_parents(tmp_path, LINEAR, {C: [B]}).run())


def test_parents_control_the_default_fake_serves_linear_parents(tmp_path):
    assert_merge(world(tmp_path, LATE_B, LINEAR).run())


def test_parents_control_two_linear_decisions_only_commits_are_covered(tmp_path):
    commits = [*RANGE, (C, [LEGACY]), (D, [LEGACY])]
    assert_merge(with_parents(tmp_path, commits, {C: [B], D: [C]}).run())


@pytest.mark.parametrize(
    "parents",
    [[B, OTHER_PARENT], [OTHER_PARENT, B], [B, B]],
    ids=["first parent is the previous", "second parent is the previous", "same parent twice"],
)
def test_parents_a_merge_commit_after_the_verdict_is_never_decisions_only(tmp_path, parents):
    gh = with_parents(tmp_path, LINEAR, {C: parents})
    assert_hold(gh.run(), NO_VERDICT)


def test_parents_a_merge_commit_between_decisions_only_commits_stops_the_walk(tmp_path):
    commits = [*RANGE, (C, [LEGACY]), (D, [LEGACY])]
    gh = with_parents(tmp_path, commits, {C: [B, OTHER_PARENT], D: [C]})
    assert_hold(gh.run(), NO_VERDICT)


def test_parents_a_parent_that_is_not_the_previous_commit_is_never_decisions_only(tmp_path):
    gh = with_parents(tmp_path, LINEAR, {C: [OTHER_PARENT]})
    assert_hold(gh.run(), NO_VERDICT)


def test_parents_a_parent_that_skips_a_commit_of_the_list_is_never_decisions_only(tmp_path):
    # D's parent is B, not C: C is not part of D's history
    commits = [*RANGE, (C, [LEGACY]), (D, [LEGACY])]
    assert_hold(with_parents(tmp_path, commits, {C: [B], D: [B]}).run(), NO_VERDICT)


def test_parents_a_mismatch_in_the_middle_of_the_run_stops_the_walk(tmp_path):
    commits = [*RANGE, (C, [LEGACY]), (D, [LEGACY])]
    gh = with_parents(tmp_path, commits, {C: [OTHER_PARENT], D: [C]})
    assert_hold(gh.run(), NO_VERDICT)


def test_parents_a_commit_without_parents_is_not_decisions_only(tmp_path):
    gh = with_parents(tmp_path, LINEAR, {C: []})
    assert_hold(gh.run(), NO_VERDICT)


def test_parents_a_commit_answer_with_no_parents_key_stops_the_walk(tmp_path):
    assert_hold(with_parents(tmp_path, LINEAR, {C: None}).run(), NO_VERDICT)


def test_parents_a_missing_parents_key_in_the_middle_of_the_run_stops_the_walk(tmp_path):
    commits = [*RANGE, (C, [LEGACY]), (D, [LEGACY])]
    assert_hold(with_parents(tmp_path, commits, {C: None, D: [C]}).run(), NO_VERDICT)


def test_parents_a_missing_parents_key_on_the_head_of_a_longer_run_stops_the_walk(tmp_path):
    commits = [*RANGE, (C, [LEGACY]), (D, [LEGACY])]
    assert_hold(with_parents(tmp_path, commits, {C: [B], D: None}).run(), NO_VERDICT)


def test_parents_control_a_reviewed_head_needs_no_parents(tmp_path):
    # the head itself carries the verdict: nothing is walked, so a missing key holds nothing
    gh = world(tmp_path, [*EARLY, ("APPROVE", B, 3, A)], RANGE)
    gh.parents.update({B: None})
    assert_merge(gh.run())
