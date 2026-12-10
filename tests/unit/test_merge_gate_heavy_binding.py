"""Unit tests for the heavy-leg job binding of the merge gate (#365, review round 1)."""

from factory_tools.pipeline import merge_gate

WF = [".github/workflows/ci.yml"]


def _leg(name, conclusion, job_id, status="COMPLETED"):
    return {
        "name": name, "status": status, "conclusion": conclusion, "workflowName": "CI",
        "detailsUrl": f"https://github.com/o/r/actions/runs/1/job/{job_id}",
    }


def _bound(legs, job):
    base = lambda: ({".github/workflows/ci.yml"}, None)  # noqa: E731
    run = {"path": ".github/workflows/ci.yml", "head_sha": "a" * 40}
    return merge_gate._heavy_reasons(
        legs, WF, "docker", None, "CI", base, lambda c: run, "a" * 40, lambda c: job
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
