import argparse
from pathlib import Path

from factory_tools import lessons

TEXT = """# Lessons

intro

## L1 · One
cause: a
links: #1
rule: r
enforced by: prose only
status: open
count: 2
extra: kept

## L2 · Two
cause: a
links: bad
rule:
enforced by: x
status: nope
count: 0
"""


def test_parse_keeps_preamble_and_unknown_keys() -> None:
    pre, entries = lessons.parse(TEXT)
    assert pre[0] == "# Lessons" and "intro" in pre
    assert [e.number for e in entries] == [1, 2]
    assert entries[0].get("extra") == "kept"
    assert lessons.render(pre, entries) == TEXT


def test_problems_name_each_fault() -> None:
    found = lessons.problems(lessons.parse(TEXT)[1])
    assert all(f.startswith("L2:") for f in found)
    assert len(found) == 5  # links, rule, status, count, duplicate cause


def test_recurrence_reopens_and_counts(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text(TEXT.replace("status: open", "status: retired"), encoding="utf-8")
    args = argparse.Namespace(
        file=str(f), cause="a", link=["#9"], title="", what="", root_cause="", rule="",
        enforced_by="", date="",
    )
    assert lessons._add(args) == 0
    e = lessons.parse(f.read_text(encoding="utf-8"))[1][0]
    assert (e.count, e.status, e.get("links")) == (3, "open", "#1, #9")
