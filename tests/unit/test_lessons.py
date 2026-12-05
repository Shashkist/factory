import argparse
from pathlib import Path

import pytest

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
    blocks = lessons.parse(TEXT)
    pre, entries = blocks[0], lessons.entries_of(blocks)
    assert pre[0] == "# Lessons" and "intro" in pre
    assert [e.number for e in entries] == [1, 2]
    assert entries[0].get("extra") == "kept"
    assert lessons.render(blocks) == TEXT


def test_problems_name_each_fault() -> None:
    found = lessons.problems(lessons.entries_of(lessons.parse(TEXT)))
    assert all(f.startswith("L2:") for f in found)
    assert len(found) == 5  # links, rule, status, count, duplicate cause


def test_recurrence_reopens_and_counts(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text(TEXT.replace("status: open", "status: retired"), encoding="utf-8")
    args = argparse.Namespace(
        file=str(f), cause="a", link=["#9"], title="", what="", root_cause="", rule="r",
        enforced_by="e", date="", layer="project", about=None, factory_file=None,
    )
    assert lessons._add(args) == 0
    e = lessons.entries_of(lessons.parse(f.read_text(encoding="utf-8")))[0]
    assert (e.count, e.status, e.get("links")) == (3, "open", "#1, #9")


def _args(f: Path, **kw: object) -> argparse.Namespace:
    base: dict[str, object] = dict(
        file=str(f), cause="a", link=["#9"], title="T", what="w", root_cause="r", rule="r",
        enforced_by="prose only", date="2026-01-01", layer="project", about=None,
        factory_file=None,
    )
    base.update(kw)
    return argparse.Namespace(**base)


def test_cause_is_normalised_and_validated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "L.md"
    f.write_text(TEXT, encoding="utf-8")
    assert lessons._add(_args(f, cause=" A ")) == 0
    assert lessons.entries_of(lessons.parse(f.read_text(encoding="utf-8")))[0].count == 3
    before = f.read_text(encoding="utf-8")
    assert lessons._add(_args(f, cause="resume bypass")) == 2
    assert "kebab-case" in capsys.readouterr().out
    assert f.read_text(encoding="utf-8") == before


def test_invalid_profile_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text("{{ not yaml", encoding="utf-8")
    ns = argparse.Namespace(file=None, orient=False, cap=15, role=None, factory_file=None)
    assert lessons._check(ns) == 2
    assert lessons._list(ns) == 2
    assert "lessons: .factory/factory.yaml: " in capsys.readouterr().out
    assert not (tmp_path / ".factory" / "LESSONS.md").exists()


def test_bom_is_ignored(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_bytes(b"\xef\xbb\xbf" + TEXT[TEXT.index("## L1"):].encode("utf-8"))
    assert [e.number for e in lessons.entries_of(lessons._load(f))] == [1, 2]


def test_trailer_stays_last_and_is_not_fields(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text(TEXT.split("## L2")[0] + "## Summary\n\nrule: not a field\n", encoding="utf-8")
    assert lessons._add(_args(f, cause="b")) == 0
    out = f.read_text(encoding="utf-8")
    assert out.index("## L2") < out.index("## Summary")
    entries = lessons.entries_of(lessons.parse(out))
    assert [e.number for e in entries] == [1, 2]
    assert entries[0].get("rule") == "r"


def test_check_flags_bad_cause() -> None:
    body = "links: #1\nrule: r\nenforced by: x\nstatus: open\ncount: 1\n"
    text = f"## L1 · A\n{body}## L2 · B\ncause: Bad Slug\n{body}"
    entries = lessons.entries_of(lessons.parse(text))
    found = lessons.problems(entries)
    assert sum("cause" in f for f in found) == 2


def test_recurrence_skips_known_links_and_odd_counts(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text(TEXT, encoding="utf-8")
    assert lessons._add(_args(f, link=["#1", "#9", "#9"])) == 0
    got = lessons.entries_of(lessons.parse(f.read_text(encoding="utf-8")))[0]
    assert got.get("links") == "#1, #9"
    for odd in ("+2", "1_0", "01"):
        e = lessons.entries_of(lessons.parse(f"## L1 · A\ncount: {odd}\n"))[0]
        assert e.count == 0


OK = "links: #1\nrule: r\nenforced by: x\nstatus: open\ncount: 1\n"
BAD = "links: bad\nrule: r\nenforced by: x\nstatus: open\ncount: 1\n"
CHECK = argparse.Namespace


def test_free_block_before_entries(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "L.md"
    text = (
        f"# Lessons\n\n## How to add\ntext\n\n## L1 · A\ncause: c-one\n{OK}\n"
        f"## L2 · B\ncause: c-two\n{BAD}"
    )
    f.write_text(text, encoding="utf-8")
    assert lessons.render(lessons.parse(text)) == text
    assert lessons._check(CHECK(file=str(f))) == 1
    assert "L2:" in capsys.readouterr().out
    assert lessons._add(_args(f, cause="c-one")) == 0
    es = lessons.entries_of(lessons.parse(f.read_text(encoding="utf-8")))
    assert [e.number for e in es] == [1, 2] and es[0].count == 2


def test_free_block_between_entries(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    text = (
        f"## L1 · A\ncause: c-one\n{OK}\n## Summary\nrule: not a field\n\n"
        f"## L2 · B\ncause: c-two\n{BAD}"
    )
    f.write_text(text, encoding="utf-8")
    assert lessons._check(CHECK(file=str(f))) == 1
    assert lessons._add(_args(f, cause="new-one")) == 0
    out = f.read_text(encoding="utf-8")
    assert out.index("## L1") < out.index("## Summary") < out.index("## L2") < out.index("## L3")


def test_new_entry_goes_before_a_closing_block(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text(f"## L1 · A\ncause: c-one\n{OK}\n## Summary\nend\n", encoding="utf-8")
    assert lessons._add(_args(f, cause="new-one")) == 0
    out = f.read_text(encoding="utf-8")
    assert out.index("## L2") < out.index("## Summary")
    assert lessons.render(lessons.parse(out)) == out


def test_bad_link_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "L.md"
    f.write_text(TEXT, encoding="utf-8")
    assert lessons._add(_args(f, cause="new-one", link=["nope"])) == 2
    assert "--link" in capsys.readouterr().out
    assert f.read_text(encoding="utf-8") == TEXT


def test_comma_link_refused_and_ledger_untouched(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text("# Lessons\n", encoding="utf-8")
    assert lessons._add(_args(f, cause="new-one", link=["#1", "#2,#3"])) == 2
    assert f.read_text(encoding="utf-8") == "# Lessons\n"
    assert lessons._add(_args(f, cause="new-one", link=["https://x.io/a,b"])) == 2


def test_first_entry_goes_after_the_first_heading_block(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_text("# Lessons\n\n## How\n\ntext\n\n## Summary\n\nend\n", encoding="utf-8")
    assert lessons._add(_args(f, cause="one-a")) == 0
    assert lessons._add(_args(f, cause="two-b")) == 0
    heads = [ln for ln in f.read_text(encoding="utf-8").splitlines() if ln.startswith("## ")]
    assert [h.split(" · ")[0] for h in heads] == ["## How", "## L1", "## L2", "## Summary"]


@pytest.mark.parametrize("fence", ["```", "~~~", "````"])
def test_fenced_heading_is_text(fence: str) -> None:
    text = f"# T\n\n## How\n\n{fence}\n## L7 · x\ncause: a\n{fence}\n\n## L1 · r\ncause: b\n"
    blocks = lessons.parse(text)
    assert [e.number for e in lessons.entries_of(blocks)] == [1]
    assert lessons.render(blocks) == text


def test_fence_closes_only_with_a_matching_marker() -> None:
    text = "# T\n\n```\n~~~\n## L7 · x\n```\n\n## L1 · r\n"
    assert [e.number for e in lessons.entries_of(lessons.parse(text))] == [1]


@pytest.mark.parametrize("closer", ["``` ", "  ```", "   ~~~~  ", "`````"])
def test_fence_closer_may_have_indent_and_trailing_space(closer: str) -> None:
    mark = "~~~" if "~" in closer else "```"
    text = f"# T\n\n## How\n\n{mark}\n## L7 · x\n{closer}\n\n## L1 · r\ncause: b\n"
    blocks = lessons.parse(text)
    assert [e.number for e in lessons.entries_of(blocks)] == [1]
    assert lessons.render(blocks) == text


@pytest.mark.parametrize("field", ["what", "title", "rule", "cause", "enforced_by", "root_cause"])
@pytest.mark.parametrize("sep", ["\n", "\r"])
def test_add_refuses_a_multi_line_value(tmp_path: Path, field: str, sep: str) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_args(f, **{field: f"a{sep}b"})) == 2
    assert not f.exists()


@pytest.mark.parametrize("link", ["#9\n", "https://example.com/a\rb"])
def test_add_refuses_a_multi_line_link(tmp_path: Path, link: str) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_args(f, link=[link])) == 2
    assert not f.exists()


@pytest.mark.parametrize("field", ["rule", "enforced_by"])
def test_add_refuses_a_blank_value(tmp_path: Path, field: str) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_args(f, **{field: "  "})) == 2
    assert not f.exists()


def test_multi_line_value_refused_for_a_known_cause(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_args(f)) == 0
    before = f.read_text(encoding="utf-8")
    assert lessons._add(_args(f, what="a\nb")) == 2
    assert f.read_text(encoding="utf-8") == before


def test_unclosed_fence_is_reported_and_blocks_add(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "L.md"
    text = "# T\n\n## How\n\n```\n## L1 · r\n"
    f.write_text(text, encoding="utf-8")
    assert lessons.parse(text).unclosed
    assert lessons._check(argparse.Namespace(file=str(f))) == 1
    assert "unclosed code fence" in capsys.readouterr().out
    assert lessons._add(_args(f)) == 2
    assert f.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("line", ["    ```", "\t```", "```code```", "```a`b"])
def test_not_a_fence(line: str) -> None:
    text = f"# T\n\n{line}\n\n## L1 · r\ncause: b\n"
    blocks = lessons.parse(text)
    assert not blocks.unclosed
    assert [e.number for e in lessons.entries_of(blocks)] == [1]


def test_keys_in_a_fenced_example_are_ignored() -> None:
    e = lessons.parse("## L1 · r\ncause: b\n```\nrule: fake\n```\nrule: real\n")[0]
    assert isinstance(e, lessons.Entry)
    assert e.get("rule") == "real"
    e.set("rule", "new")
    assert e.lines == ["## L1 · r", "cause: b", "```", "rule: fake", "```", "rule: new"]


@pytest.mark.parametrize("value", ["2026-01-01\n", "2026 0101", "2026\x850101"])
def test_add_refuses_a_multi_line_date(tmp_path: Path, value: str) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_args(f, date=value)) == 2
    assert not f.exists()


@pytest.mark.parametrize("value", ["a b", "a\x85b", "a\x0bb"])
def test_add_refuses_every_line_break_parse_honours(tmp_path: Path, value: str) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_args(f)) == 0
    before = f.read_text(encoding="utf-8")
    assert lessons._add(_args(f, what=value)) == 2
    assert f.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("orient", [False, True])
def test_list_warns_on_an_unclosed_fence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], orient: bool
) -> None:
    f = tmp_path / "L.md"
    f.write_text("# T\n\n## How\n\n```\n## L1 · r\n", encoding="utf-8")
    ns = argparse.Namespace(file=str(f), orient=orient, cap=5, role=None, factory_file=None)
    assert lessons._list(ns) == 0
    assert "unclosed code fence" in capsys.readouterr().err


def _add_args(tmp_path: Path, **over: object) -> argparse.Namespace:
    base: dict[str, object] = {
        "file": str(tmp_path / "L.md"),
        "cause": "slug-a",
        "title": "T",
        "what": "w",
        "root_cause": "r",
        "rule": "rule",
        "enforced_by": "prose only",
        "link": ["#1"],
        "date": "2026-01-01",
        "layer": "project",
        "about": None,
        "factory_file": None,
    }
    base.update(over)
    return argparse.Namespace(**base)


def test_write_text_encodes_before_touching_the_file(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    f.write_bytes(b"keep\n")
    with pytest.raises(UnicodeEncodeError):
        lessons.write_text(f, "bad \udcff")
    assert f.read_bytes() == b"keep\n"
    assert [p.name for p in tmp_path.iterdir()] == ["L.md"]


def test_write_text_uses_lf_and_leaves_no_temp_file(tmp_path: Path) -> None:
    f = tmp_path / "sub" / "L.md"
    lessons.write_text(f, "a\nb\n")
    assert f.read_bytes() == b"a\nb\n"
    assert [p.name for p in f.parent.iterdir()] == ["L.md"]


def test_add_unencodable_fails_without_creating_a_ledger(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert lessons._add(_add_args(tmp_path, what="x \udcff")) == 2
    assert not (tmp_path / "L.md").exists()
    assert "UTF-8" in capsys.readouterr().out


def test_recurrence_accepts_blank_rule_and_new_cause_does_not(tmp_path: Path) -> None:
    assert lessons._add(_add_args(tmp_path)) == 0
    assert lessons._add(_add_args(tmp_path, rule=" ", enforced_by="")) == 0
    assert lessons._add(_add_args(tmp_path, cause="other", rule=" ")) == 2


def test_recurrence_trims_and_merges_links_in_order(tmp_path: Path) -> None:
    f = tmp_path / "L.md"
    assert lessons._add(_add_args(tmp_path, link=["#1", "#2"])) == 0
    assert lessons._add(_add_args(tmp_path, link=[" #2 ", " #4", "#3 ", "#4"])) == 0
    entry = lessons.entries_of(lessons.parse(f.read_text(encoding="utf-8")))[0]
    assert entry.get("links") == "#1, #2, #4, #3"
