"""Fail-closed visibility answers and the one repositories-list parser (#164 review 1)."""

from __future__ import annotations

from pathlib import Path

import pytest

from factory_tools import progress
from factory_tools.dashboard import snapshot


@pytest.mark.parametrize(
    ("out", "private"),
    [
        ("", True),
        ("not json", True),
        ('{"visibility": null}', True),
        ('{"visibility": ""}', True),
        ('{"visibility": "PRIVATE"}', True),
        ('{"visibility": "INTERNAL"}', True),
        ('{"visibility": "PUBLIC"}', False),
        ('{"visibility": "public"}', False),
        ("[]", False),
        ("{}", False),
    ],
)
def test_reported_private_fails_closed(monkeypatch, out: str, private: bool) -> None:
    monkeypatch.setattr(snapshot, "gh_run", lambda args, token=None: out)
    assert snapshot.reported_private("a/b") is private


def test_both_readers_agree_on_the_list(tmp_path: Path) -> None:
    f = tmp_path / "r.yaml"
    f.write_text(
        "- repo: a/b\n  visibility:\n- repo: c/d\n  visibility: Public\n- repo: E/f\n"
        "- repo: g/h\n  visibility: PRIVATE\n",
        encoding="utf-8",
    )
    expected = [("a/b", True), ("c/d", False), ("E/f", False), ("g/h", True)]
    assert snapshot.read_entries(f) == expected
    assert progress._read_private(f) == {"a/b", "g/h"}


def test_default_list_path_hides_a_private_repository_in_step_events(tmp_path, monkeypatch) -> None:
    (tmp_path / "docs" / "factory").mkdir(parents=True)
    (tmp_path / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: Shashkist/Learning_factory\n  default: true\n"
        "- repo: Shashkist/factory\n  visibility: private\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    assert progress._private_repos() == {"shashkist/factory"}
    ev = {
        "kind": "step",
        "repo": "Shashkist/factory",
        "issue": 1,
        "title": "PRIVTITLE-acquisition-plan",
        "detail": "PRIVDETAIL",
        "agent": "x",
        "substep": "s",
        "status": "start",
    }
    out = str(progress.redact_private([ev], frozenset()))
    assert "PRIVTITLE" not in out
    assert "PRIVDETAIL" not in out
