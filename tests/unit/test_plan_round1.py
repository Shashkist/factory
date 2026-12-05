"""Review round 1 of #269 (D129 amendment): the check never passes a design or plan that breaks
a rule, and never ends in a traceback."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

from factory_tools import plan

TAGGED = "- R1: a thing. [source: user]\n"


def gaps_of(text: str) -> list[str]:
    return plan.check_design(text, "d.md")[0]


def run_in(tmp: Path, design: bytes, issues: bytes | str | None = None) -> int:
    d = tmp / "design.md"
    d.write_bytes(design)
    arg: str | None = None
    if isinstance(issues, bytes):
        (tmp / "issues.json").write_bytes(issues)
        arg = str(tmp / "issues.json")
    elif isinstance(issues, str):
        arg = issues
    return plan.run(argparse.Namespace(design=str(d), issues=arg))


def lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


# --- 1. fences the CommonMark way ---


@pytest.mark.parametrize(
    "text",
    [
        "~~~\n```\n- untagged\n~~~\n- bare\n",  # a backtick line inside a tilde fence
        "Use ```x``` inline.\n- bare\n",  # inline backticks are no fence
        "    ```\n- bare\n",  # indented four spaces is no fence
        "```\n- code\n~~~\n- still code\n```\n- bare\n",  # other character does not close
        "````\n- code\n```\n- still code\n````\n- bare\n",  # shorter does not close
        "``` a`b\n- bare\n",  # backtick in a backtick info string: not a fence
    ],
)
def test_a_claim_outside_real_fences_is_still_checked(text: str) -> None:
    assert any("untagged claim: bare" in g for g in gaps_of(text)), gaps_of(text)


@pytest.mark.parametrize(
    "text",
    [
        "```\n- code\n```\n",
        "~~~\n- code\n~~~\n",
        "   ```py\n- code\n   ```\n",  # up to three spaces
        "````\n- code\n```\n````\n",  # longer opener holds a shorter fence line
        "~~~ a`b\n- code\n~~~\n",  # backtick allowed in a tilde fence's info string
        "```\n- code\n`````\n",  # a longer closer closes
    ],
)
def test_items_inside_real_fences_are_not_claims(text: str) -> None:
    assert gaps_of(text) == []


def test_an_unclosed_fence_is_reported_with_its_line() -> None:
    assert gaps_of("# D\n```\n- code\n") == ["d.md:2: unclosed fence"]


def test_a_fence_in_a_design_with_crlf_lines() -> None:
    assert gaps_of("```\r\n- code\r\n```\r\n- bare\r\n") == ["d.md:4: untagged claim: bare"]


# --- 1. list item forms, byte order mark ---


@pytest.mark.parametrize("marker", ["+", "1)", "12)", "3.", "-", "*"])
def test_every_list_marker_makes_a_claim_and_a_requirement(marker: str) -> None:
    gaps, reqs = plan.check_design(f"{marker} R4: x\n", "d.md")
    assert gaps == ["d.md:1: untagged claim: R4: x"] and reqs == ["R4"]


def test_a_byte_order_mark_is_ignored(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = run_in(tmp_path, b"\xef\xbb\xbf" + TAGGED.encode())
    assert code == 0 and lines(capsys) == []
    code = run_in(tmp_path, b"\xef\xbb\xbf```\n- x\n```\n- bare\n")
    assert code == 1 and lines(capsys) == [f"{tmp_path / 'design.md'}:4: untagged claim: bare"]


def test_a_bom_before_the_first_requirement_keeps_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issues = json.dumps([{"number": 1, "body": "Design: R1"}]).encode()
    code = run_in(tmp_path, b"\xef\xbb\xbf" + TAGGED.encode(), issues)
    assert code == 0 and lines(capsys) == []


def test_an_issues_file_with_a_bom_is_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    issues = b"\xef\xbb\xbf" + json.dumps([{"number": 1, "body": "Design: R1"}]).encode()
    assert run_in(tmp_path, TAGGED.encode(), issues) == 0


# --- 2. exit 2, one line, no traceback ---


@pytest.mark.parametrize("raw", ["café".encode("cp1252"), "- x\n".encode("utf-16")])
def test_an_undecodable_design_is_exit_2_with_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], raw: bytes
) -> None:
    code = run_in(tmp_path, raw)
    out = lines(capsys)
    assert code == 2 and len(out) == 1 and "cannot read the design" in out[0]


@pytest.mark.parametrize(
    "raw",
    [
        b"[" * 100000,  # deep nesting
        b'{"a": 1}',
        b"[1]",
        b"not json",
        "[1]".encode("utf-16"),
        b"\xff\xfe\xfa",
        b"",
    ],
)
def test_an_unreadable_issues_file_is_exit_2_with_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], raw: bytes
) -> None:
    code = run_in(tmp_path, TAGGED.encode(), raw)
    out = lines(capsys)
    assert code == 2 and len(out) == 1 and "cannot read the issues" in out[0]


def test_a_missing_issues_file_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_in(tmp_path, TAGGED.encode(), str(tmp_path / "nope.json"))
    assert code == 2 and len(lines(capsys)) == 1


def test_an_empty_issues_value_is_exit_2_not_a_skipped_coverage_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_in(tmp_path, TAGGED.encode(), "")
    out = lines(capsys)
    assert code == 2 and len(out) == 1 and "--issues" in out[0]


def test_through_the_cli_there_is_no_traceback(tmp_path: Path) -> None:
    (tmp_path / "d.md").write_bytes("é".encode("cp1252"))
    (tmp_path / "i.json").write_bytes(b"[" * 100000)
    for args in (["--design", "d.md"], ["--design", "x.md", "--issues", "i.json"]):
        r = subprocess.run(
            [sys.executable, "-m", "factory_tools", "plan", "check", *args],
            cwd=tmp_path, capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        assert r.returncode == 2 and "Traceback" not in r.stdout + r.stderr
    (tmp_path / "x.md").write_text(TAGGED, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "plan", "check", "--design", "x.md",
         "--issues", "i.json"],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 2 and "Traceback" not in r.stdout + r.stderr


# --- 3. duplicate requirement ids ---


def test_a_requirement_defined_twice_is_a_gap_even_with_one_citation() -> None:
    text = "- R1: a [source: user]\n- R1: b [source: user]\n"
    gaps, reqs = plan.check_design(text, "d.md")
    assert gaps == ["duplicate requirement R1"] and reqs == ["R1"]
    assert plan.check_issues(reqs, [{"number": 1, "body": "Design: R1"}]) == []


def test_a_duplicate_requirement_without_issues_reports_uncovered_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = "- R1: a [source: user]\n- R1: b [source: user]\n"
    issues = json.dumps([]).encode()
    code = run_in(tmp_path, text.encode(), issues)
    assert code == 1
    assert lines(capsys) == ["duplicate requirement R1", "uncovered requirement R1"]


def test_distinct_ids_are_not_duplicates() -> None:
    assert plan.check_design("- R1: a [source: user]\n- R10: b [source: user]\n", "d")[0] == []


# --- 4. the Design line ---


def cited(body: str, reqs: list[str] | None = None) -> list[str]:
    return plan.check_issues(reqs or ["R1", "R2"], [{"number": 5, "body": body}])


def test_a_well_formed_line_covers_its_ids() -> None:
    assert cited("x\n\nDesign: R1, R2\n\ny") == []
    assert cited("Design: R1\r\nDepends on none", ["R1"]) == []


@pytest.mark.parametrize(
    "line",
    [
        "Design: R1 and some prose",
        "Design: R1, R2 `code`",
        "Design: R1,R2",
        "Design: R1; R2",
        "Design:R1",
        "Design: r1",
        "Design: R1,",
        "Design: ",
        "Design:",
        "  Design: R1",
        "Design: R1 R2",
    ],
)
def test_any_other_text_on_a_design_line_is_malformed(line: str) -> None:
    got = cited(f"{line}\n", ["R1"])
    assert "issue #5 has a malformed Design line" in got, got
    assert "uncovered requirement R1" in got


def test_a_second_design_line_is_a_gap_and_is_not_merged() -> None:
    got = cited("Design: R1\nDesign: R2\n")
    assert "issue #5 has a malformed Design line" in got
    assert "uncovered requirement R2" in got
    assert "uncovered requirement R1" not in got


def test_a_malformed_first_line_is_not_rescued_by_a_valid_second() -> None:
    got = cited("Design: R1 and\nDesign: R2\n", ["R2"])
    assert "issue #5 has a malformed Design line" in got


def test_a_design_line_inside_fenced_code_is_not_a_citation() -> None:
    got = cited("```\nDesign: R1\n```\n", ["R1"])
    assert got == ["issue #5 cites no design section", "uncovered requirement R1"]


def test_a_design_line_after_a_fenced_block_counts() -> None:
    assert cited("~~~\nx\n~~~\nDesign: R1\n", ["R1"]) == []


def test_ids_cited_twice_and_unknown_ids_are_handled() -> None:
    got = cited("Design: R1, R1, R7\n", ["R1"])
    assert got == ["issue #5 cites unknown requirement R7"]


@pytest.mark.parametrize("number", [None, "12", 1.5, True])
def test_an_issue_without_a_number_is_a_gap(number: object) -> None:
    got = plan.check_issues(["R1"], [{"number": number, "body": "Design: R1"}])
    assert got[0] == "issue without a number"
    assert not any("#None" in g for g in got)


def test_an_issue_with_no_number_key_at_all() -> None:
    assert plan.check_issues([], [{"body": "x"}]) == ["issue without a number"]
