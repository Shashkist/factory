"""Exam #188: the merge gate counts a line-anchored `Part of #n` like `Closes #n`.

NO NETWORK. Driven as `factory-tools merge-gate 9 --session ...` against the fake `gh`
(fake_gh_merge_gate.py), as the older merge-gate exams do. The PR body is served the way
`gh pr view --json body` returns it (one string, newline separated).

The contract pinned here:

* A line that is only `Part of #<n>` (same shape as the existing `Closes #<n>` line: optional
  leading white space, the words, one `#<digits>`, optional trailing white space, nothing else,
  case-insensitive) counts for the claim check like `Closes #<n>`: the gate reads the claim of
  #<n> and holds with "claim for #<n> is not held by session <s>" unless the session holds it.
* It does not count inside a sentence, in an inline code span, in a fenced code block, or when
  it names an issue of another repository (`Part of owner/name#<n>`).
* A body with neither line holds with the unchanged text
  "PR body has no `Closes #n` for the issue it ships".
* docs/tools.md (the merge-gate section) and plugin/skills/factory/SKILL.md (the PR and ship
  steps, 5 and 6) contain the text `Part of #`.
"""

from pathlib import Path

import pytest
from merge_gate_world import OTHER, Gate, assert_single_hold, claim_comment

ROOT = Path(__file__).resolve().parents[2]
NO_CLOSES = "PR body has no `Closes #n` for the issue it ships"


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


# --- old behaviour stays pinned -------------------------------------------------------------


def test_line_anchored_closes_still_merges(make):
    assert make(body="What.\n\nCloses #5\n").run() == (0, ["MERGE"])


def test_body_with_neither_line_holds_with_the_same_message(make):
    _no_closes(make(body="What. Only prose, and #5 in it.").run())


def test_closes_in_a_sentence_still_does_not_count(make):
    _no_closes(make(body="This partially closes #5 of the plan.").run())


# --- criterion 1: a line-anchored `Part of #n` counts ----------------------------------------


def test_part_of_line_with_the_claim_held_merges(make):
    assert make(body="What.\n\nPart of #5\n").run() == (0, ["MERGE"])


def test_part_of_line_alone_in_the_body_merges(make):
    assert make(body="Part of #5").run() == (0, ["MERGE"])


def test_part_of_line_is_case_insensitive_like_closes(make):
    assert make(body="part of #5\n").run() == (0, ["MERGE"])


def test_part_of_line_with_surrounding_white_space_merges(make):
    assert make(body="What.\n\n  Part of #5  \n\nMore.\n").run() == (0, ["MERGE"])


def test_part_of_reads_the_claim_of_the_named_issue(make):
    gh = make(body="Part of #42\n")
    gh.issues["42"] = [claim_comment(number=42)]
    assert gh.run() == (0, ["MERGE"])
    assert "42" in _claim_views(gh)


def test_part_of_held_by_another_session_holds(make):
    gh = make(body="Part of #5\n")
    gh.issues["5"] = [claim_comment(session="lf-other-9")]
    code, lines = gh.run()
    assert code == 1 and len(lines) == 1, lines
    assert lines[0] == "HOLD: claim for #5 is not held by session lf-pass-1", lines


def test_part_of_without_any_claim_holds(make):
    gh = make(body="Part of #5\n")
    gh.issues["5"] = []
    code, lines = gh.run()
    assert code == 1 and len(lines) == 1, lines
    assert lines[0] == "HOLD: claim for #5 is not held by session lf-pass-1", lines


def test_part_of_with_a_released_claim_holds(make):
    gh = make(body="Part of #5\n")
    # A release edits the claim comment itself: one comment, now in its released form.
    gh.issues["5"] = [claim_comment(released=True)]
    code, lines = gh.run()
    assert code == 1 and "claim for #5" in lines[0], lines


def test_part_of_and_closes_lines_both_need_the_claim(make):
    gh = make(body="Closes #5\nPart of #7\n")
    code, lines = gh.run()
    assert code == 1 and len(lines) == 1, lines
    assert "#7" in lines[0] and "claim" in lines[0], lines


def test_part_of_and_closes_lines_both_claimed_merge(make):
    gh = make(body="Closes #5\nPart of #7\n")
    gh.issues["7"] = [claim_comment(number=7)]
    assert gh.run() == (0, ["MERGE"])
    assert "7" in _claim_views(gh)


# --- criterion 2: what does not count --------------------------------------------------------


def test_part_of_in_a_sentence_does_not_count(make):
    _no_closes(make(body="This change is part of #5 and of the plan.\n").run())


def test_part_of_at_the_start_of_a_sentence_does_not_count(make):
    _no_closes(make(body="Part of #5 is done here, the rest later.\n").run())


def test_part_of_in_an_inline_code_span_does_not_count(make):
    _no_closes(make(body="Write `Part of #5` in the body.\n").run())


def test_part_of_alone_in_backticks_does_not_count(make):
    _no_closes(make(body="`Part of #5`\n").run())


def test_part_of_in_a_fenced_code_block_does_not_count(make):
    body = "What.\n\n```\nPart of #5\n```\n"
    _no_closes(make(body=body).run())


def test_part_of_in_a_language_fence_does_not_count(make):
    body = "What.\n\n```text\nPart of #5\n```\n"
    _no_closes(make(body=body).run())


def test_part_of_naming_an_issue_of_another_repository_does_not_count(make):
    _no_closes(make(body="What.\n\nPart of " + OTHER + "#5\n").run())


def test_part_of_in_a_sentence_does_not_hide_a_real_claim_failure(make):
    gh = make(body="Closes #7\nA step that is part of #5.\n")
    code, lines = gh.run()
    assert code == 1 and len(lines) == 1 and "#7" in lines[0], lines
    assert "5" not in _claim_views(gh)


def test_uncounted_part_of_never_reads_a_claim(make):
    gh = make(body="Write `Part of #5` here.\n")
    gh.run()
    assert _claim_views(gh) == []


# --- criterion 4: the docs name the form -----------------------------------------------------


def _section(text: str, start: str, end: str) -> str:
    head = text.index(start)
    return text[head : text.index(end, head + len(start))]


def test_tools_doc_merge_gate_section_names_part_of():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    section = _section(text, "## `factory-tools merge-gate`", "\n## ")
    assert "Part of #" in section


def test_factory_skill_ship_steps_name_part_of():
    text = (ROOT / "plugin" / "skills" / "factory" / "SKILL.md").read_text(encoding="utf-8")
    section = _section(text, "## 5 - ", "## 7 - ")
    assert "Part of #" in section
