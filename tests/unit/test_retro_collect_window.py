from datetime import date
from typing import Any

import pytest

from factory_tools import retro_collect as rc


def test_window_lists_every_day_and_the_search_range() -> None:
    w = rc.Window(date(2026, 11, 30), date(2026, 12, 2))
    assert w.days == [date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2)]
    assert (w.first, w.last) == ("2026-11-30", "2026-12-02")


def test_listing_is_capped_only_at_the_limit() -> None:
    assert not rc._capped([{}] * 999)
    assert rc._capped([{}] * 1000)


def test_search_passes_qualifier_and_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, ...]] = []

    def fake(*args: str) -> list[dict[str, Any]]:
        seen.append(args)
        return [{"number": 1}]

    monkeypatch.setattr(rc, "_gh", fake)
    assert rc._search("pr", "list", search="merged:a..b") == [{"number": 1}]
    assert seen == [("pr", "list", "--search", "merged:a..b", "--limit", "1000")]


def test_ci_lists_per_day_dedupes_and_flags_a_capped_day(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(n: int, day: str) -> dict[str, Any]:
        return {"databaseId": n, "workflowName": "CI", "headSha": "s", "headBranch": "main",
                "conclusion": "success", "createdAt": f"{day}T01:00:00Z"}  # fmt: skip

    full = [run(n, "2026-12-01") for n in range(1000)]
    calls: list[tuple[str, ...]] = []

    def fake(*args: str) -> Any:
        calls.append(args)
        if args[:2] == ("run", "view"):
            return {"jobs": []}
        return full if "2026-12-01" in args else [run(5000, "2026-11-30"), full[0]]

    monkeypatch.setattr(rc, "_gh", fake)
    ci = rc._ci("o/r", rc.Window(date(2026, 11, 30), date(2026, 12, 1)))
    assert ci["runs"] == 1001
    assert ci["runs_capped"] is True
    created = [c[c.index("--created") + 1] for c in calls if "--created" in c]
    assert created == ["2026-11-30", "2026-12-01"]


def test_booleans_render_in_the_table() -> None:
    _, md = rc.render({"ci": {"runs_capped": False, "x": True}})
    assert "| ci.runs_capped | false |" in md and "| ci.x | true |" in md


def _report(tmp_path: Any) -> Any:
    folder = tmp_path / "docs" / "factory" / "retros"
    folder.mkdir(parents=True)
    (folder / "2026-11-20.md").write_text(
        "status: complete\n\n- #1 cut flakes. Verify by: ci.flake_candidates <= 1\n",
        encoding="utf-8",
    )
    return folder


def test_action_state_is_read_when_the_listings_miss_the_issue(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    folder = _report(tmp_path)
    monkeypatch.setattr(rc.retro, "_status", lambda p: "complete")
    seen: list[tuple[str, ...]] = []

    def fake(*args: str) -> Any:
        seen.append(args)
        return {"state": "CLOSED"}

    monkeypatch.setattr(rc, "_gh", fake)
    _, actions = rc._previous(folder, date(2026, 12, 1), {}, lambda r, n: rc._state(r, n), "o/r")
    assert actions[0]["state"] == "closed"
    assert seen == [("issue", "view", "1", "-R", "o/r", "--json", "state")]


def test_listed_action_state_needs_no_view(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = _report(tmp_path)
    monkeypatch.setattr(rc.retro, "_status", lambda p: "complete")

    def boom(r: str, n: int) -> str:
        raise AssertionError("viewed")

    _, actions = rc._previous(folder, date(2026, 12, 1), {1: "open"}, boom)
    assert actions[0]["state"] == "open"


def test_failed_issue_view_stays_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: str) -> Any:
        raise rc.retro.NoVerdict("gh issue view failed")

    monkeypatch.setattr(rc, "_gh", fail)
    assert rc._state("o/r", 1) == "unknown"
