"""Exam #188, second file: cases for the findings of review round 1 (PR #307).

The first file (test_issue_188_part_of_gate.py) stays as it is. NO NETWORK; same device: the gate
is run as `factory-tools merge-gate 9 --session ...` against the fake `gh`, the PR body served
as one newline separated string, a DECISIONS.md the exam writes for the round-limit cases.

What this file pins, beyond the first file:

1. Round-limit refs stay `Closes`-only. D38 amendment 1 binds `Decides: #<n> round <k>` to the PR
   number or an issue the PR CLOSES. A `Part of #<n>` line is for the claim check only: a body that
   is only `Part of #5` does not make a D-entry `Decides: #5 round 3` decide round 3 of this PR.
2. `Part of` does not count when the line sits inside an inline code span: double-backtick spans,
   a span with text after it on the line, a span before the words, a span between the words.
3. Fences follow CommonMark: a fence closes only on a line of the same character, at least as long
   as the opener, with nothing but white space after it. So a four-backtick fence is not closed by
   a three-backtick line, a line with an info string (three backticks and `md`) does not close,
   a tilde fence works the same, and an unclosed fence runs to the end of the body.
4. Blockquote (`> Part of #5`) and list item (`- Part of #5`, `* ...`, `1. ...`) lines do NOT
   count. Choice (the issue does not settle it): the issue says "line-anchored", meaning the
   line is only the phrase, the shape of the existing `Closes #n` line (which does not count
   behind `>` or `-` either). The Learning Factory gate source (LF D19, scripts/merge_gate.py)
   is not in this checkout, so the wording is what binds.
5. The same-repository qualified form `Part of Shashkist/factory#5` counts like `Part of #5`:
   criterion 2 excludes only "an issue of another repository". Choice (not settled by the
   issue). `Closes` handling is unchanged: a `Closes #n` line counts inside a fence, in an
   unclosed fence and indented, exactly as today.
6. `Part of` does not count inside an HTML comment (also over lines), nor as indented code (four
   or more leading spaces, or a tab); up to three leading spaces still count. The words must be on
   one line: a line break or a no-break space between `part` and `of` (or `of` and `#5`) is not
   a match.
7. The factory skill: after a `Part of #n` merge the issue stays open with its claim and in-review
   label and gets only an evidence comment (steps 6 and 7 must say so; a PR that ships a step is
   not closed, released or pruned).

Two things this file leaves open on purpose: a tab between `part` and `of`, and an unclosed
HTML comment.
"""

import re
from pathlib import Path

import pytest
from merge_gate_world import (
    HEAD,
    HERE,
    OLD,
    OTHER,
    Gate,
    assert_single_hold,
    claim_comment,
    verdict,
)

ROOT = Path(__file__).resolve().parents[2]
NO_CLOSES = "PR body has no `Closes #n` for the issue it ships"
DEC = "DECISIONS.md"


@pytest.fixture
def make(tmp_path: Path):
    def build(**over):
        return Gate(tmp_path, **over)

    return build


def _no_closes(result: tuple[int, list[str]]) -> None:
    assert_single_hold(result, "PR body has no", "Closes #n", "for the issue it ships")
    assert result[1][0] == "HOLD: " + NO_CLOSES, result


def _claim_views(gh: Gate) -> list[str]:
    return [c[2] for c in gh.calls() if c[:2] == ["issue", "view"]]


def _merges(body: str, make) -> None:
    assert make(body=body).run() == (0, ["MERGE"]), body


def _not_counted(body: str, make) -> None:
    gh = make(body=body)
    _no_closes(gh.run())
    assert _claim_views(gh) == [], body


# --- 1: round-limit refs stay Closes-only ------------------------------------------------------


