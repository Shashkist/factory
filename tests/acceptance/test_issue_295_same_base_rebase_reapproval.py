"""Issue #295: a same-base rebase re-approval (D98 rule 2) survives a later rebase.

Observable behaviour only: `factory-tools merge-gate` against the fake `gh` of the merge gate
world, as in the #291 and #294 exams. Pull request #9 closes #5; the review-round limit is 2.

The #285 sequence: round 1 CHANGES, round 2 APPROVE at OLD, round 3 APPROVE twice, both
`(rebase of OLD)`, at P then Q, round 4 APPROVE `(rebase of Q)` at the head. The PR was rebased
after the round 3 pair, so neither P nor Q is in its commit list any more. The D-entries name
rounds 3 and 4. That gives MERGE.

Readings pinned here:

* The pair counts as one re-approval when neither sha is in the commit list, the second was
  posted after the first, and the very next verdict is an APPROVE marked `(rebase of <second
  sha>)`. Marking the first sha, or any other sha, does not do.
* The old holds stay: a third verdict of the round, different bases, a missing marker on either
  verdict, a CHANGES in the round, and a pair where the second sha is in the list but the first
  is not (the #294 position rule).
"""

from pathlib import Path

import pytest
from merge_gate_world import CODE_FILE, OLD, Gate, verdict

LOG = "docs/factory/DECISIONS.md"
A = OLD  # the round 2 sha and the base of the round 3 pair
P = "1" * 40  # first round 3 sha, gone after the rebase
Q = "2" * 40  # second round 3 sha, gone after the rebase
S = "3" * 40  # a third round 3 sha
OTHER = "4" * 40
X = "e" * 40
HEAD4 = "f" * 40
LISTED = "b" * 40  # a round 3 sha that IS still in the commit list
MORE_FOLLOWED = "was not a CHANGES verdict, more followed"
NOT_AFTER = "not strictly after it"
EARLY = [("CHANGES", X, 1, ""), ("APPROVE", A, 2, "")]
PAIR = [("APPROVE", P, 3, A), ("APPROVE", Q, 3, A)]
ROUND4 = ("APPROVE", HEAD4, 4, Q)
COMMITS = [("a" * 40, ["tests/acceptance/test_issue_5_x.py"]), (LISTED, [CODE_FILE]),
           (HEAD4, [LOG])]


