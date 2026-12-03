from pathlib import Path

from factory_tools import docs_check as dc


def test_code_and_prose_splits_spans_and_fences() -> None:
    text = "see `a b` and [x](y.md)\n```\nfactory-tools pick\n```\nafter `c`\n"
    rows = dc.code_and_prose(text)
    assert [r[0] for r in rows] == [1, 3, 5]
    assert rows[0][2] == ["a b"] and "`" not in rows[0][1] and "[x](y.md)" in rows[0][1]
    assert rows[1][2] == ["factory-tools pick"] and rows[1][3] is True
    assert rows[2][2] == ["c"]


def test_fence_closes_only_with_same_character_and_length() -> None:
    text = "````\n```\nstill code\n````\nprose\n"
    rows = dc.code_and_prose(text)
    assert [(r[0], r[3]) for r in rows] == [(2, True), (3, True), (5, False)]


def test_link_target_keeps_only_relative_files() -> None:
    assert dc.link_target("docs/a.md#sec") == "docs/a.md"
    assert dc.link_target("a.md?x=1") == "a.md"
    assert dc.link_target("<my%20file.md>") == "my file.md"
    for skipped in ("#top", "https://e.com/x", "mailto:a@b.c", "x/{y}.md", "#"):
        assert dc.link_target(skipped) is None


def test_repo_path_rules(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    assert dc.repo_path("docs/gone.md", tmp_path)
    for no in ("nothere/x.md", "docs", "docs/*.md", "-x/docs", "a b/c", "./docs/x", "docs://x"):
        assert not dc.repo_path(no, tmp_path)


def test_module_missing_only_under_a_root_package(tmp_path: Path) -> None:
    pkg = tmp_path / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "there.py").write_text("")
    assert not dc.module_missing("pkg.there", tmp_path)
    assert dc.module_missing("pkg.gone", tmp_path)
    assert not dc.module_missing("pytest", tmp_path)


def test_prose_absolute_and_runtime_paths_are_not_findings(tmp_path: Path) -> None:
    text = (
        "`install factory-tools from the venv` `python /opt/app.py` `python ../x.py`\n"
        "`.git/worktrees` `.../comments` `$ factory-tools nope` `a && factory-tools nope2`\n"
    )
    got = dc.scan_text(text, "README.md", tmp_path, {"pick"})
    assert got == [
        (2, "missing-command", "factory-tools nope"),
        (2, "missing-command", "factory-tools nope2"),
    ]


def test_scan_text_commands_in_spans_and_fences(tmp_path: Path) -> None:
    text = "`factory-tools nope` ok `factory-tools pick`\n```\npython3 scripts/x.py\n```\n"
    got = dc.scan_text(text, "README.md", tmp_path, {"pick"})
    assert got == [
        (1, "missing-command", "factory-tools nope"),
        (3, "missing-command", "scripts/x.py"),
    ]
