"""Issue #354: a commit's file list counts as read only if every page is a well-formed answer.

Rule (D116, review of #346): a commit's files are read only if every page is a JSON object whose
`files` is a list, and every entry has a non-empty string `filename` and a `previous_filename`
that is absent or a string. Anything else holds, naming the commit. Only an explicit
`"files": []` is a commit with no files (not a hold).

Observable behaviour only: the real `merge-gate` command against the fake gh of merge_gate_world.
The shared fake cannot print a page it did not build itself, so this file adds a small patch in
front of it: for the commits named in `raw`, `gh api ... commits/<oid>` prints exactly the given
text (pages concatenated, as `gh api --paginate` prints them); every other call is the shared
fake's, unchanged. Entry-level cases (item 2) use the fake's own dict entries.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from merge_gate_world import (
    CODE_FILE,
    HEAD,
    OLD,
    SITECUSTOMIZE,
    Gate,
    check,
    ci_run,
    holds,
)

REAL_FAKE = Path(__file__).resolve().parent / "fake_gh_merge_gate.py"

# Loaded after the world's own sitecustomize: a `gh api ... commits/<oid>` call whose commit has a
# file in the raw folder prints that file's text; any other call falls through to the shared fake.
RAW_PATCH = '''
import os as _os

_RAW = {raw!r}
_inner = subprocess.Popen.__init__


def _raw_patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in ("gh", "gh.exe"):
        if len(args) > 1 and args[1] == "api":
            for name in _os.listdir(_RAW):
                if any("/commits/" + name[:-4] in str(x) for x in args):
                    code = "import sys; sys.stdout.write(open(sys.argv[1]).read())"
                    args = [sys.executable, "-c", code, _os.path.join(_RAW, name)]
                    break
    _inner(self, args, *a, **k)


subprocess.Popen.__init__ = _raw_patched
'''


class RawGate(Gate):
    """A Gate whose chosen commits are answered with raw text."""

    def __init__(self, base: Path, **over: Any) -> None:
        super().__init__(base, **over)
        self.raw: dict[str, str] = {}
        self.raw_dir = base / "raw"
        self.raw_dir.mkdir()
        (base / "site" / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(REAL_FAKE)) + RAW_PATCH.format(raw=str(self.raw_dir)),
            encoding="utf-8",
        )

    def write(self) -> None:
        super().write()
        for oid, text in self.raw.items():
            (self.raw_dir / (oid + ".txt")).write_text(text, encoding="utf-8")


@pytest.fixture
def gate(tmp_path):
    gh = RawGate(
        tmp_path,
        statusCheckRollup=[check("unit"), check("exam-integrity"), check("changes")],
    )
    gh.ci_runs = [ci_run(HEAD)]
    return gh


def page(*files: Any) -> str:
    return json.dumps({"files": list(files)})


GOOD_PAGE = page({"filename": CODE_FILE, "status": "modified"})

# What a page that is not an answer with a list of files can look like.
BAD_PAGES = {
    "empty_object": "{}",
    "files_object": '{"files": {}}',
    "files_string": '{"files": ""}',
    "files_zero": '{"files": 0}',
    "files_null": '{"files": null}',
    "error_message": '{"message": "Server Error"}',
}


# Answers that are valid JSON but not an object, and answers with no page at all.
NON_OBJECT_PAGES = {
    "array": "[]",
    "array_of_pages": '[{"files": []}]',
    "null": "null",
    "string": '"text"',
    "number": "5",
    "boolean": "true",
}
EMPTY_ANSWERS = {"nothing": "", "blank": "  \n"}


def own_holds(lines: list[str], oid: str) -> list[str]:
    return [ln for ln in holds(lines) if oid[:7] in ln]


def assert_holds_naming(result: tuple[int, list[str]], oid: str) -> None:
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    assert own_holds(lines, oid), f"no HOLD line names commit {oid[:7]}: {lines}"


# ---- item 1: every page must be an object with a list of files -------------------------------


@pytest.mark.parametrize("kind", sorted(BAD_PAGES))
def test_a_single_page_without_a_files_list_holds_naming_the_commit(gate: Any, kind: str) -> None:
    # Kills: `page.get("files") or []` (a missing or falsy files reads as no files).
    gate.raw[HEAD] = BAD_PAGES[kind]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("kind", sorted(BAD_PAGES))
def test_a_second_page_without_a_files_list_holds_naming_the_commit(gate: Any, kind: str) -> None:
    # A real page 1, then a bad page 2. Kills: checking only the first page.
    gate.raw[HEAD] = GOOD_PAGE + BAD_PAGES[kind]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("kind", sorted(NON_OBJECT_PAGES))
def test_a_single_page_that_is_not_an_object_holds_naming_the_commit(gate: Any, kind: str) -> None:
    gate.raw[HEAD] = NON_OBJECT_PAGES[kind]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("kind", sorted(NON_OBJECT_PAGES))
def test_a_second_page_that_is_not_an_object_holds_naming_the_commit(gate: Any, kind: str) -> None:
    # A real page 1, then a page 2 that is no object. Kills: reading page 1 and ignoring the rest.
    gate.raw[HEAD] = GOOD_PAGE + NON_OBJECT_PAGES[kind]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("kind", sorted(EMPTY_ANSWERS))
def test_an_empty_answer_holds_naming_the_commit(gate: Any, kind: str) -> None:
    # Kills: reading no page at all as a commit with no files.
    gate.raw[HEAD] = EMPTY_ANSWERS[kind]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("kind", sorted(EMPTY_ANSWERS))
def test_an_empty_answer_of_an_early_commit_holds_naming_that_commit(
    gate: Any, kind: str
) -> None:
    gate.raw[OLD] = EMPTY_ANSWERS[kind]
    assert_holds_naming(gate.run(), OLD)


@pytest.mark.parametrize("kind", ["empty_object", "files_null"])
def test_a_first_page_without_a_files_list_holds_even_when_page_2_is_real(
    gate: Any, kind: str
) -> None:
    # Kills: accepting the answer because a later page has files.
    gate.raw[HEAD] = BAD_PAGES[kind] + GOOD_PAGE
    assert_holds_naming(gate.run(), HEAD)


def test_a_bad_page_of_an_early_commit_holds_naming_that_commit(gate: Any) -> None:
    # Kills: failing closed only for the head commit.
    gate.raw[OLD] = BAD_PAGES["files_object"]
    assert_holds_naming(gate.run(), OLD)


def test_real_pages_of_the_same_commit_merge(gate: Any) -> None:
    # Control for the cases above: the same PR with real pages merges (the fake is no trap).
    gate.raw[HEAD] = GOOD_PAGE + page({"filename": "docs/x.md"})
    code, lines = gate.run()
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)


def test_an_explicit_empty_files_list_is_a_commit_with_no_files_not_a_read_error(
    gate: Any,
) -> None:
    # Only `"files": []` is a commit with no files. Whatever the gate says about an empty commit,
    # it must not call it unreadable.
    gate.raw[HEAD] = page()
    code, lines = gate.run()
    assert not [ln for ln in holds(lines) if "cannot be read" in ln], (code, lines)


def test_an_explicit_empty_files_list_on_a_later_page_is_not_a_read_error(gate: Any) -> None:
    # Page 2 with `"files": []` is still an answer with a list.
    gate.raw[HEAD] = GOOD_PAGE + page()
    code, lines = gate.run()
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)


# ---- item 2: every entry has a name --------------------------------------------------------


def with_entries(gate: Any, *entries: Any) -> Any:
    gate.files[HEAD] = list(entries)
    return gate


@pytest.mark.parametrize("bad", [0, False])
def test_a_previous_filename_that_is_not_a_string_holds_naming_the_commit(
    gate: Any, bad: Any
) -> None:
    # Kills: `isinstance(f.get("previous_filename") or "", str)` (a falsy value passes).
    with_entries(gate, {"filename": CODE_FILE, "previous_filename": bad})
    assert_holds_naming(gate.run(), HEAD)


def test_an_empty_filename_alone_holds_naming_the_commit(gate: Any) -> None:
    # An empty name must not read as a commit with no files.
    with_entries(gate, {"filename": ""})
    assert_holds_naming(gate.run(), HEAD)


def test_an_empty_filename_next_to_a_real_file_holds_naming_the_commit(gate: Any) -> None:
    # Kills: checking only the first entry, or dropping empty names.
    with_entries(gate, {"filename": CODE_FILE}, {"filename": ""})
    assert_holds_naming(gate.run(), HEAD)


def test_an_empty_filename_on_page_2_holds_naming_the_commit(gate: Any) -> None:
    # Kills: validating entries of the first page only.
    gate.raw[HEAD] = GOOD_PAGE + page({"filename": ""})
    assert_holds_naming(gate.run(), HEAD)


def test_a_non_string_previous_filename_on_page_2_holds_naming_the_commit(gate: Any) -> None:
    gate.raw[HEAD] = GOOD_PAGE + page({"filename": "src/b.py", "previous_filename": 0})
    assert_holds_naming(gate.run(), HEAD)


def test_an_empty_filename_of_an_early_commit_holds_naming_that_commit(gate: Any) -> None:
    gate.files[OLD] = [{"filename": ""}]
    assert_holds_naming(gate.run(), OLD)


@pytest.mark.parametrize(
    "entry",
    [
        {"filename": "src/factory_tools/renamed.py", "status": "renamed"},
        {
            "filename": "src/factory_tools/renamed.py",
            "status": "renamed",
            "previous_filename": "src/factory_tools/old.py",
        },
    ],
    ids=["previous_filename_absent", "previous_filename_a_string"],
)
def test_a_previous_filename_that_is_absent_or_a_string_is_fine(gate: Any, entry: Any) -> None:
    # Controls: well-formed entries still merge.
    with_entries(gate, entry)
    code, lines = gate.run()
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)