def decides(n: int, *ks: int) -> str:
    marks = "".join("Decides: #9 round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " - a decision\n**Decision.** The reasons.\n" + marks + "\n"


def posted(*items: tuple[str, str, int, str]) -> list[dict]:
    out = []
    for i, (kind, sha, k, old) in enumerate(items):
        tail = " (rebase of " + old + ")" if old else ""
        body = "Review round " + str(k) + ": " + kind + " at " + sha + tail
        out.append(verdict(body=body, at=f"2026-11-24T{8 + i:02d}:00:00Z"))
    return out


def world(tmp_path: Path, verdicts: list[tuple[str, str, int, str]], commits=COMMITS) -> Gate:
    gh = Gate(
        tmp_path,
        headRefOid=commits[-1][0],
        commits=[{"oid": o} for o, _ in commits],
        comments=posted(*verdicts),
    )
    gh.files.update({o: files for o, files in commits})
    path = gh.base / "work" / Path(LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Decisions\n\nIntro.\n\n" + decides(97, 3) + decides(98, 4), encoding="utf-8")
    return gh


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


# ---- criteria 1 and 2: the #285 sequence merges ----


def test_criterion_2_the_285_sequence_gives_merge(tmp_path):
    assert_merge(world(tmp_path, [*EARLY, *PAIR, ROUND4]).run())


def test_criterion_1_pair_with_neither_sha_in_the_list_counts_as_one_re_approval(tmp_path):
    # no "round 3 follows round 3" and no "round 3 was not a CHANGES verdict" line
    code, lines = world(tmp_path, [*EARLY, *PAIR, ROUND4]).run()
    assert not [ln for ln in lines if NOT_AFTER in ln or MORE_FOLLOWED in ln], lines


def test_criterion_1_the_pair_still_counts_with_a_longer_rebase_marker(tmp_path):
    # the marker of round 4 may be a prefix of the second sha, as markers are short shas
    rounds = [*EARLY, *PAIR, ("APPROVE", HEAD4, 4, Q[:7])]
    assert_merge(world(tmp_path, rounds).run())


# ---- criterion 3: still held ----


def test_criterion_3_a_third_verdict_of_the_round_holds(tmp_path):
    rounds = [*EARLY, *PAIR, ("APPROVE", S, 3, A), ("APPROVE", HEAD4, 4, S)]
    assert_hold(world(tmp_path, rounds).run())


def test_criterion_3_a_third_verdict_of_the_round_holds_even_if_round_4_names_the_second(
    tmp_path,
):
    rounds = [*EARLY, *PAIR, ("APPROVE", S, 3, A), ROUND4]
    assert_hold(world(tmp_path, rounds).run())


def test_criterion_3_two_verdicts_with_different_bases_hold(tmp_path):
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", Q, 3, OTHER), ROUND4]
    assert_hold(world(tmp_path, rounds).run(), "round 3")


def test_criterion_3_a_missing_marker_on_the_second_holds(tmp_path):
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", Q, 3, ""), ROUND4]
    assert_hold(world(tmp_path, rounds).run(), "round 3")


def test_criterion_3_a_missing_marker_on_the_first_holds(tmp_path):
    rounds = [*EARLY, ("APPROVE", P, 3, ""), ("APPROVE", Q, 3, A), ROUND4]
    assert_hold(world(tmp_path, rounds).run(), "round 3")


def test_criterion_3_changes_then_approve_in_one_round_holds(tmp_path):
    rounds = [*EARLY, ("CHANGES", P, 3, ""), ("APPROVE", Q, 3, A), ROUND4]
    assert_hold(world(tmp_path, rounds).run())


@pytest.mark.parametrize("named", [P, OTHER, A], ids=["first sha", "other sha", "round 2 sha"])
def test_criterion_3_a_round_4_whose_marker_names_neither_second_sha_holds(tmp_path, named):
    rounds = [*EARLY, *PAIR, ("APPROVE", HEAD4, 4, named)]
    assert_hold(world(tmp_path, rounds).run(), "round 3")


def test_criterion_3_a_round_4_without_a_marker_holds(tmp_path):
    rounds = [*EARLY, *PAIR, ("APPROVE", HEAD4, 4, "")]
    assert_hold(world(tmp_path, rounds).run(), "round 3")


def test_criterion_3_the_second_same_base_approve_posted_before_the_first_holds(tmp_path):
    # posted order is Q then P; round 4 re-approves Q, which is the FIRST posted of the pair
    rounds = [*EARLY, ("APPROVE", Q, 3, A), ("APPROVE", P, 3, A), ROUND4]
    assert_hold(world(tmp_path, rounds).run(), "round 3")


def test_criterion_3_a_round_4_that_changes_holds(tmp_path):
    # no rebase marker: under D95 rule 1 a marker on a CHANGES would make it no verdict at all
    rounds = [*EARLY, *PAIR, ("CHANGES", HEAD4, 4, "")]
    assert_hold(world(tmp_path, rounds).run())


def test_criterion_3_a_pair_with_only_the_second_sha_in_the_list_holds(tmp_path):
    # the #294 position rule: the first sha is gone, the second is listed
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", LISTED, 3, A),
              ("APPROVE", HEAD4, 4, LISTED)]
    assert_hold(world(tmp_path, rounds).run(), MORE_FOLLOWED)


def test_criterion_3_no_d_entry_for_round_4_still_holds(tmp_path):
    gh = world(tmp_path, [*EARLY, *PAIR, ROUND4])
    (gh.base / "work" / Path(LOG)).write_text(
        "# Decisions\n\nIntro.\n\n" + decides(97, 3), encoding="utf-8"
    )
    assert_hold(gh.run(), "review round 4", "no D-entry names it")
