"""Make a repository factory-ready in one pull request (#131, spec 19).

`factory-tools setup [PATH] [--pin SHA] [--pin-tag TAG] [--test-command CMD]` checks the
prerequisites, then writes the profile, the decision and owner files, a marked `CLAUDE.md` section
and two pinned CI workflows on the branch `factory/setup`, creates the missing labels and opens ONE
pull request. It never prompts and never touches the checkout: it fetches `origin <default>` and
works in a temporary worktree of what it fetched, so a stale local default branch and unpushed
local commits change nothing. A fresh repository (no file under `tests/acceptance`, no
`--test-command`) gets a starter acceptance test in a first, exam-only commit (D58). A file that
already exists is kept; running again with the PR open, or after it merged, changes nothing. A
missing prerequisite is exit 2 with one line that says how to fix it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import yaml

from factory_tools import profile, repos

HEAD = "factory/setup"
DEFAULT_PIN = "29a613e65389cbee2dc646cec25e71863d00064c"
DEFAULT_TAG = "v0.2.0"
USES = "Shashkist/factory/.github/workflows"
BEGIN, END = "<!-- factory:begin -->", "<!-- factory:end -->"
LABELS = (*repos.LABELS, "phase:1")
COLORS = {"status": "0e8a16", "priority": "d93f0b", "type": "1d76db", "phase": "5319e7"}
STARTER_COMMIT = "test(factory): add a starter acceptance test"
STARTER_PY = (
    "tests/acceptance/test_factory_ready.py",
    '''"""Starter acceptance test: the repository carries its factory profile."""

from pathlib import Path


def test_the_factory_profile_exists():
    root = Path(__file__).resolve().parents[2]
    assert (root / ".factory" / "factory.yaml").is_file()
''',
)
STARTER_JS = (
    "tests/acceptance/factory-ready.test.mjs",
    """import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { describe, it } from 'node:test';

describe('factory-ready', () => {
  it('the repository carries its factory profile', () => {
    assert.ok(existsSync(new URL('../../.factory/factory.yaml', import.meta.url)));
  });
});
""",
)
PY_EXAM = "uv run --with pytest pytest tests/acceptance -q --junitxml=acceptance.xml"
PY_EXAM_NO_PROJECT = PY_EXAM.replace("uv run ", "uv run --no-project ")
JS_EXAM = (
    "node --test --test-reporter=junit --test-reporter-destination=acceptance.xml "
    "tests/acceptance/*.test.mjs"
)
JS_EXTENSIONS = ("mjs", "cjs", "js")
CLAUDE_SECTION = f"""{BEGIN}
## Factory

This repository is built by the Factory: issues are picked, built against an exam, reviewed and
merged through pull requests.

- Project facts (verify commands, exam paths, required checks): `.factory/factory.yaml`.
- Every decision and assumption is recorded in `.factory/DECISIONS.md`.
- What waits for the owner is listed in `.factory/OWNER.md`.

