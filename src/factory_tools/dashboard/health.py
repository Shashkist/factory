"""The Health tile row: eight values and trend arrows from the committed retro facts (D128)."""

from __future__ import annotations

import math
from typing import Any

TILES = ("rounds", "red", "timeouts", "flakes", "lead", "actions", "lopen", "lenf")


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return _finite(number)


def _finite(number: float | None) -> float | None:
    return number if number is not None and math.isfinite(number) else None


def _dig(facts: dict[str, Any], *path: str) -> float | None:
    node: Any = facts
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return _num(node)


def _rounds(facts: dict[str, Any]) -> float | None:
    prs = facts.get("prs")
    items = prs.get("items") if isinstance(prs, dict) else None
    if not isinstance(items, list):
        return None
    rounds = [r for r in (_num(i.get("review_rounds")) for i in items if isinstance(i, dict))
              if r is not None]
    return sum(rounds) / len(rounds) if rounds else None


def _red(facts: dict[str, Any]) -> float | None:
    red = _dig(facts, "ci", "red_runs_on_main")
    ci = facts.get("ci")
    key = "runs_on_main" if isinstance(ci, dict) and "runs_on_main" in ci else "runs"
    runs = _dig(facts, "ci", key)   # older facts without runs_on_main: all runs
    if red is None or not runs:
        return None
    return red / runs * 100


def values(facts: dict[str, Any]) -> dict[str, float | None]:
    """The eight tile values of one retro's facts; None where a number cannot be told.
    A computed value that overflows (a huge sum or ratio) is missing too, never infinite."""
    raw = {
        "rounds": _rounds(facts),
        "red": _red(facts),
        "timeouts": _dig(facts, "passes", "timeouts"),
        "flakes": _dig(facts, "ci", "flake_candidates"),
        "lead": _dig(facts, "issues", "lead_time_hours", "median"),
        "actions": _dig(facts, "previous_retro", "actions_open"),
        "lopen": _dig(facts, "lessons", "open"),
        "lenf": _dig(facts, "lessons", "enforced"),
    }
    return {key: _finite(v) for key, v in raw.items()}


def arrow(new: float | None, old: float | None) -> str | None:
    """Which way the number moved (not whether that is good); None when either is unknown."""
    if new is None or old is None:
        return None
    return "up" if new > old else "down" if new < old else "flat"


def health(retros: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The row for retro facts, oldest first; None with no facts. Numbers only."""
    if not retros:
        return None
    new = values(retros[-1])
    old = values(retros[-2]) if len(retros) > 1 else {}
    tiles = {}
    for key in TILES:
        v = new[key]
        tiles[key] = {
            "value": None if v is None else round(v, 1),
            "trend": arrow(v, old.get(key)),
        }
    return {"tiles": tiles}
