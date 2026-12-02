"""Issue #199, review round 1: fence edge cases and `add` input hygiene (part of #167).

Contracts pinned here:
1. A fence closer with trailing spaces or a tab, and a fence opened and closed with the same
   indentation of 1-3 spaces (a fence in a list item), closes the fence: a real entry after it is
   seen by `list` and `check`, and `add` with that entry's cause reports a recurrence.
2. `add` refuses (non-zero exit, ledger unchanged or not created) a blank or whitespace-only
   `--rule` or `--enforced-by`, and any value with a newline in `--what`, `--title`, `--rule`,
   `--cause` or `--enforced-by`. After any refused or accepted `add`, `check` passes.
3. An unclosed fence: `check` fails naming an unclosed code fence; `add` refuses, ledger unchanged.
4. Not a fence: a line starting with inline backticks (```code``` is inline) and a line of
   backticks or tildes indented 4 or more spaces do not open a fence.
"""

from pathlib import Path

import pytest
from helpers import run_module

BACKTICKS = "`" * 3
TILDES = "~" * 3
FENCES = [BACKTICKS, TILDES]


def lessons(tmp_path: Path, *args: str, file: Path) -> tuple[int, str]:
    r = run_module("factory_tools", "lessons", *args, "--file", str(file), cwd=tmp_path)
    return r.returncode, r.stdout + r.stderr


def add_args(cause: str = "brand-new", **override: str) -> list[str]:
    values = {
        "--cause": cause,
        "--title": "A new lesson",
        "--what": "It happened again",
        "--root-cause": "Same thing",
        "--rule": "Do the right thing",
        "--enforced-by": "prose only",
        "--date": "2026-12-01",
        "--link": "#99",
    }
    values.update({"--" + k.replace("_", "-"): v for k, v in override.items()})
    args: list[str] = ["add"]
    for k, v in values.items():
        args += [k, v]
    return args


def entry(n: int, cause: str, count: str = "1") -> str:
    return (
        f"## L{n} · Lesson number {n}\ndate: 2026-11-20\ncause: {cause}\n"
        f"root cause: x\nwhat happened: y\nlinks: #12\nrule: Rule {n}\n"
        f"enforced by: prose only\nstatus: open\ncount: {count}\n"
    )


def first_words(out: str) -> list[str]:
    return [ln.split()[0] for ln in out.splitlines() if ln.strip()]


EXAMPLE = entry(7, "example-cause", count="0")

# (opener line, closer line) pairs that must close the fence
CLOSING_PAIRS = [
    pytest.param(BACKTICKS, BACKTICKS + "  ", id="bt-trailing-spaces"),
    pytest.param(BACKTICKS, BACKTICKS + "\t", id="bt-trailing-tab"),
    pytest.param(TILDES, TILDES + "   ", id="tilde-trailing-spaces"),
    pytest.param(TILDES, TILDES + "\t", id="tilde-trailing-tab"),
    pytest.param(" " + BACKTICKS, " " + BACKTICKS, id="bt-indent-1"),
    pytest.param("  " + BACKTICKS, "  " + BACKTICKS, id="bt-indent-2"),
    pytest.param("   " + BACKTICKS, "   " + BACKTICKS, id="bt-indent-3"),
    pytest.param("   " + TILDES, "   " + TILDES, id="tilde-indent-3"),
    pytest.param("  " + BACKTICKS, "  " + BACKTICKS + "  ", id="bt-indent-2-and-trailing"),
]


def ledger_with_fence(opener: str, closer: str, real: str) -> str:
    return f"# Lessons\n\n## How to add\n\n{opener}\n{EXAMPLE}{closer}\n\n{real}"


# ---- 1: closers with whitespace, indented fences -----------------------------------------


