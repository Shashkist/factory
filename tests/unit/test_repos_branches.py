"""Unit tests for the strict own-branch check, the disconnect resume and the profile PR title."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from factory_tools import repos

TITLE = "chore(factory): connect acme/app"
WANT = {"docs/factory/repos.yaml": "- repo: a/one\n- repo: acme/app\n"}


def _git(cwd: Path, *args: str) -> str:
    p = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return p.stdout


def _world(tmp_path: Path) -> Path:
    """A bare origin with `main`; returns a clone of it (the checkout the factory runs in)."""
    bare, work = tmp_path / "o.git", tmp_path / "w"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(tmp_path, "clone", "-q", str(bare), str(work))
    (work / "docs/factory").mkdir(parents=True)
    (work / "docs/factory/repos.yaml").write_text("- repo: a/one\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "init")
    _git(work, "push", "-q", "origin", "HEAD:main")
    return work


def _push(work: Path, files: dict[str, str], subject: str = TITLE, commits: int = 1) -> None:
    _git(work, "checkout", "-q", "-B", "tmp", "origin/main")
    for i in range(commits):
        for rel, text in files.items():
            (work / rel).parent.mkdir(parents=True, exist_ok=True)
            (work / rel).write_text(text, encoding="utf-8")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "--allow-empty", "-m", subject if i == commits - 1 else "wip")
    _git(work, "push", "-q", "-f", "origin", "HEAD:refs/heads/f/connect-app")


def _state(work: Path) -> str:
    return repos._branch_state(work, "main", "f/connect-app", TITLE, WANT)


def test_not_on_origin_is_none(tmp_path: Path) -> None:
    assert _state(_world(tmp_path)) == "none"


def test_the_exact_branch_is_own(tmp_path: Path) -> None:
    work = _world(tmp_path)
    _push(work, WANT)
    assert _state(work) == "own"


def test_a_forged_branch_with_the_right_subject_but_other_files_is_foreign(tmp_path: Path) -> None:
    work = _world(tmp_path)
    _push(work, {".github/workflows/x.yml": "on: push\n"})
    assert _state(work) == "foreign"


def test_extra_file_other_content_or_extra_commit_is_foreign(tmp_path: Path) -> None:
    work = _world(tmp_path)
    _push(work, {**WANT, "x.yml": "x\n"})
    assert _state(work) == "foreign"
    _push(work, {"docs/factory/repos.yaml": "- repo: evil/x\n"})
    assert _state(work) == "foreign"
    _push(work, WANT, commits=2)
    assert _state(work) == "foreign"


def test_a_branch_not_cut_from_the_default_branch_history_is_foreign(tmp_path: Path) -> None:
    work = _world(tmp_path)
    _git(work, "checkout", "-q", "-B", "tmp", "origin/main")
    (work / "other.txt").write_text("o\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "side")
    (work / "docs/factory/repos.yaml").write_text(WANT["docs/factory/repos.yaml"], encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", TITLE)
    _git(work, "push", "-q", "origin", "HEAD:refs/heads/f/connect-app")
    assert _state(work) == "foreign"


def _request(monkeypatch: pytest.MonkeyPatch) -> tuple[repos._Request, list[tuple[str, bool]]]:
    req = object.__new__(repos._Request)
    req.slug, req.origin, req.name = "acme/app", "o/factory", "app"
    req.base, req.ship, req.here = "main", "main-ci", Path(".")
    req.text = "- repo: a/one\n  default: true\n- repo: acme/app\n  clone: /x/app\n"
    req.entries = repos._entries(req.text)
    req.entry = req.entries[1]
    req.a = argparse.Namespace(issue=1, repo="o/factory", clone_root=None)
    said: list[tuple[str, bool]] = []
    req.say = lambda text, close: said.append((text, close))  # type: ignore[method-assign]
    monkeypatch.setattr(repos, "_gh", lambda *a, **k: "[]")
    return req, said


def test_disconnect_whose_pr_create_failed_opens_the_pr_from_its_own_branch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req, said = _request(monkeypatch)
    opened: list[Any] = []
    monkeypatch.setattr(repos, "_branch_state", lambda *a: "own")
    monkeypatch.setattr(repos, "_open_pr", lambda *a: opened.append(a[2]) or "u/pr")
    monkeypatch.setattr(repos, "_branch_pr", lambda *a: pytest.fail("pushed again"))
    req.disconnect()
    assert opened == ["f/disconnect-app"] and said[0][1] is True and "u/pr" in said[0][0]


def test_disconnect_over_a_foreign_branch_opens_nothing_and_stays_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req, said = _request(monkeypatch)
    monkeypatch.setattr(repos, "_branch_state", lambda *a: "foreign")
    monkeypatch.setattr(repos, "_open_pr", lambda *a: pytest.fail("opened"))
    monkeypatch.setattr(repos, "_branch_pr", lambda *a: pytest.fail("opened"))
    req.disconnect()
    assert len(said) == 1 and said[0][1] is False and "already exists" in said[0][0]


def test_connect_with_an_open_profile_pr_of_another_title_is_refused_and_opens_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    req, said = _request(monkeypatch)
    req.entry, req.visibility = None, "public"
    req.a.clone_root = str(tmp_path)
    (tmp_path / "app" / ".git").mkdir(parents=True)
    monkeypatch.setattr(req, "is_clone", lambda c: True, raising=False)
    monkeypatch.setattr(req, "refusal", lambda: None, raising=False)
    monkeypatch.setattr(req, "open_pr", lambda repo, br, named=True: (
        {"url": "u/p", "title": "feat: other"} if br == repos.PROFILE_BRANCH else None
    ), raising=False)
    monkeypatch.setattr(repos, "_branch_state", lambda *a: "none")
    monkeypatch.setattr(repos, "_fetch", lambda *a: None)
    monkeypatch.setattr(repos, "_profile_files", lambda *a: {".factory/factory.yaml": "x"})
    monkeypatch.setattr(
        repos, "_gh", lambda *a, **k: json.dumps({"defaultBranchRef": {"name": "main"}})
    )
    monkeypatch.setattr(repos, "_branch_pr", lambda *a: pytest.fail("opened"))
    monkeypatch.setattr(repos, "_open_pr", lambda *a: pytest.fail("opened"))
    req.connect()
    assert len(said) == 1 and said[0][1] is False and "f/factory-profile" in said[0][0]
