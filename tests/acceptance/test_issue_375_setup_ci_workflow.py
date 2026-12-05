"""Issue #375: setup and the merge gate agree on one CI workflow file.

THE CONTRACT (observable behaviour only; every case runs `factory-tools setup` on a fixture
repository, as the #131 exam does, and reads what setup wrote)
==========================================================================================

The merge gate reads `CI_FILE` (`.github/workflows/ci.yml`) of the pull request head. Setup used
to write `factory.yml` named `Factory`, so every pull request of a freshly set-up repository was
held. The decision: setup writes the repository's CI as `.github/workflows/ci.yml` with
`name: CI`; the gate and the profile default `ship.ci: CI` stay as they are.

1. Setup on a fresh repository writes `.github/workflows/ci.yml` whose `name:` is `CI`, and
   writes no `.github/workflows/factory.yml`.
2. The `factory-incident.yml` setup writes listens (`on.workflow_run.workflows`) for exactly the
   `name:` of the CI file setup wrote (read from the written file, not hard-coded).
3. The gate's own workflow-file lookup (`CI_FILE` imported from the gate) finds, in setup's
   output, a workflow file; the same file the incident workflow listens for.
4. An existing `.github/workflows/ci.yml` with another `name:` is kept untouched, setup exits 0
   and prints a warning line that names `ci.yml` and the name `CI`.
5. A kept `ci.yml` that lacks the `exam-integrity` and `acceptance` jobs (calling the pinned
   reusable workflows) is kept untouched, and setup warns with a line naming `.github/workflows/
   ci.yml` and both job names; the setup pull request body carries a line naming both jobs and the
   file. A kept `ci.yml` that has both jobs gets neither. A repository with the old kit's
   `factory.yml` (name `Factory`, incident workflow on `["Factory"]`) gets no `ci.yml`; setup
   warns with a line naming `factory.yml`, `ci.yml` and `CI`, and the PR body repeats it.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import SRC
from setup_world import PYTHON_FILES, World
from test_issue_131_setup import HEAD, KINDS, PIN, lines, prs, workflow_of


@pytest.fixture(params=["python", "node"])
def kit(request: pytest.FixtureRequest, tmp_path: Path) -> World:
    w = World(tmp_path, KINDS[request.param])
    r = w.run()
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    return w


def gate_ci_file() -> str:
    sys.path.insert(0, str(SRC))
    try:
        from factory_tools.pipeline import merge_gate
    finally:
        sys.path.remove(str(SRC))
    return str(merge_gate.CI_FILE)


def test_setup_writes_ci_yml_named_ci_and_no_factory_yml(kit: World) -> None:
    files = kit.pr_files(HEAD)
    assert ".github/workflows/ci.yml" in files, files
    assert ".github/workflows/factory.yml" not in files, files
    assert workflow_of(kit, "ci.yml").get("name") == "CI"


def test_incident_workflow_listens_for_the_name_of_the_ci_file_setup_wrote(kit: World) -> None:
    ci_name = workflow_of(kit, "ci.yml").get("name")
    assert isinstance(ci_name, str) and ci_name
    inc = workflow_of(kit, "factory-incident.yml")
    run = (inc.get("on") or inc.get(True))["workflow_run"]
    assert run["workflows"] == [ci_name], (run["workflows"], ci_name)


def test_the_gates_workflow_file_lookup_finds_what_setup_wrote(kit: World) -> None:
    gate_file = gate_ci_file()
    files = kit.pr_files(HEAD)
    assert gate_file in files, f"the gate reads {gate_file}; setup wrote {files}"
    written = workflow_of(kit, Path(gate_file).name)
    inc = workflow_of(kit, "factory-incident.yml")
    run = (inc.get("on") or inc.get(True))["workflow_run"]
    assert run["workflows"] == [written.get("name")]


def test_a_kept_ci_yml_with_another_name_is_kept_and_the_warning_names_ci(
    tmp_path: Path,
) -> None:
    path = ".github/workflows/ci.yml"
    mine = (
        "name: Team CI\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: echo hi\n"
    )
    w = World(tmp_path, {**PYTHON_FILES, path: mine})
    r = w.run()
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    assert (w.repo / path).read_text("utf-8") == mine
    assert path not in w.pr_files(HEAD)
    hits = [x for x in lines(r) if "warn" in x.lower()]
    assert any(
        "ci.yml" in x and "Team CI" in x and "CI" in x.replace("Team CI", "") for x in hits
    ), hits


CI_PATH = ".github/workflows/ci.yml"
JOBS = ("exam-integrity", "acceptance")


def own_ci(name: str) -> str:
    steps = "    steps:\n      - uses: actions/checkout@v4\n      - run: make test\n"
    head = f"name: {name}\non: [push, pull_request]\n"
    return head + "jobs:\n  test:\n    runs-on: ubuntu-latest\n" + steps


def jobs_lines(text: str) -> list[str]:
    """Lines that name the file and both jobs: the instruction to add the jobs."""
    return [x for x in text.splitlines() if "ci.yml" in x and all(j in x for j in JOBS)]


def warning_lines(r: subprocess.CompletedProcess[str]) -> list[str]:
    return [x for x in lines(r) if "warn" in x.lower()]


def run_ok(w: World) -> subprocess.CompletedProcess[str]:
    r = w.run()
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    return r


@pytest.mark.parametrize("name", ["CI", "Build"])
def test_a_kept_ci_yml_without_the_exam_jobs_is_kept_and_warns_naming_both_jobs(
    tmp_path: Path, name: str
) -> None:
    mine = own_ci(name)
    w = World(tmp_path, {**PYTHON_FILES, CI_PATH: mine})
    r = run_ok(w)
    assert (w.repo / CI_PATH).read_text("utf-8") == mine
    assert CI_PATH not in w.pr_files(HEAD)
    hits = [x for x in warning_lines(r) if ".github/workflows/ci.yml" in x]
    assert any(all(j in x for j in JOBS) for x in hits), warning_lines(r)
    if name != "CI":
        assert any(
            "ci.yml" in x and name in x and "CI" in x.replace(name, "") for x in warning_lines(r)
        ), warning_lines(r)


@pytest.mark.parametrize("name", ["CI", "Build"])
def test_the_pr_body_tells_which_jobs_to_add_to_a_kept_ci_yml(tmp_path: Path, name: str) -> None:
    w = World(tmp_path, {**PYTHON_FILES, CI_PATH: own_ci(name)})
    run_ok(w)
    assert jobs_lines(prs(w)[0]["body"]), prs(w)[0]["body"]


def kit_ci_yml(tmp_path: Path) -> str:
    fresh = World(tmp_path / "fresh", PYTHON_FILES)
    run_ok(fresh)
    return fresh.pr_text(HEAD, CI_PATH)


def test_a_kept_ci_yml_with_both_exam_jobs_gets_no_missing_jobs_warning(tmp_path: Path) -> None:
    (tmp_path / "fresh").mkdir()
    (tmp_path / "kept").mkdir()
    mine = kit_ci_yml(tmp_path)
    w = World(tmp_path / "kept", {**PYTHON_FILES, CI_PATH: mine})
    r = run_ok(w)
    assert (w.repo / CI_PATH).read_text("utf-8") == mine
    assert not [x for x in lines(r) if "warn" in x.lower()], lines(r)
    assert not jobs_lines(r.stdout + r.stderr)
    assert not jobs_lines(prs(w)[0]["body"]), prs(w)[0]["body"]


OLD_FACTORY = f"""name: Factory
on:
  pull_request:
  push:
    branches: ["main"]

