"""Unit tests for the flake candidate count of ``retro collect`` (D140, amended by D156)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest

from factory_tools import retro, retro_collect


def run(rid: int, conclusion: str, hour: int, attempt: int = 1, sha: str = "s1") -> dict[str, Any]:
    return {
        "databaseId": rid, "workflowName": "CI", "headSha": sha, "conclusion": conclusion,
        "createdAt": f"2026-11-25T{hour:02d}:00:00Z", "attempt": attempt,
    }  # fmt: skip


def answer(table: dict[int, str | None], reads: list[str]) -> Callable[..., Any]:
    def gh(*args: str) -> Any:
        reads.append(args[1])
        rid = int(args[1].split("/")[5])
        if table.get(rid) is None:
            raise retro.NoVerdict("gh api failed")
        return {"conclusion": table[rid]}

    return gh


@pytest.mark.parametrize(
    ("before", "expected"),
    [("failure", 1), ("success", 0), ("cancelled", 0), (None, 1)],
)
def test_a_green_rerun_counts_by_its_earlier_attempt(
    monkeypatch: pytest.MonkeyPatch, before: str | None, expected: int
) -> None:
    reads: list[str] = []
    monkeypatch.setattr(retro_collect, "_gh", answer({1: before}, reads))
    assert retro_collect._flakes("o/r", [run(1, "success", 9, attempt=3)]) == expected
    assert reads == ["repos/o/r/actions/runs/1/attempts/2"]


def test_a_later_failed_run_cancels_the_candidate_without_a_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reads: list[str] = []
    monkeypatch.setattr(retro_collect, "_gh", answer({1: "failure"}, reads))
    runs = [run(1, "success", 9, attempt=2), run(2, "failure", 10)]
    assert retro_collect._flakes("o/r", runs) == 0
    assert reads == []


def test_a_pair_that_is_red_then_green_needs_no_read(monkeypatch: pytest.MonkeyPatch) -> None:
    reads: list[str] = []
    monkeypatch.setattr(retro_collect, "_gh", answer({}, reads))
    runs = [run(1, "failure", 8), run(2, "success", 9, attempt=2)]
    assert retro_collect._flakes("o/r", runs) == 1
    assert reads == []


def test_list_runs_and_merged_join_days_by_run_id(monkeypatch: pytest.MonkeyPatch) -> None:
    days = {"2026-11-24": [{"databaseId": 1}], "2026-11-25": [{"databaseId": 1}, {"databaseId": 2}]}

    def gh(*args: str) -> Any:
        return days[args[args.index("--created") + 1]]

    monkeypatch.setattr(retro_collect, "_gh", gh)
    per_day = retro_collect.list_runs("o/r", [date(2026, 11, 24), date(2026, 11, 25)], "databaseId")
    assert [len(d) for d in per_day] == [1, 2]
    assert [r["databaseId"] for r in retro_collect.merged(per_day)] == [1, 2]