def _decides(n: int, ref: int, *ks: int) -> str:
    marks = "".join("Decides: #" + str(ref) + " round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " · a decision\n**Decision.** The reasons.\n" + marks + "\n"


def _log(gh: Gate, *entries: str) -> str:
    path = gh.base / DEC
    path.write_text("# Decisions\n\nSome intro.\n\n" + "".join(entries), encoding="utf-8")
    return str(path)


def _three_rounds() -> list[dict]:
    out = []
    for k in (1, 2, 3):
        kind = "APPROVE" if k == 3 else "CHANGES"
        sha = HEAD if k == 3 else OLD
        out.append(verdict(kind, sha=sha, k=k, at=f"2026-11-24T{8 + k:02d}:00:00Z"))
    return out


def _round_run(gh: Gate, *entries: str) -> tuple[int, list[str]]:
    return gh.run("--decisions", _log(gh, *entries))


def test_part_of_alone_does_not_let_a_d_entry_for_that_issue_decide_a_round(make):
    gh = make(body="What.\n\nPart of #5\n", comments=_three_rounds())
    code, lines = _round_run(gh, _decides(70, 5, 3))
    assert code == 1 and "MERGE" not in lines, lines
    text = "\n".join(lines).lower()
    assert "round 3" in text and "no d-entry" in text, lines
    assert not any("D70" in ln for ln in lines), lines


def test_part_of_next_to_closes_does_not_widen_the_round_refs(make):
    gh = make(body="Closes #5\nPart of #7\n", comments=_three_rounds())
    gh.issues["7"] = [claim_comment(number=7)]
    code, lines = _round_run(gh, _decides(70, 7, 3))
    assert code == 1 and "MERGE" not in lines, lines
    assert "round 3" in "\n".join(lines).lower(), lines


def test_a_d_entry_for_the_pr_number_still_decides_with_a_part_of_body(make):
    gh = make(body="Part of #5\n", comments=_three_rounds())
    code, lines = _round_run(gh, _decides(71, 9, 3))
    assert (code, lines[-1:]) == (0, ["MERGE"]), (code, lines)
    assert any("D71" in ln and "round 3" in ln for ln in lines), lines


def test_a_d_entry_for_a_closed_issue_still_decides_beside_a_part_of_line(make):
    gh = make(body="Closes #5\nPart of #7\n", comments=_three_rounds())
    gh.issues["7"] = [claim_comment(number=7)]
    code, lines = _round_run(gh, _decides(72, 5, 3))
    assert (code, lines[-1:]) == (0, ["MERGE"]), (code, lines)


# --- 2: code spans -----------------------------------------------------------------------------


def test_part_of_in_a_double_backtick_span_does_not_count(make):
    _not_counted("What.\n\n``Part of #5``\n", make)


def test_part_of_in_a_double_backtick_span_in_a_sentence_does_not_count(make):
    _not_counted("Write ``Part of #5`` in the body.\n", make)


def test_part_of_with_a_code_span_after_it_does_not_count(make):
    _not_counted("Part of #5 `step A`\n", make)


def test_part_of_with_a_code_span_before_it_does_not_count(make):
    _not_counted("`gate` part of #5\n", make)


def test_part_of_in_a_single_backtick_span_with_text_after_it_does_not_count(make):
    _not_counted("`Part of #5` is the phrase.\n", make)


def test_stripping_a_span_does_not_join_text_into_a_match(make):
    _not_counted("Part `x` of #5\n", make)


def test_part_of_after_a_closed_span_on_an_earlier_line_still_counts(make):
    _merges("Write `x` here.\n\nPart of #5\n", make)


# --- 3: fences ---------------------------------------------------------------------------------


def test_a_four_backtick_fence_is_not_closed_by_an_inner_three_backtick_line(make):
    _not_counted("What.\n\n````\n```\nPart of #5\n```\n````\n", make)


def test_a_fence_is_not_closed_by_a_line_with_an_info_string(make):
    _not_counted("What.\n\n```\nsome code\n```md\nPart of #5\n```\n", make)


def test_a_tilde_fence_hides_part_of(make):
    _not_counted("What.\n\n~~~\nPart of #5\n~~~\n", make)


def test_a_tilde_fence_with_an_info_string_hides_part_of(make):
    _not_counted("What.\n\n~~~text\nPart of #5\n~~~\n", make)


def test_a_backtick_fence_is_not_closed_by_a_tilde_line(make):
    _not_counted("What.\n\n```\n~~~\nPart of #5\n~~~\n```\n", make)


def test_a_tilde_fence_is_not_closed_by_a_backtick_line(make):
    _not_counted("What.\n\n~~~\n```\nPart of #5\n```\n~~~\n", make)


def test_an_unclosed_fence_hides_the_rest_of_the_body(make):
    _not_counted("What.\n\n```\nPart of #5\n", make)


def test_an_unclosed_tilde_fence_hides_the_rest_of_the_body(make):
    _not_counted("What.\n\n~~~\ncode\n\nPart of #5\n", make)


def test_part_of_after_a_closed_fence_counts(make):
    _merges("```\ncode\n```\n\nPart of #5\n", make)


def test_a_closing_fence_may_have_trailing_white_space(make):
    _merges("```\ncode\n```  \nPart of #5\n", make)


def test_a_longer_closing_fence_closes(make):
    _merges("```\ncode\n````\nPart of #5\n", make)


def test_part_of_between_two_fences_counts(make):
    _merges("```\na\n```\nPart of #5\n```\nb\n```\n", make)


# --- 4: blockquote and list lines do not count -------------------------------------------------


def test_part_of_in_a_blockquote_line_does_not_count(make):
    _not_counted("What.\n\n> Part of #5\n", make)


def test_part_of_in_a_list_item_does_not_count(make):
    _not_counted("What.\n\n- Part of #5\n", make)


def test_part_of_in_a_star_list_item_does_not_count(make):
    _not_counted("What.\n\n* Part of #5\n", make)


def test_part_of_in_a_numbered_list_item_does_not_count(make):
    _not_counted("What.\n\n1. Part of #5\n", make)


# --- 5: the same-repository qualified form; Closes unchanged -----------------------------------


def test_part_of_naming_an_issue_of_this_repository_counts(make):
    gh = make(body="What.\n\nPart of " + HERE + "#5\n")
    assert gh.run() == (0, ["MERGE"])
    assert "5" in _claim_views(gh)


def test_part_of_this_repository_qualified_still_needs_the_claim(make):
    gh = make(body="Part of " + HERE + "#5\n")
    gh.issues["5"] = [claim_comment(session="lf-other-9")]
    code, lines = gh.run()
    assert code == 1 and len(lines) == 1, lines
    assert lines[0] == "HOLD: claim for #5 is not held by session lf-pass-1", lines


def test_part_of_another_repository_never_reads_a_claim(make):
    _not_counted("Part of " + OTHER + "#5\n", make)


def test_closes_inside_a_fence_counts_as_today(make):
    _merges("What.\n\n```\nCloses #5\n```\n", make)


def test_closes_inside_an_unclosed_fence_counts_as_today(make):
    _merges("What.\n\n```\nCloses #5\n", make)


def test_closes_inside_a_four_backtick_fence_counts_as_today(make):
    _merges("What.\n\n````\n```\nCloses #5\n```\n````\n", make)


def test_closes_indented_four_spaces_counts_as_today(make):
    _merges("What.\n\n    Closes #5\n", make)


def test_closes_still_counts_when_part_of_sits_in_a_fence(make):
    gh = make(body="Closes #5\n\n```\nPart of #7\n```\n")
    assert gh.run() == (0, ["MERGE"])
    assert "7" not in _claim_views(gh)


# --- 6: HTML comments, indented code, line breaks and no-break spaces --------------------------


def test_part_of_in_a_one_line_html_comment_does_not_count(make):
    _not_counted("What.\n\n<!-- Part of #5 -->\n", make)


def test_part_of_inside_an_html_comment_over_lines_does_not_count(make):
    _not_counted("What.\n\n<!--\nPart of #5\n-->\n", make)


def test_part_of_after_an_html_comment_counts(make):
    _merges("<!-- a note -->\n\nPart of #5\n", make)


def test_part_of_indented_four_spaces_is_code_and_does_not_count(make):
    _not_counted("What.\n\n    Part of #5\n", make)


def test_part_of_indented_by_a_tab_is_code_and_does_not_count(make):
    _not_counted("What.\n\n\tPart of #5\n", make)


def test_part_of_indented_three_spaces_counts(make):
    _merges("What.\n\n   Part of #5\n", make)


def test_part_and_of_split_over_two_lines_does_not_count(make):
    _not_counted("What.\n\nPart\nof #5\n", make)


def test_part_of_and_the_number_split_over_two_lines_does_not_count(make):
    _not_counted("What.\n\nPart of\n#5\n", make)


def test_part_and_of_split_by_a_blank_line_does_not_count(make):
    _not_counted("What.\n\nPart\n\nof #5\n", make)


def test_part_of_with_a_no_break_space_does_not_count(make):
    _not_counted("What.\n\nPart of #5\n", make)


def test_part_of_with_a_no_break_space_before_the_number_does_not_count(make):
    _not_counted("What.\n\nPart of #5\n", make)


def test_part_of_with_several_plain_spaces_counts(make):
    _merges("What.\n\nPart   of   #5\n", make)


# --- 7: the skill text -------------------------------------------------------------------------


def _skill_steps_6_and_7() -> str:
    text = (ROOT / "plugin" / "skills" / "factory" / "SKILL.md").read_text(encoding="utf-8")
    head = text.index("## 6 - ")
    end = text.find("\n## ", text.index("## 7 - ") + 1)
    return text[head : end if end != -1 else len(text)]


def test_skill_says_a_part_of_merge_leaves_the_issue_open_with_claim_and_label():
    steps = _skill_steps_6_and_7()
    paragraphs = [p for p in re.split(r"\n\s*\n", steps) if "Part of #" in p]
    assert paragraphs, "steps 6 and 7 of the skill do not mention a `Part of #n` merge"
    good = [
        p
        for p in paragraphs
        if re.search(r"\b(stays?|remains?) open\b|\bleft open\b", p, re.IGNORECASE)
        and re.search(r"\bclaim\b", p, re.IGNORECASE)
        and re.search(r"\bin[- ]review\b", p, re.IGNORECASE)
        and re.search(r"\bevidence comment\b", p, re.IGNORECASE)
    ]
    assert good, (
        "no paragraph of steps 6 and 7 says that after a `Part of #n` merge the issue stays open "
        "with its claim and its in-review label and gets only an evidence comment"
    )
