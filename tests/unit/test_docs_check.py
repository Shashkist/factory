from pathlib import Path

import pytest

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
    monkeypatch.setattr(dc, "check", lambda root, *_: bad)
    assert dc.run_command(_Args(tmp_path)) == 0
    sys.stdout.flush()
    assert b"dead-link" in raw.getvalue()


def _boom(root: Path, *_: object) -> list[str]:
    raise RuntimeError("boom")


def test_unexpected_error_in_report_mode_exits_zero_with_one_line(
    tmp_path: Path, monkeypatch, capsys  # type: ignore[no-untyped-def]
) -> None:
    monkeypatch.setattr(dc, "check", _boom)
    assert dc.run_command(_Args(tmp_path)) == 0
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_enforce_mode_keeps_its_exit_codes(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import re


    prof = tmp_path / "p.yaml"
    text = (Path(__file__).parents[2] / ".factory" / "factory.yaml").read_text(encoding="utf-8")
    text = re.sub(r"(?m)^docs_check:.*$", "", text)
    prof.write_text(text + "\ndocs_check: enforce\n", encoding="utf-8")
    monkeypatch.setattr(dc, "check", lambda root, *_: ["a.md:1: dead-link: x"])
    assert dc.run_command(_Args(tmp_path, str(prof))) == 1
    monkeypatch.setattr(dc, "check", lambda root, *_: [])
    assert dc.run_command(_Args(tmp_path, str(prof))) == 0
    monkeypatch.setattr(dc, "check", _boom)
    assert dc.run_command(_Args(tmp_path, str(prof))) == 2


def test_non_utf8_and_hebrew_names_are_decoded(tmp_path: Path) -> None:
    import subprocess

    def git(*a: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "docs").mkdir()
    name = "\u05e9\u05dc\u05d5\u05dd.md"
    (tmp_path / "docs" / name).write_text("[x](gone.md)\n", encoding="utf-8")
    git("add", "-A")
    assert dc.tracked_markdown(tmp_path) == [f"docs/{name}"]
    assert dc.check(tmp_path) == [f"docs/{name}:1: dead-link: gone.md"]


def test_not_a_repository_is_the_only_usage_error(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    def no_repo(root: Path) -> list[str]:
        raise dc.GitError("x is not a git repository", usage=True)

    monkeypatch.setattr(dc, "tracked_markdown", no_repo)
    assert dc.run_command(_Args(tmp_path)) == 2
    monkeypatch.setattr(dc, "check", lambda root, *_: (_ for _ in ()).throw(ValueError("x")))
    assert dc.run_command(_Args(tmp_path)) == 0
    assert "unexpected error" in capsys.readouterr().err


def test_a_closed_pipe_ends_output_quietly(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import sys

    class Closed:
        encoding = "utf-8"

        def write(self, text: str) -> int:
            raise BrokenPipeError

        def flush(self) -> None:
            raise BrokenPipeError

    monkeypatch.setattr(sys, "stdout", Closed())
    monkeypatch.setattr(dc, "check", lambda root, *_: ["a.md:1: dead-link: x"] * 3)
    assert dc.run_command(_Args(tmp_path)) == 0


def test_script_and_module_paths_stay_inside_the_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (tmp_path / "outside.py").write_text("")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("")
    try:
        (root / "pkg").symlink_to(tmp_path / "pkg", target_is_directory=True)
        (root / "lnk").symlink_to(tmp_path / "pkg", target_is_directory=True)
    except OSError:
        return
    text = "`python scripts/../../outside.py` `python lnk/gone.py` `python -m pkg.gone`\n"
    assert dc.scan_text(text, "README.md", root, set()) == []


def test_control_characters_in_a_target_are_escaped(tmp_path: Path) -> None:
    got = dc.scan_text("[x](a%0Anext-line.md)\n", "README.md", tmp_path, set())
    assert len(got) == 1 and "\n" not in got[0][2] and chr(92) + "n" in got[0][2]


def test_buffered_output_is_flushed_inside_the_guard(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import sys

    class Buffered:
        encoding = "utf-8"
        flushed = 0

        def write(self, text: str) -> int:
            return len(text)  # held in a buffer: the failure only shows on flush

        def flush(self) -> None:
            Buffered.flushed += 1
            raise BrokenPipeError

    monkeypatch.setattr(sys, "stdout", Buffered())
    monkeypatch.setattr(dc, "_silence_stdout", lambda: None)
    monkeypatch.setattr(dc, "check", lambda root, *_: ["a.md:1: dead-link: x"] * 3)
    assert dc.run_command(_Args(tmp_path)) == 0
    assert Buffered.flushed >= 1


def test_a_closed_pipe_after_a_full_buffer_exits_zero(tmp_path: Path) -> None:
    import subprocess
    import sys

    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    links = "".join(f"[x](gone-file-number-{i}.md)\n" for i in range(400))
    (root / "docs" / "m.md").write_text(links, encoding="utf-8")
    git = ["git", "-C", str(root)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "docs/m.md"], check=True)
    proc = subprocess.Popen(
        [sys.executable, "-m", "factory_tools", "docs", "check", "--root", str(root)],
        cwd=tmp_path,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    proc.stdout.readline()
    proc.stdout.close()
    err = proc.stderr.read().decode("utf-8", errors="replace")
    assert proc.wait(timeout=60) == 0, err
    assert "Traceback" not in err and "Exception ignored" not in err


def _outside_or_linked(path: Path, root: Path) -> bool:
    import os

    top = os.path.normpath(str(root))
    full = os.path.normpath(str(path))
    try:
        if os.path.commonpath([top, full]) != top:
            return True
    except ValueError:
        return True
    here = Path(top)
    for part in Path(os.path.relpath(full, top)).parts:
        here = here / part
        if here.is_symlink():
            return True
    return False


def test_repo_path_tokens_never_stat_outside_the_root(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    bs = chr(92)
    unc = f"{bs}{bs}127.0.0.1{bs}share/x"
    tokens = [unc, f"..{bs}outside/sub", "D:/nothing/here", "/etc/x"]
    try:
        (root / "link").symlink_to(tmp_path / "outside", target_is_directory=True)
        tokens.append("link/none")
    except OSError:
        pass
    seen: list[Path] = []
    real = dc._exists

    def spy(path: Path, *, file: bool = False) -> bool:
        seen.append(path)
        return real(path, file=file)

    monkeypatch.setattr(dc, "_exists", spy)
    text = "".join(f"`{t}`\n" for t in tokens)
    dc.scan_text(text, "README.md", root, set())
    assert [p for p in seen if _outside_or_linked(p, root)] == []


def test_line_separators_beyond_ascii_are_escaped() -> None:
    for sep in ("\x85", "\u2028", "\u2029", "\x9b"):
        assert len(dc._one_line(f"a{sep}b").splitlines()) == 1


def test_region_markers_hide_lines_and_keep_numbers() -> None:
    text = "a `x`\n<!-- docs-check: off -->\nb `y`\n```\nz\n```\n<!-- docs-check: on -->\nc `w`\n"
    assert [n for n, *_ in dc.code_and_prose(text)] == [1, 8]
    assert [n for n, *_ in dc.code_and_prose("a\n<!-- docs-check: off -->\nb\n")] == [1]


def test_dated_records_by_profile_path_or_name() -> None:
    records = (".factory/DECISIONS.md",)
    assert dc.dated(".factory/DECISIONS.md", records)
    assert dc.dated("docs/Factory/state.MD", records)
    assert dc.dated("History.md", records)
    assert not dc.dated("docs/history/notes.md", records)
    assert not dc.dated("OLD-STATE.md", records)
    assert dc.dated(".factory/decisions.md", records)


def test_path_suffixes_are_dropped_before_the_check() -> None:
    for token in ("a/b.md:12", "a/b.md:12:5", "a/b.md#sec"):
        assert dc._SUFFIX.sub("", token) == "a/b.md"
    assert dc._SUFFIX.sub("", "C:/x") == "C:/x"


def test_a_long_prefix_line_is_matched_in_linear_time(tmp_path: Path) -> None:
    import time

    for line in ("var a=1" + ";b=2" * 16000, "x" + ";a=a" * 16000):
        start = time.monotonic()
        dc.scan_text(f"```\n{line}\n```\n", "a.md", tmp_path, {"x"})
        assert time.monotonic() - start < 2
    assert dc._FT.search("cd x && A=1 B=2 uv run factory-tools z")


def test_dot_slash_paths_directories_suffixes_and_separators(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "a.md").write_text("x")
    text = "```\n./src/\n./a.md:1:# a\n./a.md;echo\n./gone.sh\n```\n"
    assert dc.scan_text(text, "a.md", tmp_path, set()) == [(5, "missing-command", "./gone.sh")]


def test_indented_marker_does_not_toggle() -> None:
    text = "<!-- docs-check: off -->\n    <!-- docs-check: on -->\na\n"
    assert dc.code_and_prose(text) == []


def test_git_failure_is_no_usage_error_in_report_mode(tmp_path: Path, monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    def broken(root: Path) -> list[str]:
        raise dc.GitError("git ls-files failed: bad index")

    monkeypatch.setattr(dc, "tracked_markdown", broken)
    assert dc.run_command(_Args(tmp_path)) == 0
    assert "bad index" in capsys.readouterr().err


def test_git_failure_exits_2_in_enforce_mode(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import re

    prof = tmp_path / "p.yaml"
    text = (Path(__file__).parents[2] / ".factory" / "factory.yaml").read_text(encoding="utf-8")
    text = re.sub(r"(?m)^docs_check:.*$", "", text)
    prof.write_text(text + "\ndocs_check: enforce\n", encoding="utf-8")

    def broken(root: Path) -> list[str]:
        raise dc.GitError("git ls-files failed: bad index")

    monkeypatch.setattr(dc, "tracked_markdown", broken)
    assert dc.run_command(_Args(tmp_path, str(prof))) == 2


def test_git_failure_reports_the_last_fatal_line(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import subprocess

    seen: dict[str, str] = {}

    def fake_run(cmd, **kw):  # type: ignore[no-untyped-def]
        seen["lc"] = kw["env"]["LC_ALL"]
        err = b"warning: first\nfatal: index file corrupt\n"
        return subprocess.CompletedProcess(cmd, 128, b"", err)

    monkeypatch.setattr(dc.subprocess, "run", fake_run)
    with pytest.raises(dc.GitError) as info:
        dc.tracked_markdown(tmp_path)
    assert "fatal: index file corrupt" in str(info.value)
    assert not info.value.usage
    assert seen["lc"] == "C"
