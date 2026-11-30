"""Issue #131: `/factory:setup` makes a user's repository factory-ready in one PR (spec 19, 18).

THE CONTRACT (the simplest one that meets the three acceptance criteria)
=======================================================================

Command
  `factory-tools setup [PATH] [--pin SHA] [--pin-tag TAG]`, run here as
  `python -m factory_tools setup ...`. PATH is the target repository (default: the current
  directory), a git repository with a remote named `origin` whose default branch is checked
  out. It never prompts: what it cannot infer is given by the skill's agent as flags or files.
  `--pin` is a full 40-hex commit SHA of the Factory's reusable workflows, `--pin-tag` the
  release tag written in a comment next to it. Both default to a built-in release of this
  repository (a 40-hex SHA). A `--pin` that is not 40 lowercase hex characters is refused.

Exit codes and output
  0  done, or nothing to do. stdout names the pull request URL when one was opened or already
     exists.
  2  a prerequisite is missing or the arguments are unusable. Exactly ONE non-empty line
     appears on stdout and stderr together; it names the missing piece and says how to fix it.
     Before any of the checks has passed nothing is written: no file, no branch, no commit,
     no label, no pull request, no push.
  Any other non-zero code is reserved for an unexpected failure.

Prerequisites, in this order (the first missing one is the one reported)
  git is found and PATH is a git repository; `gh` is found; `gh auth status` succeeds
  (the fix line contains `gh auth login`); the viewer may push (`viewerPermission` is WRITE,
  MAINTAIN or ADMIN); `uv` is found (`shutil.which("uv")` or running `uv --version`);
  Issues are enabled (`hasIssuesEnabled`).

The only `gh` commands setup may run (the fake `gh` supports exactly these)
  read:  `gh auth status`, `gh repo view`, `gh label list`, `gh pr list`, `gh pr view`
  write: `gh label create <name> ...` (never `--force`) and `gh pr create ...`
  The fake ignores `--json` and `--jq` and returns every field, so setup filters in Python.
  `gh repo view` returns nameWithOwner, url, viewerPermission, hasIssuesEnabled and
  defaultBranchRef.name. `gh pr list` returns number, url, headRefName, baseRefName, state,
  title, body. Git work (branch, commit, push) is plain `git`.

What one run writes (amended by D58): ONE branch `factory/setup` built from `origin/<default>`
(setup runs `git fetch origin <default>` first, before any label is created, so a stale or
missing local default branch and unpushed local commits change nothing), pushed to `origin`,
and ONE pull request (`--base` the default branch, `--head factory/setup`). The branch holds
ONE commit with the kit files, or, on a fresh repository (no file under `tests/acceptance` and
no `--test-command`), TWO commits: first one that changes only a starter acceptance test
(`tests/acceptance/test_factory_ready.py`, or `tests/acceptance/factory-ready.test.mjs` when
only a package.json exists), then the kit commit. The user's checkout is left on the branch it
was on, with a clean working tree. Nothing is pushed to the default branch. The kit commit
changes exactly these files (a file that already exists as described below is not in the
commit):
  .factory/factory.yaml
      Inferred from the repository's files and valid for `factory-tools profile check`.
      `methodology` is a non-empty string. `verify`: pyproject.toml gives `uv run pytest`
      (and `uv run ruff check .` when `[tool.ruff]` exists); package.json gives `npm test`
      when it has a `test` script and `npm run <s>` for each of `lint`, `typecheck`, `build`
      that it has (nothing for a script it lacks). `exam`: globs that match
      `tests/acceptance/<file>` and match neither `tests/unit/<file>` nor `src/<file>`.
      `required_checks`: `exam-integrity / exam-integrity` and `acceptance / gate`.
      An existing `.factory/factory.yaml` is never rewritten; the workflow below then uses
      its `exam` globs.
      (No ship-mode key: the profile has none yet, so setup infers none. Decision for the
      manager to record.)
  .factory/DECISIONS.md   a markdown file starting with a `#` heading.
  .factory/OWNER.md       a markdown file starting with a `#` heading that says secrets
                          stay the owner's (the word "secret").
  CLAUDE.md
      The user's text is kept byte for byte; a section is appended between the lines
      `<!-- factory:begin -->` and `<!-- factory:end -->` (each exactly once) that names
      `.factory/DECISIONS.md` and `.factory/OWNER.md`. A missing file is created holding just
      the section.
  .github/workflows/factory.yml
      `name: Factory`; triggers `pull_request` and `push` on the default branch; job
      `exam-integrity` calls `Shashkist/factory/.github/workflows/exam-integrity.yml@<pin>`
      with `exam-paths` = the profile's exam globs (whitespace separated); job `acceptance`
      calls `junit-gate.yml@<pin>` with a non-empty `test-command` (for Python it runs pytest
      on tests/acceptance with `--junitxml=acceptance.xml`; for a package.json-only repository
      `npm ci` first exactly when package-lock.json exists, then `node --test` with the junit
      reporter writing acceptance.xml; `--test-command CMD` is written verbatim) and has no
      `if:`. The job `exam-integrity` passes `ci-paths` that match the workflow file. No job
      names `secrets`, no job but the incident one has a write permission. No `${{ }}`
      expression and no `if:` holds a double-quoted string (Actions accepts single quotes only);
      the incident job's `if:` compares `head_branch` with the default branch as `'<name>'`.
  .github/workflows/factory-incident.yml
      `on: workflow_run` of `["Factory"]` (completed); job `incident` calls
      `incident.yml@<pin>` with `permissions: contents: read, issues: write`.
  Every `uses:` of the Factory is `@` a 40-hex SHA (never a branch or tag), the tag in a
  comment (`--pin-tag`).

Labels: for each name missing from `gh label list`, one `gh label create`. Present labels are
left alone (no create, no edit). The set includes `status:ready`, `status:in-progress`,
`status:done`, `status:needs-owner`, `priority:p0`, `priority:p1`, `priority:p2`,
`type:feature`, `type:bug`, `type:incident`, `phase:1`, and every created name starts with
`status:`, `priority:`, `type:` or `phase:`.

PR title: non-empty. PR body: lists every changed file path, the pin SHA and every created
label; no attribution of any kind.

Running again (criterion 2). Setup changes nothing and makes no `gh` write call, no commit,
no push and no new pull request when either
  (a) its pull request is still open (`gh pr list --head factory/setup --state open` finds it;
      the checked-out branch does not have the files yet), exit 0, the PR URL on stdout; or
  (b) the default branch already has every file above (the PR was merged) and all labels exist.

No secret: no token or API key from the environment is read into output, files, commits, PR
body or `gh` arguments.

The skill `plugin/skills/setup/SKILL.md` drives it: frontmatter `name: setup` and a
`description`; the body says to run `factory-tools setup`, names each step (prerequisites
git, gh, uv and Issues; the profile and `factory-tools profile check`; the `CLAUDE.md`
section; labels; the pinned CI workflow; the one pull request), says to ask only what cannot
be inferred and that running again is safe.
"""

