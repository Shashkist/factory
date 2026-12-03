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


def test_long_segment_and_nul_count_as_missing(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    long = "x" * 300
    text = f"[a]({long}.md) [b](a\x00b.md) `docs/{long}.md`\n"
    got = dc.scan_text(text, "README.md", tmp_path, set())
    assert [g[1] for g in got] == ["dead-link", "dead-link", "missing-file"]


def test_links_outside_the_root_are_skipped(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (tmp_path / "outside.md").write_text("")
    text = "[a](../outside.md) [b](../nope.md) [c](C:/nope.md) [d](docs/gone.md)\n"
    got = dc.scan_text(text, "README.md", root, set())
    assert [g[2] for g in got] == ["docs/gone.md"]


def test_symlinked_targets_and_files_are_skipped(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "docs").mkdir()
    (tmp_path / "real.md").write_text("[x](gone.md)\n")
    try:
        (tmp_path / "ln.md").symlink_to(tmp_path / "real.md")
        (tmp_path / "dl").symlink_to(tmp_path / "docs", target_is_directory=True)
    except OSError:
        return
    assert dc.scan_text("[f](dl/gone.md)\n", "README.md", tmp_path, set()) == []
    monkeypatch.setattr(dc, "tracked_markdown", lambda root: ["ln.md"])
    assert dc.check(tmp_path) == []


class _Args:
    def __init__(self, root: Path, profile: str | None = None) -> None:
        self.root = str(root)
        self.profile = profile


def test_output_never_fails_on_a_narrow_console(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import io
    import sys

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    bad = ["a.md:1: dead-link: \u05e9\u05dc\u05d5\u05dd.md"]
    monkeypatch.setattr(dc, "check", lambda root: bad)
    assert dc.run_command(_Args(tmp_path)) == 0
    sys.stdout.flush()
    assert b"dead-link" in raw.getvalue()


def _boom(root: Path) -> list[str]:
    raise RuntimeError("boom")


def test_unexpected_error_in_report_mode_exits_zero_with_one_line(
    tmp_path: Path, monkeypatch, capsys  # type: ignore[no-untyped-def]
) -> None:
    monkeypatch.setattr(dc, "check", _boom)
    assert dc.run_command(_Args(tmp_path)) == 0
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_enforce_mode_keeps_its_exit_codes(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import re

    import pytest

    prof = tmp_path / "p.yaml"
    text = (Path(__file__).parents[2] / ".factory" / "factory.yaml").read_text(encoding="utf-8")
    text = re.sub(r"(?m)^docs_check:.*$", "", text)
    prof.write_text(text + "\ndocs_check: enforce\n", encoding="utf-8")
    monkeypatch.setattr(dc, "check", lambda root: ["a.md:1: dead-link: x"])
    assert dc.run_command(_Args(tmp_path, str(prof))) == 1
    monkeypatch.setattr(dc, "check", lambda root: [])
    assert dc.run_command(_Args(tmp_path, str(prof))) == 0
    monkeypatch.setattr(dc, "check", _boom)
    with pytest.raises(RuntimeError):
        dc.run_command(_Args(tmp_path, str(prof)))