jobs:
  exam-integrity:
    if: github.event_name == 'pull_request'
    uses: Shashkist/factory/.github/workflows/exam-integrity.yml@{PIN} # v0
    with:
      exam-paths: "tests/acceptance"
      ci-paths: ".github/workflows/**"
  acceptance:
    uses: Shashkist/factory/.github/workflows/junit-gate.yml@{PIN} # v0
    with:
      test-command: "uv run pytest tests/acceptance"
"""
OLD_INCIDENT = f"""name: Factory incident
on:
  workflow_run:
    workflows: ["Factory"]
    types: [completed]

jobs:
  incident:
    if: github.event.workflow_run.event == 'push'
    uses: Shashkist/factory/.github/workflows/incident.yml@{PIN} # v0
"""


def old_kit_world(tmp_path: Path) -> World:
    return World(
        tmp_path,
        {
            **PYTHON_FILES,
            ".github/workflows/factory.yml": OLD_FACTORY,
            ".github/workflows/factory-incident.yml": OLD_INCIDENT,
        },
    )


def migration_lines(text: str) -> list[str]:
    return [x for x in text.splitlines() if "factory.yml" in x and "ci.yml" in x and "CI" in x]


def test_the_old_kits_factory_yml_gets_no_second_workflow(tmp_path: Path) -> None:
    w = old_kit_world(tmp_path)
    run_ok(w)
    assert CI_PATH not in w.pr_files(HEAD), w.pr_files(HEAD)
    assert (w.repo / ".github/workflows/factory.yml").read_text("utf-8") == OLD_FACTORY


def test_the_old_kits_factory_yml_gets_a_migration_warning(tmp_path: Path) -> None:
    w = old_kit_world(tmp_path)
    r = run_ok(w)
    assert migration_lines(os.linesep.join(warning_lines(r))), warning_lines(r)


def test_the_pr_body_repeats_the_migration_for_the_old_kits_factory_yml(tmp_path: Path) -> None:
    w = old_kit_world(tmp_path)
    run_ok(w)
    assert migration_lines(prs(w)[0]["body"]), prs(w)[0]["body"]


def kept_ci(jobs: list[tuple[str, str | None, str]]) -> str:
    """A kept ci.yml named CI; each job is (id, shown `name:` or None, reusable workflow file)."""
    out = "name: CI\non: [push, pull_request]\n\njobs:\n"
    for jid, shown, wf in jobs:
        out += f"  {jid}:\n"
        if shown:
            out += f"    name: {shown}\n"
        out += f"    uses: Shashkist/factory/.github/workflows/{wf}@{PIN} # v0\n"
    return out


EXAM, GATE = "exam-integrity.yml", "junit-gate.yml"

WRONG_SHOWN_NAMES = {
    "jobs_named_integrity_and_tests": [
        ("integrity", None, EXAM),
        ("tests", None, GATE),
    ],
    "ids_right_but_name_set_to_other_text": [
        ("exam-integrity", "Exam", EXAM),
        ("acceptance", "Tests", GATE),
    ],
    "ids_swapped_between_the_workflows": [
        ("exam-integrity", None, GATE),
        ("acceptance", None, EXAM),
    ],
}


@pytest.mark.parametrize("case", sorted(WRONG_SHOWN_NAMES))
def test_a_kept_ci_yml_whose_jobs_do_not_show_the_required_names_warns_naming_both_jobs(
    tmp_path: Path, case: str
) -> None:
    mine = kept_ci(WRONG_SHOWN_NAMES[case])
    w = World(tmp_path, {**PYTHON_FILES, CI_PATH: mine})
    r = run_ok(w)
    assert (w.repo / CI_PATH).read_text("utf-8") == mine
    hits = [x for x in warning_lines(r) if ".github/workflows/ci.yml" in x]
    assert any(all(j in x for j in JOBS) for x in hits), warning_lines(r)


@pytest.mark.parametrize("case", sorted(WRONG_SHOWN_NAMES))
def test_the_pr_body_tells_which_jobs_to_add_when_the_kept_jobs_show_other_names(
    tmp_path: Path, case: str
) -> None:
    w = World(tmp_path, {**PYTHON_FILES, CI_PATH: kept_ci(WRONG_SHOWN_NAMES[case])})
    run_ok(w)
    assert jobs_lines(prs(w)[0]["body"]), prs(w)[0]["body"]


def test_the_shown_name_decides_so_other_job_ids_with_the_required_names_give_no_warning(
    tmp_path: Path,
) -> None:
    mine = kept_ci([("int", "exam-integrity", EXAM), ("acc", "acceptance", GATE)])
    w = World(tmp_path, {**PYTHON_FILES, CI_PATH: mine})
    r = run_ok(w)
    assert (w.repo / CI_PATH).read_text("utf-8") == mine
    assert not warning_lines(r), lines(r)
    assert not jobs_lines(r.stdout + r.stderr)
    assert not jobs_lines(prs(w)[0]["body"]), prs(w)[0]["body"]
