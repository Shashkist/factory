"""Issue #449 (D159, amends D141): what counts as a same-base re-approval pair past the limit.

Observable behaviour only: `factory-tools merge-gate` against the fake `gh` of the merge gate
world, as in the #295 and #393 exams. Pull request #9 closes #5; the review-round limit is 2.

D159 items pinned here:

* Item 1: a pair counts only when its two shas differ (neither a prefix of the other), listed or
  not. Two APPROVEs of one round at the same sha are a repeated verdict and hold, with the lines
  the gate prints for a repeated round, whether the sha is still in the commit list (D98) or not.
  Two different unlisted shas re-approved by the next verdict still merge (D141 unchanged).
* Item 2: both verdicts of a pair are posted on the same PR. The last round-k APPROVE of a
  replaced PR (D134) and the first round-k APPROVE of this PR never form a pair: HOLD, with the
  repeated-round lines. The same verdicts all on this PR merge. A replaced PR that only holds
  earlier rounds still counts as before.
"""

from pathlib import Path
from typing import Any

import pytest
from merge_gate_world import CODE_FILE, OLD, Gate, verdict

LOG = "docs/factory/DECISIONS.md"
A = OLD  # the round 2 sha and the base of the round 3 pair
P = "1" * 40  # first round 3 sha
Q = "2" * 40  # second round 3 sha
X = "e" * 40
HEAD4 = "f" * 40
LISTED = "b" * 40  # a round 3 sha that IS still in the commit list
MORE_FOLLOWED = "was not a CHANGES verdict, more followed"
NOT_AFTER = "not strictly after it"
EARLY = [("CHANGES", X, 1, ""), ("APPROVE", A, 2, "")]
COMMITS = [("a" * 40, ["tests/acceptance/test_issue_5_x.py"]), (LISTED, [CODE_FILE]),
           (HEAD4, [LOG])]
PEOPLE = "Shashkist"
SHA_A = "4bd809c" + "0" * 33