Rules: the exam is written first and never changes together with the code; nothing goes straight
to the default branch; secrets are installed by the owner, never by an agent.
{END}
"""
DECISIONS = (
    "# Decisions\n\nEvery decision and assumption of the Factory, newest last. Each entry names "
    "the context, the decision, why, and how to revert it.\n"
)
OWNER = (
    "# Waiting for the owner\n\nWhat only the owner can do: accounts, money, DNS and secrets. "
    "Secrets are installed by the owner, never by an agent; list the exact command here.\n"
)


class Stop(Exception):
    """A prerequisite is missing or the arguments are unusable (exit 2, one line)."""


def run(cwd: Path | str, *cmd: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, check=False,
    )  # fmt: skip
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r


def prerequisites(path: Path) -> tuple[Path, dict[str, Any]]:
    """The repository root and `gh repo view`, or Stop with the one line that fixes it."""
    if not shutil.which("git"):
        raise Stop("git was not found: install git from https://git-scm.com and run setup again.")
    top = run(path, "git", "rev-parse", "--show-toplevel", check=False) if path.is_dir() else None
    if top is None or top.returncode != 0:
        raise Stop(f"{path} is not a git repository: run setup inside a clone of your repository.")
    root = Path(top.stdout.strip())
    if not shutil.which("gh"):
        raise Stop("gh was not found: install the GitHub CLI from https://cli.github.com first.")
    if run(root, "gh", "auth", "status", check=False).returncode != 0:
        raise Stop("gh is not signed in: run `gh auth login`, then run setup again.")
    origin = run(root, "git", "remote", "get-url", "origin", check=False).stdout.strip()
    if not origin:
        raise Stop("this repository has no remote named origin: add it, then run setup again.")
    named = re.search(r"[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", origin)
    view = run(root, "gh", "repo", "view", named.group(1) if named else origin, "--json",
               "nameWithOwner,viewerPermission,hasIssuesEnabled,defaultBranchRef",
               check=False)  # fmt: skip
    if view.returncode != 0:
        raise Stop("gh cannot read this repository: check the `origin` remote and your access.")
    repo = json.loads(view.stdout)
    if repo["viewerPermission"] not in ("WRITE", "MAINTAIN", "ADMIN"):
        raise Stop(f"you cannot push to {repo['nameWithOwner']}: ask an owner for write access.")
    if not shutil.which("uv"):
        raise Stop("uv was not found: install uv from https://docs.astral.sh/uv and run again.")
    if not repo["hasIssuesEnabled"]:
        raise Stop(f"Issues are disabled on {repo['nameWithOwner']}: enable them in its settings.")
    for key, env in (("user.name", "NAME"), ("user.email", "EMAIL")):
        if not (
            run(root, "git", "config", "--get", key, check=False).stdout.strip()
            or os.environ.get(f"GIT_AUTHOR_{env}")
        ):
            raise Stop(f"git {key} is not set: run `git config --global {key} <value>` and again.")
    return root, repo


def read_pyproject(py: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(py.read_text("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        raise Stop("pyproject.toml is not valid TOML in UTF-8: fix it, run setup again.") from None


def infer_profile(root: Path) -> dict[str, Any]:
    """The profile for the files found in the repository."""
    verify: dict[str, Any] = {}
    py = root / "pyproject.toml"
    if py.is_file():
        data = read_pyproject(py)
        # `uv run` needs a [project] table (#162); without one, run the tools outside a project.
        if "project" in data:
            run_py = ["uv run pytest"]
            ruff = "uv run ruff check ."
        else:
            run_py = ["uv run --no-project --with pytest pytest"]
            ruff = "uvx ruff check ."
        if "ruff" in data.get("tool", {}):
            run_py.append(ruff)
        verify["python"] = {"run": run_py}
    pkg = root / "package.json"
    if pkg.is_file():
        scripts = json.loads(pkg.read_text("utf-8")).get("scripts", {})
        run_js = (["npm test"] if "test" in scripts else []) + [
            f"npm run {s}" for s in ("lint", "typecheck", "build") if s in scripts
        ]
        if run_js:
            verify["node"] = {"run": run_js}
    return {
        "methodology": "0.2",
        "verify": verify,
        "exam": ["tests/acceptance/**"],
        "required_checks": ["exam-integrity / exam-integrity", "acceptance / gate"],
    }


def quoted(text: str) -> str:
    """A string inside an Actions expression: single quotes only, `'` doubled."""
    return "'" + text.replace("'", "''") + "'"


def exam_command(root: Path) -> str:
    """The default exam command for the files found (D58): Node only when only package.json."""
    py = root / "pyproject.toml"
    if (root / "package.json").is_file() and not py.is_file():
        npm_ci = "npm ci && " if (root / "package-lock.json").is_file() else ""
        folder = root / "tests" / "acceptance"
        found = [e for e in JS_EXTENSIONS if any(folder.rglob(f"*.test.{e}"))]
        if not found:
            return npm_ci + JS_EXAM
        globs = " ".join(f"'tests/acceptance/**/*.test.{e}'" for e in found)
        return npm_ci + JS_EXAM.replace("tests/acceptance/*.test.mjs", globs)
    if py.is_file():
        if "project" not in read_pyproject(py):
            return PY_EXAM_NO_PROJECT
    return PY_EXAM


def workflows(branch: str, exam: list[str], test: str, pin: str, tag: str) -> dict[str, str]:
    def uses(name: str) -> str:
        return f"uses: {USES}/{name}@{pin} # {tag}"

    q = json.dumps(branch)
    factory = f"""name: CI
on:
  pull_request:
  push:
    branches: [{q}]

permissions:
  contents: read

