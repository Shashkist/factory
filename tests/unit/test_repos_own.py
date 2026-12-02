"""Unit tests: the single-parent, merge-base, no-rename and raw-bytes branch rules, and the rule
that an open PR is the factory's own only when the running account opened it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_repos_branches import TITLE, WANT, _git, _request, _state, _world

from factory_tools import repos

LIST = WANT["docs/factory/repos.yaml"]


def _commit(work: Path, msg: str) -> str:
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", msg)
    return _git(work, "rev-parse", "HEAD").strip()


def _force(work: Path) -> None:
    _git(work, "push", "-q", "-f", "origin", "HEAD:refs/heads/f/connect-app")


def test_a_merge_commit_is_foreign(tmp_path: Path) -> None:
    work = _world(tmp_path)
    (work / "old.txt").write_text("o\n", encoding="utf-8")
    old = _commit(work, "old")
    _git(work, "push", "-q", "origin", "HEAD:main")
    (work / "new.txt").write_text("n\n", encoding="utf-8")
    _commit(work, "new")
    _git(work, "push", "-q", "origin", "HEAD:main")
    _git(work, "checkout", "-q", "-B", "tmp", old)
    (work / "docs/factory/repos.yaml").write_text(LIST, encoding="utf-8")
    _commit(work, "x")
    _git(work, "merge", "-q", "--no-ff", "-m", TITLE, "origin/main")
    _force(work)
    assert _state(work) == "foreign"


def test_a_deletion_hidden_behind_a_rename_is_foreign(tmp_path: Path) -> None:
    work = _world(tmp_path)
    body = "".join(f"line {i}\n" for i in range(40))
    (work / "a.txt").write_text(body, encoding="utf-8")
    _commit(work, "a")
    _git(work, "push", "-q", "origin", "HEAD:main")
    _git(work, "checkout", "-q", "-B", "tmp", "origin/main")
    _git(work, "rm", "-q", "a.txt")
    (work / "b.txt").write_text(body + "x\n", encoding="utf-8")
    (work / "docs/factory/repos.yaml").write_text(LIST, encoding="utf-8")
    _commit(work, TITLE)
    _force(work)
    assert _state(work) == "foreign"


def test_non_utf8_content_is_foreign_not_a_crash(tmp_path: Path) -> None:
    work = _world(tmp_path)
    _git(work, "checkout", "-q", "-B", "tmp", "origin/main")
    (work / "docs/factory/repos.yaml").write_bytes(b"- repo: \xff\xfe\n")
    _commit(work, TITLE)
    _force(work)
    assert _state(work) == "foreign"


def _prs(monkeypatch: pytest.MonkeyPatch, author: str, login: str | None) -> repos._Request:
    req, _ = _request(monkeypatch)

    def gh(*a: str, **k: object) -> str:
        if a[:2] == ("api", "user"):
            if login is None:
                raise RuntimeError("gh api: down")
            return login + "\n"
        row = {"url": "u/1", "title": TITLE, "isCrossRepository": False}
        return json.dumps([{**row, "author": {"login": author}}])

    monkeypatch.setattr(repos, "_gh", gh)
    return req


def test_a_pr_counts_as_own_only_for_the_running_account(monkeypatch: pytest.MonkeyPatch) -> None:
    mine = _prs(monkeypatch, "lf-bot", "lf-bot").open_pr("o/f", "b")
    other = _prs(monkeypatch, "other", "lf-bot").open_pr("o/f", "b")
    assert mine is not None and mine["mine"] is True
    assert other is not None and other["mine"] is False


def test_an_unreadable_login_makes_no_pr_own_and_leaves_the_request_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req = _prs(monkeypatch, "lf-bot", None)
    found = req.open_pr("o/f", "b")
    assert found is not None and found["mine"] is False
    said: list[tuple[str, bool]] = []
    req.say = lambda text, close: said.append((text, close))  # type: ignore[method-assign]
    assert req.already_requested("f/disconnect-app") is True
    assert said and said[0][1] is False
