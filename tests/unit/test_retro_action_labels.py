"""Unit tests for the labels `retro actions` puts on an opened issue (#282)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from factory_tools import retro_report as rr

CAND = {"title": "t", "priority": "p1", "verify_by": "a <= 1"}


def test_own_repo_gets_ready_and_type_defaults() -> None:
    assert rr._issue_labels(CAND, True, None) == [
        "from:retro", "priority:p1", "status:ready", "type:feature",
    ]  # fmt: skip


def test_other_repo_keeps_only_retro_and_priority() -> None:
    assert rr._issue_labels(CAND, False, None) == ["from:retro", "priority:p1"]


def test_type_is_looked_up_in_the_profile_map() -> None:
    prof = SimpleNamespace(labels={"ready": "go", "bug": "kind/bug"})
    got = rr._issue_labels({**CAND, "type": "bug"}, True, prof)
    assert got[2:] == ["go", "kind/bug"]
    assert rr._issue_labels({**CAND, "type": "chore"}, True, prof)[3] == "type:chore"


def test_type_must_be_a_string() -> None:
    _, bad = rr.parse_candidates([{**CAND, "type": 3}])
    assert bad == ["t: type is not a string"]
    assert rr.parse_candidates([{**CAND, "type": None}])[1] == []


def test_missing_label_is_dropped_with_one_warning(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, ...]] = []

    def fake(*args: str, stdin: str | None = None) -> str:
        calls.append(args)
        if "x" in args:
            raise RuntimeError("gh issue failed: could not add label: 'x' not found")
        return "https://github.com/o/n/issues/1"

    monkeypatch.setattr(rr, "_gh", fake)
    out: Any = rr._create_issue("o/n", "t", ["a", "x"], "b")
    assert out.endswith("/1") and len(calls) == 2
    assert capsys.readouterr().err.count("warning") == 1