jobs:
  exam-integrity:
    if: github.event_name == 'pull_request'
    permissions:
      contents: read
      pull-requests: read
    {uses("exam-integrity.yml")}
    with:
      exam-paths: {json.dumps(" ".join(exam))}
      ci-paths: ".github/workflows/**"
  acceptance:
    {uses("junit-gate.yml")}
    with:
      test-command: {json.dumps(test)}
"""
    run_ctx = "github.event.workflow_run"
    incident = f"""name: Factory incident
on:
  workflow_run:
    workflows: ["CI"]
    types: [completed]

jobs:
  incident:
    if: {run_ctx}.head_branch == {quoted(branch)} && {run_ctx}.event == 'push'
    permissions:
      contents: read
      issues: write
    {uses("incident.yml")}
    with:
      workflow-name: ${{{{ {run_ctx}.name }}}}
      run-url: ${{{{ {run_ctx}.html_url }}}}
      conclusion: ${{{{ {run_ctx}.conclusion }}}}
"""
    return {
        ".github/workflows/ci.yml": factory,
        ".github/workflows/factory-incident.yml": incident,
    }


def create_labels(root: Path, slug: str) -> list[str]:
    out = run(root, "gh", "label", "list", "-R", slug, "--limit", "500", "--json", "name").stdout
    have = {x["name"] for x in json.loads(out)}
    created = []
    for name in LABELS:
        if name not in have:
            family = name.split(":")[0]
            run(root, "gh", "label", "create", name, "-R", slug, "--color", COLORS[family],
                "--description", f"Factory {family}")  # fmt: skip
            created.append(name)
    return created


STARTER_NOTE = (
    'Expected once: `exam-integrity` fails on this pull request with "PR changes the exam '
    'together with the CI surface". The default branch already has a profile '
    "(`.factory/factory.yaml`), "
    "so the whole-PR rule applies, and this one PR adds the starter test `{starter}` (its own "
    "exam-only first commit) and the workflows together; the per-commit rules still pass "
    "(Shashkist/factory#161, D62): check the starter commit, then merge this PR by hand."
)


def put(wt: Path, rel: str, data: str) -> None:
    p = wt / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data.encode("utf-8"))


CI_REL = ".github/workflows/ci.yml"
OLD_REL = ".github/workflows/factory.yml"


# Each required exam check `<caller> / <job>` binds to the job whose shown name (`name:`,
# else the job id) is the caller, and that job must call the matching pinned workflow.
EXAM_CALLERS = (("exam-integrity", "exam-integrity.yml"), ("acceptance", "junit-gate.yml"))


def missing_exam_jobs(text: str) -> bool:
    """True when a required exam caller has no job showing its name and calling its workflow."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError:
        return True
    jobs = doc.get("jobs") if isinstance(doc, dict) else None
    shown = [
        (str(j.get("name") or jid), str(j.get("uses", "")))
        for jid, j in (jobs.items() if isinstance(jobs, dict) else [])
        if isinstance(j, dict)
    ]
    return not all(
        any(name == caller and uses.startswith(f"{USES}/{wf}@") for name, uses in shown)
        for caller, wf in EXAM_CALLERS
    )


def kit_notes(wt: Path) -> list[str]:
    """Instructions for a repository whose own workflow setup keeps or must not duplicate."""
    notes: list[str] = []
    kept = wt / CI_REL
    if kept.exists() and missing_exam_jobs(kept.read_text("utf-8", errors="replace")):
        notes.append(
            f"{CI_REL} is kept as it is but lacks the `exam-integrity` and `acceptance` jobs "
            "(calling the pinned reusable workflows): add both jobs, the profile requires "
            "`exam-integrity / exam-integrity` and `acceptance / gate`."
        )
    if (wt / OLD_REL).exists():
        notes.append(
            f"{OLD_REL} (the old kit) exists, so {CI_REL} is not written: rename factory.yml "
            "to ci.yml, name the workflow CI, and point factory-incident.yml at CI."
        )
    return notes