@pytest.mark.parametrize(("opener", "closer"), CLOSING_PAIRS)
def test_a_real_entry_after_a_closed_fence_is_listed(
    tmp_path: Path, opener: str, closer: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(ledger_with_fence(opener, closer, entry(1, "real-cause")), encoding="utf-8")
    for extra in ([], ["--orient"]):
        rc, out = lessons(tmp_path, "list", *extra, file=f)
        assert rc == 0, out
        assert first_words(out) == ["L1"], out
    assert lessons(tmp_path, "check", file=f)[0] == 0


@pytest.mark.parametrize(("opener", "closer"), CLOSING_PAIRS)
def test_check_sees_a_faulty_real_entry_after_a_closed_fence(
    tmp_path: Path, opener: str, closer: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(
        ledger_with_fence(opener, closer, entry(1, "real-cause", count="0")), encoding="utf-8"
    )
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc != 0, out
    assert "L1" in out, out


@pytest.mark.parametrize(("opener", "closer"), CLOSING_PAIRS)
def test_add_with_the_cause_of_an_entry_after_a_closed_fence_recurs(
    tmp_path: Path, opener: str, closer: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(ledger_with_fence(opener, closer, entry(1, "real-cause")), encoding="utf-8")
    rc, out = lessons(tmp_path, *add_args("real-cause"), file=f)
    assert rc == 0, out
    assert "L1 recurred (count 2)" in out, out
    assert "added" not in out, out
    assert "count: 2" in f.read_text(encoding="utf-8")
    assert lessons(tmp_path, "check", file=f)[0] == 0


# ---- 2: add refuses values that would make a ledger check rejects ------------------------

BASE = "# Lessons\n\n" + entry(1, "slug-a")
BAD_VALUES = [
    pytest.param("rule", "", id="rule-empty"),
    pytest.param("rule", "   ", id="rule-spaces"),
    pytest.param("rule", "\t", id="rule-tab"),
    pytest.param("enforced_by", "", id="enforced-by-empty"),
    pytest.param("enforced_by", "  ", id="enforced-by-spaces"),
    pytest.param("enforced_by", "\t ", id="enforced-by-tab"),
    pytest.param("what", "first line\nsecond line", id="what-newline"),
    pytest.param("what", "x\n## L1 · Forged\nstatus: retired", id="what-forged-heading"),
    pytest.param("title", "A title\nstatus: retired", id="title-newline"),
    pytest.param("rule", "Do this\nstatus: verified", id="rule-forged-key"),
    pytest.param("rule", "Do this\n" + BACKTICKS + "\n", id="rule-opens-fence"),
    pytest.param("cause", "slug-b\nstatus: retired", id="cause-newline"),
    pytest.param("cause", "slug-a\n", id="cause-trailing-newline"),
    pytest.param("enforced_by", "a test\nstatus: verified", id="enforced-by-newline"),
    pytest.param("what", "line one\r\nline two", id="what-crlf"),
]


@pytest.mark.parametrize(("option", "value"), BAD_VALUES)
def test_add_refuses_a_bad_value_and_leaves_the_ledger_unchanged(
    tmp_path: Path, option: str, value: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(BASE, encoding="utf-8")
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args(**{option: value}), file=f)
    assert rc != 0, out
    assert out.strip(), "a refusal says why"
    assert f.read_bytes() == before
    assert lessons(tmp_path, "check", file=f)[0] == 0


@pytest.mark.parametrize(("option", "value"), BAD_VALUES)
def test_add_with_a_bad_value_does_not_create_a_ledger(
    tmp_path: Path, option: str, value: str
) -> None:
    f = tmp_path / "new" / "LESSONS.md"
    rc, out = lessons(tmp_path, *add_args(**{option: value}), file=f)
    assert rc != 0, out
    assert not f.exists()


@pytest.mark.parametrize(
    ("option", "value"),
    [
        pytest.param("rule", "Do this\nstatus: verified", id="rule"),
        pytest.param("what", "x\n## L1 · Forged", id="what"),
    ],
)
def test_add_refuses_a_multi_line_value_for_a_known_cause_too(
    tmp_path: Path, option: str, value: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(BASE, encoding="utf-8")
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args("slug-a", **{option: value}), file=f)
    assert rc != 0, out
    assert f.read_bytes() == before


def test_add_still_accepts_ordinary_values_and_check_passes(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(BASE, encoding="utf-8")
    rc, out = lessons(
        tmp_path,
        *add_args(rule="  Keep the rule on one line.  ", enforced_by="tests/x.py::test_y"),
        file=f,
    )
    assert rc == 0, out
    assert "L2 added" in out, out
    assert lessons(tmp_path, "check", file=f)[0] == 0


# ---- 3: an unclosed fence -----------------------------------------------------------------


def unclosed(fence: str, where: str) -> str:
    opened = f"{fence}\nsome example text\n"
    if where == "end":
        return "# Lessons\n\n" + entry(1, "slug-a") + "\n## Notes\n\n" + opened
    return "# Lessons\n\n## How to add\n\n" + opened + "\n" + entry(1, "slug-a")


UNCLOSED = [
    pytest.param(fence, where, id=f"{name}-{where}")
    for fence, name in ((BACKTICKS, "backticks"), (TILDES, "tildes"))
    for where in ("end", "swallows-entry")
]


@pytest.mark.parametrize(("fence", "where"), UNCLOSED)
def test_check_fails_and_names_an_unclosed_fence(tmp_path: Path, fence: str, where: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(unclosed(fence, where), encoding="utf-8")
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc != 0, out
    assert "unclosed" in out.lower() and "fence" in out.lower(), out


@pytest.mark.parametrize(("fence", "where"), UNCLOSED)
def test_add_refuses_a_ledger_with_an_unclosed_fence(
    tmp_path: Path, fence: str, where: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(unclosed(fence, where), encoding="utf-8")
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args("brand-new"), file=f)
    assert rc != 0, out
    assert out.strip(), "a refusal says why"
    assert f.read_bytes() == before


def test_add_refuses_an_unclosed_fence_for_a_known_cause_too(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(unclosed(BACKTICKS, "end"), encoding="utf-8")
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args("slug-a"), file=f)
    assert rc != 0, out
    assert f.read_bytes() == before


# ---- 4: lines that are not fences ---------------------------------------------------------

NOT_FENCES = [
    pytest.param(BACKTICKS + "code" + BACKTICKS + " is inline", id="inline-backticks"),
    pytest.param(BACKTICKS + "x" + BACKTICKS, id="inline-backticks-only"),
    pytest.param("    " + BACKTICKS, id="bt-indent-4"),
    pytest.param("      " + BACKTICKS, id="bt-indent-6"),
    pytest.param("\t" + BACKTICKS, id="bt-tab"),
    pytest.param("    " + TILDES, id="tilde-indent-4"),
]


def ledger_with_line(line: str, real: str) -> str:
    return f"# Lessons\n\n## How to add\n\nSome text.\n\n{line}\n\n{real}"


@pytest.mark.parametrize("line", NOT_FENCES)
def test_a_non_fence_line_does_not_hide_the_entries_after_it(tmp_path: Path, line: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(ledger_with_line(line, entry(1, "real-cause")), encoding="utf-8")
    for extra in ([], ["--orient"]):
        rc, out = lessons(tmp_path, "list", *extra, file=f)
        assert rc == 0, out
        assert first_words(out) == ["L1"], out
    assert lessons(tmp_path, "check", file=f)[0] == 0


@pytest.mark.parametrize("line", NOT_FENCES)
def test_check_sees_a_faulty_entry_after_a_non_fence_line(tmp_path: Path, line: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(ledger_with_line(line, entry(1, "real-cause", count="0")), encoding="utf-8")
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc != 0, out
    assert "L1" in out and "unclosed" not in out.lower(), out


@pytest.mark.parametrize("line", NOT_FENCES)
def test_add_after_a_non_fence_line_recurs_and_numbers_correctly(tmp_path: Path, line: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(ledger_with_line(line, entry(1, "real-cause")), encoding="utf-8")
    rc, out = lessons(tmp_path, *add_args("real-cause"), file=f)
    assert rc == 0, out
    assert "L1 recurred (count 2)" in out, out
    rc, out = lessons(tmp_path, *add_args("another-cause"), file=f)
    assert rc == 0 and "L2 added" in out, out
    assert lessons(tmp_path, "check", file=f)[0] == 0
