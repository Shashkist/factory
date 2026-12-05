import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from factory_tools import flaky, retro_report


def run(rid: int, wf: str, sha: str, at: str, branch: str = "f/x") -> dict[str, Any]:
    return {"databaseId": rid, "workflowName": wf, "headSha": sha, "headBranch": branch,
            "createdAt": at, "conclusion": "failure"}  # fmt: skip


def job(conclusion: str, name: str = "test") -> list[dict[str, Any]]:
    return [{"name": name, "conclusion": conclusion}]


def test_candidate_groups_need_two_runs_and_an_early_failure() -> None:
    runs = [
        run(1, "CI", "a", "2026-11-22T10:00:00Z"),
        run(2, "CI", "a", "2026-11-22T11:00:00Z"),
        run(3, "CI", "b", "2026-11-22T10:00:00Z"),
    ]
    assert list(flaky.candidate_groups(runs)) == [("CI", "a", "None")]


def test_fail_then_pass_is_a_flake_and_the_reverse_is_not() -> None:
    runs = [run(1, "CI", "a", "2026-11-22T10:00:00Z"), run(2, "CI", "a", "2026-11-22T11:00:00Z")]
    groups = flaky.candidate_groups(runs)
    got = flaky.find_flakes(groups, {(1, 1): job("failure"), (2, 1): job("success")})
    assert got["CI / test"][0].runs == [1, 2]
    assert flaky.find_flakes(groups, {(1, 1): job("success"), (2, 1): job("failure")}) == {}


def test_a_deploy_workflow_or_main_blocks() -> None:
    deploy = [run(1, "Deploy", "a", "t1"), run(2, "Deploy", "a", "t2")]
    main = [run(3, "CI", "b", "t1", "main"), run(4, "CI", "b", "t2", "main")]
    jobs = {(1, 1): job("failure"), (2, 1): job("success")}
    jobs |= {(3, 1): job("failure"), (4, 1): job("success")}
    groups = flaky.candidate_groups(deploy + main)
    got = flaky.find_flakes(groups, jobs)
    assert got["Deploy / test"][0].blocked and got["CI / test"][0].blocked
    renamed = flaky.find_flakes(groups, jobs, "Ship")
    assert not renamed["Deploy / test"][0].blocked and renamed["CI / test"][0].blocked


def test_decide_threshold_priority_exists_and_quarantine() -> None:
    f = flaky.Flake
    found = {
        "A": [f([1, 2]), f([3, 4], True)],
        "B": [f([5, 6]), f([7, 8])],
        "C": [f([9, 10])],
    }
    got = {t["test"]: t for t in flaky.decide(found, {"flaky: B": 7}, "m")}
    assert got["A"]["priority"] == "p1" and got["A"]["action"] == "open"
    assert got["A"]["quarantined"] is True
    assert got["B"]["action"] == "exists" and got["B"]["issue"] == 7
    assert got["B"]["priority"] == "p2"
    assert got["C"]["action"] == "none" and got["C"]["quarantined"] is False
    assert flaky.decide(found, {}, None)[0]["quarantined"] is False


def test_issue_body_names_runs_and_marker_only() -> None:
    entry = {"test": "CI / test", "flakes": 2, "blocked": True}
    body = flaky.issue_body(entry, [flaky.Flake([1, 2]), flaky.Flake([], False, 40)], "lf_q")
    assert "runs 1 (failed), 2 (passed)" in body and "incident #40" in body
    assert "lf_q" in body and "Test: CI / test" in body
    assert "lf_q" not in flaky.issue_body(entry, [], None)


def test_report_section_without_scan_and_with_scan() -> None:
    assert retro_report._flaky_lines({}) == ["Not yet automated."]
    scan = {"tests": [{"test": "CI / t", "flakes": 3, "issue": 9}, {"test": "X", "flakes": 1}]}
    assert retro_report._flaky_lines({"flaky": scan}) == [
        "- CI / t: 3 flakes, #9",
        "- X: 1 flakes",
    ]


def test_a_rerun_run_is_one_entry_per_attempt_and_a_candidate_alone() -> None:
    r = run(1, "CI", "a", "2026-11-22T10:00:00Z") | {"attempt": 3, "conclusion": "success"}
    groups = flaky.candidate_groups([r])
    entries = groups[("CI", "a", "None")]
    assert [e["attempt"] for e in entries] == [1, 2, 3]
    assert [e["conclusion"] for e in entries] == [None, None, "success"]
    jobs = {(1, 1): job("failure"), (1, 2): job("failure"), (1, 3): job("success")}
    assert flaky.find_flakes(groups, jobs)["CI / test"][0].runs == [1, 1]
    jobs = {(1, 1): job("success"), (1, 2): job("failure"), (1, 3): job("failure")}
    assert flaky.find_flakes(groups, jobs) == {}


