"""Make a repository factory-ready in one pull request (#131, spec 19).

`factory-tools setup [PATH] [--pin SHA] [--pin-tag TAG]` checks the prerequisites, then writes the
profile, the decision and owner files, a marked `CLAUDE.md` section and two pinned CI workflows on
the branch `factory/setup`, creates the missing labels and opens ONE pull request. It never
prompts and never touches the checkout: the work happens in a temporary worktree of the default
branch. A file that already exists is kept; running again with the PR open, or after it merged,
changes nothing. A missing prerequisite is exit 2 with one line that says how to fix it.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import yaml

from factory_tools import profile

HEAD = "factory/setup"
DEFAULT_PIN = "29a613e65389cbee2dc646cec25e71863d00064c"
DEFAULT_TAG = "v0.2.0"
USES = "Shashkist/factory/.github/workflows"
BEGIN, END = "<!-- factory:begin -->", "<!-- factory:end -->"
LABELS = {
    "status": ("0e8a16", ["ready", "in-progress", "done", "needs-owner"]),
    "priority": ("d93f0b", ["p0", "p1", "p2"]),
    "type": ("1d76db", ["feature", "bug", "incident"]),
    "phase": ("5319e7", ["1"]),
}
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
    view = run(root, "gh", "repo", "view", "--json", "nameWithOwner,viewerPermission,"
               "hasIssuesEnabled,defaultBranchRef", check=False)  # fmt: skip
    if view.returncode != 0:
        raise Stop("gh cannot read this repository: check the `origin` remote and your access.")
    repo = json.loads(view.stdout)
    if repo["viewerPermission"] not in ("WRITE", "MAINTAIN", "ADMIN"):
        raise Stop(f"you cannot push to {repo['nameWithOwner']}: ask an owner for write access.")
    if not shutil.which("uv"):
        raise Stop("uv was not found: install uv from https://docs.astral.sh/uv and run again.")
    if not repo["hasIssuesEnabled"]:
        raise Stop(f"Issues are disabled on {repo['nameWithOwner']}: enable them in its settings.")
    return root, repo


def infer_profile(root: Path) -> dict[str, Any]:
    """The profile for the files found in the repository."""
    verify: dict[str, Any] = {}
    py = root / "pyproject.toml"
    if py.is_file():
        run_py = ["uv run pytest"]
        if "ruff" in tomllib.loads(py.read_text("utf-8")).get("tool", {}):
            run_py.append("uv run ruff check .")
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


def workflows(branch: str, exam: list[str], python: bool, pin: str, tag: str) -> dict[str, str]:
    def uses(name: str) -> str:
        return f"uses: {USES}/{name}@{pin} # {tag}"

    if python:
        test, note = "uv run pytest tests/acceptance -q --junitxml=acceptance.xml", ""
    else:
        test = "npm test -- tests/acceptance"
        note = "      # Make this command write acceptance.xml (a JUnit report).\n"
    q = json.dumps(branch)
    factory = f"""name: Factory
on:
  pull_request:
  push:
    branches: [{q}]

permissions:
  contents: read

jobs:
  exam-integrity:
    if: github.event_name == 'pull_request'
    {uses("exam-integrity.yml")}
    with:
      exam-paths: {json.dumps(" ".join(exam))}
  acceptance:
    {uses("junit-gate.yml")}
    with:
{note}      test-command: {json.dumps(test)}
"""
    run_ctx = "github.event.workflow_run"
    incident = f"""name: Factory incident
on:
  workflow_run:
    workflows: ["Factory"]
    types: [completed]

jobs:
  incident:
    if: {run_ctx}.head_branch == {q} && {run_ctx}.event == 'push'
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
        ".github/workflows/factory.yml": factory,
        ".github/workflows/factory-incident.yml": incident,
    }


def create_labels(root: Path) -> list[str]:
    out = run(root, "gh", "label", "list", "--limit", "500", "--json", "name").stdout
    have = {x["name"] for x in json.loads(out)}
    created = []
    for family, (color, names) in LABELS.items():
        for n in names:
            if f"{family}:{n}" not in have:
                run(root, "gh", "label", "create", f"{family}:{n}", "--color", color,
                    "--description", f"Factory {family}")  # fmt: skip
                created.append(f"{family}:{n}")
    return created


def put(wt: Path, rel: str, data: str) -> None:
    p = wt / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data.encode("utf-8"))


def body(files: list[str], pin: str, tag: str, labels: list[str]) -> str:
    lines = ["Makes this repository ready for the Factory.", "", "Files:"]
    lines += [f"- `{f}`" for f in files]
    lines += ["", f"CI pin: `{pin}` ({tag}). Move it in a pull request to take a newer release."]
    lines += ["", "Labels created: " + (", ".join(f"`{x}`" for x in labels) or "none")]
    lines += ["", "Check `.factory/factory.yaml`, then merge. Secrets stay the owner's."]
    return "\n".join(lines) + "\n"


def write_kit(wt: Path, branch: str, pin: str, tag: str) -> list[str]:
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
    wanted.update(workflows(branch, exam, (wt / "pyproject.toml").is_file(), pin, tag))
    for rel, text in wanted.items():
        if not (wt / rel).exists():
            put(wt, rel, text)
            changed.append(rel)
    claude = wt / "CLAUDE.md"
    old = claude.read_bytes().decode("utf-8") if claude.exists() else ""
    if BEGIN not in old:
        sep = "" if not old or old.endswith("\n\n") else "\n" if old.endswith("\n") else "\n\n"
        put(wt, "CLAUDE.md", old + sep + CLAUDE_SECTION)
        changed.append("CLAUDE.md")
    return sorted(changed)


def setup(path: Path, pin: str, tag: str) -> str | None:
    """Returns the pull request URL, or None when there is nothing to do."""
    if not re.fullmatch(r"[0-9a-f]{40}", pin):
        raise Stop("--pin must be a full 40-character lowercase hex commit SHA of the Factory.")
    root, repo = prerequisites(path)
    branch = repo["defaultBranchRef"]["name"]
    listed = run(root, "gh", "pr", "list", "--head", HEAD, "--state", "open", "--json",
                 "number,url,headRefName,state").stdout  # fmt: skip
    for pr in json.loads(listed):
        if pr["headRefName"] == HEAD and pr["state"].upper() == "OPEN":
            return str(pr["url"])
    labels = create_labels(root)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        wt = Path(tmp) / "wt"
        run(root, "git", "worktree", "add", "--detach", str(wt), branch)
        try:
            changed = write_kit(wt, branch, pin, tag)
            if not changed:
                return None
            run(wt, "git", "add", "--", *changed)
            run(wt, "git", "commit", "-m", "chore(factory): make the repository factory-ready")
            run(wt, "git", "push", "origin", f"HEAD:refs/heads/{HEAD}")
        finally:
            run(root, "git", "worktree", "remove", "--force", str(wt), check=False)
    made = run(root, "gh", "pr", "create", "--base", branch, "--head", HEAD,
               "--title", "Make the repository factory-ready",
               "--body", body(changed, pin, tag, labels)).stdout.strip()  # fmt: skip
    return made.splitlines()[-1] if made else None


def run_setup(args: argparse.Namespace) -> int:
    try:
        url = setup(Path(args.path).resolve(), args.pin, args.pin_tag)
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
    p.set_defaults(func=run_setup)
