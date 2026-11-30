"""Unit tests for deploy-status decisions and the wait budget arithmetic."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from factory_tools import profile, shipping

HISTORY = ["a", "b", "c"]


def run(
    n: int, sha: str, status: str = "completed", conclusion: str | None = "success",
    branch: str = "main", created: int | None = None, updated: int | None = None,
) -> dict[str, Any]:
    made = n if created is None else created
    return {
        "id": n, "status": status, "conclusion": conclusion, "head_sha": sha,
        "head_branch": branch, "created_at": f"2026-11-29T10:{made:02d}:00Z",
        "updated_at": f"2026-11-29T10:{made if updated is None else updated:02d}:30Z",
    }


def gh(args: list[str]) -> str:
    base, _, head = args[1].rpartition("/")[2].partition("...")
    if base == head:
        status = "identical"
    elif base in HISTORY and head in HISTORY:
        status = "ahead" if HISTORY.index(base) < HISTORY.index(head) else "behind"
    else:
        status = "diverged"
    return json.dumps({"status": status})


def decide(runs: list[dict[str, Any]], sha: str = "a") -> str:
    """Runs are given oldest first; the command reads them newest first."""
    return shipping.decide(reversed(runs), sha, "main", gh)[0]


def test_no_run_is_pending() -> None:
    assert decide([]) == "pending"


def test_newest_completed_run_decides() -> None:
    assert decide([run(1, "a", conclusion="failure"), run(2, "a")]) == "green"
    assert decide([run(1, "a"), run(2, "a", conclusion="failure")]) == "red"


def test_running_run_does_not_take_back_a_green() -> None:
    assert decide([run(1, "a"), run(2, "b", "in_progress", None)]) == "green"


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped"])
def test_cancelled_and_skipped_are_ignored(conclusion: str) -> None:
    assert decide([run(1, "a", conclusion=conclusion)]) == "pending"
    assert decide([run(1, "a"), run(2, "a", conclusion=conclusion)]) == "green"


@pytest.mark.parametrize("conclusion", ["failure", "timed_out", "startup_failure"])
def test_failures_are_red(conclusion: str) -> None:
    assert decide([run(1, "a", conclusion=conclusion)]) == "red"


def test_ancestor_is_checked_with_compare() -> None:
    assert decide([run(1, "b")], "a") == "green"  # a is behind b
    assert decide([run(1, "a")], "b") == "pending"  # run is before the commit
    assert decide([run(1, "x")], "a") == "pending"  # diverged


def test_other_branch_is_ignored() -> None:
    assert decide([run(1, "a", branch="dev")]) == "pending"


def test_a_later_head_counts_only_after_the_floor() -> None:
    floor = datetime(2026, 11, 29, 10, 5, tzinfo=UTC)
    older = [run(1, "b", created=4)]
    later = [run(1, "b", created=5)]
    assert shipping.decide(older, "a", "main", gh, floor)[0] == "pending"
    assert shipping.decide(later, "a", "main", gh, floor)[0] == "green"
    assert shipping.decide(older, "a", "main", gh, shipping.NEVER)[0] == "pending"
    assert shipping.decide([run(1, "a", created=1)], "a", "main", gh, shipping.NEVER)[0] == "green"


def test_decide_returns_the_completion_of_the_green_run() -> None:
    assert shipping.decide([run(1, "a", updated=3)], "a", "main", gh) == (
        "green", "2026-11-29T10:03:30Z"
    )


def test_red_beats_pending_and_green_needs_all() -> None:
    assert shipping.overall(["pending", "red"]) == "red"
    assert shipping.overall(["green", "pending"]) == "pending"
    assert shipping.overall(["green", "green"]) == "green"


def test_runs_are_paged_until_the_decisive_one() -> None:
    pages: list[str] = []

    def fake(args: list[str]) -> str:
        pages.append(args[1])
        page = int(args[1].rsplit("page=", 1)[1])
        found = [run(i, "c", conclusion="cancelled") for i in range(100)] if page == 1 else [
            run(1, "a")
        ]
        return json.dumps({"workflow_runs": found})

    got = list(shipping._runs(fake, 7, "main"))
    assert len(got) == 101 and len(pages) == 2 and "workflows/7/runs" in pages[0]


def test_status_without_deploy_ignores_it() -> None:
    def fake(args: list[str]) -> str:
        path = args[1]
        if path == "repos/{owner}/{repo}":
            return json.dumps({"default_branch": "main"})
        if path.endswith("actions/workflows"):
            return json.dumps({"workflows": [{"id": 1, "name": "CI"}]})
        if "/runs?" in path:
            return json.dumps({"workflow_runs": [run(1, "a")]})
        return gh(args)

    assert shipping.status("a", "CI", None, fake) == ("green", {"ci": "green"})
    verdict, per = shipping.status("a", "CI", "Deploy", fake)  # no such workflow: pending
    assert (verdict, per) == ("pending", {"ci": "green", "deploy": "pending"})


def test_ship_defaults_and_validation(tmp_path: Any) -> None:
    f = tmp_path / "f.yaml"
    f.write_text('methodology: "0.1"\n', encoding="utf-8")
    prof, _ = profile.load_profile(f)
    assert prof is not None and prof.ship == profile.Ship("CI", None)
    f.write_text('methodology: "0.1"\nship:\n  deploy: Ship\n', encoding="utf-8")
    prof, _ = profile.load_profile(f)
    assert prof is not None and prof.ship == profile.Ship("CI", "Ship")


S = "2026-11-29T08:00:00Z"


def at(minutes: int) -> str:
    return f"2026-11-29T{8 + minutes // 60:02d}:{minutes % 60:02d}:00Z"


@pytest.mark.parametrize(
    "elapsed, expected, word",
    [(74, 20, "wait"), (75, 20, "stop"), (65, 45, "wait"), (66, 45, "stop"), (0, 111, "stop")],
)
def test_budget_arithmetic(elapsed: int, expected: int, word: str) -> None:
    assert shipping.budget(S, at(elapsed), expected, 75, 110) == word


@pytest.mark.parametrize(
    "start, now",
    [("nope", at(1)), (S, "2026-11-29T07:00:00Z"), ("2026-11-29T08:00:00", at(1))],
)
def test_budget_bad_input_raises(start: str, now: str) -> None:
    with pytest.raises(ValueError):
        shipping.budget(start, now, 10, 75, 110)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_budget_non_finite_minutes_raise(bad: float) -> None:
    with pytest.raises(ValueError):
        shipping.budget(S, at(1), bad, 75, 110)
