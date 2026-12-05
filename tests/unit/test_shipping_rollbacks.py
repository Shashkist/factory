"""Unit tests for #275: runs that may have deployed older code keep deploy-status from green."""

import json
from typing import Any

import pytest

from factory_tools import shipping

HISTORY = ["aaaaaaa", "bbbbbbb", "ccccccc"]  # oldest first; "1234567" is diverged


def gh(args: list[str]) -> str:
    base, _, head = args[1].rpartition("/")[2].partition("...")
    if base == head:
        status = "identical"
    elif base in HISTORY and head in HISTORY:
        status = "ahead" if HISTORY.index(base) < HISTORY.index(head) else "behind"
    else:
        status = "diverged"
    return json.dumps({"status": status})


def run(
    n: int, sha: str = "ccccccc", updated: int | None = None, started: int | None = None,
    event: str = "workflow_run", title: str | None = None, status: str = "completed",
    conclusion: str | None = "success", branch: str = "main",
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": n, "status": status, "conclusion": conclusion, "head_sha": sha,
        "head_branch": branch, "event": event, "name": title,
        "created_at": f"2026-11-29T10:{n:02d}:00Z",
        "updated_at": f"2026-11-29T10:{n if updated is None else updated:02d}:30Z",
    }
    if started is not None:
        out["run_started_at"] = f"2026-11-29T10:{started:02d}:00Z"
    return out


def verdict(listing: list[dict[str, Any]], rivals: list[dict[str, Any]] | None = None) -> str:
    """``listing`` is the default branch's runs, newest first; rivals default to the same runs."""
    other = listing if rivals is None else rivals
    return shipping.decide(listing, "ccccccc", "main", gh, rivals=other)[0]


HEAD = run(20, title="Deploy ccccccc")


def rollback(named: str | None, **kw: Any) -> dict[str, Any]:
    title = "Deploy " + named if named else None
    return run(kw.pop("n", 5), event="workflow_dispatch", title=title, **kw)


def test_started_prefers_run_started_at() -> None:
    assert shipping._started(run(1, updated=5, started=3)) == shipping._parse(
        "2026-11-29T10:03:00Z"
    )
    assert shipping._started(run(1, updated=5)) == shipping._parse("2026-11-29T10:05:30Z")


def test_without_rivals_nothing_changes() -> None:
    assert shipping.decide([HEAD], "ccccccc", "main", gh)[0] == "green"


def test_no_rival_is_green() -> None:
    assert verdict([HEAD]) == "green"


@pytest.mark.parametrize("named", ["aaaaaaa", "bbbbbbb", "1234567", "deadbee"])
def test_rerun_rollback_after_the_deploy_began_is_pending(named: str) -> None:
    assert verdict([HEAD, rollback(named, updated=40, started=39)]) == "pending"


def test_rollback_finished_before_the_deploy_began_is_green() -> None:
    assert verdict([HEAD, rollback("aaaaaaa", updated=6)]) == "green"


def test_rerun_of_the_head_deploy_is_green() -> None:
    again = run(20, title="Deploy ccccccc", updated=41, started=40)
    assert verdict([again, rollback("aaaaaaa", updated=31, started=30)]) == "green"


def test_older_workflow_run_deploy_rerun_after_is_pending() -> None:
    old = run(4, sha="bbbbbbb", title="Deploy bbbbbbb", updated=41, started=40)
    assert verdict([HEAD, old]) == "pending"


def test_older_workflow_run_deploy_that_ran_before_is_green() -> None:
    assert verdict([HEAD, run(4, sha="bbbbbbb", title="Deploy bbbbbbb")]) == "green"


@pytest.mark.parametrize("state", ["queued", "in_progress"])
def test_unfinished_older_dispatch_is_pending_even_below_the_deploy(state: str) -> None:
    assert verdict([HEAD, rollback("aaaaaaa", status=state, conclusion=None)]) == "pending"


@pytest.mark.parametrize("named", ["ccccccc", None])
def test_unfinished_dispatch_naming_the_head_or_nothing_is_green(named: str | None) -> None:
    running = rollback(named, n=25, status="in_progress", conclusion=None)
    assert verdict([running, HEAD]) == "green"


def test_cancelled_older_dispatch_after_the_deploy_is_pending() -> None:
    assert verdict([rollback("aaaaaaa", n=25, conclusion="cancelled"), HEAD]) == "pending"


@pytest.mark.parametrize("named", ["ccccccc", None])
def test_cancelled_dispatch_naming_the_head_or_nothing_is_green(named: str | None) -> None:
    assert verdict([rollback(named, n=25, conclusion="cancelled"), HEAD]) == "green"


