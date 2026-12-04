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
"""

import sys
from pathlib import Path

import pytest
from helpers import SRC
from setup_world import PYTHON_FILES, World
from test_issue_131_setup import HEAD, KINDS, lines, workflow_of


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
