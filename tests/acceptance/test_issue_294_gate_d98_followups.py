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
from merge_gate_world import CODE_FILE, OLD, Gate, verdict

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
    # the profile at another ref says docs/factory; the base branch (main) says the default
    gh = profiled(tmp_path, SPLIT, log_at=PROFILE_DEFAULT)
    gh.serve_profile(
        "methodology: '0.1'\nowner_files:\n  decisions: " + LEGACY + "\n", ref="some-branch"
    )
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
