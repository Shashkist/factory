"""Connect or disconnect a repository from an issue (`factory-tools repos connect <n>`).

The requester is checked first (the owner, or a login in docs/factory/members.yaml), then the repo.
The change to docs/factory/repos.yaml goes through a pull request. Every handled outcome exits 0.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

REPOS = "docs/factory/repos.yaml"
MEMBERS = "docs/factory/members.yaml"
PROFILE = ".factory/factory.yaml"
SHIPS = ("main-ci", "deploy-smoke")
SLUG = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\Z")
PUSH = ("WRITE", "MAINTAIN", "ADMIN")
LABELS = (
    "status:ready",
    "status:in-progress",
    "status:in-review",
    "status:done",
    "priority:p0",
    "priority:p1",
    "priority:p2",
    "type:feature",
    "type:bug",
)
STARTER = """\
methodology: "0.1"

labels:
  ready: "status:ready"
  in-progress: "status:in-progress"
  done: "status:done"
  p0: "priority:p0"
  p1: "priority:p1"
  feature: "type:feature"
"""
SMOKE = """
# Name the workflow that checks the live site after a deploy.
smoke:
  workflow: smoke.yml
"""
RULES = """\
## Rules

1. Every change is an issue, a branch `f/<issue>-<slug>` and a pull request into the default branch.
2. The acceptance tests are written first and are never changed together with the code.
3. Secrets are installed by the owner. Never print, commit or log one.
4. Commit by explicit path list. Done means: checks green, merged, and the result checked for real.
"""


def _run(cmd: list[str], cwd: str | Path | None = None) -> str:
    p = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if p.returncode != 0:
        raise RuntimeError(" ".join(cmd[:4]) + ": " + (p.stderr or p.stdout).strip()[:300])
    return p.stdout


def _gh(*args: str, cwd: str | Path | None = None) -> str:
    return _run(["gh", *args], cwd)


def _branch_pr(
    cwd: Path, branch: str, files: dict[str, str], title: str, body: str, repo: str
) -> str:
    """Commit `files` on `branch`, push it to origin, open the PR, return to where it was."""
    was = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd).strip()
    if was == "HEAD":
        was = _run(["git", "rev-parse", "HEAD"], cwd).strip()
    _run(["git", "checkout", "-q", "-B", branch], cwd)
    try:
        for rel, text in files.items():
            (cwd / rel).parent.mkdir(parents=True, exist_ok=True)
            (cwd / rel).write_text(text, encoding="utf-8", newline="\n")
        _run(["git", "add", "--", *files], cwd)
        _run(["git", "commit", "-q", "-m", title, "--", *files], cwd)
        _run(["git", "push", "-q", "-f", "origin", branch], cwd)
        url = _gh(
            "pr", "create", "-R", repo, "--head", branch, "--title", title, "--body", body, cwd=cwd
        )
    finally:
        _run(["git", "checkout", "-q", was], cwd)
        _run(["git", "branch", "-D", "-q", branch], cwd)
    return url.strip().splitlines()[-1]


def _edit_list(want: list[dict[str, Any]], text_edit: Callable[[], str]) -> str:
    """Edit the list as text, so comments survive; dump it when the text edit is not exact."""
    out = text_edit()
    try:
        if yaml.safe_load(out) == want:
            return out
    except yaml.YAMLError:
        pass
    return yaml.safe_dump(want, sort_keys=False)


def _add(text: str, entries: list[dict[str, Any]], entry: dict[str, Any]) -> str:
    block = (
        f"- repo: {entry['repo']}\n  path: {json.dumps(entry['path'])}\n"
        f"  ship: {entry['ship']}\n  default: false\n"
    )
    return _edit_list([*entries, entry], lambda: text.rstrip("\n") + "\n" + block)


def _remove(text: str, entries: list[dict[str, Any]], slug: str) -> str:
    def cut() -> str:
        out: list[str] = []
        skipping = False
        for ln in text.splitlines():
            if ln.startswith("- "):
                skipping = (
                    re.match(rf"^- repo:\s*[\"']?{re.escape(slug)}[\"']?\s*$", ln) is not None
                )
            if not skipping:
                out.append(ln)
        return "\n".join(out) + "\n"

    return _edit_list([e for e in entries if e["repo"] != slug], cut)


def _say(n: int, factory: str, text: str, close: bool) -> None:
    _gh("issue", "comment", str(n), "-R", factory, "--body", text)
    if close:
        _gh("issue", "close", str(n), "-R", factory)
    print(("closed: " if close else "left open: ") + text.splitlines()[0])


def _profile_pr(clone: Path, slug: str, ship: str) -> str | None:
    if (clone / PROFILE).exists():
        return None
    files = {PROFILE: STARTER + (SMOKE if ship == "deploy-smoke" else "")}
    claude = clone / "CLAUDE.md"
    old = claude.read_text(encoding="utf-8") if claude.exists() else ""
    if not re.search(r"(?m)^## Rules", old):
        files["CLAUDE.md"] = (old.rstrip("\n") + "\n\n" if old.strip() else "") + RULES
    body = "A starter profile and the rules section. Edit the verify commands and areas."
    return _branch_pr(
        clone, "f/factory-profile", files, "chore(factory): starter profile", body, slug
    )


def _disconnect(
    a: argparse.Namespace,
    here: Path,
    text: str,
    entries: list[dict[str, Any]],
    entry: dict[str, Any] | None,
    slug: str,
    name: str,
) -> None:
    if entry is None:
        _say(a.issue, a.repo, f"{slug} is not connected; nothing to remove.", True)
    elif entry.get("default"):
        _say(
            a.issue,
            a.repo,
            f"{slug} is the default repository and is not disconnected here.",
            False,
        )
    else:
        pr = _branch_pr(
            here,
            f"f/disconnect-{name}",
            {REPOS: _remove(text, entries, slug)},
            f"chore(factory): disconnect {slug}",
            f"Disconnects {slug}. Closes #{a.issue}.",
            a.repo,
        )
        _say(
            a.issue,
            a.repo,
            f"Disconnected {slug}. Repositories list PR: {pr}\n"
            f"The clone is left in place at {entry['path']}.",
            True,
        )


def _connect(
    a: argparse.Namespace,
    here: Path,
    text: str,
    entries: list[dict[str, Any]],
    entry: dict[str, Any] | None,
    slug: str,
    name: str,
    ship: str,
) -> None:
    n, factory = a.issue, a.repo
    if entry:
        _say(n, factory, f"{slug} is already connected; no change.", True)
        return
    try:
        perm = json.loads(_gh("repo", "view", slug, "--json", "nameWithOwner,viewerPermission"))[
            "viewerPermission"
        ]
    except RuntimeError as e:
        if "Could not resolve" not in str(e):
            raise
        _say(
            n,
            factory,
            f"The repository {slug} does not exist or is not visible to the factory's account.",
            False,
        )
        return
    if perm not in PUSH:
        _say(
            n,
            factory,
            f"The factory's account cannot push to {slug}. Add that account as a collaborator "
            "with write access, then comment here.",
            False,
        )
        return
    path = os.path.abspath(Path(a.clone_root or here.resolve().parent) / name)
    if not (Path(path) / ".git").exists():
        _gh("repo", "clone", slug, path)
    new = {"repo": slug, "path": path, "ship": ship, "default": False}
    entry_pr = _branch_pr(
        here,
        f"f/connect-{name}",
        {REPOS: _add(text, entries, new)},
        f"chore(factory): connect {slug}",
        f"Connects {slug} ({ship}). Closes #{n}.",
        factory,
    )
    profile_pr = _profile_pr(Path(path), slug, ship)
    for label in LABELS:
        _gh("label", "create", label, "-R", slug, "--force")
    lines = [
        f"Connected {name} ({slug}).",
        f"Repositories list PR: {entry_pr}",
        f"Profile PR: {profile_pr}" if profile_pr else "The repository already has a profile.",
        f"Clone: {path}. The {name} tab appears on the dashboard after the next snapshot.",
    ]
    _say(n, factory, "\n".join(lines), True)


def run(a: argparse.Namespace) -> int:
    here = Path.cwd()
    try:
        it = json.loads(
            _gh(
                "issue",
                "view",
                str(a.issue),
                "-R",
                a.repo,
                "--json",
                "number,title,body,state,labels,author",
            )
        )
        members: list[Any] = []
        if (here / MEMBERS).exists():
            members = (yaml.safe_load((here / MEMBERS).read_text(encoding="utf-8")) or {}).get(
                "members"
            ) or []
        allowed = {a.owner.lower(), *(str(m).lower() for m in members)}
        if str(it["author"]["login"]).lower() not in allowed:
            _say(
                a.issue,
                a.repo,
                "Only the owner and the listed members can change the connected repositories; "
                "nothing was done.",
                True,
            )
            return 0
        body = it.get("body") or ""
        found = re.search(r"(?m)^repo:[ \t]*(\S+)[ \t]*$", body)
        slug = found.group(1) if found else ""
        shipped = re.search(r"(?m)^ship:[ \t]*(\S+)[ \t]*$", body)
        ship = shipped.group(1) if shipped else "main-ci"
        if not SLUG.match(slug) or ship not in SHIPS:
            _say(
                a.issue,
                a.repo,
                "The issue needs the lines `repo: owner/name` and `ship: main-ci` or "
                "`ship: deploy-smoke`.",
                False,
            )
            return 0
        text = (here / REPOS).read_text(encoding="utf-8")
        entries = yaml.safe_load(text) or []
        entry = next((e for e in entries if e.get("repo") == slug), None)
        args = (a, here, text, entries, entry, slug, slug.split("/")[1])
        if a.verb == "disconnect":
            _disconnect(*args)
        else:
            _connect(*args, ship)
    except (RuntimeError, OSError, KeyError, ValueError) as e:
        print(f"factory-tools repos: {e}", file=sys.stderr)
        return 1
    return 0


def add_commands(groups: Any) -> None:
    grp = groups.add_parser("repos", help="connect or disconnect a repository from an issue")
    cmds = grp.add_subparsers(dest="verb", required=True)
    for verb, helptext in (
        ("connect", "connect the repository named in a connect-repo issue"),
        ("disconnect", "disconnect the repository named in a disconnect-repo issue"),
    ):
        p = cmds.add_parser(verb, help=helptext)
        p.add_argument("issue", type=int)
        p.add_argument(
            "--repo",
            default="Shashkist/factory",
            help="the factory repository (default: %(default)s)",
        )
        p.add_argument("--clone-root", help="where clones go (default: next to this checkout)")
        p.add_argument(
            "--owner", default="Shashkist", help="the owner's login (default: %(default)s)"
        )
        p.set_defaults(func=run)
