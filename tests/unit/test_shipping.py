"""Unit tests for deploy-status decisions and the wait budget arithmetic."""

import json
from typing import Any

import pytest

from factory_tools import profile, shipping

HISTORY = ["a", "b", "c"]


def run(
    n: int, wf: str, sha: str, status: str = "completed", conclusion: str | None = "success",
    branch: str = "main",
) -> dict[str, Any]:
    return {
        "id": n, "name": wf, "status": status, "conclusion": conclusion, "head_sha": sha,
        "head_branch": branch, "created_at": f"2026-11-29T10:{n:02d}:00Z",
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
    return shipping.decide(runs, sha, "CI", "main", gh)


def test_no_run_is_pending() -> None:
    assert decide([]) == "pending"


def test_newest_completed_run_decides() -> None:
    assert decide([run(1, "CI", "a", conclusion="failure"), run(2, "CI", "a")]) == "green"
    assert decide([run(1, "CI", "a"), run(2, "CI", "a", conclusion="failure")]) == "red"


def test_running_run_does_not_take_back_a_green() -> None:
    assert decide([run(1, "CI", "a"), run(2, "CI", "b", "in_progress", None)]) == "green"


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped"])
def test_cancelled_and_skipped_are_ignored(conclusion: str) -> None:
    assert decide([run(1, "CI", "a", conclusion=conclusion)]) == "pending"
    assert decide([run(1, "CI", "a"), run(2, "CI", "a", conclusion=conclusion)]) == "green"


@pytest.mark.parametrize("conclusion", ["failure", "timed_out", "startup_failure"])
def test_failures_are_red(conclusion: str) -> None:
    assert decide([run(1, "CI", "a", conclusion=conclusion)]) == "red"


def test_ancestor_is_checked_with_compare() -> None:
    assert decide([run(1, "CI", "b")], "a") == "green"  # a is behind b
    assert decide([run(1, "CI", "a")], "b") == "pending"  # run is before the commit
    assert decide([run(1, "CI", "x")], "a") == "pending"  # diverged


def test_other_workflow_and_branch_are_ignored() -> None:
    assert decide([run(1, "Lint", "a"), run(2, "CI", "a", branch="dev")]) == "pending"


def test_red_beats_pending_and_green_needs_all() -> None:
    assert shipping.overall(["pending", "red"]) == "red"
    assert shipping.overall(["green", "pending"]) == "pending"
    assert shipping.overall(["green", "green"]) == "green"


def test_status_without_deploy_ignores_it() -> None:
    def fake(args: list[str]) -> str:
        if args[1] == "repos/{owner}/{repo}":
            return json.dumps({"default_branch": "main"})
        if "actions/runs" in args[1]:
            return json.dumps({"workflow_runs": [run(1, "CI", "a")]})
        return gh(args)

    verdict, per = shipping.status("a", {"ci": "CI", "deploy": None}, fake)
    assert (verdict, per) == ("green", {"ci": "green"})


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
