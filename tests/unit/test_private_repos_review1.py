"""Private repositories (#147), review round 1: substeps, crew nodes, visibility, bad answers."""

from pathlib import Path
from typing import Any

import pytest

from factory_tools import progress
from factory_tools.dashboard import snapshot
from factory_tools.dashboard.snapshot import TOKEN_VAR, Source, read_entries

ROWS = "- repo: a/b\n  default: true\n- repo: c/d\n  visibility: private\n"


@pytest.fixture
def private_list(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text(ROWS, encoding="utf-8")
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    progress._repo_cache.clear()


def test_private_substeps_are_neutral_and_finished_is_kept(private_list: None) -> None:
    evs = [
        {"kind": "step", "repo": "c/d", "agent": "x", "substep": "push f/12-acme-export"},
        {"kind": "step", "repo": "c/d", "agent": "x", "substep": "finished"},
        {"kind": "step", "repo": "a/b", "agent": "x", "substep": "push f/1-public"},
    ]
    out = progress.redact_private(evs, frozenset())
    assert out[0]["substep"] == "private"
    assert out[1]["substep"] == "finished"
    assert out[2]["substep"] == "push f/1-public"


def test_crew_nodes_are_blanked_when_any_repository_is_private(
    private_list: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from factory_tools import crew

    node: dict[str, Any] = {
        "type": "agent", "state": "busy", "tool": "Bash", "title": "T", "label": "L",
        "started": "s", "last": "l",
        "children": [{"type": "sub", "title": "T2", "label": "L2", "children": []}],
    }
    monkeypatch.setenv("LF_CREW_DIR", str(tmp_path))
    monkeypatch.setattr(crew, "build", lambda *a, **k: [node])
    out = progress.render_crew(progress.parse("2026-01-01T00:00:00+00:00"))
    assert (out[0]["title"], out[0]["label"]) == ("", "")
    assert (out[0]["type"], out[0]["state"], out[0]["tool"]) == ("agent", "busy", "Bash")
    assert out[0]["children"][0]["title"] == "" and out[0]["children"][0]["label"] == ""


def test_crew_nodes_are_kept_when_all_repositories_are_public(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from factory_tools import crew

    listed = tmp_path / "repos.yaml"
    listed.write_text("- repo: a/b\n  default: true\n- repo: c/d\n  visibility: public\n")
    monkeypatch.setenv("LF_REPOS_FILE", str(listed))
    progress._repo_cache.clear()
    monkeypatch.setenv("LF_CREW_DIR", str(tmp_path))
    monkeypatch.setattr(crew, "build", lambda *a, **k: [{"title": "T", "label": "L"}])
    out = progress.render_crew(progress.parse("2026-01-01T00:00:00+00:00"))
    assert out == [{"title": "T", "label": "L"}]
    monkeypatch.delenv("LF_REPOS_FILE")
    monkeypatch.chdir(tmp_path)  # no list read at all: blanked (D65)
    assert progress.render_crew(progress.parse("2026-01-01T00:00:00+00:00")) != out


@pytest.mark.parametrize(
    ("line", "private"),
    [
        ("", False),
        ("  visibility: public\n", False),
        ("  visibility: Public\n", False),
        ("  visibility: private\n", True),
        ("  visibility: internal\n", True),
        ("  visibility: secret\n", True),
    ],
)
def test_only_a_missing_or_public_visibility_is_public(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str, private: bool
) -> None:
    f = tmp_path / "r.yaml"
    f.write_text("- repo: c/d\n" + line, encoding="utf-8")
    assert read_entries(f) == [("c/d", private)]
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    assert (progress._private_repos() == frozenset({"c/d"})) is private


@pytest.mark.parametrize("answer", ["not json", '[{"labels": []}]', '{"a": 1}'])
def test_a_bad_answer_gives_na(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, answer: str
) -> None:
    monkeypatch.setenv(TOKEN_VAR, "fake")
    monkeypatch.setattr(snapshot, "gh_run", lambda args, token="": answer)
    assert Source(None, "c/d", True).counts() is None


def test_the_gh_child_never_inherits_the_read_token(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake(cmd: list[str], **kw: Any) -> object:
        seen["env"] = kw["env"]
        return type("P", (), {"returncode": 0, "stdout": "[]", "stderr": ""})()

    monkeypatch.setenv(TOKEN_VAR, "fake-read")
    monkeypatch.setattr(snapshot.subprocess, "run", fake)
    snapshot.gh_run(["issue", "list"])
    assert TOKEN_VAR not in seen["env"]
    snapshot.gh_run(["issue", "list"], "fake-read")
    assert TOKEN_VAR not in seen["env"] and seen["env"]["GH_TOKEN"] == "fake-read"