import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import ROOT, env
from setup_world import (
    NODE_SCRIPTS,
    PYTHON_FILES,
    SENTINEL,
    USER_TEXT,
    World,
    git,
    node_files,
)
from test_issue_27_plugin_agents import FORBIDDEN

HEAD = "factory/setup"
BEGIN = "<!-- factory:begin -->"
END = "<!-- factory:end -->"
KIT_FILES = [
    ".factory/DECISIONS.md",
    ".factory/OWNER.md",
    ".factory/factory.yaml",
    ".github/workflows/factory-incident.yml",
    ".github/workflows/factory.yml",
    "CLAUDE.md",
]
LABELS = [
    "status:ready",
    "status:in-progress",
    "status:done",
    "status:needs-owner",
    "priority:p0",
    "priority:p1",
    "priority:p2",
    "type:feature",
    "type:bug",
    "type:incident",
    "phase:1",
]
PIN = "0123456789abcdef0123456789abcdef01234567"
USES = re.compile(r"^Shashkist/factory/\.github/workflows/([a-z-]+\.yml)@(.+)$")
FIX_HINT = re.compile(
    r"install|run |enable|sign in|log ?in|ask |settings|permission|access|https?://", re.I
)
KINDS: dict[str, dict[str, str]] = {
    "python": PYTHON_FILES,
    "node": node_files(NODE_SCRIPTS),
    "node-test-only": node_files({"test": "jest"}),
}
VERIFY = {  # kind -> (commands present, commands absent)
    "python": (["uv run pytest", "uv run ruff check"], ["npm"]),
    "node": (["npm test", "npm run lint", "npm run build"], ["uv ", "pytest"]),
    "node-test-only": (["npm test"], ["npm run lint", "npm run build", "uv ", "pytest"]),
}


ATTRIBUTION = r"claude|co-authored|generated with|\bAI\b"


def without_kit_paths(text: str) -> str:
    """The text minus the kit's own file names (CLAUDE.md is one of them)."""
    for path in KIT_FILES:
        text = text.replace(path, "")
    return text


