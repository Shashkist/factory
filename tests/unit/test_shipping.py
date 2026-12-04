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
        if "actions/workflows?" in path:
            return json.dumps({"workflows": [{"id": 1, "name": "CI"}]})
        if "/runs?" in path:
            return json.dumps({"workflow_runs": [run(1, "a")]})
        return gh(args)

    assert shipping.status("a", "CI", None, fake) == ("green", {"ci": "green"})
    with pytest.raises(RuntimeError, match="workflow Deploy not found"):
        shipping.status("a", "CI", "Deploy", fake)


def test_an_older_completed_run_after_a_running_one_is_one_compare_and_pending() -> None:
    compares: list[str] = []

    def counting(args: list[str]) -> str:
        compares.append(args[1])
        return gh(args)

    runs = [run(2, "b", "in_progress", None), run(1, "a")]  # newest first
    assert shipping.decide(runs, "b", "main", counting)[0] == "pending"
    assert len(compares) == 1


def test_a_failed_pull_request_run_on_main_is_ignored() -> None:
    failed = {**run(2, "a", conclusion="failure"), "event": "pull_request"}
    assert shipping.decide([failed, run(1, "a")], "a", "main", gh)[0] == "green"


def test_a_fork_s_run_is_ignored() -> None:
    fork = {**run(2, "a", conclusion="failure"), "head_repository": {"full_name": "x/fork"}}
    own = {**run(1, "a"), "head_repository": {"full_name": "Own/Repo"}}
    assert shipping.decide([fork, own], "a", "main", gh, repo="own/repo")[0] == "green"
    assert shipping.decide([fork], "a", "main", gh, repo="own/repo")[0] == "pending"
    assert shipping.decide([run(1, "a")], "a", "main", gh, repo="own/repo")[0] == "pending"


def deploy(n: int, sha: str, created: int) -> dict[str, Any]:
    return {**run(n, sha, created=created), "event": "workflow_run"}


def test_a_workflow_run_deploy_needs_the_ci_before_it_green() -> None:
    ci = [run(5, "b", "in_progress", None, created=3), run(1, "a", created=1, updated=2)]
    # newest CI before the Deploy (created at 4) is still running: it does not count
    assert shipping.decide([deploy(9, "a", 4)], "a", "main", gh, ci_runs=ci)[0] == "pending"
    done = [run(5, "b", created=3, updated=3), *ci[1:]]
    assert shipping.decide([deploy(9, "b", 4)], "a", "main", gh, ci_runs=done)[0] == "green"
    # a CI run created after the Deploy is irrelevant; with none before it nothing counts
    assert shipping.decide([deploy(9, "a", 4)], "a", "main", gh, ci_runs=[run(7, "a", created=6)])[
        0
    ] == "pending"


def test_a_ci_at_an_older_commit_does_not_license_a_deploy() -> None:
    ci = [run(1, "a", created=1, updated=2)]
    assert shipping.decide([deploy(9, "b", 4)], "b", "main", gh, ci_runs=ci)[0] == "pending"


def test_a_pending_deploy_with_older_deploys_is_one_compare_not_one_per_deploy() -> None:
    compares: list[str] = []

    def counting(args: list[str]) -> str:
        compares.append(args[1])
        return gh(args)

    ci = [run(1, "a", created=1, updated=2)]  # at an older commit than the asked one
    older = [deploy(100 - i, "a", 10 + i) for i in range(50)]  # older commits' Deploys
    newest_first = [run(200, "b", "in_progress", None, created=5), *older]
    assert shipping.decide(newest_first, "b", "main", counting, ci_runs=ci)[0] == "pending"
    assert len(compares) <= 2


def test_a_stale_rerun_deploy_is_skipped_and_the_older_deploy_decides() -> None:
    # CI of "a" (created 1) and of "b" (created 3, green at 4); then "a"'s CI is rerun (done at 20)
    ci = [run(3, "b", created=3, updated=4), run(1, "a", created=1, updated=20)]
    own = {**deploy(8, "b", 5), "conclusion": "failure"}
    stale = deploy(9, "b", 21)
    assert shipping.decide([stale, own], "b", "main", gh, ci_runs=ci)[0] == "red"
    assert shipping.decide([stale], "b", "main", gh, ci_runs=ci)[0] == "pending"


def test_a_title_naming_the_asked_commit_counts_when_the_ci_is_stale() -> None:
    a, b, c = "a" * 40, "b" * 40, "c" * 40

    def long_gh(args: list[str]) -> str:
        base, _, head = args[1].rpartition("/")[2].partition("...")
        order = [a, b, c]
        ahead = order.index(base) <= order.index(head)
        return json.dumps({"status": "ahead" if ahead else "behind"})

    ci = [run(3, b, created=3, updated=4), run(1, a, created=1, updated=20)]
    for named, verdict in ((b, "green"), (c, "green"), (a, "pending"), ("short", "pending")):
        d = {**deploy(9, b, 21), "name": "Deploy " + named}
        assert shipping.decide([d], b, "main", long_gh, ci_runs=ci)[0] == verdict


