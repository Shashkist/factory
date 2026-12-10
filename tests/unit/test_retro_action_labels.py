"""Unit tests for the labels `retro actions` puts on an opened issue (#282)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from factory_tools import pick
from factory_tools import retro_report as rr

CAND = {"title": "t", "priority": "p1", "verify_by": "a <= 1"}


def test_own_repo_gets_ready_and_type_defaults() -> None:
    assert rr._issue_labels(CAND, True, {}) == [
        "from:retro", "priority:p1", "status:ready", "type:feature",
    ]  # fmt: skip


def test_other_repo_keeps_only_retro_and_priority() -> None:
    assert rr._issue_labels(CAND, False, {}) == ["from:retro", "priority:p1"]


def test_type_is_looked_up_in_the_profile_map() -> None:
    names = {"ready": "go", "bug": "kind/bug"}
    got = rr._issue_labels({**CAND, "type": "bug"}, True, names)
    assert got[2:] == ["go", "kind/bug"]
    assert rr._issue_labels({**CAND, "type": "chore"}, True, names)[3] == "type:chore"


def test_a_type_prefix_is_not_doubled() -> None:
    assert rr._issue_labels({**CAND, "type": "type:bug"}, True, {})[3] == "type:bug"


def test_names_come_from_the_lenient_reader(tmp_path: Path) -> None:
    prof = tmp_path / "factory.yaml"
    prof.write_text(
        "labels: {ready: ready-to-build, feature: kind/feature}\nlimits: {ci_rounds: 0}\n",
        encoding="utf-8",
    )
    names = pick.read_labels(prof)
    assert rr._issue_labels(CAND, True, names)[2:] == ["ready-to-build", "kind/feature"]
    assert pick.read_labels(tmp_path / "missing.yaml") == {}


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


def test_missing_retro_label_stays_a_failed_create(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(*args: str, stdin: str | None = None) -> str:
        raise RuntimeError("gh issue failed: could not add label: 'from:retro' not found")

    monkeypatch.setattr(rr, "_gh", fake)
    with pytest.raises(RuntimeError):
        rr._create_issue("o/n", "t", ["from:retro", "status:ready"], "b")


def test_other_errors_raise_again(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(*args: str, stdin: str | None = None) -> str:
        raise RuntimeError("gh issue failed: HTTP 502")

    monkeypatch.setattr(rr, "_gh", fake)
    with pytest.raises(RuntimeError):
        rr._create_issue("o/n", "t", ["a"], "b")


def test_fatal_label_fails_the_create_other_stays_a_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake(*args: str, stdin: str | None = None) -> str:
        raise RuntimeError("gh issue failed: could not add label: 'prio/high' not found")

    monkeypatch.setattr(rr, "_gh", fake)
    with pytest.raises(RuntimeError):
        rr._create_issue("o/n", "t", ["from:retro", "prio/high"], "b", ("from:retro", "prio/high"))


def test_priority_label_from_the_profile_only_in_the_own_repo() -> None:
    names = {"p1": "prio/high"}
    assert rr._issue_labels(CAND, True, names)[1] == "prio/high"
    assert rr._issue_labels(CAND, False, names)[1] == "priority:p1"
    assert rr._issue_labels(CAND, True, {})[1] == "priority:p1"


@pytest.mark.parametrize("key", ["ready", "blocked", "p3", "type:in-review"])
def test_type_that_is_a_status_or_priority_key_is_a_problem(key: str) -> None:
    _, bad = rr.parse_candidates([{**CAND, "type": key}])
    assert len(bad) == 1 and "type" in bad[0] and key in bad[0]


def test_debt_type_is_still_a_type() -> None:
    assert rr.parse_candidates([{**CAND, "type": "debt"}])[1] == []


def test_done_and_a_renamed_status_label_are_not_types() -> None:
    assert len(rr.parse_candidates([{**CAND, "type": "done"}])[1]) == 1
    assert len(rr.parse_candidates([{**CAND, "type": "type:done"}])[1]) == 1
    names = {"bug": "status:blocked", "feature": "prio/high", "p1": "prio/high"}
    for kind in ("bug", "feature"):
        assert len(rr.parse_candidates([{**CAND, "type": kind}], names)[1]) == 1
    assert rr.parse_candidates([{**CAND, "type": "chore"}], names)[1] == []


def test_the_default_label_keys_are_split_into_status_priority_and_type_keys() -> None:
    others = set(pick.DEFAULT_LABELS) - {*pick.STATUS_KEYS, *pick.PRIORITY_KEYS}
    assert others == {"incident", "debt"}


def test_a_missing_priority_label_is_fatal_only_in_the_own_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake(*args: str, stdin: str | None = None) -> str:
        if "priority:p1" in args:
            raise RuntimeError("gh issue failed: could not add label: 'priority:p1' not found")
        return "https://github.com/o/n/issues/1"

    monkeypatch.setattr(rr, "_gh", fake)
    labels = rr._issue_labels(CAND, False, {})
    with pytest.raises(RuntimeError):
        rr._create_issue("o/n", "t", labels, "b", ("from:retro", "priority:p1"))
    assert rr._create_issue("o/n", "t", labels, "b", ("from:retro",)).endswith("/1")
