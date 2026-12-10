"""progress render takes privacy from the visibility answer as well as from the list (#301)."""

from pathlib import Path
from typing import Any

import pytest

from factory_tools import progress
from factory_tools import visibility as visibility_mod
from factory_tools.dashboard import snapshot

A = "acme/vault"
B = "acme/atlas"


@pytest.fixture(autouse=True)
def listing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "repos.yaml"
    f.write_text(
        f"- repo: {A}\n  visibility: public\n- repo: {B}\n"
        "- repo: acme/closed\n  visibility: private\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    progress._repo_cache.clear()


def step(repo: str, agent: str = "a1") -> dict[str, Any]:
    return {
        "kind": "step", "repo": repo, "agent": agent, "title": "T", "detail": "D", "substep": "x",
    }


@pytest.mark.parametrize("answer", [None, "PRIVATE", [{"visibility": "PRIVATE"}], [{}]])
def test_odd_answers_are_private(monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
    monkeypatch.setattr(snapshot, "gh_json", lambda a, t=None: answer)
    assert snapshot.reported_private("a/b") is True


def test_asked_private_asks_each_unlisted_name_once(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def fake(repo: str, ask: object = None) -> bool:
        asked.append(repo)
        return repo == A

    monkeypatch.setattr(visibility_mod, "reported_private", fake)
    assert progress.asked_private() == {A.lower()}
    assert sorted(asked) == sorted([A, B])  # the listed-private one is not asked


def test_redact_private_takes_the_answer_too() -> None:
    out = progress.redact_private([step(A), step(B)], frozenset({A}))
    assert out[0]["title"] == "" and out[0]["agent"] == "private-1" and out[0]["detail"] == ""
    assert out[1]["title"] == "T"


def test_render_asks_once_per_name(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake(repo: str, ask: object = None) -> bool:
        calls.append(repo)
        return repo == A

    monkeypatch.setattr(visibility_mod, "reported_private", fake)
    ev = {**step(A), "at": "2026-01-01T00:00:00+00:00", "role": "r", "station": "s"}
    ev |= {"status": "start", "issue": 1}
    progress.render([ev, {**ev}, {**ev, "repo": B}])
    assert sorted(calls) == sorted([A, B])
