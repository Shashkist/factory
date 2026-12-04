"""Connect or disconnect a repository from an issue (`factory-tools repos connect <n>`).

Runs in the checkout that holds docs/factory/repos.yaml. The list change is a pull request on that
checkout's origin, cut from the fetched default branch in a temporary worktree, so the checkout and
its unpushed commits are never touched. `--repo` is only the repository of the request issue.
Every handled outcome exits 0.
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
from pathlib import Path
from typing import Any

import yaml

from factory_tools import claims

REPOS = "docs/factory/repos.yaml"
MEMBERS = "docs/factory/members.yaml"
PROFILE = ".factory/factory.yaml"
PROFILE_BRANCH = "f/factory-profile"
SHIPS = ("main-ci", "deploy-smoke")
PART = r"[A-Za-z0-9][A-Za-z0-9._-]*"
SLUG = re.compile(rf"^{PART}/{PART}\Z")
PUSH = ("WRITE", "MAINTAIN", "ADMIN")
LABELS = (
    "status:ready",
    "status:in-progress",
    "status:in-review",
    "status:done",
    "status:needs-owner",
    "status:blocked",
    "priority:p0",
    "priority:p1",
    "priority:p2",
    "type:feature",
    "type:bug",
    "type:incident",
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


class _BadList(ValueError):
    """The repositories list cannot be parsed."""


def _run(cmd: list[str], cwd: str | Path | None = None) -> str:
    p = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if p.returncode != 0:
        raise RuntimeError(" ".join(cmd[:4]) + ": " + (p.stderr or p.stdout).strip()[:300])
    return p.stdout


def _gh(*args: str, cwd: str | Path | None = None) -> str:
    return _run(["gh", *args], cwd)


def _login(cwd: Path | None = None) -> str | None:
    """The login of the account running the command (a login only, never a token), or None."""
    try:
        return _gh("api", "user", "--jq", ".login", cwd=cwd).strip() or None
    except RuntimeError:
        return None


def _show(cwd: Path, ref: str, path: str) -> str | None:
    """A file at a ref, byte for byte, or None when it is not there."""
    p = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=cwd, capture_output=True)
    return p.stdout.decode("utf-8") if p.returncode == 0 else None


def _fetch(cwd: Path, branch: str) -> None:
    spec = f"+refs/heads/{branch}:refs/remotes/origin/{branch}"
    _run(["git", "fetch", "-q", "origin", spec], cwd)


def _on_remote(cwd: Path, branch: str) -> bool:
    out = _run(["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], cwd)
    return bool(out.strip())


def _branch_pr(
    cwd: Path, base: str, branch: str, files: dict[str, str], title: str, body: str, repo: str
) -> str:
    """Commit `files` on `branch` cut from origin/<base> in a temporary worktree, push it (never
    forced) and open the PR on `repo`."""
    tmp = Path(tempfile.mkdtemp(prefix="factory-repos-"))
    wt = tmp / "wt"
    try:
        _run(["git", "worktree", "add", "-q", "--detach", str(wt), f"origin/{base}"], cwd)
        for rel, text in files.items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_bytes(text.encode("utf-8"))
        _run(["git", "add", "--", *files], wt)
        _run(["git", "commit", "-q", "-m", title], wt)
        _run(["git", "push", "-q", "origin", f"HEAD:refs/heads/{branch}"], wt)
        url = _open_pr(cwd, base, branch, title, body, repo)
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt)], cwd=cwd, capture_output=True
        )
        subprocess.run(["git", "worktree", "prune"], cwd=cwd, capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return url


def _open_pr(cwd: Path, base: str, branch: str, title: str, body: str, repo: str) -> str:
    url = _gh(
        *("pr", "create", "-R", repo, "--head", branch, "--base", base),
        *("--title", title, "--body", body),
        cwd=cwd,
    )
    return url.strip().splitlines()[-1]


def _branch_state(cwd: Path, base: str, branch: str, title: str, files: dict[str, str]) -> str:
    """`none` when the branch is not on origin, `own` when it is exactly what the factory would
    push now (one commit titled `title` on an ancestor of origin/<base>, changing exactly
    `files`, with the same content), else `foreign`."""
    if not _on_remote(cwd, branch):
        return "none"
    _fetch(cwd, branch)
    tip = f"origin/{branch}"
    try:
        if _run(["git", "rev-list", "--count", f"origin/{base}..{tip}"], cwd).strip() != "1":
            return "foreign"
        if len(_run(["git", "rev-list", "--parents", "-n1", tip], cwd).split()) != 2:
            return "foreign"  # a merge (or root) commit: not the factory's single commit
        if _run(["git", "log", "-1", "--format=%s", tip], cwd).strip() != title:
            return "foreign"
        anc = subprocess.run(
            ["git", "merge-base", "--is-ancestor", f"{tip}~1", f"origin/{base}"],
            cwd=cwd,
            capture_output=True,
        )
        if anc.returncode != 0:
            return "foreign"
        # what the PR against the base shows (merge-base diff); renames off so a deletion shows
        changed = _run(
            ["git", "diff", "--no-renames", "--name-only", "-z", f"origin/{base}...{tip}"], cwd
        )
    except RuntimeError:  # a root commit, an unreadable ref
        return "foreign"
    if set(changed.split("\0")) - {""} != set(files):
        return "foreign"
    for f, t in files.items():  # raw bytes: a file that is not UTF-8 is simply not ours
        p = subprocess.run(["git", "show", f"{tip}:{f}"], cwd=cwd, capture_output=True)
        if p.returncode != 0 or p.stdout != t.encode("utf-8"):
            return "foreign"
    return "own"


def _add(text: str, entry: dict[str, str]) -> str:
    return (
        text.rstrip("\n")
        + f"\n- repo: {entry['repo']}\n  clone: {entry['clone']}\n"
        + f"  ship: {entry['ship']}\n  default: false\n"
        + (f"  visibility: {entry['visibility']}\n" if "visibility" in entry else "")
    )


def _remove(text: str, slug: str) -> str:
    """Drop the entry and the comment lines right above it; the next entry's comment stays."""
    lines = text.splitlines()
    pat = re.compile(rf"^- repo:\s*[\"']?{re.escape(slug)}[\"']?\s*(#.*)?$", re.IGNORECASE)
    start = next((i for i, ln in enumerate(lines) if pat.match(ln)), None)
    if start is None:
        return text
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- ")), len(lines))
    while end > start + 1 and lines[end - 1].startswith("#"):
        end -= 1
    while start > 0 and lines[start - 1].startswith("#"):
        start -= 1
    return "\n".join(lines[:start] + lines[end:]) + "\n"