def decides(n: int, *ks: int) -> str:
    marks = "".join("Decides: #9 round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " - a decision\n**Decision.** The reasons.\n" + marks + "\n"


def one(kind: str, sha: str, k: int, old: str, hour: int) -> dict[str, Any]:
    tail = " (rebase of " + old + ")" if old else ""
    body = "Review round " + str(k) + ": " + kind + " at " + sha + tail
    return verdict(body=body, at=f"2026-11-24T{hour:02d}:00:00Z")


def posted(items: list[tuple[str, str, int, str]], first_hour: int = 8) -> list[dict]:
    return [one(*it, first_hour + i) for i, it in enumerate(items)]


def world(
    tmp_path: Path,
    verdicts: list[tuple[str, str, int, str]],
    commits=COMMITS,
    replaced: list[tuple[str, str, int, str]] | None = None,
) -> Gate:
    over: dict[str, Any] = {
        "headRefOid": commits[-1][0],
        "commits": [{"oid": o} for o, _ in commits],
        "comments": posted(verdicts, 12),
    }
    if replaced is not None:
        over["body"] = "What.\n\nCloses #5\n\nReplaces #11\n"
    gh = Gate(tmp_path, **over)
    if replaced is not None:
        gh.other_prs = {"11": {
            "author": {"login": PEOPLE},
            "body": "What.\n\nCloses #5\n",
            "state": "CLOSED",
            "closed": True,
            "closedAt": "2026-11-25T12:00:00Z",
            "mergedAt": None,
            "closingIssuesReferences": [{"number": 5}],
            "headRefOid": SHA_A,
            "headRefName": "f/5-old",
            "baseRefName": "main",
            "isCrossRepository": False,
            "commits": [{"oid": SHA_A}],
            "statusCheckRollup": [],
            "comments": posted(replaced, 8),
            "url": "https://github.com/Shashkist/factory/pull/11",
        }}
    gh.files.update({o: files for o, files in commits})
    path = gh.base / "work" / Path(LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Decisions\n\nIntro.\n\n" + decides(97, 3) + decides(98, 4), encoding="utf-8")
    return gh


def assert_merge(result: tuple[int, list[str]]) -> None:
    code, lines = result
    assert (code, lines[-1:]) == (0, ["MERGE"]), result
    assert not [ln for ln in lines if ln.startswith("HOLD: ")], lines


def assert_repeated_round_hold(result: tuple[int, list[str]], k: int) -> None:
    """A HOLD that carries both reason lines of a repeated round k (not just any HOLD)."""
    code, lines = result
    assert code == 1, result
    assert "MERGE" not in lines, lines
    holds = [ln for ln in lines if ln.startswith("HOLD: ")]
    more = f"HOLD: review round {k} {MORE_FOLLOWED}"
    after = f"HOLD: review round {k} follows round {k}, {NOT_AFTER}"
    assert more in holds, (more, lines)
    assert after in holds, (after, lines)


# ---- item 1: a same-sha duplicate pair holds, listed or not ----


def test_item_1_a_same_sha_duplicate_pair_that_is_unlisted_holds(tmp_path):
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", P, 3, A), ("APPROVE", HEAD4, 4, P)]
    assert_repeated_round_hold(world(tmp_path, rounds).run(), 3)


def test_item_1_a_same_sha_duplicate_with_a_short_second_sha_holds(tmp_path):
    # a prefix of the first sha is the same sha: neither is a different commit
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", P[:7], 3, A), ("APPROVE", HEAD4, 4, P[:7])]
    assert_repeated_round_hold(world(tmp_path, rounds).run(), 3)


def test_item_1_a_same_sha_duplicate_pair_that_is_listed_holds_as_before_d98(tmp_path):
    rounds = [*EARLY, ("APPROVE", LISTED, 3, A), ("APPROVE", LISTED, 3, A),
              ("APPROVE", HEAD4, 4, LISTED)]
    assert_repeated_round_hold(world(tmp_path, rounds).run(), 3)


def test_item_1_control_two_different_unlisted_shas_re_approved_by_the_next_verdict_merge(
    tmp_path,
):
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", Q, 3, A), ("APPROVE", HEAD4, 4, Q)]
    assert_merge(world(tmp_path, rounds).run())


# ---- item 2: a pair never spans a replaced PR and this PR ----


@pytest.mark.parametrize("second_listed", [False, True], ids=["unlisted", "listed second"])
def test_item_2_a_pair_across_a_replaced_pr_holds(tmp_path, second_listed):
    # replaced PR #11: round 1 CHANGES, round 2 APPROVE, round 3 APPROVE (rebase of A) at P.
    # This PR: round 3 APPROVE (rebase of A) at Q, then round 4 re-approves Q.
    second = LISTED if second_listed else Q
    gh = world(
        tmp_path,
        [("APPROVE", second, 3, A), ("APPROVE", HEAD4, 4, second)],
        replaced=[*EARLY, ("APPROVE", P, 3, A)],
    )
    assert_repeated_round_hold(gh.run(), 3)


def test_item_2_control_the_same_verdicts_all_on_this_pr_merge(tmp_path):
    rounds = [*EARLY, ("APPROVE", P, 3, A), ("APPROVE", Q, 3, A), ("APPROVE", HEAD4, 4, Q)]
    assert_merge(world(tmp_path, rounds).run())


def test_item_2_control_a_replaced_pr_holding_only_the_earlier_rounds_still_counts(tmp_path):
    # the replaced PR gives rounds 1 and 2; the pair and the re-approval are all on this PR
    gh = world(
        tmp_path,
        [("APPROVE", P, 3, A), ("APPROVE", Q, 3, A), ("APPROVE", HEAD4, 4, Q)],
        replaced=list(EARLY),
    )
    assert_merge(gh.run())


def two_replaced_world(tmp_path, second_pr_rounds, this_pr_rounds):
    """This PR replaces #11 (rounds 1 to 3, closed 11-24T06) and #12 (closed 11-24T11)."""
    gh = world(tmp_path, this_pr_rounds, replaced=[*EARLY, ("APPROVE", P, 3, A)])
    first = gh.other_prs["11"]
    first["comments"] = posted([*EARLY, ("APPROVE", P, 3, A)], 2)
    first["closedAt"] = "2026-11-24T06:00:00Z"
    second = {**first, "headRefName": "f/5-old-2", "headRefOid": "9" * 40,
              "commits": [{"oid": "9" * 40}], "closedAt": "2026-11-24T11:00:00Z",
              "comments": posted(second_pr_rounds, 8),
              "url": "https://github.com/Shashkist/factory/pull/12"}
    gh.other_prs["12"] = second
    return gh


def replaces_both(gh):
    gh.pr["body"] = "What.\n\nCloses #5\n\nReplaces #11\n\nReplaces #12\n"
    return gh


def test_item_2_a_pair_across_two_replaced_prs_holds(tmp_path):
    # #11 holds rounds 1, 2 and the round 3 APPROVE at P; #12 holds the round 3 APPROVE at Q;
    # this PR re-approves Q in round 4. Round 3 never has a pair on one PR.
    gh = two_replaced_world(tmp_path, [("APPROVE", Q, 3, A)], [("APPROVE", HEAD4, 4, Q)])
    assert_repeated_round_hold(replaces_both(gh).run(), 3)


def test_item_2_control_a_rebase_chain_across_two_replaced_prs_merges(tmp_path):
    # #12 carries round 3 at Q and round 4 at Z (a rebase chain across PRs, D99); this PR holds
    # round 5 at HEAD4. No round repeats, so no pair spans PRs.
    z = "3" * 40
    gh = two_replaced_world(
        tmp_path, [("APPROVE", Q, 3, A), ("APPROVE", z, 4, Q)], [("APPROVE", HEAD4, 5, z)]
    )
    path = gh.base / "work" / Path(LOG)
    path.write_text(path.read_text(encoding="utf-8") + decides(99, 5), encoding="utf-8")
    assert_merge(replaces_both(gh).run())