def body(
    files: list[str], pin: str, tag: str, labels: list[str], starter: str = "",
    notes: list[str] | None = None,
) -> str:  # fmt: skip
    lines = ["Makes this repository ready for the Factory.", "", "Files:"]
    lines += [f"- `{f}`" for f in files]
    if (
        starter
        and ".factory/factory.yaml" not in files
        and any(f.startswith(".github/workflows/") for f in files)
    ):
        lines += ["", STARTER_NOTE.format(starter=starter)]
    if notes:
        lines += ["", "To do by hand:"] + [f"- {n}" for n in notes]
    lines += ["", f"CI pin: `{pin}` ({tag}). Move it in a pull request to take a newer release."]
    lines += ["", "Labels created: " + (", ".join(f"`{x}`" for x in labels) or "none")]
    lines += ["", "Check `.factory/factory.yaml`, then merge. Secrets stay the owner's."]
    return "\n".join(lines) + "\n"


def write_kit(wt: Path, branch: str, pin: str, tag: str, test_command: str | None) -> list[str]:
    """Write every kit file the default branch lacks into `wt`; the paths written."""
    changed: list[str] = []
    prof_path = wt / ".factory" / "factory.yaml"
    if prof_path.exists():
        found, problems = profile.load_profile(prof_path, root=wt)
        if found is None or problems:
            raise RuntimeError("the existing .factory/factory.yaml fails `profile check`")
        exam = list(found.exam)
    else:
        data = infer_profile(wt)
        exam = data["exam"]
        put(wt, ".factory/factory.yaml", yaml.safe_dump(data, sort_keys=False))
        _, problems = profile.load_profile(prof_path, root=wt)
        if problems:
            raise RuntimeError("the inferred profile fails `profile check`: " + problems[0].message)
        changed.append(".factory/factory.yaml")
    wanted = {".factory/DECISIONS.md": DECISIONS, ".factory/OWNER.md": OWNER}
    test = test_command if test_command is not None else exam_command(wt)
    wanted.update(workflows(branch, exam, test, pin, tag))
    if (wt / OLD_REL).exists():
        wanted.pop(CI_REL, None)
    kept = wt / ".github" / "workflows" / "ci.yml"
    if kept.exists():
        try:
            doc = yaml.safe_load(kept.read_text("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError):
            doc = None
        found_name = doc.get("name") if isinstance(doc, dict) else None
        if found_name != "CI":
            what = (
                "cannot be read as a workflow"
                if not isinstance(doc, dict)
                else "has no `name:`"
                if found_name is None
                else f"is named {found_name!r}"
            )
            print(
                f"warning: kept .github/workflows/ci.yml {what}, not 'CI': the "
                "generated factory-incident.yml listens on workflows: [\"CI\"], so it will "
                "not fire; rename the workflow to CI.",
                file=sys.stderr,
            )
    for note in kit_notes(wt):
        print(f"warning: {note}", file=sys.stderr)
    for rel, text in wanted.items():
        if not (wt / rel).exists():
            put(wt, rel, text)
            changed.append(rel)
    claude = wt / "CLAUDE.md"
    try:
        old = claude.read_bytes().decode("utf-8") if claude.exists() else ""
    except UnicodeDecodeError:
        raise Stop("CLAUDE.md is not valid UTF-8: save it as UTF-8 and run setup again.") from None
    if BEGIN not in old:
        sep = "" if not old or old.endswith("\n\n") else "\n" if old.endswith("\n") else "\n\n"
        put(wt, "CLAUDE.md", old + sep + CLAUDE_SECTION)
        changed.append("CLAUDE.md")
    return sorted(changed)


def starter_test(wt: Path) -> tuple[str, str]:
    """The starter acceptance test for the files found in `wt`."""
    return STARTER_JS if exam_command(wt).startswith(("node", "npm")) else STARTER_PY


def needs_starter(wt: Path, test_command: str | None) -> bool:
    folder = wt / "tests" / "acceptance"
    has_tests = folder.is_dir() and any(f.is_file() for f in folder.rglob("*"))
    return test_command is None and not has_tests


def fetch_default(root: Path, branch: str) -> str:
    """Fetch `origin <branch>` and return the commit fetched (one line on failure)."""
    r = run(root, "git", "fetch", "origin", branch, check=False)
    if r.returncode != 0:
        why = " ".join((r.stderr.strip() or r.stdout.strip()).split())
        raise RuntimeError(f"git fetch origin {branch} failed: {why}")
    return run(root, "git", "rev-parse", "FETCH_HEAD^{commit}").stdout.strip()


OWN_SUBJECTS = {STARTER_COMMIT, "chore(factory): make the repository factory-ready"}


def leftover_tip(root: Path, base: str) -> str | None:
    """The tip of a leftover remote `factory/setup` (None: absent); Stop on foreign commits."""
    listed = run(root, "git", "ls-remote", "origin", f"refs/heads/{HEAD}").stdout.split()
    if not listed:
        return None
    tip = listed[0]
    fetched = run(root, "git", "fetch", "origin", f"refs/heads/{HEAD}", check=False)
    subjects = None
    if fetched.returncode == 0:
        log = run(root, "git", "log", "--format=%s", f"{base}..{tip}", check=False)
        subjects = log.stdout.splitlines() if log.returncode == 0 else None
    if subjects is None or any(x not in OWN_SUBJECTS for x in subjects):
        raise Stop(f"the remote branch {HEAD} holds commits setup did not make: "
                   f"delete it with: git push origin --delete {HEAD}")  # fmt: skip
    return tip


def setup(path: Path, pin: str, tag: str, test_command: str | None = None) -> str | None:
    """Returns the pull request URL, or None when there is nothing to do."""
    if not re.fullmatch(r"[0-9a-f]{40}", pin):
        raise Stop("--pin must be a full 40-character lowercase hex commit SHA of the Factory.")
    if test_command is not None and not test_command.strip():
        raise Stop("--test-command must not be empty: give the command that runs your exam.")
    root, repo = prerequisites(path)
    branch = repo["defaultBranchRef"]["name"]
    slug = str(repo["nameWithOwner"])
    listed = run(root, "gh", "pr", "list", "-R", slug, "--head", HEAD, "--state", "open", "--json",
                 "number,url,headRefName,state,isCrossRepository").stdout  # fmt: skip
    for pr in json.loads(listed):
        if pr.get("isCrossRepository") is True:
            continue  # a fork's PR from its own `factory/setup` branch is not ours
        if pr["headRefName"] == HEAD and pr["state"].upper() == "OPEN":
            return str(pr["url"])
    base = fetch_default(root, branch)
    tip = leftover_tip(root, base)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        wt = Path(tmp) / "wt"
        run(root, "git", "worktree", "add", "--detach", str(wt), base)
        try:
            changed = write_kit(wt, branch, pin, tag, test_command)
            notes = kit_notes(wt)
            starter = ""
            if changed and needs_starter(wt, test_command):
                starter, text = starter_test(wt)
                put(wt, starter, text)
            if not changed:
                create_labels(root, slug)
                return None
            if starter:
                run(wt, "git", "add", "--", starter)
                run(wt, "git", "commit", "-m", STARTER_COMMIT)
            run(wt, "git", "add", "--", *changed)
            run(wt, "git", "commit", "-m", "chore(factory): make the repository factory-ready")
            # A leftover made only of setup's own commits is replaced, under a lease (D92).
            lease = [f"--force-with-lease=refs/heads/{HEAD}:{tip}"] if tip else []
            run(wt, "git", "push", *lease, "origin", f"HEAD:refs/heads/{HEAD}")
            labels = create_labels(root, slug)
        finally:
            run(root, "git", "worktree", "remove", "--force", str(wt), check=False)
    files = sorted([*changed, starter] if starter else changed)
    made = run(root, "gh", "pr", "create", "-R", slug, "--base", branch, "--head", HEAD,
               "--title", "Make the repository factory-ready",
               "--body", body(files, pin, tag, labels, starter, notes)).stdout.strip()  # fmt: skip
    return made.splitlines()[-1] if made else None


def run_setup(args: argparse.Namespace) -> int:
    try:
        url = setup(Path(args.path).resolve(), args.pin, args.pin_tag, args.test_command)
    except Stop as stop:
        print(stop, file=sys.stderr)
        return 2
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 1
    print(url or "already set up: nothing to do")
    return 0


def add_commands(groups: Any) -> None:
    p = groups.add_parser("setup", help="make a repository factory-ready in one pull request")
    p.add_argument("path", nargs="?", default=".", help="the repository (default: here)")
    p.add_argument("--pin", default=DEFAULT_PIN, help="40-hex commit of the reusable workflows")
    p.add_argument("--pin-tag", default=DEFAULT_TAG, help="the release tag written in a comment")
    p.add_argument("--test-command", help="the command that runs the exam, written verbatim")
    p.set_defaults(func=run_setup)