def test_test_names_are_scrubbed_and_capped() -> None:
    assert flaky._name("CI / " + "x" * 300) == ("CI / " + "x" * 300)[: flaky.NAME_MAX]
    assert "ghp_" not in flaky._name("CI / ghp_" + "a" * 36)


def timed(name: str, concl: str, start: str, end: str) -> dict[str, Any]:
    return {"name": name, "conclusion": concl, "startedAt": f"2026-11-22T{start}:00Z",
            "completedAt": f"2026-11-22T{end}:00Z"}  # fmt: skip


def test_a_gate_failing_after_a_job_is_skipped_but_not_when_overlapping_or_alone() -> None:
    runs = [run(1, "CI", "a", "t1"), run(2, "CI", "a", "t2")]
    groups = flaky.candidate_groups(runs)
    green = [
        timed("shard", "success", "10:00", "10:05"),
        timed("gate", "success", "10:06", "10:07"),
    ]

    def names(first: list[dict[str, Any]]) -> set[str]:
        return set(flaky.find_flakes(groups, {(1, 1): first, (2, 1): green}))

    after = [
        timed("shard", "failure", "09:00", "09:05"),
        timed("gate", "failure", "09:05", "09:06"),
    ]
    assert names(after) == {"CI / shard"}
    side = [timed("shard", "failure", "09:00", "09:05"), timed("gate", "failure", "09:04", "09:06")]
    assert names(side) == {"CI / shard", "CI / gate"}
    alone = [
        timed("shard", "success", "09:00", "09:05"),
        timed("gate", "failure", "09:06", "09:07"),
    ]
    assert names(alone) == {"CI / gate"}
    bare = [{"name": "shard", "conclusion": "failure"}, {"name": "gate", "conclusion": "failure"}]
    assert names(bare) == {"CI / shard", "CI / gate"}


def test_a_success_after_a_failure_is_never_dropped_as_a_repeat() -> None:
    late_ok = [timed("a", "failure", "09:00", "09:01"), timed("b", "success", "09:02", "09:03")]
    assert not flaky._repeats(late_ok[1], late_ok)
    assert flaky._repeats(timed("b", "failure", "09:02", "09:03"), late_ok)


def test_the_deployed_sha_comes_from_the_title_of_a_workflow_run_only() -> None:
    wr = run(1, "Deploy", "head", "t") | {"event": "workflow_run"}
    assert flaky._sha(wr | {"displayTitle": "Deploy abc1234 now"}) == "abc1234"
    assert flaky._sha(wr | {"displayTitle": "Deploy ABCDEF1 and 1234567"}) == "ABCDEF1"
    assert flaky._sha(wr | {"displayTitle": "Deploy abc123"}) == "head"  # 6 hex digits
    assert flaky._sha(wr | {"displayTitle": "Deploy abc1234xyz"}) == "head"  # not a whole word
    assert flaky._sha(wr | {"displayTitle": "x" + "a" * 41}) == "head"
    assert flaky._sha(wr | {"displayTitle": None}) == "head"
    assert flaky._sha(wr | {"event": "push", "displayTitle": "Deploy abc1234"}) == "head"


def test_groups_are_split_by_event_and_by_deployed_sha() -> None:
    a = run(1, "CI", "s", "t1") | {"event": "pull_request"}
    b = run(2, "CI", "s", "t2") | {"event": "push"}
    assert flaky.candidate_groups([a, b]) == {}
    d1 = run(3, "Deploy", "h1", "t1") | {"event": "workflow_run", "displayTitle": "D abc1234"}
    d2 = run(4, "Deploy", "h2", "t2") | {"event": "workflow_run", "displayTitle": "D abc1234"}
    assert list(flaky.candidate_groups([d1, d2])) == [("Deploy", "abc1234", "workflow_run")]


def test_the_default_branch_replaces_main_for_blocking() -> None:
    runs = [run(1, "CI", "a", "t1", "trunk"), run(2, "CI", "a", "t2", "trunk")]
    jobs = {(1, 1): job("failure"), (2, 1): job("success")}
    groups = flaky.candidate_groups(runs)
    assert flaky.find_flakes(groups, jobs, default_branch="trunk")["CI / test"][0].blocked
    assert not flaky.find_flakes(groups, jobs)["CI / test"][0].blocked


