from __future__ import annotations

from typing import Any

from factory_tools.dashboard.health import arrow, health, values


def facts(rounds=(1, 3), red=6, runs=20, lessons=None) -> dict[str, Any]:
    f: dict[str, Any] = {
        "prs": {"items": [{"review_rounds": r} for r in rounds]},
        "ci": {"runs": runs, "red_runs_on_main": red, "flake_candidates": 1},
        "passes": {"timeouts": 2},
        "issues": {"lead_time_hours": {"median": 12}},
        "previous_retro": {"actions_open": 4},
    }
    if lessons:
        f["lessons"] = lessons
    return f


def test_values_follow_d128():
    v = values(facts(lessons={"open": 5, "enforced": 7}))
    assert v == {"rounds": 2.0, "red": 30.0, "timeouts": 2.0, "flakes": 1.0, "lead": 12.0,
                 "actions": 4.0, "lopen": 5.0, "lenf": 7.0}


def test_a_missing_lessons_key_gives_none_on_the_two_lesson_tiles():
    v = values(facts())
    assert v["lopen"] is None and v["lenf"] is None
    assert v["rounds"] == 2.0


def test_zero_runs_and_no_prs_give_none_not_an_error():
    v = values(facts(rounds=(), runs=0))
    assert v["red"] is None and v["rounds"] is None


def test_garbage_values_are_none():
    assert values({"ci": "x", "prs": {"items": "y"}, "passes": {"timeouts": True}}) == {
        k: None for k in values({})}


def test_arrow():
    assert arrow(2, 1) == "up"
    assert arrow(1, 2) == "down"
    assert arrow(2, 2) == "flat"
    assert arrow(None, 2) is None
    assert arrow(2, None) is None


def test_health_uses_the_last_two_retros_and_none_for_no_retro():
    assert health([]) is None
    one = health([facts()])
    assert one is not None and one["tiles"]["flakes"] == {"value": 1.0, "trend": None}
    two = health([facts(red=2), facts(red=6)])
    assert two is not None
    assert two["tiles"]["red"] == {"value": 30.0, "trend": "up"}
    assert two["tiles"]["timeouts"]["trend"] == "flat"
    assert two["tiles"]["lopen"] == {"value": None, "trend": None}
