import base64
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


def test_the_default_branch_is_read_and_an_unread_one_is_no_verdict(
    monkeypatch: pytest.MonkeyPatch,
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
    with pytest.raises(flaky.retro.NoVerdict):
        flaky._default_branch("o/n")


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


def test_the_quarantine_age_ignores_future_reports_and_counts_one_retro_a_day(
    tmp_path: Path,
) -> None:
    folder = retros(tmp_path / "r", "2026-10-02", "2026-10-02-2", "2026-12-20")
    today = date(2026, 12, 1)
    assert flaky.aged_quarantines([quarantine_issue()], "m", folder, today) == []
    folder = retros(tmp_path / "r2", "2026-10-02", "2026-10-03", "2026-12-20")
    assert len(flaky.aged_quarantines([quarantine_issue()], "m", folder, today)) == 1


WORKFLOW = """
jobs:
  manager: {}
  docker: {}
  image-term:
    needs: docker
  gate:
    needs: [image-term]
"""


def test_a_gate_is_a_repeat_only_when_it_needs_a_failed_job() -> None:
    g = flaky.graph_of(WORKFLOW)
    assert g is not None
    first = [
        timed("manager", "failure", "10:00", "10:01"),
        timed("docker", "success", "10:02", "10:10"),
        timed("image-term", "failure", "10:11", "10:12"),
    ]
    assert not flaky._repeats(first[2], first, lambda: g)
    both = first[:1] + [timed("docker", "failure", "10:02", "10:10")] + first[2:]
    assert flaky._repeats(both[2], both, lambda: g)  # needs docker, which failed
    chain = [
        timed("docker", "failure", "10:02", "10:10"),
        timed("gate", "failure", "10:20", "10:21"),
    ]
    assert flaky._repeats(chain[1], chain, lambda: g)  # transitively
    assert not flaky._repeats(chain[0], chain, lambda: g)


def test_the_needs_decide_in_find_flakes_and_a_missing_file_falls_back_to_timing() -> None:
    runs = [run(1, "CI", "x", "t1"), run(2, "CI", "x", "t2")]
    groups = flaky.candidate_groups(runs)
    first = [
        timed("manager", "failure", "10:00", "10:01"),
        timed("docker", "success", "10:02", "10:10"),
        timed("image-term", "failure", "10:11", "10:12"),
    ]
    green = [timed(n, "success", "11:00", "11:01") for n in ("manager", "docker", "image-term")]
    jobs = {(1, 1): first, (2, 1): green}
    g = flaky.graph_of(WORKFLOW)
    assert set(flaky.find_flakes(groups, jobs, graph=lambda r: g)) == {
        "CI / manager",
        "CI / image-term",
    }
    assert set(flaky.find_flakes(groups, jobs)) == {"CI / manager"}  # timing: no file
    assert flaky.graph_of("jobs: [") is None and flaky.graph_of("a: 1") is None


def test_a_dispatch_deploy_is_grouped_by_the_sha_in_its_title() -> None:
    disp = {"event": "workflow_dispatch"}
    d = [
        run(1, "Deploy", "z", "t1") | disp | {"displayTitle": "Deploy aaaaaaa"},
        run(2, "Deploy", "z", "t2") | disp | {"displayTitle": "Deploy bbbbbbb"},
    ]
    assert flaky.candidate_groups(d) == {}
    d[1]["displayTitle"] = "Deploy aaaaaaa"
    assert list(flaky.candidate_groups(d)) == [("Deploy", "aaaaaaa", "workflow_dispatch")]
    assert flaky._sha(d[0] | {"displayTitle": "manual run abc1234"}) == "z"


def test_an_incident_is_skipped_only_for_the_test_that_counted_its_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = [
        run(100, "CI", "a", "2026-11-22T10:00:00Z") | {"event": "push"},
        run(101, "CI", "a", "2026-11-22T11:00:00Z") | {"event": "push"},
    ]
    inc = {
        "number": 9,
        "closedAt": "2026-11-23T00:00:00Z",
        "body": "x /actions/runs/100\nTest: CI / B",
    }

    def gh(*a: str) -> Any:
        if a[:2] == ("repo", "view"):
            return {"defaultBranchRef": {"name": "main"}}
        if a[:2] == ("run", "list"):
            return runs
        if a[:2] == ("run", "view"):
            return {"jobs": job("failure" if a[2] == "100" else "success", "A")}
        return [inc] if "closed" in a else []

    monkeypatch.setattr(flaky.retro_collect, "_gh", gh)
    out = flaky.scan("o/n", date(2026, 11, 20), date(2026, 12, 1), None, True)
    assert {t["test"]: t["flakes"] for t in out["tests"]} == {"CI / A": 1, "CI / B": 1}


def test_the_scan_reads_needs_from_the_workflow_file_at_the_run_sha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = [
        run(1, "CI", "x", "2026-11-22T10:00:00Z") | {"event": "push"},
        run(2, "CI", "x", "2026-11-22T11:00:00Z") | {"event": "push"},
    ]
    first = [
        timed("manager", "failure", "10:00", "10:01"),
        timed("docker", "success", "10:02", "10:10"),
        timed("image-term", "failure", "10:11", "10:12"),
    ]
    green = [timed(n, "success", "11:00", "11:01") for n in ("manager", "docker", "image-term")]
    reads: list[tuple[str, ...]] = []

    def gh(*a: str) -> Any:
        reads.append(a)
        if a[:2] == ("repo", "view"):
            return {"defaultBranchRef": {"name": "main"}}
        if a[:2] == ("run", "list"):
            return runs
        if a[:2] == ("run", "view"):
            return {"jobs": first if a[2] == "1" else green}
        if a[0] == "api" and a[1].endswith("/actions/runs/1"):
            return {"path": ".github/workflows/ci.yml"}
        if a[0] == "api" and "/contents/.github/workflows/ci.yml?ref=x" in a[1]:
            return {"content": base64.b64encode(WORKFLOW.encode()).decode()}
        return []

    monkeypatch.setattr(flaky.retro_collect, "_gh", gh)
    out = flaky.scan("o/n", date(2026, 11, 20), date(2026, 12, 1), None, True)
    assert [t["test"] for t in out["tests"]] == ["CI / image-term", "CI / manager"]
    assert sum(1 for c in reads if c[0] == "api" and "/contents/" in c[1]) == 1


CI_SHAPE = """
jobs:
  changes:
    runs-on: ubuntu-latest
  docker:
    name: docker shard ${{ matrix.shard }}
    needs: changes
  docker-gate:
    name: docker
    needs: [changes, docker]
"""

OS_SHAPE = """
jobs:
  test:
    name: Test (${{ matrix.os }})
  test-gate:
    name: Test gate
    needs: test
"""


def scan_with(
    monkeypatch: pytest.MonkeyPatch,
    workflow: str | None,
    first: list[dict[str, Any]],
    green: list[dict[str, Any]],
    shas: tuple[str, ...] = ("x", "y"),
) -> tuple[dict[str, Any], list[tuple[str, ...]]]:
    runs = []
    for n, sha in enumerate(shas):
        runs += [
            run(10 * n + 1, "CI", sha, "2026-11-22T10:00:00Z") | {"event": "push"},
            run(10 * n + 2, "CI", sha, "2026-11-22T11:00:00Z") | {"event": "push"},
        ]
    reads: list[tuple[str, ...]] = []

    def gh(*a: str) -> Any:
        reads.append(a)
        if a[:2] == ("repo", "view"):
            return {"defaultBranchRef": {"name": "main"}}
        if a[:2] == ("run", "list"):
            return runs
        if a[:2] == ("run", "view"):
            return {"jobs": first if int(a[2]) % 10 == 1 else green}
        if a[0] == "api" and "/contents/" in a[1] and workflow is not None:
            return {"content": base64.b64encode(workflow.encode()).decode()}
        if a[0] == "api":
            return {"path": ".github/workflows/ci.yml"} if workflow is not None else None
        return []

    monkeypatch.setattr(flaky.retro_collect, "_gh", gh)
    out = flaky.scan("o/n", date(2026, 11, 20), date(2026, 12, 1), None, True)
    return out, reads


def test_a_templated_matrix_name_and_a_gate_named_like_a_job_id_map_right(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = [
        timed("changes", "success", "10:00", "10:01"),
        timed("docker shard 7", "failure", "10:02", "10:20"),
        timed("docker shard 1", "success", "10:02", "10:20"),
        timed("docker", "failure", "10:21", "10:22"),
    ]
    green = [timed(n, "success", "11:00", "11:01") for n in ("docker shard 7", "docker")]
    out, _ = scan_with(monkeypatch, CI_SHAPE, first, green)
    assert {t["test"]: t["flakes"] for t in out["tests"]} == {"CI / docker shard 7": 2}


def test_a_templated_name_with_a_matrix_suffix_and_a_gate_needing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = [
        timed("Test (ubuntu)", "failure", "10:00", "10:05"),
        timed("Test gate", "failure", "10:06", "10:07"),
    ]
    green = [timed(n, "success", "11:00", "11:01") for n in ("Test (ubuntu)", "Test gate")]
    out, _ = scan_with(monkeypatch, OS_SHAPE, first, green)
    assert {t["test"]: t["flakes"] for t in out["tests"]} == {"CI / Test (ubuntu)": 2}


def test_ids_use_the_name_pattern_and_the_id_only_without_a_name() -> None:
    g = flaky.graph_of(CI_SHAPE)
    assert g is not None
    assert flaky._ids("docker shard 7", g) == {"docker"}
    assert flaky._ids("docker", g) == {"docker-gate"}
    assert flaky._ids("docker (x)", g) == {"docker-gate"}
    assert flaky._ids("changes", g) == {"changes"} and flaky._ids("nope", g) == set()
    assert flaky._ids("dockerXshard 7", g) == set()


def test_a_name_that_maps_to_no_id_falls_back_to_timing() -> None:
    g = flaky.graph_of(CI_SHAPE)
    assert g is not None
    jobs = [
        timed("mystery", "failure", "10:00", "10:01"),
        timed("docker", "failure", "10:05", "10:06"),
    ]
    assert flaky._repeats(jobs[1], jobs, lambda: g)  # started after mystery ended
    overlap = [timed("mystery", "failure", "10:00", "10:09"), jobs[1]]
    assert not flaky._repeats(overlap[1], overlap, lambda: g)


def test_a_failed_workflow_read_is_fetched_once_for_nine_failed_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = [timed(f"j{i}", "failure", "10:00", "10:01") for i in range(9)]
    green = [timed(f"j{i}", "success", "11:00", "11:01") for i in range(9)]
    out, reads = scan_with(monkeypatch, None, first, green, ("x",))
    assert len(out["tests"]) == 9
    assert sum(1 for c in reads if c[0] == "api") == 1


MATRIX_SHAPE = """
jobs:
  unit: {}
  build: {}
  build-x:
    name: build (${{ matrix.os }})
  gate:
    needs: [unit]
"""


MIXED_SHAPE = """
jobs:
  unit: {}
  a:
    needs: unit
  b:
    name: a
"""

AMBIGUOUS_OTHER_SHAPE = """
jobs:
  build: {}
  test:
    needs: build
  build-x:
    name: build (${{ matrix.arch }})
    needs: test
    if: always()
"""


def test_an_ambiguous_other_job_does_not_settle_the_doubt_as_a_skip() -> None:
    g = flaky.graph_of(AMBIGUOUS_OTHER_SHAPE)
    assert g is not None
    # test needs build, but build (arm) may also be build-x, which needs test: timing decides
    run = [
        timed("build (linux)", "success", "10:00", "10:02"),
        timed("test", "failure", "10:03", "10:05"),
        timed("build (arm)", "failure", "10:06", "10:07"),
    ]
    assert not flaky._repeats(run[1], run, lambda: g)
    # build (arm) as build-x needs test, as build does not: timing, and test failed first
    assert flaky._repeats(run[2], run, lambda: g)


CALL_SHAPE = """
jobs:
  mcall:
    uses: ./w.yml
  other: {}
"""


def test_a_pair_is_judged_per_candidate_not_per_run() -> None:
    g = flaky.graph_of(MATRIX_SHAPE)
    assert g is not None
    jobs = [
        timed("build (linux)", "failure", "10:00", "10:01"),
        timed("unit", "failure", "10:05", "10:06"),
    ]
    # build (linux) is two candidates, neither needs unit: unit is not its repeat, nor the reverse
    assert not flaky._repeats(jobs[1], jobs, lambda: g)
    assert not flaky._repeats(jobs[0], jobs, lambda: g)
    # an unrelated unmapped job does not push the pair to timing
    jobs.append(timed("${{ matrix.name }}", "failure", "10:00", "10:01"))
    jobs[0] = timed("gate", "failure", "10:05", "10:06")
    assert flaky._repeats(jobs[0], jobs, lambda: g)  # needs unit
    # candidates that disagree use timing
    mixed = flaky.graph_of(MIXED_SHAPE)
    assert mixed is not None
    pair = [timed("unit", "failure", "10:00", "10:01"), timed("a", "failure", "10:05", "10:06")]
    assert flaky._repeats(pair[1], pair, lambda: mixed)
    early = [timed("unit", "failure", "10:00", "10:09"), pair[1]]
    assert not flaky._repeats(early[1], early, lambda: mixed)
    # a failed job that maps to no job: timing for it
    lone = [timed("unit", "failure", "10:00", "10:01"), timed("zzz", "failure", "10:05", "10:06")]
    assert flaky._repeats(lone[1], lone, lambda: g)


def test_a_name_with_a_matrix_and_a_reusable_workflow_suffix_maps_to_the_caller() -> None:
    g = flaky.graph_of(CALL_SHAPE)
    assert g is not None
    assert flaky._ids("mcall (x) / inner", g) == {"mcall"}
    assert flaky._ids("mcall / inner", g) == {"mcall"}
