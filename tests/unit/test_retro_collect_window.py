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
