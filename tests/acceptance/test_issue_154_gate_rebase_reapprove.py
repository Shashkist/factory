"""Issue #154: a verdict that re-approves a rebase passes the gate past the review limit (D95).

Observable behaviour only: `factory-tools merge-gate` against the fake `gh` of the merge gate
world, with a DECISIONS.md the exam writes. No live GitHub call. Pull request #9 closes #5;
the review-round limit is 2.

The contract pinned here (D95):

* A verdict line may end with ` (rebase of <old sha>)` (7-40 hex). It is a verdict within the
  limit as well. The marker on a CHANGES verdict, or a malformed marker, makes the line no
  verdict at all.
* Past the limit an APPROVE is exempt from "was not a CHANGES verdict, more followed" when the
  verdict right after it is an APPROVE whose marker names it (the two shas are the same commit,
  one a prefix of the other). Chains work the same. Every other rule is unchanged: each round
  past the limit needs a D-entry, rounds strictly increase, the latest verdict is an APPROVE at
  the head.
* The docs say what to do when a reviewed PR conflicts after a merge.
"""

from pathlib import Path

import pytest
from merge_gate_world import HEAD, OLD, Gate, verdict

ROOT = Path(__file__).resolve().parents[2]
TOP = "# Decisions\n\nSome intro.\n\n"
A = OLD
B = "b" * 40
C = "c" * 40
D = "d" * 40
X = "e" * 40
OTHER_SHA = "9" * 40
MORE_FOLLOWED = "review round 3 was not a CHANGES verdict, more followed"


@pytest.fixture
def make(tmp_path: Path):
    def build(head: str = HEAD, **over):
        gh = Gate(tmp_path, headRefOid=head, **over)
        gh.pr["commits"] = [{"oid": OLD}, {"oid": head}]
        gh.files[head] = gh.files[HEAD]
        return gh

    return build