def test_the_default_branch_is_read_and_falls_back_to_main(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        flaky.retro_collect, "_gh", lambda *a: {"defaultBranchRef": {"name": "trunk"}}
    )
    assert flaky._default_branch("o/n") == "trunk"
    monkeypatch.setattr(flaky.retro_collect, "_gh", lambda *a: {"defaultBranchRef": None})
    assert flaky._default_branch("o/n") == "main"

    def boom(*a: str) -> Any:
        raise flaky.retro.NoVerdict("down")

    monkeypatch.setattr(flaky.retro_collect, "_gh", boom)
    assert flaky._default_branch("o/n") == "main"
    assert "default branch unread" in capsys.readouterr().err


def test_the_scan_searches_open_issues_by_title_and_skips_an_incident_of_a_counted_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    runs = [
        run(1, "CI", "a", "2026-11-22T10:00:00Z") | {"event": "push"},
        run(2, "CI", "a", "2026-11-22T11:00:00Z") | {"event": "push"},
    ]
    inc = {
        "number": 9,
        "closedAt": "2026-11-23T00:00:00Z",
        "body": "x /actions/runs/1\nTest: CI / test",
    }

    def gh(*a: str) -> Any:
        calls.append(a)
        if a[:2] == ("repo", "view"):
            return {"defaultBranchRef": {"name": "main"}}
        if a[:2] == ("run", "list"):
            return runs
        if a[:2] == ("run", "view"):
            return {"jobs": job("failure" if a[2] == "1" else "success")}
        return [inc] if "closed" in a else []

    monkeypatch.setattr(flaky.retro_collect, "_gh", gh)
    out = flaky.scan("o/n", date(2026, 11, 20), date(2026, 12, 1), None, True)
    assert out["tests"][0]["flakes"] == 1 and out["retro_actions"] == []
    (opened,) = [c for c in calls if c[:2] == ("issue", "list") and "open" in c]
    assert opened[opened.index("--search") + 1] == 'in:title "flaky:"'


def retros(folder: Path, *days: str, status: str = "complete") -> Path:
    folder.mkdir(parents=True)
    for d in days:
        (folder / f"{d}.md").write_text(f"# R\n\nstatus: {status}\n", encoding="utf-8")
    return folder


def quarantine_issue(
    created: str = "2026-10-01T09:00:00Z", body: str = "uses `m`"
) -> dict[str, Any]:
    return {"title": "flaky: CI / t", "createdAt": created, "body": body}


def test_a_quarantine_is_raised_after_two_complete_retros(tmp_path: Path) -> None:
    folder = retros(tmp_path / "r", "2026-09-01", "2026-09-02", "2026-10-03")
    assert flaky.aged_quarantines([quarantine_issue()], "m", folder) == []
    folder = retros(tmp_path / "r2", "2026-09-01", "2026-10-02", "2026-10-03", "2026-10-04")
    (action,) = flaky.aged_quarantines([quarantine_issue()], "m", folder)
    assert "CI / t" in action["title"] and action["priority"] == "p1"
    assert action["verify_by"] == "ci.flake_candidates <= 0"
    json.dumps(action)


def test_a_quarantine_needs_the_marker_the_key_complete_retros_and_a_flaky_title(
    tmp_path: Path,
) -> None:
    folder = retros(tmp_path / "r", "2026-10-02", "2026-10-03")
    assert flaky.aged_quarantines([quarantine_issue()], None, folder) == []
    assert flaky.aged_quarantines([quarantine_issue()], "m", None) == []
    assert flaky.aged_quarantines([quarantine_issue(body="nothing")], "m", folder) == []
    other = quarantine_issue() | {"title": "Task"}
    assert flaky.aged_quarantines([other], "m", folder) == []
    assert flaky.aged_quarantines([quarantine_issue("bad date")], "m", folder) == []
    unfinished = retros(tmp_path / "u", "2026-10-02", "2026-10-03", status="unfinished")
    assert flaky.aged_quarantines([quarantine_issue()], "m", unfinished) == []
    assert flaky.aged_quarantines([quarantine_issue()], "m", tmp_path / "missing") == []
    same_day = quarantine_issue("2026-10-03T09:00:00Z")
    assert flaky.aged_quarantines([same_day], "m", folder) == []
