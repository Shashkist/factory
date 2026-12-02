"""Issue #199: lessons ledger follow-ups (part of #167), driven through the CLI like the #167 exam.

Contracts pinned here:
1. Comma in a link. `lessons add` REFUSES a `--link` that contains a comma: non-zero exit, a
   message on stdout or stderr, and the ledger file byte for byte unchanged (or not created). So
   `add` never writes a ledger that `check` rejects. (A comma can never be part of a valid link,
   because `check` splits the links field on commas.)
2. First entry in a template. A ledger with no entries and only free blocks puts the first entry
   before the first free block that follows the block of the first `## ` heading: for
   `# Lessons`, `## How to add`, `## Summary` the order is preamble, how to add, L1, summary.
   A second add puts L2 directly after L1, still before the summary: entries stay contiguous, the
   closing block stays last, and `check` passes.
3. Fences. A `## L<n>` line inside a fenced code block (three backticks or three tildes) is text,
   not an entry: it is ignored by `check`, `list` and the numbering and cause lookup of `add`,
   and it is kept untouched.
"""

import re
from pathlib import Path

import pytest
from helpers import run_module

GOOD = "#12"
BACKTICKS = "`" * 3
TILDES = "~" * 3
FENCES = [BACKTICKS, TILDES]


def lessons(tmp_path: Path, *args: str, file: Path) -> tuple[int, str]:
    r = run_module("factory_tools", "lessons", *args, "--file", str(file), cwd=tmp_path)
    return r.returncode, r.stdout + r.stderr


def add_args(cause: str, *links: str) -> list[str]:
    args = [
        "add",
        "--cause",
        cause,
        "--title",
        "A new lesson",
        "--what",
        "It happened again",
        "--root-cause",
        "Same thing",
        "--rule",
        "Do the right thing",
        "--enforced-by",
        "prose only",
        "--date",
        "2026-12-01",
    ]
    for ln in links or ("#99",):
        args += ["--link", ln]
    return args


def entry(n: int, cause: str, links: str = GOOD, count: str = "1") -> str:
    return (
        f"## L{n} · Lesson number {n}\ndate: 2026-11-20\ncause: {cause}\n"
        f"root cause: x\nwhat happened: y\nlinks: {links}\nrule: Rule {n}\n"
        f"enforced by: prose only\nstatus: open\ncount: {count}\n"
    )


