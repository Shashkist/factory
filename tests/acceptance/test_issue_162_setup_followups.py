"""Issue #162: setup follow-ups (review of #159; the #131 exam stays as it is).

THE CONTRACT (observable behaviour only; every case runs `factory-tools setup` against a fixture
repository, a bare remote and the fake `gh` of the #131 exam)
==============================================================================================

1. A `pyproject.toml` without a `[project]` table. `uv run` fails on such a file ("No project
   table found"), so no command setup generates may be a bare `uv run`. For every command in the
   generated profile (`verify.*.run`) and every `&&` step of the generated exam command: a step
   that starts with `uv run` must carry `--no-project` (`uvx ...` and anything that is not `uv`
   pass too, and so does a profile with no Python verify at all: the file may be treated as
   "neither"). Setup still exits 0, the profile passes `profile check`, the exam command still
   runs pytest on `tests/acceptance` and writes `acceptance.xml`, and running its pytest step in
   a checkout of the setup branch passes with at least one test. A pyproject WITH `[project]`
   keeps `uv run pytest` (the #131 exam pins that).

2. A Node repository with an existing `tests/acceptance/*.test.js` and no `.mjs` test. The gate
   must not end in "no acceptance tests ran": in a checkout of the setup branch, the file
   arguments of the generated `node --test` step (shell globs and `{a,b}` braces expanded, as the
   gate's shell does) match at least one file under `tests/acceptance/`. Either a starter is
   added or the command also globs `.test.js`; setup exits 0. When Node 22 or newer is installed
   the matched files are run for real: exit 0 and `acceptance.xml` holds at least one passing
   test case.

3. Order and reruns.
   a. Labels are created only after the commit and push succeeded. A pre-commit hook that
      refuses every commit makes setup exit non-zero with no `gh label create` call, no label in
      the repository, no pull request, no `factory/setup` branch on the remote. With the hook
      gone, running setup again succeeds and then creates the labels.
   b. A leftover remote branch `factory/setup` whose pull request was closed (not merged), with
      the default branch moved on since, does not make a rerun fail: exit 0 and no git
      "non-fast-forward" / "rejected" / "hint:" text in the output; a NEW open pull request
      exists with head `factory/setup`; the remote branch then holds the kit on top of the new
      default branch tip (the tip is its ancestor; the files against the default branch are the
      starter and the kit files, in two commits as on a first run); nothing is pushed to the
      default branch.

4. A kept `.github/workflows/ci.yml` whose `name:` is not `CI`. Setup still exits 0 and
   leaves that file alone, and prints a line (stdout or stderr) that contains "warn" (any case),
   the workflow path `.github/workflows/ci.yml`, the name found and the name `CI`: the
   generated `factory-incident.yml` listens on `CI`, so it would not fire for a differently
   named workflow. With `name: CI` kept and the exam jobs present, no output line contains "warn"
   (a kept ci.yml named `CI` without the exam jobs warns, see #375).
"""

import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from helpers import env
from setup_world import PYTHON_FILES, World, git, node_files
from test_issue_131_setup import (
    HEAD,
    KIT_FILES,
    LABELS,
    PIN,
    STARTER,
    commit_files,
    commit_shas,
    gate_command,
    lines,
    passed_tests,
    profile_of,
    prs,
    run_exam_command,
)

NO_PROJECT_PYPROJECT = (
    '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n\n[tool.ruff]\nline-length = 100\n'
)
NO_PROJECT_FILES = {**PYTHON_FILES, "pyproject.toml": NO_PROJECT_PYPROJECT}


def run_ok(w: World, *extra: str) -> subprocess.CompletedProcess[str]:
    r = w.run(*extra)
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    return r


def clone_branch(w: World, tmp_path: Path) -> Path:
    tree = tmp_path / "tree"
    git(tmp_path, "clone", "--quiet", "--branch", HEAD, str(w.remote), str(tree))
    return tree


def steps(command: str) -> list[list[str]]:
    return [s.split() for s in command.split("&&") if s.strip()]


def profile_commands(w: World) -> list[str]:
    out: list[str] = []
    for section in (profile_of(w).get("verify") or {}).values():
        out += [str(c) for c in (section or {}).get("run", [])]
    return out


# --- 1. pyproject.toml without a [project] table ---