@pytest.fixture(params=list(KINDS))
def kind(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture
def fresh(kind: str, tmp_path: Path) -> World:
    return World(tmp_path, KINDS[kind])


@pytest.fixture
def kit(fresh: World) -> World:
    r = fresh.run()
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    fresh.first_run = r  # type: ignore[attr-defined]
    return fresh


@pytest.fixture
def py(tmp_path: Path) -> World:
    return World(tmp_path, PYTHON_FILES)


def lines(r: subprocess.CompletedProcess[str]) -> list[str]:
    return [x for x in (r.stdout + "\n" + r.stderr).splitlines() if x.strip()]


def profile_of(w: World) -> dict[str, Any]:
    data = yaml.safe_load(w.pr_text(HEAD, ".factory/factory.yaml"))
    assert isinstance(data, dict)
    return data


def workflow_of(w: World, name: str) -> dict[str, Any]:
    data = yaml.safe_load(w.pr_text(HEAD, f".github/workflows/{name}"))
    assert isinstance(data, dict)
    return data


def calls_of(wf: dict[str, Any]) -> dict[str, tuple[str, str, dict[str, Any], str]]:
    """Factory workflow name -> (job id, pin, `with` inputs, job name)."""
    out = {}
    for jid, job in (wf.get("jobs") or {}).items():
        m = USES.match(str(job.get("uses", "")))
        if m:
            out[m.group(1)] = (jid, m.group(2), job.get("with") or {}, str(job.get("name", jid)))
    return out


def prs(w: World) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = w.state()["prs"]
    return out


STARTER = {
    "python": "tests/acceptance/test_factory_ready.py",
    "node": "tests/acceptance/factory-ready.test.mjs",
    "node-test-only": "tests/acceptance/factory-ready.test.mjs",
}
LOCK = json.dumps({"name": "widget", "lockfileVersion": 3, "requires": True, "packages": {}})
MJS_TEST = "import test from 'node:test';\ntest('m', () => {});\n"
MY_TEST = {
    "python": ("tests/acceptance/test_mine.py", "def test_mine():\n    assert True\n"),
    "node": ("tests/acceptance/mine.test.mjs", MJS_TEST),
    "node-test-only": ("tests/acceptance/mine.test.mjs", MJS_TEST),
}


def commit_shas(w: World) -> list[str]:
    """The commits of the setup branch, oldest first."""
    out = git(w.remote, "rev-list", "--reverse", f"main..{HEAD}")
    return out.split()


def commit_files(w: World, sha: str) -> list[str]:
    out = git(w.remote, "show", "--name-only", "--format=", sha)
    return sorted(x for x in out.splitlines() if x)


def gate_command(w: World) -> str:
    return str(calls_of(workflow_of(w, "factory.yml"))["junit-gate.yml"][2]["test-command"])


def run_ok(w: World, *extra: str) -> None:
    r = w.run(*extra)
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"


def remote_refs(w: World) -> str:
    return git(w.remote, "for-each-ref")


def run_exam_command(tree: Path, cmd: str) -> subprocess.CompletedProcess[str] | None:
    """Run the last step of a generated test-command in `tree`, as the gate would.

    Python: `uv run --with pytest pytest ARGS` runs here as `python -m pytest ARGS` (the same
    arguments; uv and the network are not needed, pytest is in the exam environment). Node: the
    `node --test ...` step runs for real when Node 22 or newer is installed (the junit reporter
    needs it); the shell glob is expanded here. Otherwise None: the caller then relies on the
    command-shape assertions it made (this exam never skips).
    """
    tokens = shlex.split(cmd.split("&&")[-1])
    e = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
    if "pytest" in tokens:
        i = len(tokens) - 1 - tokens[::-1].index("pytest")
        argv = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *tokens[i + 1 :]]
    elif tokens and tokens[0] == "node" and shutil.which("node"):
        version = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30)
        if int(re.sub(r"\D.*", "", version.stdout.strip().lstrip("v") or "0")) < 22:
            return None
        args: list[str] = []
        for t in tokens[1:]:
            hits = sorted(p.relative_to(tree).as_posix() for p in tree.glob(t)) if "*" in t else []
            args += hits or [t]
        argv = ["node", *args]
    else:
        return None
    return subprocess.run(
        argv, cwd=tree, env=e, capture_output=True, text=True, encoding="utf-8", timeout=180
    )


def passed_tests(report: Path) -> int:
    root = ET.parse(report).getroot()
    cases = list(root.iter("testcase"))
    bad = [c for c in cases if any(c.find(k) is not None for k in ("failure", "error", "skipped"))]
    return len(cases) - len(bad)


# --- Criterion 1: the expected files and the expected PR body ---


def test_first_run_opens_one_pr_with_a_starter_commit_then_exactly_the_kit_files(
    kit: World, kind: str
) -> None:
    shas = commit_shas(kit)
    assert len(shas) == 2
    assert commit_files(kit, shas[0]) == [STARTER[kind]]
    assert commit_files(kit, shas[1]) == KIT_FILES
    assert kit.pr_files(HEAD) == sorted([STARTER[kind], *KIT_FILES])
    assert len(prs(kit)) == 1
    pr = prs(kit)[0]
    assert (pr["baseRefName"], pr["headRefName"]) == ("main", HEAD)
    assert pr["title"].strip()
    assert [c for c in kit.write_calls() if c[:2] == ["pr", "create"]] == kit.write_calls()[-1:]


def test_first_run_prints_the_pr_url_and_leaves_the_checkout_alone(kit: World) -> None:
    assert prs(kit)[0]["url"] in kit.first_run.stdout  # type: ignore[attr-defined]
    assert kit.branch() == "main"
    assert kit.status() == ""
    assert not (kit.repo / ".factory").exists()


