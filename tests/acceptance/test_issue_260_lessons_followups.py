"""Issue #260: lessons ledger follow-ups (review of #258), driven through the CLI.

Contracts pinned here:
1. A value that cannot be encoded as UTF-8 (a lone surrogate such as U+DCFF, what a non-UTF-8
   command-line byte becomes on Linux and macOS) makes `lessons add` exit non-zero and leave an
   existing ledger byte for byte unchanged. It must not truncate the file.
2. A recurrence of a known cause accepts a blank `--rule` and/or `--enforced-by` (the recurrence
   path ignores both) and the stored rule and enforced by text stay as they were. A NEW cause
   still refuses blanks.
3. A recurrence compares links trimmed: `--link " #1"` with `#1` already linked leaves `links:`
   unchanged, and a new link with surrounding blanks is stored trimmed.

How the surrogate reaches the tool: Windows cannot put a lone surrogate into a process command
line, so the tests start a child interpreter whose `-c` program builds the argument with chr()
and calls the tool's entry point `factory_tools.cli.main(argv)` in that child. The ledger is a
real file, the exit code is the child's.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env, run_module

SURROGATE = "\udcff"

# The child builds the surrogate itself: argv entries that are the literal marker "<SURROGATE>"
# are replaced by chr(0xDCFF), and "<SURROGATE>" inside a longer value is replaced in place.
CHILD = (
    "import sys\n"
    "from factory_tools.cli import main\n"
    "argv = [a.replace('<SURROGATE>', chr(0xDCFF)) for a in sys.argv[1:]]\n"
    "sys.exit(main(argv))\n"
)


def lessons(tmp_path: Path, *args: str, file: Path) -> tuple[int, str]:
    r = run_module("factory_tools", "lessons", *args, "--file", str(file), cwd=tmp_path)
    return r.returncode, r.stdout + r.stderr


def lessons_in_child(tmp_path: Path, *args: str, file: Path) -> tuple[int, str]:
    """Like `lessons`, but any '<SURROGATE>' in an argument becomes a lone U+DCFF in the tool."""
    r = subprocess.run(
        [sys.executable, "-c", CHILD, "lessons", *args, "--file", str(file)],
        cwd=tmp_path,
        env=env(),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
    )
    return r.returncode, r.stdout + r.stderr


def entry(n: int, cause: str, links: str = "#1", rule: str = "Keep the rule") -> str:
    return (
        f"## L{n} · Lesson number {n}\ndate: 2026-11-20\ncause: {cause}\n"
        f"root cause: x\nwhat happened: y\nlinks: {links}\nrule: {rule}\n"
        "enforced by: a pre-commit hook\nstatus: enforced\ncount: 1\n"
    )


def make_ledger(tmp_path: Path, links: str = "#1") -> Path:
    """A valid ledger, written byte-exact (no newline translation) and confirmed by `check`."""
    f = tmp_path / "LESSONS.md"
    f.write_bytes(("# Lessons\n\n" + entry(1, "slug-a", links=links)).encode("utf-8"))
    rc, out = lessons(tmp_path, "check", file=f)
    assert rc == 0, f"fixture is not a valid ledger: {out}"
    return f


def add_args(cause: str = "slug-a", **over: str | list[str]) -> list[str]:
    v: dict[str, str | list[str]] = {
        "title": "A new lesson",
        "what": "It happened again",
        "root-cause": "Same thing",
        "rule": "Do the right thing",
        "enforced-by": "prose only",
        "date": "2026-12-01",
        "link": ["#99"],
    }
    v.update(over)
    args = ["add", "--cause", cause]
    for k, val in v.items():
        for one in val if isinstance(val, list) else [val]:
            args += [f"--{k}", one]
    return args


def field_line(f: Path, key: str) -> str:
    text = f.read_text(encoding="utf-8")
    m = re.search(rf"^{re.escape(key)}:[ \t]*(.*)$", text, re.MULTILINE)
    assert m, f"no {key!r} line in:\n{text}"
    return m.group(0)


# ---- 1: an unencodable value must not empty the ledger ----------------------------------------


@pytest.mark.parametrize(
    "over",
    [
        {"what": f"bad {'<SURROGATE>'} byte"},
        {"title": "<SURROGATE>"},
        {"rule": "Do <SURROGATE> this"},
        {"root-cause": "<SURROGATE>"},
        {"enforced-by": "<SURROGATE>"},
        {"link": ["https://example.com/<SURROGATE>"]},
    ],
    ids=["what", "title", "rule", "root-cause", "enforced-by", "link"],
)
def test_add_new_cause_with_an_unencodable_value_fails_and_keeps_the_ledger_bytes(
    tmp_path: Path, over: dict[str, str | list[str]]
) -> None:
    # Catches: write_text truncating before encoding (the file ends at 0 bytes), swallowing the
    # error and exiting 0, and "repairing" the value with a replacement character.
    f = make_ledger(tmp_path)
    before = f.read_bytes()
    assert before
    rc, out = lessons_in_child(tmp_path, *add_args("brand-new", **over), file=f)
    assert rc != 0, f"an unencodable value must fail, got exit 0: {out}"
    after = f.read_bytes()
    assert after == before, f"ledger changed: {len(before)} bytes before, {len(after)} after"
    assert lessons(tmp_path, "check", file=f)[0] == 0
    rc, listing = lessons(tmp_path, "list", file=f)
    assert rc == 0 and listing.startswith("L1 "), listing


def test_add_recurrence_with_an_unencodable_link_fails_and_keeps_the_ledger_bytes(
    tmp_path: Path,
) -> None:
    # Catches: the same truncation on the recurrence path (count and links are rewritten there).
    f = make_ledger(tmp_path)
    before = f.read_bytes()
    rc, out = lessons_in_child(
        tmp_path, *add_args("slug-a", link=["https://example.com/<SURROGATE>"]), file=f
    )
    assert rc != 0, out
    assert f.read_bytes() == before
    assert field_line(f, "count") == "count: 1", "a failed recurrence must not count"


def test_unencodable_value_does_not_create_a_ledger(tmp_path: Path) -> None:
    # Catches: creating an empty or partial file for a ledger that did not exist.
    f = tmp_path / "sub" / "LESSONS.md"
    rc, out = lessons_in_child(tmp_path, *add_args("brand-new", what="x <SURROGATE> y"), file=f)
    assert rc != 0, out
    assert not f.exists() or f.stat().st_size > 0, "a failed add left an empty ledger"


def test_the_child_really_delivers_a_surrogate_to_the_tool(tmp_path: Path) -> None:
    # Guards the guard: if the surrogate never reached the tool the tests above would pass
    # for the wrong reason. Run the child against the tool's own argv view.
    probe = (
        "import sys\n"
        "from factory_tools.cli import build_parser\n"
        "a = [x.replace('<SURROGATE>', chr(0xDCFF)) for x in sys.argv[1:]]\n"
        "ns = build_parser().parse_args(a)\n"
        "sys.exit(0 if ns.what == chr(0xDCFF) else 9)\n"
    )
    r = subprocess.run(
        [sys.executable, "-c", probe, "lessons", *add_args("c", what="<SURROGATE>")],
        cwd=tmp_path,
        env=env(),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_add_still_accepts_non_ascii_text_that_is_valid_utf8(tmp_path: Path) -> None:
    # Catches: an over-broad fix that refuses every non-ASCII value, not only unencodable ones.
    f = make_ledger(tmp_path)
    rc, out = lessons_in_child(tmp_path, *add_args("brand-new", what="שלום café"), file=f)
    assert rc == 0, out
    assert "L2 added" in out, out
    assert "שלום café" in f.read_text(encoding="utf-8")
    assert lessons(tmp_path, "check", file=f)[0] == 0


# ---- 2: a recurrence accepts blank rule / enforced-by and keeps the stored text ---------------

BLANKS = [
    {"rule": ""},
    {"rule": "   "},
    {"enforced-by": ""},
    {"enforced-by": "  "},
    {"rule": " ", "enforced-by": " "},
]
BLANK_IDS = ["rule-empty", "rule-spaces", "enforced-empty", "enforced-spaces", "both"]


@pytest.mark.parametrize("over", BLANKS, ids=BLANK_IDS)
def test_recurrence_accepts_blank_rule_and_enforced_by(
    tmp_path: Path, over: dict[str, str | list[str]]
) -> None:
    # Catches: the blank-value refusal still running before the recurrence lookup (exit 2).
    f = make_ledger(tmp_path)
    rc, out = lessons(tmp_path, *add_args("slug-a", **over), file=f)
    assert rc == 0, out
    assert "L1 recurred (count 2)" in out, out
    assert field_line(f, "count") == "count: 2"
    assert lessons(tmp_path, "check", file=f)[0] == 0


@pytest.mark.parametrize("over", BLANKS, ids=BLANK_IDS)
def test_recurrence_with_blanks_keeps_the_stored_rule_and_enforced_by(
    tmp_path: Path, over: dict[str, str | list[str]]
) -> None:
    # Catches: accepting the blank and then writing it over the stored text (`rule:` empty,
    # which `check` reports as "empty rule").
    f = make_ledger(tmp_path)
    assert lessons(tmp_path, *add_args("slug-a", **over), file=f)[0] == 0
    assert field_line(f, "rule") == "rule: Keep the rule"
    assert field_line(f, "enforced by") == "enforced by: a pre-commit hook"
    assert field_line(f, "status") == "status: enforced"
    rc, out = lessons(tmp_path, "list", file=f)
    assert "Keep the rule" in out and "a pre-commit hook" in out, out


def test_recurrence_with_a_different_rule_does_not_replace_the_stored_one(
    tmp_path: Path,
) -> None:
    # Catches: an implementation that "fixes" the blank case by starting to take the rule and
    # enforced by values from a recurrence (the path ignores both).
    f = make_ledger(tmp_path)
    rc, out = lessons(
        tmp_path, *add_args("slug-a", rule="Another rule", **{"enforced-by": "prose only"}), file=f
    )
    assert rc == 0, out
    assert field_line(f, "rule") == "rule: Keep the rule"
    assert field_line(f, "enforced by") == "enforced by: a pre-commit hook"


@pytest.mark.parametrize(
    "over",
    [{"rule": ""}, {"rule": "  "}, {"enforced-by": ""}, {"enforced-by": "   "}],
    ids=["rule-empty", "rule-spaces", "enforced-empty", "enforced-spaces"],
)
def test_a_new_cause_still_refuses_a_blank_rule_or_enforced_by(
    tmp_path: Path, over: dict[str, str | list[str]]
) -> None:
    # Catches: dropping the blank check altogether, which would write an entry that `check`
    # then rejects.
    f = make_ledger(tmp_path)
    before = f.read_bytes()
    rc, out = lessons(tmp_path, *add_args("brand-new", **over), file=f)
    assert rc != 0, out
    assert "must not be blank" in out, out
    assert f.read_bytes() == before


# ---- 3: a recurrence trims links before comparing them ---------------------------------------


@pytest.mark.parametrize(
    "new", [" #1", "#1 ", "  #1  ", "\t#1"], ids=["lead", "trail", "both", "tab"]
)
def test_recurrence_with_an_already_linked_link_plus_blanks_adds_no_duplicate(
    tmp_path: Path, new: str
) -> None:
    # Catches: comparing the untrimmed new link with the trimmed stored ones (`links: #1, #1`).
    f = make_ledger(tmp_path)
    rc, out = lessons(tmp_path, *add_args("slug-a", link=[new]), file=f)
    assert rc == 0, out
    assert "L1 recurred (count 2)" in out, out
    assert field_line(f, "links") == "links: #1"
    assert lessons(tmp_path, "check", file=f)[0] == 0


def test_recurrence_with_a_new_link_with_blanks_stores_it_trimmed(tmp_path: Path) -> None:
    # Catches: storing the new link as given (`links: #1,  #2 ` or a doubled space).
    f = make_ledger(tmp_path)
    rc, out = lessons(tmp_path, *add_args("slug-a", link=["  #2  "]), file=f)
    assert rc == 0, out
    assert field_line(f, "links") == "links: #1, #2"


def test_recurrence_links_old_dedupe_and_new_in_order(tmp_path: Path) -> None:
    # Catches: dedupe done only against the stored links (the same new link twice, once padded,
    # is stored twice), and a reordering of the stored links.
    f = make_ledger(tmp_path, links="#1, D5")
    rc, out = lessons(
        tmp_path, *add_args("slug-a", link=[" D5", " #2", "#2 ", "Shashkist/factory#7 "]), file=f
    )
    assert rc == 0, out
    assert field_line(f, "links") == "links: #1, D5, #2, Shashkist/factory#7"
    assert lessons(tmp_path, "check", file=f)[0] == 0


def test_the_exam_runs_from_the_repository_checkout() -> None:
    # The child imports the tool from src/ through helpers.env(); make sure it is there.
    assert (ROOT / "src" / "factory_tools" / "lessons.py").is_file()
