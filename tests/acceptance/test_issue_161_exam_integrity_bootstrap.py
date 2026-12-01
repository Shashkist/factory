"""Exam for #161: exam integrity bootstraps the whole-PR rule when the base has no profile.

Spec: exam integrity and the setup kit (D58, D62). On a fresh repository the setup pull request
holds the exam-only starter commit and the workflows, which the generated `ci-paths` make CI
surface, so the whole-PR rule "PR changes the exam together with the CI surface" fails on the very
PR that installs the gate. The judge has `--bootstrap` for this case; the reusable
`exam-integrity.yml` must pass it exactly when the base branch, as fetched, holds no
`.factory/factory.yaml`. The per-commit rules (exam and code apart, no exam after code, no merge
commits) run in every case.

How this exam observes it: the reusable workflow's `run` steps are executed as written, in bash,
against real temporary git repositories (a bare remote, a clone with `origin/<base>` fetched and
the PR head checked out), with the judge from THIS checkout copied to `.factory-tools/` as the
workflow expects. `/usr/bin/python3` is mapped to the interpreter running this exam, the Actions
expressions of each step's `env` are resolved here, and `$GITHUB_ENV` writes carry over to later
steps. Steps that need GitHub (`gh api`) are not run; no exam-commit marker is in play.

Left to the release step, not tested here, because the release does not exist yet:
- criterion 3: the new tag and the move of setup's DEFAULT_PIN / DEFAULT_TAG to it. This exam only
  holds the constants well-formed (a full 40-hex SHA, a `vX.Y.Z` tag) and the docs example in step
  with them; no future SHA is pinned.
- criterion 4: removing the D62 note from the setup PR body once the pin holds the fix. The note
  contract below holds NOW (the note is present exactly when the setup PR holds the starter commit
  and a `.github/workflows/` path). At the release the note cases change: a fresh repository's PR
  body then carries no note at all, and the "no note" cases stay as they are.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import ROOT, SRC
from setup_world import NODE_SCRIPTS, PYTHON_FILES, World, node_files
from setup_world import git as world_git

WORKFLOW = ROOT / ".github" / "workflows" / "exam-integrity.yml"
JUDGE = SRC / "factory_tools" / "ci" / "exam_integrity.py"
CI_SURFACE_MSG = "PR changes the exam together with the CI surface"
PROFILE = ".factory/factory.yaml"
SETUP_HEAD = "factory/setup"
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Exam",
    "GIT_AUTHOR_EMAIL": "exam@example.invalid",
    "GIT_COMMITTER_NAME": "Exam",
    "GIT_COMMITTER_EMAIL": "exam@example.invalid",
}


# --- the workflow's run steps, executed as written ---


def bash() -> str:
    """Git Bash on Windows (not the WSL launcher), plain bash elsewhere."""
    if os.name == "nt":
        for p in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
        ):
            if Path(p).is_file():
                return p
        git = shutil.which("git")
        if git:
            cand = Path(git).resolve().parents[1] / "bin" / "bash.exe"
            if cand.is_file():
                return str(cand)
    found = shutil.which("bash")
    assert found, "bash is needed to run the workflow's steps"
    return found


def g(cwd: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert r.returncode == 0, f"git {' '.join(args)} failed: {r.stderr}"
    return r.stdout.strip()


def resolve(expr: str, ctx: dict[str, str]) -> str:
    """The value of an Actions expression made of `||` and the names the workflow may use."""

    def one(tok: str) -> str:
        tok = tok.strip()
        if tok in ctx:
            return ctx[tok]
        if tok.startswith("'") and tok.endswith("'"):
            return tok[1:-1]
        raise AssertionError(f"this exam cannot resolve the expression `{tok}`")

    for tok in expr.split("||"):
        val = one(tok)
        if val:
            return val
    return ""


# Keys of the workflow, the job and a run step that this harness models. Any other key (a step
# `if:`, `working-directory:`, `shell:`, `defaults:`, `continue-on-error:`, a job `if:` ...) could
# change what runs, so the exam fails closed on it instead of running the step as if it were absent.
# YAML reads the key `on` as True
WORKFLOW_KEYS: set[Any] = {"name", "on", True, "permissions", "env", "jobs"}
JOB_KEYS = {"runs-on", "timeout-minutes", "steps", "env", "permissions"}
STEP_KEYS = {"name", "run", "env", "uses", "with"}


def unmodelled(node: dict[Any, Any], modelled: set[Any], where: str) -> None:
    extra = sorted(map(str, set(node) - modelled))
    assert not extra, f"this exam does not model {where} key(s) {extra}; it fails closed"


def workflow_parts() -> tuple[dict[str, str], dict[str, str], list[dict[str, Any]]]:
    """(workflow env, job env, the judge steps); fails on any key it does not model."""
    wf = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    unmodelled(wf, WORKFLOW_KEYS, "workflow-level")
    assert list(wf["jobs"]) == ["exam-integrity"], list(wf["jobs"])
    job = wf["jobs"]["exam-integrity"]
    unmodelled(job, JOB_KEYS, "job-level")
    run_steps = [s for s in job["steps"] if "run" in s]
    for s in run_steps:
        unmodelled(s, STEP_KEYS, f"step {s.get('name')!r}")
    assert any("exam_integrity.py" in s["run"] for s in run_steps), "no step runs the judge"
    steps = [s for s in run_steps if "gh api" not in s["run"]]
    return wf.get("env") or {}, job.get("env") or {}, steps


def judge_steps() -> list[dict[str, Any]]:
    return workflow_parts()[2]


def run_workflow(
    clone: Path,
    base: str,
    head: str,
    exam_paths: str = "",
    ci_paths: str = "",
    base_ref_input: str = "",
) -> tuple[int, str]:
    """Run the judge steps of exam-integrity.yml in `clone`; (exit code, output).

    `base` is `github.base_ref`; `base_ref_input` is `inputs.base-ref` (wins when non-empty)."""
    dest = clone / ".factory-tools" / "src" / "factory_tools" / "ci"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy(JUDGE, dest / "exam_integrity.py")
    py = shlex.quote(sys.executable.replace("\\", "/"))
    ctx = {
        "inputs.base-ref": base_ref_input,
        "inputs.exam-paths": exam_paths,
        "inputs.ci-paths": ci_paths,
        "github.base_ref": base,
        "github.event.pull_request.base.ref": base,
        "github.event.pull_request.head.sha": head,
        "github.event.pull_request.number": "1",
        "github.repository": "acme/widget",
        "github.token": "not-a-token",
        "job.workflow_repository": "Shashkist/factory",
        "job.workflow_sha": "0" * 40,
    }
    env_file = clone / ".factory-tools" / "github_env"
    env_file.write_text("", encoding="utf-8")
    carried: dict[str, str] = {"EXAM_COMMITS": ""}
    out = ""
    wf_env, job_env, steps = workflow_parts()
    for step in steps:
        env = {**os.environ, **GIT_ENV, **carried}
        # workflow env, then job env, then the step's own env (the step wins)
        merged = {**wf_env, **job_env, **(step.get("env") or {})}
        for k, v in merged.items():
            env[k] = re.sub(r"\$\{\{\s*(.+?)\s*\}\}", lambda m: resolve(m.group(1), ctx), str(v))
        env["MSYS2_ARG_CONV_EXCL"] = "*"  # Git Bash must not rewrite `ref:path` arguments
        env["GITHUB_ENV"] = env_file.resolve().as_posix()
        script = step["run"].replace("/usr/bin/python3", py)
        r = subprocess.run(
            [bash(), "-c", script],
            cwd=clone,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        out += r.stdout + r.stderr
        if r.returncode != 0:
            return r.returncode, out
        for line in env_file.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            carried[k] = v
        env_file.write_text("", encoding="utf-8")
    return 0, out


class Repo:
    """A bare remote, a clone, a `main` base and a PR branch `pr` checked out."""

    def __init__(self, base: Path, base_files: dict[str, str]) -> None:
        base.mkdir(parents=True, exist_ok=True)
        self.remote = base / "remote.git"
        self.clone = base / "caller"
        g(base, "init", "--bare", "-b", "main", str(self.remote))
        g(base, "clone", "-q", str(self.remote), str(self.clone))
        g(self.clone, "checkout", "-q", "-b", "main")
        self.commit(dict(base_files), "base")
        g(self.clone, "push", "-q", "-u", "origin", "main")
        g(self.clone, "checkout", "-q", "-b", "pr")

    def commit(self, files: dict[str, str | None], msg: str) -> None:
        """Write the files (None deletes) and commit exactly them."""
        for rel, text in files.items():
            p = self.clone / rel
            if text is None:
                g(self.clone, "rm", "-q", "--", rel)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            g(self.clone, "add", "--", rel)
        g(self.clone, "commit", "-q", "-m", msg)

    def branch(self, name: str, files: dict[str, str | None], msg: str) -> None:
        """A second remote branch cut from `main` with `files` committed on it."""
        g(self.clone, "checkout", "-q", "-b", name, "main")
        self.commit(files, msg)
        g(self.clone, "push", "-q", "origin", name)
        g(self.clone, "checkout", "-q", "pr")

    def judge(self, base_ref: str = "main", **kw: str) -> tuple[int, str]:
        g(self.clone, "fetch", "-q", "origin")
        return run_workflow(self.clone, base_ref, g(self.clone, "rev-parse", "HEAD"), **kw)


BASE_NO_PROFILE = {"README.md": "widget\n", "src/widget.py": "VALUE = 1\n"}
BASE_PROFILE = {**BASE_NO_PROFILE, PROFILE: "methodology: '0.2'\n"}
STARTER = {"tests/acceptance/test_factory_ready.py": "def test_ready():\n    assert True\n"}
WORKFLOWS = {
    ".github/workflows/factory.yml": "name: Factory\non: pull_request\njobs: {}\n",
    ".github/workflows/factory-incident.yml": "name: Incident\non: push\njobs: {}\n",
}
SETUP_INPUTS = {"exam_paths": "tests/acceptance/**", "ci_paths": ".github/workflows/**"}


@pytest.fixture
def no_profile(tmp_path: Path) -> Repo:
    return Repo(tmp_path / "np", BASE_NO_PROFILE)


@pytest.fixture
def with_profile(tmp_path: Path) -> Repo:
    return Repo(tmp_path / "wp", BASE_PROFILE)


# --- criterion 1: --bootstrap exactly when the base has no profile ---


@pytest.mark.parametrize("inputs", [{}, SETUP_INPUTS], ids=["defaults", "setup-inputs"])
def test_base_without_profile_passes_the_starter_plus_workflows_pull_request(
    no_profile: Repo, inputs: dict[str, str]
) -> None:
    no_profile.commit(STARTER, "test(factory): add a starter acceptance test")
    no_profile.commit({**WORKFLOWS, PROFILE: "methodology: '0.2'\n"}, "kit")
    code, out = no_profile.judge(**inputs)
    assert code == 0, out
    assert CI_SURFACE_MSG not in out


@pytest.mark.parametrize("inputs", [{}, SETUP_INPUTS], ids=["defaults", "setup-inputs"])
def test_base_with_profile_fails_exam_together_with_the_ci_surface(
    with_profile: Repo, inputs: dict[str, str]
) -> None:
    with_profile.commit(STARTER, "test: exam")
    with_profile.commit(WORKFLOWS, "ci: workflows")
    code, out = with_profile.judge(**inputs)
    assert code != 0
    assert CI_SURFACE_MSG in out


def test_a_pull_request_that_deletes_the_profile_does_not_bootstrap_itself(
    with_profile: Repo,
) -> None:
    with_profile.commit(STARTER, "test: exam")
    with_profile.commit({**WORKFLOWS, PROFILE: None}, "ci: workflows, drop the profile")
    code, out = with_profile.judge()
    assert code != 0
    assert CI_SURFACE_MSG in out


def test_a_pull_request_that_edits_the_profile_with_exam_and_ci_still_fails(
    with_profile: Repo,
) -> None:
    with_profile.commit(STARTER, "test: exam")
    with_profile.commit({**WORKFLOWS, PROFILE: "methodology: '0.3'\n"}, "ci: workflows, profile")
    code, out = with_profile.judge()
    assert code != 0
    assert CI_SURFACE_MSG in out


def test_the_decision_follows_the_input_base_ref_when_it_has_a_profile_and_github_base_ref_none(
    no_profile: Repo,
) -> None:
    """`inputs.base-ref` names a branch with a profile; `github.base_ref` one without."""
    no_profile.branch("with-profile", {PROFILE: "methodology: '0.2'\n"}, "profile")
    no_profile.commit(STARTER, "test: exam")
    no_profile.commit(WORKFLOWS, "ci: workflows")
    code, out = no_profile.judge(base_ref="main", base_ref_input="with-profile")
    assert code != 0
    assert CI_SURFACE_MSG in out


def test_the_decision_follows_the_input_base_ref_when_it_has_no_profile_and_github_base_ref_has(
    with_profile: Repo,
) -> None:
    """`inputs.base-ref` names a branch without a profile; `github.base_ref` one with."""
    with_profile.branch("bare", {PROFILE: None}, "no profile")
    with_profile.commit(STARTER, "test: exam")
    with_profile.commit(WORKFLOWS, "ci: workflows")
    code, out = with_profile.judge(base_ref="main", base_ref_input="bare")
    assert code == 0, out
    assert CI_SURFACE_MSG not in out


def test_base_with_profile_still_passes_an_exam_only_pull_request(with_profile: Repo) -> None:
    with_profile.commit(STARTER, "test: exam")
    code, out = with_profile.judge()
    assert code == 0, out


def test_base_with_profile_still_passes_a_ci_only_pull_request(with_profile: Repo) -> None:
    with_profile.commit(WORKFLOWS, "ci: workflows")
    code, out = with_profile.judge()
    assert code == 0, out


def test_base_without_profile_still_refuses_exam_and_code_in_one_commit(no_profile: Repo) -> None:
    no_profile.commit({**STARTER, "src/widget.py": "VALUE = 2\n"}, "test and code together")
    code, out = no_profile.judge()
    assert code != 0
    assert "exam and code together" in out


def test_base_without_profile_still_refuses_exam_after_code(no_profile: Repo) -> None:
    no_profile.commit({"src/widget.py": "VALUE = 2\n"}, "code")
    no_profile.commit(STARTER, "test after code")
    code, out = no_profile.judge()
    assert code != 0
    assert "after code" in out


def test_base_without_profile_still_refuses_merge_commits(no_profile: Repo) -> None:
    g(no_profile.clone, "checkout", "-q", "-b", "side", "main")
    no_profile.commit({"notes.txt": "side\n"}, "side work")
    g(no_profile.clone, "checkout", "-q", "pr")
    no_profile.commit(STARTER, "starter")
    g(no_profile.clone, "merge", "--no-ff", "-q", "-m", "merge side", "side")
    code, out = no_profile.judge()
    assert code != 0
    assert "merge commits" in out


# --- criterion 5: a fresh repository's setup PR, built by setup, replayed through the judge ---

KINDS = {
    "python": PYTHON_FILES,
    "node": node_files(NODE_SCRIPTS),
    "node-test-only": node_files({"test": "jest"}),
}


@pytest.fixture(params=list(KINDS))
def setup_pr(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[World, Path]:
    w = World(tmp_path, KINDS[request.param])
    r = w.run()
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    caller = tmp_path / "caller"
    g(tmp_path, "clone", "-q", str(w.remote), str(caller))
    g(caller, "checkout", "-q", SETUP_HEAD)
    return w, caller


def generated_inputs(w: World) -> dict[str, str]:
    text = world_git(w.remote, "show", f"{SETUP_HEAD}:.github/workflows/factory.yml")
    job = yaml.safe_load(text)["jobs"]["exam-integrity"]["with"]
    return {"exam_paths": job["exam-paths"], "ci_paths": job["ci-paths"]}


def test_a_fresh_repositorys_setup_pull_request_passes_the_judge(
    setup_pr: tuple[World, Path],
) -> None:
    w, caller = setup_pr
    head = g(caller, "rev-parse", "HEAD")
    code, out = run_workflow(caller, "main", head, **generated_inputs(w))
    assert code == 0, out
    assert CI_SURFACE_MSG not in out


def test_the_same_setup_pull_request_fails_once_the_base_holds_a_profile(
    setup_pr: tuple[World, Path],
) -> None:
    """The bootstrap is not blanket: the same PR on a base with a profile fails."""
    w, caller = setup_pr
    head = g(caller, "rev-parse", "HEAD")
    inputs = generated_inputs(w)
    # a base that already has the profile: the PR's own first commit's parent plus the profile
    g(caller, "checkout", "-q", "-b", "with-profile", "origin/main")
    (caller / ".factory").mkdir(exist_ok=True)
    (caller / PROFILE).write_text("methodology: '0.2'\n", encoding="utf-8")
    g(caller, "add", "--", PROFILE)
    g(caller, "commit", "-q", "-m", "profile on the base")
    g(caller, "update-ref", "refs/remotes/origin/with-profile", "HEAD")
    code, out = run_workflow(caller, "with-profile", head, **inputs)
    assert code != 0
    assert CI_SURFACE_MSG in out


# --- the setup PR note (D62): present only when the PR holds the starter and a workflows path ---

NOTE_TAG = re.compile(r"#161")


def pr_body(w: World) -> str:
    prs = w.state()["prs"]
    assert len(prs) == 1, prs
    return str(prs[0]["body"])


def test_fresh_repository_setup_pr_with_the_profile_carries_no_note(tmp_path: Path) -> None:
    """D78 item 3 (#187): the setup PR of a fresh repository adds .factory/factory.yaml, so the
    exam integrity gate already bootstraps on it; the D62 note (CI_SURFACE_MSG) is absent."""
    w = World(tmp_path, PYTHON_FILES)
    assert w.run().returncode == 0
    changed = w.pr_files(SETUP_HEAD)
    assert ".factory/factory.yaml" in changed, changed
    body = pr_body(w)
    assert CI_SURFACE_MSG not in body
    assert not NOTE_TAG.search(body)


def test_no_note_when_the_workflows_are_already_on_the_default_branch(tmp_path: Path) -> None:
    w = World(tmp_path, {**PYTHON_FILES, **WORKFLOWS})
    r = w.run()
    assert r.returncode == 0, r.stdout + r.stderr
    changed = w.pr_files(SETUP_HEAD)
    assert "tests/acceptance/test_factory_ready.py" in changed, changed  # the starter is in
    assert not any(p.startswith(".github/workflows/") for p in changed), changed
    body = pr_body(w)
    assert CI_SURFACE_MSG not in body
    assert not NOTE_TAG.search(body)


def test_no_note_when_there_is_no_starter_commit(tmp_path: Path) -> None:
    mine = {"tests/acceptance/test_mine.py": "def test_mine():\n    assert True\n"}
    w = World(tmp_path, {**PYTHON_FILES, **mine})
    r = w.run()
    assert r.returncode == 0, r.stdout + r.stderr
    changed = w.pr_files(SETUP_HEAD)
    assert any(p.startswith(".github/workflows/") for p in changed), changed
    assert "tests/acceptance/test_factory_ready.py" not in changed
    body = pr_body(w)
    assert CI_SURFACE_MSG not in body
    assert not NOTE_TAG.search(body)


# --- docs: the setup section tells about the note and links the issue ---


def setup_section() -> str:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    m = re.search(r"^## `factory-tools setup`\n(.*?)(?=^## )", text, re.S | re.M)
    assert m, "docs/tools.md has no setup section"
    return m.group(1)


def test_tools_doc_setup_section_names_the_note_and_links_the_issue() -> None:
    paras = [p for p in setup_section().split("\n\n") if re.search(r"issues/161", p)]
    assert paras, "the setup section does not link Shashkist/factory issue 161"
    para = " ".join(paras).lower()
    assert "note" in para, para
    assert "fresh" in para, para
    assert "exam" in para, para


# --- criterion 3 (held well-formed only): the pin constants ---


def test_setup_pin_constants_are_a_full_sha_and_a_release_tag_in_step_with_the_docs() -> None:
    sys.path.insert(0, str(SRC))
    try:
        from factory_tools import setup as setup_mod
    finally:
        sys.path.remove(str(SRC))
    assert re.fullmatch(r"[0-9a-f]{40}", setup_mod.DEFAULT_PIN)
    assert re.fullmatch(r"v\d+\.\d+\.\d+", setup_mod.DEFAULT_TAG)
    section = setup_section()
    assert setup_mod.DEFAULT_PIN in section
    assert setup_mod.DEFAULT_TAG in section
