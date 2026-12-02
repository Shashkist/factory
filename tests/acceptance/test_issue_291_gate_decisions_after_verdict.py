"""Issue #291: a decisions-only commit after a past-limit rebase verdict must not hold the PR.

Observable behaviour only: `factory-tools merge-gate` against the fake `gh` of the merge gate
world. The decision log is a real file the exam writes at the default path
(docs/factory/DECISIONS.md under the gate's working directory), and the decisions-only commit
changes exactly that path. Pull request #9 closes #5; the review-round limit is 2.

The contract pinned here (decision of #291, building on D89 and D95):

* An APPROVE at commit X counts for a head whose only commits after X change only the
  decisions file (the rule D89 uses for CI rounds). A code commit, or a commit that mixes the
  decisions file with anything else, after the last verdict still leaves "no APPROVE verdict
  for head".
* Two verdicts for the same round k, both APPROVE, both with a rebase marker naming the same
  base, the second at a descendant head (later in the PR's commit list), are one re-approved
  verdict: neither "was not a CHANGES verdict, more followed" nor "follows round k, not
  strictly after it" is said. Any other pair for one round keeps the old strictness.
* The skill's ship step says to write the D-entry for a past-limit rebase round before the
  rebase is reviewed.
"""

from pathlib import Path

import pytest
from merge_gate_world import CODE_FILE, OLD, Gate, verdict

ROOT = Path(__file__).resolve().parents[2]
DECISIONS_FILE = "docs/factory/DECISIONS.md"
A = OLD
B = "b" * 40
C = "c" * 40
D = "d" * 40
X = "e" * 40
OTHER_SHA = "9" * 40
MORE_FOLLOWED = "was not a CHANGES verdict, more followed"
NOT_STRICTLY = "not strictly after it"


def decides(n: int, *ks: int) -> str:
    marks = "".join("Decides: #9 round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " - a decision\n**Decision.** The reasons.\n" + marks + "\n"


def write_log(gh: Gate, *entries: str) -> None:
    path = gh.base / "work" / "docs" / "factory" / "DECISIONS.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Decisions\n\nSome intro.\n\n" + "".join(entries), encoding="utf-8")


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
    commits: list[tuple[str, list[str]]],
    decided: tuple[int, ...] = (3,),
) -> Gate:
    """A PR whose commits are (oid, files) in order, the last one the head."""
    gh = Gate(
        tmp_path,
        headRefOid=commits[-1][0],
        commits=[{"oid": o} for o, _ in commits],
        comments=posted(*verdicts),
    )
    gh.files.update({o: files for o, files in commits})
    write_log(gh, decides(97, *decided))
    return gh


# A: the reviewed exam commit; B: code, the rebased head; C: the D-entry commit.
RANGE = [(A, ["tests/acceptance/test_issue_5_x.py"]), (B, [CODE_FILE])]
WITH_DECISIONS = [*RANGE, (C, [DECISIONS_FILE])]
EARLY = [("CHANGES", X, 1, ""), ("APPROVE", A, 2, "")]


def assert_merge(result: tuple[int, list[str]]) -> None:
    code, lines = result
    assert (code, lines[-1:]) == (0, ["MERGE"]), result


def assert_hold(result: tuple[int, list[str]], *words: str) -> str:
    code, lines = result
    assert code == 1, result
    assert "MERGE" not in lines, lines
    text = "\n".join(ln for ln in lines if ln.startswith("HOLD: ")).lower()
    assert text, lines
    for w in words:
        assert w.lower() in text, (w, lines)
    return text


# ---- case 1: the exact #285 sequence merges ----


def test_the_285_sequence_merges(tmp_path):
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, A)]
    assert_merge(world(tmp_path, rounds, WITH_DECISIONS).run())


# ---- case 2 (criterion 1): the verdict at B covers a decisions-only head ----


def test_criterion_1_approve_at_b_counts_for_a_decisions_only_head(tmp_path):
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_merge(world(tmp_path, rounds, WITH_DECISIONS).run())