def _entries(text: str) -> list[dict[str, str]]:
    """The entries of a list text, read by the factory's own reader."""
    return claims.parse_repos_text(text)


def _say(n: int, factory: str, text: str, close: bool) -> None:
    seen = json.loads(_gh("issue", "view", str(n), "-R", factory, "--json", "comments"))
    last = (seen.get("comments") or [{}])[-1].get("body")
    if last is None or str(last).strip() != text.strip():
        _gh("issue", "comment", str(n), "-R", factory, "--body", text)
    if close:
        _gh("issue", "close", str(n), "-R", factory)
    print(("closed: " if close else "left open: ") + text.splitlines()[0])


def _origin_slug(clone: Path) -> str:
    url = _run(["git", "config", "--get", "remote.origin.url"], clone).strip()
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else url


def _norm(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _profile_files(clone: Path, base: str, ship: str) -> dict[str, str] | None:
    """The files of the starter profile, or None when the default branch already has one."""
    if _show(clone, f"origin/{base}", PROFILE) is not None:
        return None
    files = {PROFILE: STARTER + (SMOKE if ship == "deploy-smoke" else "")}
    old = _show(clone, f"origin/{base}", "CLAUDE.md") or ""
    if not re.search(r"(?m)^## Rules", old):
        files["CLAUDE.md"] = (old.rstrip("\n") + "\n\n" if old.strip() else "") + RULES
    return files


class _Request:
    """One request issue, handled in the checkout `here`."""

    def __init__(self, a: argparse.Namespace, here: Path, slug: str, ship: str) -> None:
        self.a, self.here, self.slug, self.ship = a, here, slug, ship
        self.visibility = "public"  # set by refusal() from `gh repo view`
        self.name = slug.split("/")[1]
        view = json.loads(
            _gh("repo", "view", _origin_slug(here), "--json", "nameWithOwner,defaultBranchRef")
        )
        self.origin = view["nameWithOwner"]
        self.base = view["defaultBranchRef"]["name"]
        _fetch(here, self.base)
        self.text = _show(here, f"origin/{self.base}", REPOS) or (here / REPOS).read_text(
            encoding="utf-8"
        )
        try:
            self.entries = _entries(self.text)
        except ValueError as e:
            raise _BadList(str(e)) from e
        self.entry = next((e for e in self.entries if e["repo"].lower() == slug.lower()), None)

    def say(self, text: str, close: bool) -> None:
        _say(self.a.issue, self.a.repo, text, close)

    def ref(self) -> str:
        return f"{self.a.repo}#{self.a.issue}"

    def open_pr(self, repo: str, branch: str, named: bool = True) -> dict[str, Any] | None:
        """The factory's own open PR (url, title) from `branch` on `repo`, or None."""
        found = json.loads(
            _gh(
                *("pr", "list", "-R", repo, "--head", branch),
                *("--state", "open", "--json", "url,title,isCrossRepository,author"),
            )
        )
        # Only the factory's own PR: a fork's PR from a branch of the same name, or (for the
        # list) the PR of another owner's repository with the same name, is not one.
        found = [
            p
            for p in found
            if not p.get("isCrossRepository")
            and (not named or self.slug.lower() in str(p.get("title", "")).lower().split())
        ]
        if not found:
            return None
        if not hasattr(self, "_me"):  # read once per run
            self._me = _login(self.here)
        pr: dict[str, Any] = found[0]
        login = str((pr.get("author") or {}).get("login") or "").lower()
        # Only a PR opened by the account running the command is the factory's own.
        pr["mine"] = bool(self._me) and login == str(self._me).lower()
        return pr

    def already_requested(self, branch: str) -> bool:
        found = self.open_pr(self.origin, branch)
        if found and not found["mine"]:  # someone else's (or the account is unknown): taken
            return self.foreign("foreign", branch)
        url = found["url"] if found else None
        if url:
            self.say(f"Already requested: {url} is open for {self.slug}.", True)
        return bool(url)

    def foreign(self, state: str, branch: str) -> bool:
        if state == "foreign":
            self.say(
                f"The branch {branch} already exists and was left as it is. "
                "Remove it, then comment here.",
                False,
            )
        return state == "foreign"

    def disconnect(self) -> None:
        e, slug, branch = self.entry, self.slug, f"f/disconnect-{self.name}"
        if e is None:
            self.say(f"{slug} is not connected; nothing to remove.", True)
        elif e.get("default", "").lower() in ("true", "yes"):
            self.say(f"{slug} is the default repository and is not disconnected here.", False)
        elif _remove(self.text, slug) == self.text:
            self.say(
                f"The entry of {slug} in the repositories list does not start with `repo:`; "
                "edit the list by hand.",
                False,
            )
        elif not self.already_requested(branch):
            folder = Path(e.get("clone", self.name)).name
            title = f"chore(factory): disconnect {slug}"
            files = {REPOS: _remove(self.text, slug)}
            body = f"Disconnects {slug}. Requested in {self.ref()}."
            state = _branch_state(self.here, self.base, branch, title, files)
            if self.foreign(state, branch):
                return
            if state == "own":
                pr = _open_pr(self.here, self.base, branch, title, body, self.origin)
            else:
                pr = _branch_pr(self.here, self.base, branch, files, title, body, self.origin)
            self.say(
                f"Disconnected {slug}. Repositories list PR: {pr}\n"
                f"The clone is left in place in the folder {folder}.",
                True,
            )

    def refusal(self) -> str | None:
        """Why the repository cannot be connected, or None."""
        slug = self.slug
        try:
            info = json.loads(_gh("repo", "view", slug, "--json", "viewerPermission,visibility"))
        except RuntimeError as e:
            if "Could not resolve" not in str(e):
                raise
            return f"The repository {slug} does not exist or is not visible to the account."
        if info["viewerPermission"] not in PUSH:
            return (
                f"The factory's account cannot push to {slug}. Add that account as a "
                "collaborator with write access, then comment here."
            )
        self.visibility = "public" if str(info["visibility"]).upper() == "PUBLIC" else "private"
        return None

    def connect(self) -> None:
        slug, name = self.slug, self.name
        branch = f"f/connect-{name}"
        if self.entry:
            self.say(f"{slug} is already connected; no change.", True)
            return
        if subprocess.run(
            ["git", "check-ref-format", "--branch", branch], cwd=self.here, capture_output=True
        ).returncode:
            self.say(f"The name {name} is not valid for the branch {branch}; nothing done.", False)
            return
        title = f"chore(factory): connect {slug}"
        found = self.open_pr(self.origin, branch)
        if found and not found["mine"]:
            self.foreign("foreign", branch)
            return
        if found and found.get("title") != title:  # someone else's request for this repository
            self.say(f"Already requested: {found['url']} is open for {slug}.", True)
            return
        entry_pr = str(found["url"]) if found else None
        reason = self.refusal()
        if reason:
            self.say(reason, False)
            return
        path = os.path.abspath(Path(self.a.clone_root or self.here.resolve().parent) / name)
        clone = Path(path)  # written and cloned as named; _norm only for comparing
        if any(_norm(e["clone"]) == _norm(path) for e in self.entries if e.get("clone")):
            self.say(f"The clone folder {name} is already used by a listed repository.", False)
            return
        if clone.exists() and not self.is_clone(clone):
            self.say(f"The folder {name} exists and is not a clone of {slug}.", False)
            return
        new = {"repo": slug, "clone": path, "ship": self.ship, "visibility": self.visibility}
        files = {REPOS: _add(self.text, new)}
        state = "none" if entry_pr else _branch_state(self.here, self.base, branch, title, files)
        if self.foreign(state, branch):
            return
        if not clone.exists():
            _gh("repo", "clone", slug, path)
        view = json.loads(_gh("repo", "view", slug, "--json", "defaultBranchRef"))
        default = view["defaultBranchRef"]["name"]
        _fetch(clone, default)
        profile = _profile_files(clone, default, self.ship)
        existing = self.open_pr(slug, PROFILE_BRANCH, False) if profile else None
        ptitle = "chore(factory): starter profile"
        if existing and (existing.get("title") != ptitle or not existing["mine"]):
            self.foreign("foreign", PROFILE_BRANCH)
            return
        profile_pr = str(existing["url"]) if existing else None
        pstate = "none"
        if profile and not profile_pr:
            pstate = _branch_state(clone, default, PROFILE_BRANCH, ptitle, profile)
            if self.foreign(pstate, PROFILE_BRANCH):
                return
        if not entry_pr:
            body = f"Connects {slug} ({self.ship}). Requested in {self.ref()}."
            if state == "own":
                entry_pr = _open_pr(self.here, self.base, branch, title, body, self.origin)
            else:
                entry_pr = _branch_pr(self.here, self.base, branch, files, title, body, self.origin)
        if profile and not profile_pr:
            pbody = "A starter profile and the rules section. Edit the verify commands and areas."
            if pstate == "own":
                profile_pr = _open_pr(clone, default, PROFILE_BRANCH, ptitle, pbody, slug)
            else:
                profile_pr = _branch_pr(
                    clone, default, PROFILE_BRANCH, profile, ptitle, pbody, slug
                )
        for label in LABELS:
            try:
                _gh("label", "create", label, "-R", slug)
            except RuntimeError as e:
                if "already exists" not in str(e):
                    raise
        self.say(
            "\n".join(
                [
                    f"Connected {name} ({slug}).",
                    f"Repositories list PR: {entry_pr}",
                    f"Profile PR: {profile_pr}"
                    if profile_pr
                    else "The repository already has a profile.",
                    f"Clone folder: {name}. The {name} tab appears on the dashboard once the "
                    "repositories list PR is merged; the owner reviews and merges it (it has "
                    "no `Closes` line, D51).",
                    f"The labels were created directly on {slug}, not through a pull request.",
                ]
            ),
            True,
        )

    def is_clone(self, clone: Path) -> bool:
        try:
            return (clone / ".git").exists() and _origin_slug(clone).lower() == self.slug.lower()
        except RuntimeError:  # no `origin` remote
            return False


def _members(path: Path) -> list[str]:
    """The `members` logins; a broken file or a non-list is ignored (only the owner is allowed)."""

    def warn(what: str) -> list[str]:
        print(f"factory-tools repos: {what} in {path}; ignored", file=sys.stderr)
        return []

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError:
        return warn("members.yaml cannot be parsed")
    if data is None:
        return []
    if not isinstance(data, dict):
        return warn("members.yaml is not a mapping")
    value = data.get("members")
    if value is None:
        return []
    if not isinstance(value, list):
        return warn("`members` is not a list")
    if not all(isinstance(m, str) for m in value):
        warn("`members` has an item that is not a string")
    return [m for m in value if isinstance(m, str)]


def run(a: argparse.Namespace) -> int:
    here = Path.cwd()
    try:
        fields = "number,title,body,state,labels,author"
        it = json.loads(_gh("issue", "view", str(a.issue), "-R", a.repo, "--json", fields))
        labels = [x["name"] for x in it["labels"]]
        # Members without triage rights lose the label from the new-issue link: the title counts.
        titled = str(it.get("title", "")).lower().startswith(f"{a.verb} repository ")
        if str(it["state"]).upper() != "OPEN" or not (f"{a.verb}-repo" in labels or titled):
            return 0
        members: list[str] = []
        if (here / MEMBERS).exists():
            members = _members(here / MEMBERS)
        allowed = {a.owner.lower(), *(m.lower() for m in members)}
        if str(it["author"]["login"]).lower() not in allowed:
            _say(
                a.issue,
                a.repo,
                "Only the owner and the listed members can change the connected repositories; "
                "nothing was done.",
                True,
            )
            return 0
        body = (it.get("body") or "").replace("\r\n", "\n").replace("\r", "\n")
        found = re.findall(r"(?m)^repo:[ \t]*(\S+)[ \t]*$", body)
        shipped = re.search(r"(?m)^ship:[ \t]*(\S+)[ \t]*$", body)
        slug = found[0] if len(found) == 1 else ""
        ship = shipped.group(1) if shipped else "main-ci"
        if not SLUG.match(slug) or slug.lower().endswith(".git") or ship not in SHIPS:
            _say(
                a.issue,
                a.repo,
                "The issue needs exactly one line `repo: owner/name` and `ship: main-ci` or "
                "`ship: deploy-smoke`.",
                False,
            )
            return 0
        try:
            req = _Request(a, here, slug, ship)
        except _BadList:  # the detail reaches stderr through the handler below
            _say(
                a.issue,
                a.repo,
                "The repositories list could not be read; the owner has to fix it. "
                "Nothing was done.",
                False,
            )
            raise
        if a.verb == "disconnect":
            req.disconnect()
        else:
            req.connect()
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
            help="the repository the request issue lives in (default: %(default)s)",
        )
        p.add_argument("--clone-root", help="where clones go (default: next to this checkout)")
        p.add_argument(
            "--owner", default="Shashkist", help="the owner's login (default: %(default)s)"
        )
        p.set_defaults(func=run)
