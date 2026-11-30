"""Private repositories (#147): visibility reading, counts, redaction, the entry text."""

from pathlib import Path

import pytest

from factory_tools import progress, repos
from factory_tools.dashboard import snapshot
from factory_tools.dashboard.snapshot import TOKEN_VAR, Source, read_entries


def test_read_entries_defaults_to_public(tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text("- repo: a/b\n- repo: c/d\n  visibility: Private\n", encoding="utf-8")
    assert read_entries(f) == [("a/b", False), ("c/d", True)]


def test_counts_are_none_without_a_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(TOKEN_VAR, "  ")
    src = Source(tmp_path, "c/d", True)
    assert src.counts() is None and not src.readable


def test_counts_with_a_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(TOKEN_VAR, "x")
    (tmp_path / "c__d").mkdir()
    (tmp_path / "c__d" / "issues.json").write_text(
        '[{"state":"OPEN","labels":[{"name":"status:in-progress"}]},'
        '{"state":"OPEN","labels":[]},{"state":"CLOSED","labels":[]}]',
        encoding="utf-8",
    )
    assert Source(tmp_path, "c/d", True).counts() == {"open": 2, "in_progress": 1}


def test_gh_run_sets_the_token_in_the_environment_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake(cmd: list[str], **kw: object) -> object:
        seen.update(cmd=cmd, env=kw["env"])
        return type("P", (), {"returncode": 0, "stdout": "[]", "stderr": ""})()

    monkeypatch.setattr(snapshot.subprocess, "run", fake)
    snapshot.gh_run(["issue", "list"], "SECRET")
    assert "SECRET" not in seen["cmd"] and seen["env"]["GH_TOKEN"] == "SECRET"  # type: ignore[index,operator]
    snapshot.gh_run(["issue", "list"])
    assert "GH_TOKEN" not in seen["env"]  # type: ignore[operator]


def test_add_writes_the_visibility() -> None:
    entry = {"repo": "c/d", "clone": "x", "ship": "main-ci", "visibility": "private"}
    text = repos._add("- repo: a/b\n", entry)
    assert text.endswith("  default: false\n  visibility: private\n")


def test_a_bad_file_hides_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text("[" * 5000, encoding="utf-8")
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    assert progress._private_repos() == frozenset()


def test_redaction_names_agents_in_order(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    rows = "- repo: a/b\n  default: true\n- repo: c/d\n  visibility: private\n"
    f.write_text(rows, encoding="utf-8")
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    evs = [
        {"kind": "step", "repo": "c/d", "agent": "zed", "title": "T", "detail": "D"},
        {"kind": "step", "repo": "a/b", "agent": "zed", "title": "T", "detail": "D"},
    ]
    out = progress.redact_private(evs)
    assert (out[0]["agent"], out[0]["title"], out[0]["detail"]) == ("private-1", "", "")
    assert out[1] == evs[1]