def test_criterion_1_several_decisions_only_commits_after_the_verdict_merge(tmp_path):
    commits = [*RANGE, (C, [DECISIONS_FILE]), (D, [DECISIONS_FILE])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_merge(world(tmp_path, rounds, commits).run())


def test_criterion_1_within_the_limit_a_decisions_only_head_merges(tmp_path):
    rounds = [("CHANGES", X, 1, ""), ("APPROVE", B, 2, "")]
    assert_merge(world(tmp_path, rounds, WITH_DECISIONS, decided=()).run())


# ---- case 3: a code commit after the last verdict still holds ----


def test_a_code_commit_after_the_verdict_still_holds(tmp_path):
    commits = [*RANGE, (C, [CODE_FILE])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), "no APPROVE verdict for head")


def test_a_commit_mixing_decisions_and_code_after_the_verdict_still_holds(tmp_path):
    commits = [*RANGE, (C, [DECISIONS_FILE, CODE_FILE])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), "no APPROVE verdict for head")


def test_a_code_commit_after_a_decisions_commit_still_holds(tmp_path):
    commits = [*WITH_DECISIONS, (D, [CODE_FILE])]
    rounds = [*EARLY, ("APPROVE", B, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), "no APPROVE verdict for head")


def test_a_code_commit_after_the_second_verdict_still_holds(tmp_path):
    commits = [*WITH_DECISIONS, (D, [CODE_FILE])]
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, A)]
    assert_hold(world(tmp_path, rounds, commits).run(), "no APPROVE verdict for head")


def test_a_decisions_only_commit_after_a_changes_verdict_still_holds(tmp_path):
    rounds = [*EARLY, ("CHANGES", B, 3, "")]
    assert_hold(world(tmp_path, rounds, WITH_DECISIONS).run(), "no APPROVE verdict for head")


def test_the_round_still_needs_its_d_entry(tmp_path):
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, A)]
    gh = world(tmp_path, rounds, WITH_DECISIONS, decided=())
    assert_hold(gh.run(), "review round 3 is over the limit", "no D-entry names it")


# ---- case 4: the old strictness for other pairs of verdicts of one round ----


def test_second_verdict_naming_another_base_holds(tmp_path):
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, OTHER_SHA)]
    assert_hold(world(tmp_path, rounds, WITH_DECISIONS).run(), MORE_FOLLOWED)


def test_second_verdict_without_a_marker_holds(tmp_path):
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, "")]
    assert_hold(world(tmp_path, rounds, WITH_DECISIONS).run(), MORE_FOLLOWED)


def test_first_verdict_without_a_marker_holds(tmp_path):
    rounds = [*EARLY, ("APPROVE", B, 3, ""), ("APPROVE", C, 3, A)]
    assert_hold(world(tmp_path, rounds, WITH_DECISIONS).run(), MORE_FOLLOWED)


def test_changes_then_another_verdict_of_the_same_round_holds(tmp_path):
    rounds = [*EARLY, ("CHANGES", B, 3, ""), ("APPROVE", C, 3, A)]
    assert_hold(world(tmp_path, rounds, WITH_DECISIONS).run(), NOT_STRICTLY)


def test_changes_then_approve_with_a_marker_of_the_same_round_holds(tmp_path):
    rounds = [*EARLY, ("CHANGES", B, 3, ""), ("APPROVE", C, 3, B)]
    assert_hold(world(tmp_path, rounds, WITH_DECISIONS).run(), NOT_STRICTLY)


@pytest.mark.parametrize("kind", ["CHANGES", "APPROVE"])
def test_a_later_round_after_the_re_approval_keeps_the_rules(tmp_path, kind):
    # round 3 twice with the same base, then a round 3 again (not strictly increasing) holds
    commits = [*WITH_DECISIONS, (D, [DECISIONS_FILE])]
    last = (kind, D, 3, "" if kind == "CHANGES" else A)
    rounds = [*EARLY, ("APPROVE", B, 3, A), ("APPROVE", C, 3, A), last]
    gh = world(tmp_path, rounds, commits)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines


# ---- case 5: the skill says when to write the D-entry ----


def test_the_skill_says_to_write_the_d_entry_before_the_rebase_is_reviewed():
    text = (ROOT / "plugin/skills/factory/SKILL.md").read_text(encoding="utf-8")
    ship = text[text.index("## 6 - Ship and prove"):].lower()
    assert "d-entry before the rebase is reviewed" in ship
