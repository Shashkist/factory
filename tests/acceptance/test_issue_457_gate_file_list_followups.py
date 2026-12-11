"""Issue #457: a malformed file entry or parents list holds; it is never read as a plain answer.

Follow-ups of #354 (D116, amendment 2). The merge gate reads each commit's files with
`gh api --paginate`. For one commit:

* a bad `previous_filename` (not a string, or an empty string) and a `filename` that is empty or
  only white space are a malformed file entry: the commit holds, and the cause says "a file entry
  is malformed" (not "has no file name", which is wrong for a bad previous name);
* `parents`, when the answer carries the key, must be a list of objects. A null, a number, an
  empty string, `false` or an empty object is malformed: the commit holds, naming it. (An empty
  list is a list: a commit without parents, which D98 treats as not decisions-only, #294.)

Observable behaviour only: the real `merge-gate` command against the fake gh of merge_gate_world.
The shared fake cannot print a `parents` it did not build itself, so (as the #354 exam does) a
small patch in front of it prints the given raw text for the chosen commits; entry-level cases use
the fake's own dict entries.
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


def own_holds(lines: list[str], oid: str) -> list[str]:
    return [ln for ln in holds(lines) if f"commit {oid[:7]} files cannot be read" in ln]


def assert_holds_naming(result: tuple[int, list[str]], oid: str) -> list[str]:
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    mine = own_holds(lines, oid)
    assert mine, f"no HOLD line says commit {oid[:7]} files cannot be read: {lines}"
    return mine


def assert_merges(result: tuple[int, list[str]]) -> None:
    code, lines = result
    assert code == 0 and lines[-1:] == ["MERGE"], result


def raw_answer(files: Any, **extra: Any) -> str:
    return json.dumps({"files": files, **extra})


RENAME = {
    "filename": "src/factory_tools/renamed.py",
    "status": "renamed",
    "previous_filename": "src/factory_tools/old.py",
}


# ---- item 3: the cause of a malformed entry says so ----------------------------------------


@pytest.mark.parametrize("bad", [0, False, 5, ["a"], {"a": 1}, None])
def test_a_bad_previous_filename_holds_with_the_cause_a_file_entry_is_malformed(
    gate: Any, bad: Any
) -> None:
    gate.files[HEAD] = [{"filename": CODE_FILE, "previous_filename": bad}]
    reasons = assert_holds_naming(gate.run(), HEAD)
    assert all("a file entry is malformed" in ln for ln in reasons), reasons
    assert not any("no file name" in ln for ln in reasons), reasons


@pytest.mark.parametrize("bad", ["", 0, None, 5, ["a"]], ids=repr)
def test_a_bad_filename_holds_with_the_cause_a_file_entry_is_malformed(
    gate: Any, bad: Any
) -> None:
    gate.files[HEAD] = [{"filename": bad}]
    reasons = assert_holds_naming(gate.run(), HEAD)
    assert all("a file entry is malformed" in ln for ln in reasons), reasons


def test_an_entry_that_is_not_an_object_holds_with_the_cause_malformed(gate: Any) -> None:
    gate.raw[HEAD] = raw_answer([CODE_FILE])
    reasons = assert_holds_naming(gate.run(), HEAD)
    assert all("a file entry is malformed" in ln for ln in reasons), reasons


def test_a_malformed_entry_of_an_early_commit_names_that_commit_and_the_cause(gate: Any) -> None:
    gate.files[OLD] = [{"filename": CODE_FILE, "previous_filename": 0}]
    reasons = assert_holds_naming(gate.run(), OLD)
    assert all("a file entry is malformed" in ln for ln in reasons), reasons


def test_a_normal_rename_entry_still_merges(gate: Any) -> None:
    # Control for items 3 and 5: a rename with a real previous name is no malformed entry.
    gate.files[HEAD] = [RENAME]
    assert_merges(gate.run())


def test_an_entry_without_a_previous_filename_still_merges(gate: Any) -> None:
    gate.files[HEAD] = [{"filename": CODE_FILE, "status": "modified"}]
    assert_merges(gate.run())


# ---- item 5: an empty previous name and a blank file name are refused ----------------------


def test_an_empty_previous_filename_holds_naming_the_commit(gate: Any) -> None:
    gate.files[HEAD] = [{"filename": CODE_FILE, "previous_filename": ""}]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("blank", [" ", "   ", "\t", "\n", " \t\n"], ids=repr)
def test_a_whitespace_only_filename_holds_naming_the_commit(gate: Any, blank: str) -> None:
    gate.files[HEAD] = [{"filename": blank}]
    assert_holds_naming(gate.run(), HEAD)


def test_a_whitespace_only_filename_next_to_a_real_file_holds(gate: Any) -> None:
    gate.files[HEAD] = [CODE_FILE, {"filename": "  "}]
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("blank", ["", "  "], ids=repr)
def test_a_blank_name_on_page_2_holds_naming_the_commit(gate: Any, blank: str) -> None:
    good = {"filename": CODE_FILE}
    gate.raw[HEAD] = raw_answer([good]) + raw_answer([{"filename": blank}])
    assert_holds_naming(gate.run(), HEAD)


def test_an_empty_previous_filename_on_page_2_holds_naming_the_commit(gate: Any) -> None:
    good = {"filename": CODE_FILE}
    second = {"filename": "b.py", "previous_filename": ""}
    gate.raw[HEAD] = raw_answer([good]) + raw_answer([second])
    assert_holds_naming(gate.run(), HEAD)


def test_a_blank_name_of_an_early_commit_holds_naming_that_commit(gate: Any) -> None:
    gate.files[OLD] = [{"filename": " "}]
    assert_holds_naming(gate.run(), OLD)


def test_a_filename_with_inner_spaces_is_still_a_name(gate: Any) -> None:
    # Control: only a name that is all white space is refused; a path with a space is a path.
    gate.files[HEAD] = [{"filename": "docs/my notes.md"}]
    assert_merges(gate.run())


# ---- item 4: parents that are not a list of objects hold -----------------------------------

GOOD = {"filename": CODE_FILE}
PARENT = [{"sha": "a" * 40}]


@pytest.mark.parametrize(
    "bad",
    [None, 0, False, "", {}, "a" * 40, 5, [1], ["a" * 40], [None]],
    ids=repr,
)
def test_parents_that_are_not_a_list_of_objects_hold_naming_the_commit(
    gate: Any, bad: Any
) -> None:
    # Kills: `page["parents"] or []` (null, 0, false, "" and {} read as no parents).
    gate.raw[HEAD] = raw_answer([GOOD], parents=bad)
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("bad", [None, 0, False, "", {}], ids=repr)
def test_falsy_parents_on_the_first_page_hold_even_when_page_2_has_parents(
    gate: Any, bad: Any
) -> None:
    gate.raw[HEAD] = raw_answer([GOOD], parents=bad) + raw_answer([GOOD], parents=PARENT)
    assert_holds_naming(gate.run(), HEAD)


@pytest.mark.parametrize("bad", [None, 0, False, "", {}], ids=repr)
def test_falsy_parents_of_an_early_commit_hold_naming_that_commit(gate: Any, bad: Any) -> None:
    gate.raw[OLD] = raw_answer([GOOD], parents=bad)
    assert_holds_naming(gate.run(), OLD)


def test_parents_that_are_a_list_of_objects_merge(gate: Any) -> None:
    # Control: normal parents are no read error.
    gate.raw[HEAD] = raw_answer([GOOD], parents=PARENT)
    assert_merges(gate.run())


def test_two_parents_that_are_objects_are_no_read_error(gate: Any) -> None:
    # A merge commit is not unreadable; whatever else the gate says, it never calls it that.
    gate.raw[HEAD] = raw_answer([GOOD], parents=PARENT + [{"sha": "b" * 40}])
    _, lines = gate.run()
    assert not own_holds(lines, HEAD), lines


def test_an_empty_parents_list_is_no_read_error(gate: Any) -> None:
    # An empty list is a list (a commit with no parents, D98 and #294): not unreadable.
    gate.raw[HEAD] = raw_answer([GOOD], parents=[])
    _, lines = gate.run()
    assert not own_holds(lines, HEAD), lines


def test_an_answer_without_a_parents_key_is_no_read_error(gate: Any) -> None:
    # The key may be absent (D98: no `parents` key only stops the decisions-only walk).
    gate.raw[HEAD] = raw_answer([GOOD])
    code, lines = gate.run()
    assert not own_holds(lines, HEAD), (code, lines)
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)