def test_profile_passes_profile_check(kit: World, tmp_path: Path) -> None:
    probe = tmp_path / "probe" / ".factory"
    probe.mkdir(parents=True)
    (probe / "factory.yaml").write_text(kit.pr_text(HEAD, ".factory/factory.yaml"), "utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check", ".factory/factory.yaml"],
        cwd=probe.parent,
        env=env(),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_profile_infers_verify_commands_from_the_repository_files(kit: World, kind: str) -> None:
    present, absent = VERIFY[kind]
    verify = profile_of(kit).get("verify") or {}
    runs = [c for group in verify.values() for c in group["run"]]
    assert runs, "verify is empty"
    text = "\n".join(runs)
    for want in present:
        assert want in text, f"{want!r} not in {runs}"
    for bad in absent:
        assert bad not in text, f"{bad!r} must not be in {runs}"


def test_profile_exam_globs_cover_acceptance_and_not_unit_or_source(kit: World) -> None:
    exam = profile_of(kit).get("exam")
    assert isinstance(exam, list) and exam

    def hit(path: str) -> bool:
        return any(fnmatch.fnmatch(path, g) for g in exam)

    assert hit("tests/acceptance/test_x.py")
    assert not hit("tests/unit/test_x.py")
    assert not hit("src/x.py")


def test_profile_requires_the_two_exam_checks_and_has_a_methodology(kit: World) -> None:
    p = profile_of(kit)
    assert isinstance(p.get("methodology"), str) and p["methodology"].strip()
    assert {"exam-integrity / exam-integrity", "acceptance / gate"} <= set(
        p.get("required_checks") or []
    )


def test_claude_md_gets_a_marked_section_and_keeps_the_user_text(kit: World, kind: str) -> None:
    text = kit.pr_text(HEAD, "CLAUDE.md")
    assert text.count(BEGIN) == 1 and text.count(END) == 1
    assert text.index(BEGIN) < text.index(END)
    section = text[text.index(BEGIN) : text.index(END)]
    assert ".factory/DECISIONS.md" in section and ".factory/OWNER.md" in section
    if kind == "python":
        original = git(kit.repo, "show", "main:CLAUDE.md")
        assert text.startswith(original)
        assert USER_TEXT in text


def test_decisions_and_owner_files_start_with_a_heading(kit: World) -> None:
    for name in ("DECISIONS.md", "OWNER.md"):
        assert kit.pr_text(HEAD, f".factory/{name}").lstrip().startswith("#")
    assert "secret" in kit.pr_text(HEAD, ".factory/OWNER.md").lower()


def test_ci_workflow_calls_the_three_reusable_workflows_pinned(kit: World) -> None:
    main = calls_of(workflow_of(kit, "factory.yml"))
    inc = calls_of(workflow_of(kit, "factory-incident.yml"))
    assert set(main) == {"exam-integrity.yml", "junit-gate.yml"}
    assert set(inc) == {"incident.yml"}
    for name, (_, pin, _, _) in {**main, **inc}.items():
        assert re.fullmatch(r"[0-9a-f]{40}( .*)?", pin.split(" #")[0]), f"{name} pin {pin!r}"
    for f in ("factory.yml", "factory-incident.yml"):
        text = kit.pr_text(HEAD, f".github/workflows/{f}")
        assert "@main" not in text and "@master" not in text
        assert "secrets." not in text


def test_ci_workflow_shape_matches_the_check_names_the_profile_requires(kit: World) -> None:
    wf = workflow_of(kit, "factory.yml")
    assert wf.get("name") == "Factory"
    triggers = wf.get("on", wf.get(True))
    assert "pull_request" in triggers and "push" in triggers
    main = calls_of(wf)
    assert main["exam-integrity.yml"][0] == "exam-integrity"
    gate_job = main["junit-gate.yml"][0]
    assert gate_job == "acceptance"
    assert "if" not in wf["jobs"][gate_job]
    assert str(main["junit-gate.yml"][2].get("test-command", "")).strip()
    profile_exam = profile_of(kit)["exam"]
    assert str(main["exam-integrity.yml"][2]["exam-paths"]).split() == profile_exam


def test_ci_python_exam_runs_pytest_with_a_junit_report(py: World) -> None:
    assert py.run().returncode == 0
    cmd = str(calls_of(workflow_of(py, "factory.yml"))["junit-gate.yml"][2]["test-command"])
    assert "pytest" in cmd and "--junitxml" in cmd


def test_incident_workflow_watches_the_factory_workflow_with_least_permissions(kit: World) -> None:
    wf = workflow_of(kit, "factory-incident.yml")
    run = (wf.get("on") or wf.get(True))["workflow_run"]
    assert run["workflows"] == ["Factory"]
    assert "completed" in run["types"]
    job = wf["jobs"]["incident"]
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    main = workflow_of(kit, "factory.yml")
    perms = [main.get("permissions"), *(j.get("permissions") for j in main["jobs"].values())]
    blob = json.dumps(perms)
    assert "write" not in blob