def decides(n: int, *ks: int) -> str:
    marks = "".join("Decides: #9 round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " - a decision\n**Decision.** The reasons.\n" + marks + "\n"


def write_log(gh: Gate, *entries: str) -> str:
    path = gh.base / "DECISIONS.md"
    path.write_text(TOP + "".join(entries), encoding="utf-8")
    return str(path)


def posted(*items: tuple[str, str, int, str]) -> list[dict]:
    """Verdicts in posting order from (kind, sha, round, marker) tuples; marker is '' or a sha."""
    out = []
    for i, (kind, sha, k, old) in enumerate(items):
        tail = " (rebase of " + old + ")" if old else ""
        body = "Review round " + str(k) + ": " + kind + " at " + sha + tail
        out.append(verdict(body=body, at=f"2026-11-24T{8 + i:02d}:00:00Z"))
    return out


def base_rounds() -> list[tuple[str, str, int, str]]:
    return [("CHANGES", A, 1, ""), ("CHANGES", A, 2, ""), ("APPROVE", B, 3, "")]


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


# ---- criterion 1: APPROVE at round 3, rebase, round 4 APPROVE with the marker: MERGE ----


def test_criterion_1_round_4_approve_naming_the_rebase_of_round_3_merges(make):
    gh = make(head=C, comments=posted(*base_rounds(), ("APPROVE", C, 4, B)))
    assert_merge(gh.run("--decisions", write_log(gh, decides(60, 3, 4))))


def test_criterion_1_chain_of_rebases_merges(make):
    gh = make(
        head=D,
        comments=posted(*base_rounds(), ("APPROVE", C, 4, B), ("APPROVE", D, 5, C)),
    )
    assert_merge(gh.run("--decisions", write_log(gh, decides(60, 3, 4, 5))))


def test_criterion_1_a_short_marker_sha_names_a_full_earlier_sha(make):
    gh = make(head=C, comments=posted(*base_rounds(), ("APPROVE", C, 4, B[:7])))
    assert_merge(gh.run("--decisions", write_log(gh, decides(60, 3, 4))))


def test_criterion_1_a_full_marker_sha_names_a_short_earlier_sha(make):
    rounds = [("CHANGES", A, 1, ""), ("CHANGES", A, 2, ""), ("APPROVE", B[:7], 3, "")]
    gh = make(head=C, comments=posted(*rounds, ("APPROVE", C, 4, B)))
    assert_merge(gh.run("--decisions", write_log(gh, decides(60, 3, 4))))


def test_the_marker_works_within_the_limit_too(make):
    gh = make(
        head=B,
        comments=posted(("APPROVE", A, 1, ""), ("APPROVE", B, 2, A)),
    )
    assert_merge(gh.run())


# ---- criterion 2: without the marker, or the wrong predecessor, HOLD as today ----


def test_criterion_2_without_the_marker_holds_round_3_was_not_changes(make):
    gh = make(head=C, comments=posted(*base_rounds(), ("APPROVE", C, 4, "")))
    log = write_log(gh, decides(60, 3, 4))
    assert_hold(gh.run("--decisions", log), MORE_FOLLOWED)


def test_criterion_2_a_marker_naming_another_sha_holds(make):
    gh = make(head=C, comments=posted(*base_rounds(), ("APPROVE", C, 4, OTHER_SHA)))
    log = write_log(gh, decides(60, 3, 4))
    assert_hold(gh.run("--decisions", log), MORE_FOLLOWED)


def test_criterion_2_previous_verdict_changes_at_another_head_holds(make):
    rounds = [*base_rounds(), ("CHANGES", X, 4, ""), ("APPROVE", C, 5, B)]
    gh = make(head=C, comments=posted(*rounds))
    log = write_log(gh, decides(60, 3, 4, 5))
    assert_hold(gh.run("--decisions", log), MORE_FOLLOWED)


def test_criterion_2_the_round_with_the_marker_still_needs_its_d_entry(make):
    gh = make(head=C, comments=posted(*base_rounds(), ("APPROVE", C, 4, B)))
    log = write_log(gh, decides(60, 3))
    result = gh.run("--decisions", log)
    assert_hold(result, "review round 4 is over the limit", "no D-entry names it")


def test_criterion_2_a_chain_with_a_broken_link_holds(make):
    rounds = [*base_rounds(), ("APPROVE", C, 4, B), ("APPROVE", D, 5, OTHER_SHA)]
    gh = make(head=D, comments=posted(*rounds))
    log = write_log(gh, decides(60, 3, 4, 5))
    result = gh.run("--decisions", log)
    assert_hold(result, "review round 4 was not a CHANGES verdict, more followed")


# ---- a malformed marker, or a marker on CHANGES, is not a verdict ----


@pytest.mark.parametrize(
    "line",
    [
        "Review round 2: APPROVE at " + B + " (rebase of nothex1)",
        "Review round 2: APPROVE at " + B + " (rebase of abc12)",
        "Review round 2: APPROVE at " + B + " (rebase  of " + A + ")",
        "Review round 2: APPROVE at " + B + " (rebased from " + A + ")",
        "Review round 2: APPROVE at " + B + " (rebase of " + A,
        "Review round 2: APPROVE at " + B + "(rebase of " + A + ")",
        "Review round 2: APPROVE at " + B + " (rebase of " + A + ") extra",
    ],
    ids=["not-hex", "too-short", "two-spaces", "wrong-words", "unclosed", "no-space", "trailing"],
)
def test_a_malformed_marker_is_no_verdict(make, line):
    comments = [verdict("APPROVE", sha=A, k=1), verdict(body=line, at="2026-11-24T11:00:00Z")]
    gh = make(head=B, comments=comments)
    assert_hold(gh.run(), "no APPROVE verdict for head")


def test_a_marker_on_a_changes_verdict_is_no_verdict(make):
    body = "Review round 2: CHANGES at " + B + " (rebase of " + A + ")"
    comments = [verdict("APPROVE", sha=A, k=1), verdict(body=body, at="2026-11-24T11:00:00Z")]
    gh = make(head=B, comments=comments)
    assert_hold(gh.run(), "no APPROVE verdict for head")


# ---- criterion 3: the docs name the marker and the conflict path ----


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_criterion_3_the_skill_ship_step_names_the_marker_and_the_conflict_path():
    text = read("plugin/skills/factory/SKILL.md")
    ship = text[text.index("## 6 - Ship and prove"):].lower()
    assert "(rebase of" in ship
    assert "conflict" in ship
    assert "rebase" in ship


def test_criterion_3_the_tools_doc_merge_gate_section_names_the_marker():
    text = read("docs/tools.md")
    start = text.index("## `factory-tools merge-gate`")
    nxt = text.find("\n## ", start + 1)
    section = text[start: nxt if nxt != -1 else len(text)]
    assert "(rebase of" in section
