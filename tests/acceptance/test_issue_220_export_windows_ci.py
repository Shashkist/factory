"""Exam for #220: the Windows half of the export exams runs in CI (D113).

CI was ubuntu-only, so the drive and UNC cases of the #210 exam (defined on Windows only) never
ran there. The decision: a job of `.github/workflows/ci.yml` on `windows-latest` runs
`tests/acceptance/test_issue_210_export_home_guards.py` and this exam with the same pytest
invocation style as the `acceptance` job, with a timeout, on pull requests, and without
`continue-on-error`.

The workflow is read with a YAML parser; the cases assert on the job's own fields and on the
pytest command lines of its steps.
"""

from typing import Any

import pytest
import yaml
from helpers import ROOT

CI = ROOT / ".github" / "workflows" / "ci.yml"
GUARDS = "tests/acceptance/test_issue_210_export_home_guards.py"


def workflow() -> dict[str, Any]:
    doc = yaml.safe_load(CI.read_text(encoding="utf-8"))
    assert isinstance(doc, dict), "ci.yml is not a mapping"
    return doc


def windows_jobs() -> dict[str, dict[str, Any]]:
    jobs = workflow().get("jobs") or {}
    found = {}
    for name, job in jobs.items():
        runs_on = job.get("runs-on") if isinstance(job, dict) else None
        labels = runs_on if isinstance(runs_on, list) else [runs_on]
        if "windows-latest" in labels:
            found[name] = job
    return found


def the_job() -> tuple[str, dict[str, Any]]:
    jobs = windows_jobs()
    assert jobs, "no job of ci.yml runs on windows-latest"
    for name, job in jobs.items():
        if any(GUARDS in cmd for cmd in pytest_commands(job)):
            return name, job
    pytest.fail(f"no windows-latest job runs pytest on {GUARDS}: {sorted(jobs)}")


def pytest_commands(job: dict[str, Any]) -> list[str]:
    return [
        str(step["run"])
        for step in job.get("steps") or []
        if isinstance(step, dict) and "pytest" in str(step.get("run", ""))
    ]


def export_command() -> str:
    _, job = the_job()
    return next(cmd for cmd in pytest_commands(job) if GUARDS in cmd)


def test_a_job_runs_on_windows_latest() -> None:
    assert windows_jobs(), "no job of ci.yml runs on windows-latest"


def test_the_windows_job_runs_pytest_on_the_export_home_guards_exam() -> None:
    the_job()


def test_the_windows_job_runs_this_exam_too() -> None:
    assert "tests/acceptance/test_issue_220_export_windows_ci.py" in export_command()


def test_the_windows_job_has_a_timeout() -> None:
    _, job = the_job()
    minutes = job.get("timeout-minutes")
    assert isinstance(minutes, int) and not isinstance(minutes, bool), job
    assert 0 < minutes <= 60, minutes


def test_the_windows_job_does_not_continue_on_error() -> None:
    _, job = the_job()
    assert job.get("continue-on-error") not in (True, "true"), job
    for step in job.get("steps") or []:
        assert step.get("continue-on-error") not in (True, "true"), step


def test_the_windows_job_keeps_the_acceptance_job_pytest_style() -> None:
    cmd = export_command()
    assert "pytest -c pytest.ini" in cmd, cmd
    assert '-o addopts=""' in cmd, cmd
    assert "--confcutdir=tests" in cmd, cmd


def test_the_windows_job_runs_on_pull_requests() -> None:
    doc = workflow()
    triggers = doc.get("on", doc.get(True))  # YAML 1.1 reads a bare `on` as True
    assert isinstance(triggers, dict) and "pull_request" in triggers, triggers
    _, job = the_job()
    assert "if" not in job, f"the windows job has a condition: {job.get('if')}"


def test_the_windows_job_checks_the_repository_out() -> None:
    _, job = the_job()
    uses = [str(s.get("uses", "")) for s in job.get("steps") or []]
    assert any(u.startswith("actions/checkout@") for u in uses), uses


def test_the_existing_ubuntu_acceptance_job_is_kept() -> None:
    acceptance = (workflow().get("jobs") or {}).get("acceptance")
    assert isinstance(acceptance, dict), "the acceptance job is gone"
    assert "tests/acceptance" in acceptance["with"]["test-command"]