def test_explicit_pin_and_tag_are_used_everywhere(fresh: World) -> None:
    r = fresh.run("--pin", PIN, "--pin-tag", "v9.9.9")
    assert r.returncode == 0, r.stdout + r.stderr
    for f in ("factory.yml", "factory-incident.yml"):
        text = fresh.pr_text(HEAD, f".github/workflows/{f}")
        assert text.count(f"@{PIN}") >= 1
        assert "v9.9.9" in text
        assert re.findall(r"@([0-9a-f]{40})\b", text) == [PIN] * text.count("@" + PIN)
    assert PIN in prs(fresh)[0]["body"]


def test_pr_body_lists_the_files_the_pin_and_the_labels(kit: World) -> None:
    body = prs(kit)[0]["body"]
    for path in KIT_FILES:
        assert path in body, f"{path} missing from the PR body"
    pin = re.findall(r"@([0-9a-f]{40})\b", kit.pr_text(HEAD, ".github/workflows/factory.yml"))[0]
    assert pin in body
    for label in kit.state()["labels"]:
        assert label in body
    assert not re.search(ATTRIBUTION, without_kit_paths(body), re.I)


def test_labels_are_created_through_gh_in_the_four_families(kit: World) -> None:
    created = [c[2] for c in kit.calls() if c[:2] == ["label", "create"]]
    assert set(LABELS) <= set(created)
    assert len(created) == len(set(created))
    assert all(n.split(":")[0] in ("status", "priority", "type", "phase") for n in created)
    assert not any("--force" in c for c in kit.calls())
    allowed = (["label", "create"], ["pr", "create"])
    assert [c for c in kit.write_calls() if c[:2] not in allowed] == []
    assert kit.state()["unsupported"] == []


def test_existing_labels_are_not_created_again(py: World) -> None:
    py.set_state(labels=["type:bug", "status:ready"])
    assert py.run().returncode == 0
    created = [c[2] for c in py.calls() if c[:2] == ["label", "create"]]
    assert "type:bug" not in created and "status:ready" not in created
    assert set(LABELS) - {"type:bug", "status:ready"} <= set(created)
    assert set(LABELS) <= set(py.state()["labels"])


def test_an_existing_profile_is_kept_and_its_exam_globs_reach_the_workflow(py: World) -> None:
    mine = 'methodology: "0.1"\nexam:\n  - "qa/**"\n'
    (py.repo / ".factory").mkdir()
    (py.repo / ".factory" / "factory.yaml").write_text(mine, "utf-8")
    git(py.repo, "add", "-A")
    git(py.repo, "commit", "-m", "my profile")
    git(py.repo, "push", "origin", "main")
    r = py.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert ".factory/factory.yaml" not in py.pr_files(HEAD)
    wf = calls_of(workflow_of(py, "factory.yml"))
    assert str(wf["exam-integrity.yml"][2]["exam-paths"]).split() == ["qa/**"]


# --- D58: starter test, default exam commands, safe expressions, ci-paths ---

CUSTOM = "make exam \"ci\" && echo 'done'"
PYTHONISH = {
    "pyproject": PYTHON_FILES,
    "pyproject-and-package-json": {**PYTHON_FILES, **node_files(NODE_SCRIPTS)},
    "neither": {"README.md": "# widget\n"},
}


def test_an_existing_acceptance_test_means_one_commit_with_exactly_the_kit_files(
    kind: str, tmp_path: Path
) -> None:
    name, text = MY_TEST[kind]
    w = World(tmp_path, {**KINDS[kind], name: text})
    run_ok(w)
    assert len(commit_shas(w)) == 1
    assert w.pr_files(HEAD) == KIT_FILES
    assert gate_command(w).strip()


def test_test_command_flag_is_written_verbatim_and_no_starter_test_is_added(
    fresh: World,
) -> None:
    run_ok(fresh, "--test-command", CUSTOM)
    assert gate_command(fresh) == CUSTOM
    assert len(commit_shas(fresh)) == 1
    assert fresh.pr_files(HEAD) == KIT_FILES
    assert git(fresh.remote, "ls-tree", "-r", "--name-only", HEAD, "tests/acceptance").strip() == ""


@pytest.mark.parametrize("files", list(PYTHONISH.values()), ids=list(PYTHONISH))
def test_default_python_exam_command_runs_pytest_on_acceptance_and_writes_junit(
    files: dict[str, str], tmp_path: Path
) -> None:
    w = World(tmp_path, files)
    run_ok(w)
    cmd = gate_command(w)
    assert "pytest" in cmd and "tests/acceptance" in cmd
    assert "--junitxml=acceptance.xml" in cmd
    assert "npm" not in cmd and "node --test" not in cmd
    shas = commit_shas(w)
    assert len(shas) == 2
    assert commit_files(w, shas[0]) == [STARTER["python"]]
    assert commit_files(w, shas[1]) == KIT_FILES