def order(path: Path) -> list[str]:
    """Top-level `## ` headings in file order, outside code fences."""
    out: list[str] = []
    fence: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*(`{3}|~{3})", line)
        if m:
            fence = None if fence == m.group(1) else (fence or m.group(1))
        elif fence is None and line.startswith("## "):
            out.append(line.split(" · ")[0])
    return out


def first_words(out: str) -> list[str]:
    return [ln.split()[0] for ln in out.splitlines() if ln.strip()]


# ---- 1: a comma in a link ----------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    ["https://example.com/a,nolink", "#12,#13", "D5, D6", "Shashkist/factory#7,x"],
)
def test_add_refuses_a_link_with_a_comma_and_leaves_the_ledger_unchanged(
    tmp_path: Path, bad: str
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text("# Lessons\n\n" + entry(1, "slug-a"), encoding="utf-8")
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args("brand-new", "#99", bad), file=f)
    assert rc != 0, out
    assert out.strip(), "a refusal says why"
    assert f.read_bytes() == before
    assert lessons(tmp_path, "check", file=f)[0] == 0


def test_add_refuses_a_comma_link_for_a_known_cause_too(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text("# Lessons\n\n" + entry(1, "slug-a"), encoding="utf-8")
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args("slug-a", "https://example.com/a,nolink"), file=f)
    assert rc != 0, out
    assert f.read_bytes() == before
    assert lessons(tmp_path, "check", file=f)[0] == 0


def test_add_with_a_comma_link_does_not_create_a_ledger(tmp_path: Path) -> None:
    f = tmp_path / "new" / "LESSONS.md"
    rc, out = lessons(tmp_path, *add_args("slug-a", "https://example.com/a,nolink"), file=f)
    assert rc != 0, out
    assert not f.exists()


def test_add_still_accepts_every_plain_link_form(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    rc, out = lessons(
        tmp_path,
        *add_args("slug-a", "#12", "Shashkist/factory#7", "D73", "https://example.com/run/1"),
        file=f,
    )
    assert rc == 0, out
    assert lessons(tmp_path, "check", file=f)[0] == 0


# ---- 2: the first entry in a ledger made of free blocks ----------------------------------

TEMPLATE = (
    "# Lessons\n\nIntro text.\n\n## How to add\n\nRun `factory-tools lessons add`.\n\n"
    "## Summary\n\nClosing words.\n"
)


def test_first_entry_goes_before_the_free_block_after_the_first_heading(
    tmp_path: Path,
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(TEMPLATE, encoding="utf-8")
    rc, out = lessons(tmp_path, *add_args("slug-a"), file=f)
    assert rc == 0, out
    assert order(f) == ["## How to add", "## L1", "## Summary"]
    assert lessons(tmp_path, "check", file=f)[0] == 0
    text = f.read_text(encoding="utf-8")
    for kept in ("Intro text.", "Run `factory-tools lessons add`.", "Closing words."):
        assert kept in text


def test_second_add_keeps_entries_contiguous_and_the_closing_block_last(
    tmp_path: Path,
) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(TEMPLATE, encoding="utf-8")
    assert lessons(tmp_path, *add_args("slug-a"), file=f)[0] == 0
    assert lessons(tmp_path, *add_args("slug-b"), file=f)[0] == 0
    assert order(f) == ["## How to add", "## L1", "## L2", "## Summary"]
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc == 0, out
    rc, out = lessons(tmp_path, "list", file=f)
    assert first_words(out) == ["L1", "L2"]


def test_the_entry_does_not_swallow_the_closing_block(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(TEMPLATE, encoding="utf-8")
    assert lessons(tmp_path, *add_args("slug-a"), file=f)[0] == 0
    text = f.read_text(encoding="utf-8")
    assert re.search(r"^## Summary$", text, re.MULTILINE)
    assert text.index("count: 1") < text.index("## Summary")


def test_first_entry_in_a_preamble_only_ledger_makes_a_valid_ledger(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text("# Lessons\n", encoding="utf-8")
    assert lessons(tmp_path, *add_args("slug-a"), file=f)[0] == 0
    assert order(f) == ["## L1"]
    assert lessons(tmp_path, "check", file=f)[0] == 0


# ---- 3: headings inside code fences ------------------------------------------------------


def fenced_ledger(fence: str) -> str:
    example = entry(7, "example-cause", links="see above", count="0")
    return (
        "# Lessons\n\n## How to add\n\nCopy this shape:\n\n"
        f"{fence}\n{example}{fence}\n\n" + entry(1, "real-cause")
    )


@pytest.mark.parametrize("fence", FENCES)
def test_check_ignores_an_invalid_example_entry_inside_a_fence(tmp_path: Path, fence: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(fenced_ledger(fence), encoding="utf-8")
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc == 0, out


@pytest.mark.parametrize("fence", FENCES)
def test_check_does_not_see_a_fenced_duplicate_number_or_cause(tmp_path: Path, fence: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(
        f"# Lessons\n\n## How to add\n\n{fence}\n{entry(1, 'real-cause')}{fence}\n\n"
        + entry(1, "real-cause"),
        encoding="utf-8",
    )
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc == 0, out


@pytest.mark.parametrize("fence", FENCES)
def test_list_shows_only_the_real_entries(tmp_path: Path, fence: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(fenced_ledger(fence), encoding="utf-8")
    for extra in ([], ["--orient"]):
        rc, out = lessons(tmp_path, "list", *extra, file=f)
        assert rc == 0, out
        assert first_words(out) == ["L1"], out


@pytest.mark.parametrize("fence", FENCES)
def test_add_numbers_after_the_real_entries_not_the_fenced_one(tmp_path: Path, fence: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(fenced_ledger(fence), encoding="utf-8")
    rc, out = lessons(tmp_path, *add_args("brand-new"), file=f)
    assert rc == 0, out
    assert "L2 added" in out, out
    assert order(f) == ["## How to add", "## L1", "## L2"]
    assert lessons(tmp_path, "check", file=f)[0] == 0
    assert "## L7 · Lesson number 7" in f.read_text(encoding="utf-8")


@pytest.mark.parametrize("fence", FENCES)
def test_add_with_the_cause_of_a_fenced_example_is_a_new_entry(tmp_path: Path, fence: str) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(fenced_ledger(fence), encoding="utf-8")
    rc, out = lessons(tmp_path, *add_args("example-cause"), file=f)
    assert rc == 0, out
    assert "recurred" not in out, out
    assert "L2 added" in out, out
    text = f.read_text(encoding="utf-8")
    assert "count: 0" in text, "the fenced example was rewritten"
    assert lessons(tmp_path, "check", file=f)[0] == 0


def test_a_fenced_heading_in_a_ledger_without_entries_is_not_an_entry(tmp_path: Path) -> None:
    f = tmp_path / "LESSONS.md"
    f.write_text(
        f"# Lessons\n\n## How to add\n\n{BACKTICKS}\n" + entry(5, "example") + f"{BACKTICKS}\n",
        encoding="utf-8",
    )
    assert lessons(tmp_path, "check", file=f)[0] == 0
    rc, out = lessons(tmp_path, "list", file=f)
    assert rc == 0 and not out.strip(), out
    rc, out = lessons(tmp_path, *add_args("slug-a"), file=f)
    assert rc == 0 and "L1 added" in out, out