def test_a_pyproject_without_a_project_table_yields_no_bare_uv_run(tmp_path: Path) -> None:
    w = World(tmp_path, NO_PROJECT_FILES)
    run_ok(w)
    assert gate_command(w).strip()
    for command in [*profile_commands(w), gate_command(w)]:
        for step in steps(command):
            if step[:2] == ["uv", "run"]:
                assert "--no-project" in step, f"fails with 'No project table found': {command!r}"


def test_a_pyproject_without_a_project_table_still_gets_a_valid_profile(tmp_path: Path) -> None:
    w = World(tmp_path, NO_PROJECT_FILES)
    run_ok(w)
    probe = tmp_path / "probe" / ".factory"
    probe.mkdir(parents=True)
    (probe / "factory.yaml").write_text(w.pr_text(HEAD, ".factory/factory.yaml"), "utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check", ".factory/factory.yaml"],
        cwd=probe.parent,
        env=env(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_pyproject_without_a_project_table_keeps_a_working_pytest_exam(tmp_path: Path) -> None:
    w = World(tmp_path, NO_PROJECT_FILES)
    run_ok(w)
    cmd = gate_command(w)
    assert "pytest" in cmd and "tests/acceptance" in cmd
    assert "--junitxml=acceptance.xml" in cmd
    tree = clone_branch(w, tmp_path)
    r = run_exam_command(tree, cmd)
    assert r is not None, "the exam command has no runnable pytest step"
    assert r.returncode == 0, r.stdout + r.stderr
    assert passed_tests(tree / "acceptance.xml") >= 1


def test_a_pyproject_with_a_project_table_keeps_uv_run_pytest(tmp_path: Path) -> None:
    w = World(tmp_path, PYTHON_FILES)
    run_ok(w)
    assert "uv run pytest" in profile_commands(w)


# --- 2. Node repository with an existing tests/acceptance/*.test.js ---

JS_TEST = "const test = require('node:test');\ntest('mine', () => {});\n"


def brace_expand(token: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", token)
    if not m:
        return [token]
    out: list[str] = []
    for alt in m.group(1).split(","):
        out += brace_expand(token[: m.start()] + alt + token[m.end() :])
    return out


def node_arguments(tree: Path, command: str) -> list[str]:
    """The files the last `node --test` step names, globs and braces expanded like a shell."""
    node_steps = [s for s in steps(command) if s[0] == "node"]
    assert node_steps, f"no node step in {command!r}"
    args: list[str] = []
    for token in node_steps[-1][1:]:
        token = token.strip("'\"")
        if token.startswith("-"):
            continue
        for pattern in brace_expand(token):
            if re.search(r"[*?\[]", pattern):
                args += sorted(
                    p.relative_to(tree).as_posix() for p in tree.glob(pattern) if p.is_file()
                )
            elif (tree / pattern).is_file():
                args.append(pattern)
    return args


def node_world(tmp_path: Path) -> World:
    files = {**node_files({"test": "node --test"}), "tests/acceptance/mine.test.js": JS_TEST}
    return World(tmp_path, files)


def test_a_node_repository_with_an_existing_test_js_does_not_end_with_no_tests(
    tmp_path: Path,
) -> None:
    w = node_world(tmp_path)
    run_ok(w)
    tree = clone_branch(w, tmp_path)
    cmd = gate_command(w)
    matched = node_arguments(tree, cmd)
    assert matched, f"the exam command matches no acceptance test: {cmd!r}"
    assert all(m.startswith("tests/acceptance/") for m in matched)


def test_that_node_exam_command_runs_and_reports_a_passing_test(tmp_path: Path) -> None:
    w = node_world(tmp_path)
    run_ok(w)
    tree = clone_branch(w, tmp_path)
    args = node_arguments(tree, gate_command(w))
    assert args, "the exam command matches no acceptance test"
    if shutil.which("node") is None:
        return  # the command shape is asserted above; never a skip
    version = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30)
    if int(re.sub(r"\D.*", "", version.stdout.strip().lstrip("v") or "0")) < 22:
        return
    argv = ["node", "--test", "--test-reporter=junit"]
    argv += ["--test-reporter-destination=acceptance.xml", *args]
    r = subprocess.run(argv, cwd=tree, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr
    assert passed_tests(tree / "acceptance.xml") >= 1


# --- 3. labels after the push; a leftover remote branch ---


def refusing_hook(w: World) -> Path:
    hook = w.repo / ".git" / "hooks" / "pre-commit"
    hook.write_bytes(b"#!/bin/sh\necho 'refused by the exam hook' >&2\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook


def test_a_refusing_pre_commit_hook_leaves_no_labels_behind(tmp_path: Path) -> None:
    w = World(tmp_path, PYTHON_FILES)
    refusing_hook(w)
    r = w.run()
    assert r.returncode != 0
    assert "Traceback" not in r.stdout + r.stderr
    assert [c for c in w.write_calls() if c[:2] == ["label", "create"]] == []
    assert w.state()["labels"] == []
    assert prs(w) == []
    assert not w.has_branch(HEAD)


def test_a_rerun_after_the_hook_is_gone_succeeds_and_creates_the_labels(tmp_path: Path) -> None:
    w = World(tmp_path, PYTHON_FILES)
    hook = refusing_hook(w)
    assert w.run().returncode != 0
    hook.unlink()
    run_ok(w)
    assert set(LABELS) <= set(w.state()["labels"])
    assert len(prs(w)) == 1 and w.has_branch(HEAD)


def test_a_leftover_remote_branch_with_a_closed_pr_does_not_fail_the_rerun(
    tmp_path: Path,
) -> None:
    w = World(tmp_path, PYTHON_FILES)
    run_ok(w)
    first = w.remote_main()
    closed = w.state()["prs"]
    closed[0]["state"] = "CLOSED"
    w.set_state(prs=closed)
    (w.repo / "NOTES.md").write_text("main moved on\n", "utf-8")
    git(w.repo, "add", "NOTES.md")
    git(w.repo, "commit", "-m", "move main on")
    git(w.repo, "push", "origin", "main")
    tip = w.remote_main()
    assert tip != first and w.has_branch(HEAD)

    r = w.run()
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert not re.search(r"non-fast-forward|rejected|hint:", out, re.I), out
    open_prs = [p for p in prs(w) if p["state"].upper() == "OPEN"]
    assert len(open_prs) == 1 and open_prs[0]["headRefName"] == HEAD
    check = subprocess.run(
        ["git", "merge-base", "--is-ancestor", tip, HEAD], cwd=w.remote, capture_output=True
    )
    assert check.returncode == 0, "the setup branch is not built on the new default branch tip"
    assert w.pr_files(HEAD) == sorted([STARTER["python"], *KIT_FILES])
    assert w.remote_main() == tip
    shas = commit_shas(w)
    assert len(shas) == 2 and commit_files(w, shas[0]) == [STARTER["python"]]


# --- 4. a kept factory workflow with another name ---

WORKFLOW = ".github/workflows/ci.yml"
OTHER = (
    "name: {name}\non: [push]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
    "    steps:\n      - run: echo hi\n"
)


def test_a_kept_workflow_with_another_name_gives_a_warning_naming_the_mismatch(
    tmp_path: Path,
) -> None:
    mine = OTHER.format(name="Team CI")
    w = World(tmp_path, {**PYTHON_FILES, WORKFLOW: mine})
    r = run_ok(w)
    assert WORKFLOW not in w.pr_files(HEAD)
    assert (w.repo / WORKFLOW).read_text("utf-8") == mine
    hits = [x for x in lines(r) if "warn" in x.lower()]
    assert hits, f"no warning in {r.stdout!r} {r.stderr!r}"
    assert any(
        WORKFLOW in x and "Team CI" in x and "CI" in x.replace("Team CI", "") for x in hits
    ), hits


NAMED_CI_WITH_EXAM_JOBS = f"""name: CI
on: [push]
jobs:
  t:
    runs-on: ubuntu-latest
    steps:
      - run: echo hi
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


def test_a_kept_workflow_named_factory_gives_no_warning(tmp_path: Path) -> None:
    # The kept ci.yml named CI carries the two exam jobs in the shape setup writes:
    # since #375 (D125) a kept ci.yml without them gets a missing-jobs warning, and this
    # case asserts there is no warning at all.
    w = World(tmp_path, {**PYTHON_FILES, WORKFLOW: NAMED_CI_WITH_EXAM_JOBS})
    r = run_ok(w)
    assert [x for x in lines(r) if "warn" in x.lower()] == []