@pytest.mark.parametrize("lockfile", [False, True], ids=["no-lockfile", "lockfile"])
def test_default_node_exam_command_writes_junit_and_runs_npm_ci_only_with_a_lockfile(
    lockfile: bool, tmp_path: Path
) -> None:
    files = node_files(NODE_SCRIPTS)
    if lockfile:
        files["package-lock.json"] = LOCK
    w = World(tmp_path, files)
    run_ok(w)
    cmd = gate_command(w)
    assert "--test-reporter=junit" in cmd and "acceptance.xml" in cmd
    assert "tests/acceptance" in cmd and "pytest" not in cmd
    if lockfile:
        assert re.search(r"\bnpm ci\b", cmd), cmd
        assert cmd.index("npm ci") < cmd.index("node --test"), cmd
    else:
        assert "npm ci" not in cmd, cmd
    assert commit_files(w, commit_shas(w)[0]) == [STARTER["node"]]


def test_the_starter_test_passes_under_the_default_test_command_and_writes_junit(
    kit: World, kind: str, tmp_path: Path
) -> None:
    """Runs the generated command's pytest/node step in a checkout of the setup branch.

    Python always runs (as `python -m pytest`, same arguments: no uv, no network needed). Node
    runs when Node 22+ is installed; otherwise only the command shape is asserted (never a skip).
    """
    tree = tmp_path / "tree"
    git(tmp_path, "clone", "--quiet", "--branch", HEAD, str(kit.remote), str(tree))
    cmd = gate_command(kit)
    if kind == "python":
        assert "pytest" in cmd and "--junitxml=acceptance.xml" in cmd
    else:
        assert "--test-reporter=junit" in cmd and "acceptance.xml" in cmd
    r = run_exam_command(tree, cmd)
    if r is None:
        assert kind != "python"
        return
    assert r.returncode == 0, r.stdout + r.stderr
    report = tree / "acceptance.xml"
    assert report.is_file(), "the test-command wrote no acceptance.xml"
    assert passed_tests(report) >= 1
    gate = subprocess.run(
        [sys.executable, "-m", "factory_tools.ci.junit_gate", str(report)],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert gate.returncode == 0, gate.stdout + gate.stderr
    report.unlink()
    (tree / ".factory" / "factory.yaml").unlink()
    broken = run_exam_command(tree, cmd)
    assert broken is not None and broken.returncode != 0, "the starter must check the profile"


def expressions(text: str) -> list[str]:
    return re.findall(r"\$\{\{(.*?)\}\}", text, re.S)


def conditions(node: Any) -> list[Any]:
    out: list[Any] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "if":
                out.append(v)
            out += conditions(v)
    elif isinstance(node, list):
        for v in node:
            out += conditions(v)
    return out


@pytest.mark.parametrize("name", ["factory.yml", "factory-incident.yml"])
def test_actions_expressions_and_conditions_hold_no_double_quoted_string(
    kit: World, name: str
) -> None:
    text = kit.pr_text(HEAD, f".github/workflows/{name}")
    for e in expressions(text):
        assert '"' not in e, f"double quote in expression {e!r}"
    for cond in conditions(workflow_of(kit, name)):
        assert '"' not in str(cond), f"double quote in if: {cond!r}"


def test_the_incident_condition_compares_head_branch_with_the_default_branch(kit: World) -> None:
    cond = str(workflow_of(kit, "factory-incident.yml")["jobs"]["incident"]["if"])
    assert re.search(r"head_branch\s*==\s*'main'|'main'\s*==\s*[\w.]*head_branch", cond), cond


def test_exam_integrity_passes_ci_paths_that_match_the_workflow_file(kit: World) -> None:
    inputs = calls_of(workflow_of(kit, "factory.yml"))["exam-integrity.yml"][2]
    globs = str(inputs.get("ci-paths", "")).split()
    assert globs, "no ci-paths input"
    assert any(fnmatch.fnmatch(".github/workflows/factory.yml", g) for g in globs), globs


# --- D58: the kit is built from the fetched default branch ---


def merge_on_the_remote(w: World) -> None:
    """The setup PR merges (fast-forward) and its branch is deleted; the local clone is stale."""
    git(w.remote, "update-ref", "refs/heads/main", f"refs/heads/{HEAD}")
    git(w.remote, "branch", "-D", HEAD)
    s = w.state()
    s["prs"][0]["state"] = "MERGED"
    w.set_state(prs=s["prs"])


def test_a_rerun_after_a_merge_with_a_stale_local_default_branch_changes_nothing(
    kit: World,
) -> None:
    merge_on_the_remote(kit)
    local_main = git(kit.repo, "rev-parse", "main").strip()
    kit.clear_calls()
    before = remote_refs(kit)
    r = kit.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert kit.write_calls() == []
    assert remote_refs(kit) == before
    assert len(prs(kit)) == 1
    assert git(kit.repo, "rev-parse", "main").strip() == local_main
    assert kit.status() == "" and kit.branch() == "main"


def test_unpushed_local_commits_never_appear_in_the_setup_pr(py: World) -> None:
    (py.repo / "local_only.txt").write_text("local\n", "utf-8")
    with (py.repo / "CLAUDE.md").open("a", encoding="utf-8") as f:
        f.write("LOCAL-ONLY-LINE\n")
    git(py.repo, "add", "--", "local_only.txt", "CLAUDE.md")
    git(py.repo, "commit", "-m", "local only work")
    local = git(py.repo, "rev-parse", "main").strip()
    before = py.remote_main()
    run_ok(py)
    assert py.pr_files(HEAD) == sorted([STARTER["python"], *KIT_FILES])
    assert "LOCAL-ONLY-LINE" not in py.pr_text(HEAD, "CLAUDE.md")
    assert local not in git(py.remote, "rev-list", HEAD).split()
    assert "local only work" not in git(py.remote, "log", "--format=%B", f"main..{HEAD}")
    assert py.remote_main() == before
    assert git(py.repo, "rev-parse", "main").strip() == local
    assert py.status() == "" and py.branch() == "main"


def test_the_kit_is_built_on_the_default_branch_as_fetched_from_origin(
    py: World, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    git(tmp_path, "clone", "--quiet", str(py.remote), str(other))
    git(other, "config", "user.name", "Other User")
    git(other, "config", "user.email", "other@example.invalid")
    (other / "later.txt").write_text("later\n", "utf-8")
    git(other, "add", "--", "later.txt")
    git(other, "commit", "-m", "later work")
    git(other, "push", "origin", "main")
    local = git(py.repo, "rev-parse", "main").strip()
    run_ok(py)
    assert git(py.remote, "cat-file", "-p", f"{HEAD}:later.txt").strip() == "later"
    assert py.pr_files(HEAD) == sorted([STARTER["python"], *KIT_FILES])
    assert git(py.repo, "rev-parse", "main").strip() == local
    assert py.status() == "" and py.branch() == "main"


def test_a_clone_with_no_local_default_branch_still_works(py: World, tmp_path: Path) -> None:
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "--quiet", str(py.remote), str(clone))
    git(clone, "checkout", "-b", "topic")
    git(clone, "branch", "-D", "main")
    r = py.run(target=clone)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(prs(py)) == 1 and prs(py)[0]["url"] in r.stdout
    assert py.pr_files(HEAD) == sorted([STARTER["python"], *KIT_FILES])
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD").strip() == "topic"
    assert git(clone, "status", "--porcelain", "--untracked-files=all") == ""


def test_a_failed_fetch_stops_before_any_label_or_pr_is_created(py: World, tmp_path: Path) -> None:
    git(py.repo, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    refs = py.refs()
    r = py.run()
    assert r.returncode != 0
    assert "Traceback" not in r.stdout + r.stderr
    assert py.write_calls() == []
    assert py.state()["labels"] == [] and prs(py) == []
    assert py.refs() == refs and py.status() == ""


# --- Nothing goes straight to main; no secret ---


def test_nothing_is_pushed_to_the_default_branch(fresh: World) -> None:
    before = fresh.remote_main()
    local = git(fresh.repo, "rev-parse", "main").strip()
    assert fresh.run().returncode == 0
    assert fresh.remote_main() == before
    assert git(fresh.repo, "rev-parse", "main").strip() == local
    heads = sorted(git(fresh.remote, "for-each-ref", "--format=%(refname)", "refs/heads").split())
    assert heads == ["refs/heads/factory/setup", "refs/heads/main"]
    assert fresh.branch() == "main"
    msg = git(fresh.remote, "log", "--format=%an %ae %B", f"main..{HEAD}")
    assert not re.search(ATTRIBUTION, without_kit_paths(msg), re.I)


def test_no_secret_from_the_environment_is_read_into_anything(kit: World) -> None:
    blobs = [json.dumps(kit.state()), json.dumps(prs(kit))]
    for f in KIT_FILES:
        blobs.append(kit.pr_text(HEAD, f))
    assert not any(SENTINEL in b for b in blobs)
    r = kit.run()
    assert SENTINEL not in r.stdout + r.stderr


# --- Criterion 2: running again changes nothing ---


def test_second_run_with_the_pr_still_open_changes_nothing(kit: World) -> None:
    kit.clear_calls()
    refs = kit.refs()
    r = kit.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert kit.write_calls() == []
    assert kit.refs() == refs
    assert len(prs(kit)) == 1
    assert prs(kit)[0]["url"] in r.stdout
    assert kit.status() == "" and kit.branch() == "main"


def test_third_run_is_the_same_as_the_second(kit: World) -> None:
    kit.run()
    kit.clear_calls()
    refs = kit.refs()
    assert kit.run().returncode == 0
    assert kit.write_calls() == [] and kit.refs() == refs and len(prs(kit)) == 1


def test_second_run_after_the_pr_was_merged_changes_nothing(kit: World) -> None:
    git(kit.repo, "fetch", "origin")
    git(kit.repo, "merge", "--ff-only", f"origin/{HEAD}")
    git(kit.repo, "push", "origin", "main")
    s = kit.state()
    s["prs"][0]["state"] = "MERGED"
    kit.set_state(prs=s["prs"])
    kit.clear_calls()
    refs = kit.refs()
    claude = (kit.repo / "CLAUDE.md").read_bytes()
    r = kit.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert kit.write_calls() == []
    assert kit.refs() == refs
    assert len(prs(kit)) == 1
    assert kit.status() == ""
    assert (kit.repo / "CLAUDE.md").read_bytes() == claude
    assert claude.decode("utf-8").count(BEGIN) == 1


# --- Criterion 3: a missing prerequisite stops setup with one clear line ---

STOPS = [
    pytest.param({"missing": "git"}, r"\bgit\b", id="git-missing"),
    pytest.param({"missing": "gh"}, r"\bgh\b", id="gh-missing"),
    pytest.param({"missing": "uv"}, r"\buv\b", id="uv-missing"),
    pytest.param({"missing": "gh,uv"}, r"\b(gh|uv)\b", id="gh-and-uv-missing"),
    pytest.param({"state": {"auth": False}}, r"gh auth login", id="gh-signed-out"),
    pytest.param({"state": {"permission": "READ"}}, r"push|write", id="no-push-rights"),
    pytest.param({"state": {"permission": "TRIAGE"}}, r"push|write", id="triage-only"),
    pytest.param({"state": {"issues_enabled": False}}, r"issues", id="issues-disabled"),
]


@pytest.mark.parametrize(("how", "names"), STOPS)
def test_a_missing_prerequisite_stops_with_one_clear_line_and_writes_nothing(
    py: World, how: dict[str, Any], names: str
) -> None:
    if "state" in how:
        py.set_state(**how["state"])
    refs = py.refs()
    r = py.run(missing=how.get("missing", ""))
    assert r.returncode != 0
    out = lines(r)
    assert len(out) == 1, f"want one line, got {out!r}"
    assert re.search(names, out[0], re.I), out[0]
    assert FIX_HINT.search(out[0]), f"no fix in {out[0]!r}"
    assert "Traceback" not in r.stdout + r.stderr
    assert py.write_calls() == []
    assert py.refs() == refs
    assert py.status() == ""
    assert not (py.repo / ".factory").exists() and not (py.repo / ".github").exists()
    assert prs(py) == [] and py.state()["labels"] == []


def test_a_missing_prerequisite_exits_2(py: World) -> None:
    r = py.run(missing="uv")
    assert r.returncode == 2
    assert len(lines(r)) == 1 and re.search(r"\buv\b", lines(r)[0])


def test_a_directory_that_is_not_a_git_repository_stops_with_one_line(tmp_path: Path) -> None:
    w = World(tmp_path, PYTHON_FILES)
    plain = tmp_path / "plain"
    plain.mkdir()
    r = w.run(target=plain)
    assert r.returncode != 0
    assert len(lines(r)) == 1 and re.search(r"git|repositor", lines(r)[0], re.I)
    assert list(plain.iterdir()) == []
    assert w.write_calls() == []


@pytest.mark.parametrize("pin", ["main", "abc123", "A" * 40, "0" * 39])
def test_a_pin_that_is_not_a_full_sha_is_refused_before_anything_is_written(
    py: World, pin: str
) -> None:
    refs = py.refs()
    r = py.run("--pin", pin)
    assert r.returncode != 0
    assert len(lines(r)) == 1 and "pin" in lines(r)[0].lower()
    assert py.write_calls() == [] and py.refs() == refs and py.status() == ""


# --- The skill that drives it ---

SKILL = ROOT / "plugin" / "skills" / "setup" / "SKILL.md"


def skill_text() -> str:
    assert SKILL.is_file(), "missing plugin/skills/setup/SKILL.md"
    return SKILL.read_text(encoding="utf-8")


def test_skill_has_frontmatter_name_setup_and_a_description() -> None:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", skill_text(), re.DOTALL)
    assert m, "no YAML frontmatter"
    fm = yaml.safe_load(m.group(1))
    assert fm.get("name") == "setup"
    assert str(fm.get("description", "")).strip()


@pytest.mark.parametrize(
    "pattern",
    [
        r"factory-tools setup",
        r"\bgit\b",
        r"\bgh\b",
        r"\buv\b",
        r"\bissues\b",
        r"profile check",
        r"factory\.yaml",
        r"CLAUDE\.md",
        r"DECISIONS\.md",
        r"OWNER\.md",
        r"\blabels?\b",
        r"workflow",
        r"\bpin(ned)?\b",
        r"one (PR|pull request)|single (PR|pull request)",
        r"\bask",
        r"again|idempotent|re-?run",
    ],
)
def test_skill_names_each_step(pattern: str) -> None:
    assert re.search(pattern, skill_text(), re.I), f"the skill never mentions {pattern!r}"


def test_skill_keeps_to_the_plugin_rules() -> None:
    text = skill_text()
    for bad in FORBIDDEN:
        assert bad not in text
    assert not re.search(r"co-authored|generated with", text, re.I)
