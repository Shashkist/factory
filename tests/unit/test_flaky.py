from typing import Any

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
    assert list(flaky.candidate_groups(runs)) == [("CI", "a")]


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
    entries = groups[("CI", "a")]
    assert [e["attempt"] for e in entries] == [1, 2, 3]
    assert [e["conclusion"] for e in entries] == [None, None, "success"]
    jobs = {(1, 1): job("failure"), (1, 2): job("failure"), (1, 3): job("success")}
    assert flaky.find_flakes(groups, jobs)["CI / test"][0].runs == [1, 1]
    jobs = {(1, 1): job("success"), (1, 2): job("failure"), (1, 3): job("failure")}
    assert flaky.find_flakes(groups, jobs) == {}


def test_test_names_are_scrubbed_and_capped() -> None:
    assert flaky._name("CI / " + "x" * 300) == ("CI / " + "x" * 300)[: flaky.NAME_MAX]
    assert "ghp_" not in flaky._name("CI / ghp_" + "a" * 36)
