"""Unit tests for the heavy-leg job binding of the merge gate (#365, review round 1)."""

from factory_tools.pipeline import merge_gate

WF = [".github/workflows/ci.yml"]


def _leg(name, conclusion, job_id, status="COMPLETED"):
    return {
        "name": name, "status": status, "conclusion": conclusion, "workflowName": "CI",
        "detailsUrl": f"https://github.com/o/r/actions/runs/1/job/{job_id}",
    }


def _bound(legs, job, rollup=None, run=None):
    base = lambda: ({".github/workflows/ci.yml"}, None)  # noqa: E731
    run = run or {"path": ".github/workflows/ci.yml", "head_sha": "a" * 40}
    kw = {} if rollup is None else {"rollup": rollup}
    return merge_gate._heavy_reasons(
        legs, WF, "docker", None, "CI", base, lambda c: run, "a" * 40, lambda c: job, **kw
    )


def _job(name):
    return {"run_id": 1, "head_sha": "a" * 40, "name": name, "status": "completed",
            "conclusion": "success"}


def test_two_heavy_checks_naming_one_job_hold():
    for other in ("docker", "docker (y)"):
        reasons = _bound([_leg("docker", "SUCCESS", 901), _leg(other, "SUCCESS", 901)],
                         _job("docker"))
        assert reasons and "job 901 backs more than one check" in reasons[0]
    assert _bound([_leg("docker", "SUCCESS", 901)], _job("docker")) == []


def test_the_job_name_is_compared_with_the_raw_check_name():
    name = "docker (a" + chr(27) + ")"
    assert _bound([_leg(name, "SUCCESS", 901)], _job(name)) == []


def test_a_pending_leg_is_not_bound_to_a_job():
    reasons = _bound([_leg("docker", None, 901, status="IN_PROGRESS")], None)
    assert reasons and "job" not in reasons[0] and "cannot count" not in reasons[0]


def test_a_job_named_by_a_dropped_twin_still_counts_once_per_entry():
    older = _leg("docker", "SUCCESS", 801)
    forged = _leg("docker", "SUCCESS", 801)
    reasons = _bound([forged], _job("docker"), rollup=[older, forged])
    assert reasons and "job 801 backs more than one check" in reasons[0]
    # control: the same newest entry alone in the rollup is one job, one entry
    assert _bound([forged], _job("docker"), rollup=[forged]) == []


def test_a_leg_without_status_is_bound_to_its_run():
    other = {"path": ".github/workflows/evil.yml", "head_sha": "a" * 40}
    leg = _leg("docker", "SUCCESS", 901)
    del leg["status"]
    reasons = _bound([leg], _job("docker"), run=other)
    assert reasons and "did not conclude success" in reasons[0]
    # control: the genuine run binds the same leg
    del_ok = _bound([leg], _job("docker"))
    assert del_ok == []


def test_a_long_leg_name_does_not_cut_off_the_reason():
    name = "docker (" + "x" * 100 + ")"
    job = dict(_job(name), conclusion="failure")
    reasons = _bound([_leg(name, "SUCCESS", 901)], job)
    assert reasons and "not completed with success" in reasons[0]
    # control: a short name shows the same reason
    assert "not completed with success" in _bound([_leg("docker", "SUCCESS", 901)],
                                                  dict(_job("docker"), conclusion="failure"))[0]


def test_a_zero_padded_id_is_not_an_actions_job():
    older = _leg("docker", "SUCCESS", 801)
    for padded in ("0801", "00801"):
        forged = _leg("docker", "SUCCESS", padded)
        reasons = _bound([forged], _job("docker"), rollup=[older, forged])
        assert reasons and "did not conclude success" in reasons[0], padded
    padded_run = dict(older, detailsUrl="https://github.com/o/r/actions/runs/01/job/801")
    assert _bound([padded_run], _job("docker"), rollup=[older, padded_run])
    for url in ("https://github.com/o/r/actions/runs/1/job/0801",
                "https://github.com/o/r/actions/runs/0/job/801",
                "https://github.com/o/r/actions/runs/1/job/0"):
        assert merge_gate.JOB_URL.match(url) is None, url
    # controls: the canonical ids still bind
    assert merge_gate.JOB_URL.match("https://github.com/o/r/actions/runs/10/job/801/")
    assert _bound([older], _job("docker"), rollup=[older]) == []


def test_the_exam_check_binding_still_accepts_only_lowercase_success():
    upper = dict(_job("docker"), conclusion="SUCCESS")
    assert merge_gate.job_reason("docker", "1", "9", upper, "a" * 40)
    assert merge_gate.job_reason("docker", "1", "9", _job("docker"), "a" * 40) is None
    # the heavy-leg side compares case-insensitively
    assert _bound([_leg("docker", "SUCCESS", 901)], upper) == []
