"""Private repository helpers of the dashboard snapshot (#164)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from factory_tools.dashboard import snapshot


def test_a_name_is_private_if_any_spelling_of_it_is_private(tmp_path: Path) -> None:
    path = tmp_path / "repos.yaml"
    path.write_text(
        "- repo: a/b\n- repo: A/B\n  visibility: private\n- repo: c/d\n  visibility: public\n",
        encoding="utf-8",
    )
    assert snapshot.read_entries(path) == [("a/b", True), ("A/B", True), ("c/d", False)]


def test_reported_private_follows_what_github_says(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"PUBLIC": False, "PRIVATE": True, "INTERNAL": True}
    for word, expected in answers.items():
        monkeypatch.setattr(snapshot, "gh_json", lambda a, t=None, w=word: {"visibility": w})
        assert snapshot.reported_private("a/b") is expected


def test_a_failed_visibility_call_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(args: list[str], token: str | None = None) -> Any:
        raise RuntimeError("404")

    monkeypatch.setattr(snapshot, "gh_json", boom)
    assert snapshot.reported_private("a/b") is True


@pytest.mark.parametrize("answer", [[], {}, {"other": 1}])
def test_an_answer_without_visibility_leaves_the_list_in_charge(
    monkeypatch: pytest.MonkeyPatch, answer: Any
) -> None:
    monkeypatch.setattr(snapshot, "gh_json", lambda a, t=None: answer)
    assert snapshot.reported_private("a/b") is False


def test_check_visibility_asks_once_per_name_and_skips_private(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def fake(repo: str) -> bool:
        asked.append(repo)
        return repo == "x/y"

    monkeypatch.setattr(snapshot, "reported_private", fake)
    out = snapshot.check_visibility([("x/y", False), ("X/Y", False), ("p/q", True), ("o/k", False)])
    assert out == [("x/y", True), ("X/Y", True), ("p/q", True), ("o/k", False)]
    assert asked == ["x/y", "o/k"]
