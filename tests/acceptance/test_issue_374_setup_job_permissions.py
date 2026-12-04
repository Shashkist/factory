"""Issue #374: the workflow `factory-tools setup` writes must start on a fresh repository.

THE CONTRACT (observable behaviour only; every case runs `factory-tools setup` on a fixture
repository, as the #131 exam does, and parses the generated workflows with the YAML loader)
==========================================================================================

A called (reusable) workflow cannot get more permission than its caller grants. The generated
`factory.yml` has top-level `permissions: contents: read` and calls `exam-integrity.yml`, which
declares `pull-requests: read`: GitHub refuses the run (`startup_failure`) before any job starts.

1. In the generated `factory.yml` the job `exam-integrity` has its own `permissions` block that
   covers every scope the repository's `exam-integrity.yml` declares at top level (today
   `contents: read` and `pull-requests: read`; the scopes are read from that file, not
   hardcoded). The job `acceptance` keeps exactly `contents: read` (its effective permissions
   are `{contents: read}`: nothing more).
2. General rule, for every generated caller job (`factory.yml` and `factory-incident.yml`) that
   `uses:` one of `exam-integrity.yml`, `junit-gate.yml`, `incident.yml`: its effective
   permissions (the job's block, else the workflow's top-level block; an absent scope is
   `none`; `write` covers `read`) cover the top-level `permissions` of that reusable workflow as
   declared in this repository's `.github/workflows/`. The check itself is proven against
   hand-made workflows: it passes a caller that covers the called workflow and fails one that
   does not.
3. The existing exams assert no generated permission text beyond "no write outside the incident
   job" (#131), which still holds, so no existing exam changes.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import ROOT
from setup_world import World
from test_issue_131_setup import KINDS, USES, workflow_of

REUSABLE = ["exam-integrity.yml", "junit-gate.yml", "incident.yml"]
LEVEL = {"none": 0, "read": 1, "write": 2}
GENERATED = ["factory.yml", "factory-incident.yml"]


@pytest.fixture(params=["python", "node"])
def kit(request: pytest.FixtureRequest, tmp_path: Path) -> World:
    w = World(tmp_path, KINDS[request.param])
    r = w.run()
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    return w


def declared(name: str) -> dict[str, str]:
    """Top-level `permissions` of a reusable workflow of this repository."""
    data = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text("utf-8"))
    perms = data.get("permissions")
    assert isinstance(perms, dict) and perms, f"{name} declares no top-level permissions"
    return {str(k): str(v) for k, v in perms.items()}


def effective(wf: dict[str, Any], job: dict[str, Any]) -> dict[str, str]:
    perms = job["permissions"] if "permissions" in job else wf.get("permissions")
    if perms in ("read-all", "write-all"):
        raise AssertionError(f"blanket permissions {perms!r} are not accepted here")
    return {str(k): str(v) for k, v in (perms or {}).items()}


def shortfalls(wf: dict[str, Any], resolve: Any = declared) -> list[str]:
    """One line per scope a caller job grants less than the called workflow declares."""
    out = []
    for jid, job in (wf.get("jobs") or {}).items():
        m = USES.match(str(job.get("uses", "")))
        if not m:
            continue
        have = effective(wf, job)
        for scope, level in resolve(m.group(1)).items():
            if LEVEL[have.get(scope, "none")] < LEVEL[level]:
                out.append(
                    f"job {jid} calls {m.group(1)} which needs {scope}: {level}, "
                    f"caller grants {have.get(scope, 'none')}"
                )
    return out


def test_exam_integrity_job_has_the_permissions_the_called_workflow_declares(kit: World) -> None:
    wf = workflow_of(kit, "factory.yml")
    job = wf["jobs"]["exam-integrity"]
    assert "permissions" in job, "the exam-integrity job has no permissions block of its own"
    needed = declared("exam-integrity.yml")
    assert needed.get("pull-requests") == "read" and needed.get("contents") == "read"
    have = effective(wf, job)
    for scope, level in needed.items():
        assert LEVEL[have.get(scope, "none")] >= LEVEL[level], (scope, level, have)


def test_acceptance_job_keeps_contents_read_only(kit: World) -> None:
    wf = workflow_of(kit, "factory.yml")
    assert effective(wf, wf["jobs"]["acceptance"]) == {"contents": "read"}


def test_no_generated_caller_job_grants_less_than_its_reusable_workflow_declares(
    kit: World,
) -> None:
    for name in GENERATED:
        problems = shortfalls(workflow_of(kit, name))
        assert problems == [], f"{name}: {problems}"


def test_every_generated_job_calling_a_reusable_workflow_is_covered_by_the_check(
    kit: World,
) -> None:
    called = set()
    for name in GENERATED:
        for job in (workflow_of(kit, name).get("jobs") or {}).values():
            m = USES.match(str(job.get("uses", "")))
            if m:
                called.add(m.group(1))
    assert called == set(REUSABLE)


# The checker itself: it must fail a caller that grants too little and pass one that covers it.


def fake(name: str) -> dict[str, str]:
    return {"contents": "read", "pull-requests": "read"}


def caller(top: Any, job: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "uses": "Shashkist/factory/.github/workflows/exam-integrity.yml@" + "a" * 40
    }
    if job is not None:
        body["permissions"] = job
    wf: dict[str, Any] = {"jobs": {"j": body}}
    if top is not None:
        wf["permissions"] = top
    return wf


def test_the_check_fails_a_caller_with_only_top_level_contents_read() -> None:
    assert shortfalls(caller({"contents": "read"}, None), fake)


def test_the_check_fails_a_job_block_that_replaces_the_top_level_one_with_less() -> None:
    assert shortfalls(
        caller({"contents": "read", "pull-requests": "read"}, {"contents": "read"}), fake
    )


def test_the_check_passes_a_covering_job_block_and_accepts_write_for_read() -> None:
    assert (
        shortfalls(
            caller({"contents": "read"}, {"contents": "read", "pull-requests": "read"}), fake
        )
        == []
    )
    assert shortfalls(caller(None, {"contents": "write", "pull-requests": "write"}), fake) == []
    assert shortfalls(caller({"contents": "read", "pull-requests": "read"}, None), fake) == []


def test_the_declared_scopes_are_read_from_the_repository_workflows() -> None:
    for name in REUSABLE:
        assert declared(name).get("contents") in LEVEL
