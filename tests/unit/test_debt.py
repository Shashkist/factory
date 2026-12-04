import json
from typing import Any

import pytest

from factory_tools import debt, profile


@pytest.mark.parametrize(
    "title,labels,expected",
    [
        ("Plain", [], False),
        ("Plain", ["type:debt"], True),
        ("Plain", ["tech-debt"], False),
        ("Nits (review of #346)", [], True),
        ("Nits (FROM #12)", [], True),
        ("Layers (from AI-DLC rules)", [], False),
        ("Broken (from #12", [], False),
        ("Maybe (from #)", [], False),
    ],
)
def test_is_debt(title: str, labels: list[str], expected: bool) -> None:
    assert debt.is_debt(title, labels) is expected


def test_is_debt_custom_label() -> None:
    assert debt.is_debt("x", ["tech-debt"], "tech-debt")


def _closed(
    reason: str, at: str, title: str = "t", labels: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "stateReason": reason,
        "closedAt": at,
        "title": title,
        "labels": [{"name": n} for n in labels],
    }


def test_since_last_debt_counts_newest_first_until_a_debt_closure() -> None:
    rows = [
        _closed("COMPLETED", "2026-11-01T00:00:00Z"),
        _closed("COMPLETED", "2026-11-03T00:00:00Z"),
        _closed("NOT_PLANNED", "2026-11-04T00:00:00Z", labels=("type:debt",)),
        _closed("COMPLETED", "2026-11-02T00:00:00Z", labels=("type:debt",)),
    ]
    assert debt.since_last_debt(rows, "type:debt") == 1


def test_claims_since_debt_adds_live_claims_and_a_debt_claim_resets() -> None:
    closed = [_closed("COMPLETED", "2026-11-01T00:00:00Z")]
    views = {"5": {"title": "A", "labels": []}, "6": {"title": "B (from #1)", "labels": []}}

    def run(args: list[str]) -> str:
        if args[:2] == ["issue", "list"]:
            return json.dumps(closed)
        return json.dumps(views[args[2]])

    row5 = {"repo": "o/r", "number": 5}
    row6 = {"repo": "o/r", "number": 6}
    assert debt.claims_since_debt(["o/r"], [row5], "type:debt", run) == 2
    assert debt.claims_since_debt(["o/r"], [row5, row6], "type:debt", run) == 0


def test_claims_since_debt_raises_when_a_list_cannot_be_read() -> None:
    def run(args: list[str]) -> str:
        raise RuntimeError("down")

    with pytest.raises(RuntimeError, match="o/r"):
        debt.claims_since_debt(["o/r"], [], "type:debt", run)


def test_parse_debt() -> None:
    assert profile.parse_debt({}) == (profile.Debt(), [])
    assert profile.parse_debt({"every_nth_claim": 3})[0] == profile.Debt(3, 21)
    got, problems = profile.parse_debt(5)
    assert got is None and "mapping" in problems[0].message
    got, problems = profile.parse_debt({"max_age_days": True})
    assert got is None and problems[0].path == "debt.max_age_days"