def test_cancelled_run_that_is_not_a_dispatch_is_judged_by_its_head() -> None:
    older = run(25, sha="aaaaaaa", conclusion="cancelled")
    assert verdict([older, HEAD]) == "pending"
    assert verdict([run(25, conclusion="cancelled"), HEAD]) == "green"


def test_dispatch_from_another_branch_is_pending_when_it_names_older_code() -> None:
    other = rollback("aaaaaaa", n=25, sha="1234567", branch="feature")
    assert verdict([HEAD], [other]) == "pending"


def test_dispatch_from_another_branch_naming_the_head_is_green() -> None:
    other = rollback("ccccccc", n=25, sha="1234567", branch="feature")
    assert verdict([HEAD], [other]) == "green"


def test_other_event_on_another_branch_is_ignored() -> None:
    other = run(25, sha="aaaaaaa", title="Deploy aaaaaaa", branch="feature")
    assert verdict([HEAD], [other]) == "green"


def test_a_forks_run_is_ignored() -> None:
    fork = rollback("aaaaaaa", updated=40, started=39)
    fork["head_repository"] = {"full_name": "someone/else"}
    mine = dict(HEAD, head_repository={"full_name": "me/mine"})
    got = shipping.decide([mine], "ccccccc", "main", gh, repo="me/mine", rivals=[mine, fork])
    assert got[0] == "green"


def test_a_red_verdict_is_left_alone() -> None:
    red = run(20, title="Deploy ccccccc", conclusion="failure")
    assert verdict([red, rollback("aaaaaaa", updated=40, started=39)]) == "red"


def test_runs_lists_every_branch_by_event() -> None:
    seen: list[str] = []

    def fake(args: list[str]) -> str:
        seen.append(args[1])
        return json.dumps({"workflow_runs": []})

    list(shipping._runs(fake, 7, None, "workflow_dispatch"))
    path = "repos/{owner}/{repo}/actions/workflows/7/runs"
    assert seen == [path + "?event=workflow_dispatch&per_page=100&page=1"]


# ---- the one rival predicate (D94 amendment 3)

DONE = run(20, title="Deploy ccccccc", started=21, updated=22)


def rival(candidate: dict[str, Any]) -> bool:
    return shipping._is_rival(candidate, DONE, "ccccccc", "main", None, gh, {})


def test_rival_untitled_dispatch_is_judged_by_head_on_any_branch() -> None:
    assert rival(run(5, "aaaaaaa", event="workflow_dispatch", started=30, branch="topic"))
    assert not rival(run(5, "ccccccc", event="workflow_dispatch", started=30, branch="topic"))


def test_rival_ended_after_the_deploy_ended() -> None:
    assert rival(run(5, "aaaaaaa", started=10, updated=30))
    assert not rival(run(5, "aaaaaaa", started=10, updated=21))


def test_rival_unfinished_counts_and_cancelled_counts() -> None:
    assert rival(run(5, "aaaaaaa", started=10, updated=10, status="queued", conclusion=None))
    assert rival(run(5, "aaaaaaa", started=30, conclusion="cancelled"))


def test_rival_skipped_run_and_the_deploy_itself_are_not() -> None:
    assert not rival(run(5, "aaaaaaa", started=30, conclusion="skipped"))
    assert not rival(run(20, "aaaaaaa", started=30))


def test_rival_other_event_on_another_branch_is_not() -> None:
    assert not rival(run(5, "aaaaaaa", started=30, event="push", branch="topic"))
    assert not rival(run(5, "aaaaaaa", started=30, event="pull_request"))


def test_rival_descendant_is_not_and_diverged_title_is() -> None:
    descendant = run(5, "bbbbbbb", started=30, event="workflow_dispatch", title="Deploy ccccccc")
    assert not rival(descendant)
    assert rival(run(5, "ccccccc", started=30, event="workflow_dispatch", title="Deploy 1234567"))


def test_rival_compares_are_cached_per_commit() -> None:
    known: dict[str, bool] = {}
    calls: list[list[str]] = []

    def counting(args: list[str]) -> str:
        calls.append(args)
        return gh(args)

    for n in (5, 6, 7):
        shipping._is_rival(run(n, "aaaaaaa", started=30), DONE, "ccccccc", "main", None,
                           counting, known)
    assert len(calls) == 1


def test_rival_title_of_a_run_that_is_not_a_dispatch_is_ignored() -> None:
    stale = run(5, "ccccccc", started=30, title="Deploy aaaaaaa")
    assert not rival(stale)