def test_a_titled_stale_deploy_is_decided_by_its_title_and_does_not_read_the_ci_history() -> None:
    a, b = "a" * 40, "b" * 40
    reads: list[int] = []

    def history() -> Any:
        yield run(3, b, created=3, updated=4)
        reads.append(1)  # anything past the newest CI run is the history being read
        yield run(1, a, created=1, updated=20)

    own = {**deploy(8, b, 5), "name": "Deploy " + b, "conclusion": "failure"}
    stale = {**deploy(9, b, 21), "name": "Deploy " + a}

    def long_gh(args: list[str]) -> str:
        return json.dumps({"status": "behind"})

    # the stale Deploy's title names an older commit: skipped, its own failed Deploy decides
    ci = shipping._Memo(history())
    verdict = shipping.decide([stale, own], b, "main", long_gh, ci_runs=ci)[0]
    assert verdict == "red"
    assert reads == []


def test_a_deploy_whose_head_has_no_ci_is_judged_by_the_newest_ci_before_it() -> None:
    fresh = [run(3, "b", created=3, updated=4)]
    assert shipping.decide([deploy(9, "c", 6)], "b", "main", gh, ci_runs=fresh)[0] == "green"
    rerun = [run(3, "b", created=3, updated=4), run(1, "a", created=1, updated=20)]
    assert shipping.decide([deploy(9, "c", 21)], "b", "main", gh, ci_runs=rerun)[0] == "pending"


def test_the_api_full_name_wins_over_the_repo_text() -> None:
    renamed = {**run(1, "a"), "head_repository": {"full_name": "New/Name"}}

    def fake(args: list[str]) -> str:
        path = args[1]
        if path == "repos/{owner}/{repo}":
            return json.dumps({"default_branch": "main", "full_name": "New/Name"})
        if "actions/workflows?" in path:
            return json.dumps({"workflows": [{"id": 1, "name": "CI"}]})
        if "/runs?" in path:
            return json.dumps({"workflow_runs": [renamed]})
        return gh(args)

    assert shipping.status("a", "CI", None, fake, "Old/Name")[0] == "green"


def test_workflows_are_read_100_to_a_page() -> None:
    seen: list[str] = []

    def fake(args: list[str]) -> str:
        seen.append(args[1])
        page = int(args[1].rsplit("page=", 1)[1])
        n = 100 if page == 1 else 1
        return json.dumps({"workflows": [{"id": page * 1000 + i, "name": f"W{page}-{i}"}
                                         for i in range(n)]})

    ids = shipping._workflows(fake)
    assert len(ids) == 101 and all("per_page=100" in p for p in seen) and len(seen) == 2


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


def test_a_title_older_than_the_newest_ci_head_does_not_count() -> None:
    a, b, c = "a" * 40, "b" * 40, "c" * 40

    def long_gh(args: list[str]) -> str:
        base, _, head = args[1].rpartition("/")[2].partition("...")
        order = [a, b, c]
        ahead = order.index(base) <= order.index(head)
        return json.dumps({"status": "ahead" if ahead else "behind"})

    ci = [run(3, c, created=3, updated=4), run(1, a, created=1, updated=20)]
    stale = {**deploy(9, c, 21), "name": "Deploy " + b}  # b is asked, named, but CI had passed c
    assert shipping.decide([stale], b, "main", long_gh, ci_runs=ci)[0] == "pending"
    ok = {**deploy(9, c, 21), "name": "Deploy " + c}
    assert shipping.decide([ok], b, "main", long_gh, ci_runs=ci)[0] == "green"


def test_a_dispatched_deploy_counts_only_for_the_commit_its_title_names_or_an_ancestor() -> None:
    a, b, c = "a" * 40, "b" * 40, "c" * 40
    order = [a, b, c]

    def long_gh(args: list[str]) -> str:
        base, _, head = args[1].rpartition("/")[2].partition("...")
        ahead = order.index(base) <= order.index(head)
        return json.dumps({"status": "ahead" if ahead else "behind"})

    cases = ((c, "green"), (b, "green"), (a, "pending"), (None, "green"), ("short", "green"))
    for named, want in cases:
        d = {**run(9, c, created=9), "event": "workflow_dispatch"}
        d["name"] = "Deploy " + named if named else "Run workflow"
        assert shipping.decide([d], b, "main", long_gh)[0] == want


def test_a_rollback_dispatch_stops_the_scan_over_an_older_green_deploy() -> None:
    a, b, c = "a" * 40, "b" * 40, "c" * 40
    order = [a, b, c]

    def long_gh(args: list[str]) -> str:
        base, _, head = args[1].rpartition("/")[2].partition("...")
        base, head = (next((k for k in order if k.startswith(v)), v) for v in (base, head))
        if base not in order or head not in order:
            raise RuntimeError("gh api failed: HTTP 404")
        if base == head:
            return json.dumps({"status": "identical"})
        ahead = order.index(base) < order.index(head)
        return json.dumps({"status": "ahead" if ahead else "behind"})

    dispatched = {**run(5, c, created=5), "event": "workflow_dispatch"}
    green = run(3, c, created=3)
    cases = ((a, "pending"), (a[:7], "pending"), ("0" * 40, "pending"), (b[:7], "green"))
    for named, want in cases:
        dispatched["name"] = "Deploy " + named
        assert shipping.decide([dispatched, green], b, "main", long_gh)[0] == want, named


def test_a_ci_run_created_after_the_deploy_does_not_make_it_stale() -> None:
    ci = [run(9, "b", created=9, updated=9), run(3, "b", created=3, updated=4)]
    assert shipping.decide([deploy(5, "b", 6)], "b", "main", gh, ci_runs=ci)[0] == "green"
