"""Issue #129: connect (and disconnect) a repository from the dashboard, with GitHub as the backend.

Part A, the page (static site, node fake browser). Part B, `factory-tools repos connect|disconnect <issue>`
against a fake `gh` (fake_gh_connect.py) and temporary git repositories: no network, no remote clone, no secret.
Part C, the manager skill names the orient step.

CONTRACT THE IMPLEMENTER MEETS (the issue leaves these open; the exam fixes them; D51 amends the first version)

Page (src/factory_tools/dashboard/static, index.html + app.js)
* A `<button id="connect-open">` whose text holds "Connect repository", in the page's top area: not inside
  `<main>` and NOT inside `nav#repo-tabs` (the tab bar keeps one tab per repository, #45). Its label puts no
  word "Ship" before the station names (the older #18 exam still holds).
* A `<form id="connect-form">` holding `<input id="connect-repo" name="repo">` (owner/name) and
  `<select id="connect-ship" name="ship">` (options `main-ci`, `deploy-smoke`). The page reads the two
  controls' `.value` (the fake browser has no FormData). The form may be hidden until the button is clicked.
* On `submit` of the form the page calls `preventDefault()` and opens ONE address with `window.open(url)` or
  `location.assign/href`: https://github.com/Shashkist/factory/issues/new with query `title`, `body` and
  `labels=connect-repo` (exactly that one label). The title contains the repository; the body has the two
  lines `repo: <owner/name>` and `ship: <main-ci|deploy-smoke>`. A value that is not `owner/name` (one slash,
  letters digits . _ -) opens nothing. Text typed by the user can never add a query parameter or label.
* The page holds no token and calls no other network address: fetches stay `snapshot.json` and `live.json`
  (relative), the form has no off-site `action`, no external script or stylesheet, no token-shaped string.

Command (module factory_tools.cli; run as `python -m factory_tools repos connect|disconnect <issue> ...`)
* The command runs in a git checkout of the repository that RUNS THE FACTORY (in the real setup Learning
  Factory; in the exam a stand-in, "here" = Shashkist/Learning_factory), NOT in Shashkist/factory. Its
  `origin` is where branches are pushed and where the list pull request goes. The slug of that origin is what
  `gh repo view --json nameWithOwner` answers with no repository (the fake answers it; `claims.origin_repo()`
  is the existing helper); `git remote get-url origin` expands the exam's `insteadOf` rule and must not be
  relied on. Files, relative to the working directory: `docs/factory/repos.yaml` (the real list, read by
  `claims.read_repos`: entries `repo`, `clone`, `ship`, `default`, the `clone` path unquoted, comments kept)
  and `docs/factory/members.yaml` (`members:` a list of GitHub logins; a missing file means no members).
* Options: `--repo <owner/name>` the repository the REQUEST ISSUE lives in (default Shashkist/factory), read
  with `gh issue view <n> -R <repo>`, commented and closed there, and named in the list PR body as
  `<repo>#<n>`; `--clone-root <dir>` where clones go (default: the parent of the working directory; the clone
  is `<clone-root>/<name>`); `--owner <login>` (default Shashkist).
* The issue body has the lines `repo: <owner/name>` and `ship: <main-ci|deploy-smoke>` (ship defaults to
  main-ci); the body may use CRLF line ends (web-form issues do); two `repo:` lines are refused.
  Only these `gh` forms are available (see fake_gh_connect.py): issue view/comment/close, repo view
  (`viewerPermission`, `visibility`, `defaultBranchRef`; WRITE or ADMIN can push), repo clone `<slug> <path>`,
  pr create (always with -R), pr list, label create. The program is started as `gh`.
* Handled outcomes exit 0 and say what happened on stdout. The command never leaves the checkout on another
  branch or dirty, and never disturbs commits that are not pushed: a branch is cut from the FETCHED
  `origin/<default branch>` (never from HEAD), pushed to `origin` WITHOUT force, the PR opened, the checkout
  returned to where it was (also when a step fails).
* Nothing is done (no comment, no close, no PR, no label, no clone, exit 0) when the issue is closed or does
  not carry the verb's label (`connect-repo` for connect, `disconnect-repo` for disconnect).
* connect, requester not the owner nor listed in members.yaml (logins compare case-insensitively): the issue
  is closed with a comment; nothing else happens.
* connect, repository missing or not pushable: the issue stays open and gets a comment. For a repository that
  is not pushable the comment says to add the account as a **collaborator**; for a missing one it names the
  repository. A PRIVATE repository is connected like a public one (D59, #147: its entry records
  `visibility: private`, see test_issue_147_private_repos.py). A slug whose parts do not start with a letter
  or digit, or that is `.`, `..` or ends `.git`, is refused with a comment, and nothing happens.
* connect, repository already in the list (case-insensitive): no entry, no PR, no clone; the issue is closed
  with a comment that says it is **already** connected. An open list PR for the repository (branch
  `f/connect-<name>`) counts as already requested: no second PR, and the PR's URL is in the comment.
* connect, refused with a comment and the issue left open, nothing pushed: the clone folder exists and its
  origin is another repository; the clone path is already in the list; the list branch or the new
  repository's profile branch already exists on its remote (no force, the existing branch is not touched).
* connect, accepted: branch `f/connect-<name>` pushed to origin whose repos.yaml is the old text (comments
  and all) plus an entry `repo`, `clone: <clone-root>/<name>` (unquoted), `ship`, `default: false`; a PR for it
  on the checkout's origin repository whose body names the request as `<issue repo>#<n>` and has no
  `Closes`; the repository cloned with `gh repo clone <slug> <path>` (an existing clone of the same
  repository is reused); if the new repository's DEFAULT branch has no `.factory/factory.yaml`: a branch
  `f/factory-profile` pushed to the clone's origin (cut from origin/<default>) with `.factory/factory.yaml` (a
  starter `factory-tools profile check` accepts; a `smoke:` section when ship is deploy-smoke), a `CLAUDE.md`
  with a `## Rules` heading (an existing CLAUDE.md keeps its content, and keeps its rules when it has them),
  and a PR on the new repository; labels `status:ready`, `status:in-progress`, `status:in-review`,
  `status:done`, `status:needs-owner`, `status:blocked`, `priority:p0`, `priority:p1`, `priority:p2`,
  `type:feature`, `type:bug`, `type:incident` created with `gh label create`, never with `--force`
  ("already exists" is fine). The issue is then closed, the closing text (comment on close, or a comment
  before it) holding the list PR URL, the profile PR URL when there is one, the repository's short name and
  the word "dashboard".
* Public text (comments, closing text, PR titles and bodies) names a clone by its folder name, never by its
  local path.
* disconnect (issue labelled disconnect-repo, same body, same requester check): branch
  `f/disconnect-<name>` whose repos.yaml lacks the entry (the other entries and comments kept; the removed
  entry's own heading comment goes with it), a PR on the origin repository, the clone directory untouched,
  the closing text says the clone is left in place and names the folder. A repository not in the list: closed
  with a comment saying it is not connected. The `default: true` entry is refused (comment, issue open).
* The dashboard is data-driven: the builder run over the new repos.yaml shows the new repository with no page
  change.

Skill: plugin/skills/factory/SKILL.md names the orient step: `repos connect`, `repos disconnect`, the labels
`connect-repo` and `disconnect-repo`, and the word orient.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml
from helpers import ROOT, SRC, env
from test_issue_6_dashboard import build, write_json
from test_issue_45_repo_tabs import NOW, build_world, live

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from factory_tools import claims  # noqa: E402

HERE = Path(__file__).resolve().parent
FAKE = HERE / "fake_gh_connect.py"
HARNESS_45 = HERE / "dashboard" / "dom_harness_45.js"
STATIC = SRC / "factory_tools" / "dashboard" / "static"
PAGE_FILES = ("index.html", "app.js", "styles.css", "theme.js")
SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"

FACTORY = "Shashkist/factory"
LF = "Shashkist/Learning_factory"
NEW = "acme/app"
LABELS = ["status:ready", "status:in-progress", "status:in-review", "status:done", "status:needs-owner", "status:blocked",
          "priority:p0", "priority:p1", "priority:p2", "type:feature", "type:bug", "type:incident"]


# ---------------------------------------------------------------- Part A: the page

def harness_129(tmp_path: Path) -> Path:
    """dom_harness_45 plus: window.open and non-hash navigation are recorded (`opened`), and a step may carry
    `connect: {repo, ship}`: click #connect-open, set the two controls' value, fire submit on #connect-form."""
    t = HARNESS_45.read_text(encoding="utf-8")

    def sub(old: str, new: str) -> None:
        nonlocal t
        assert old in t, f"harness 45 changed: {old!r}"
        t = t.replace(old, new, 1)

    sub("const sandbox = {", "const opened = [];\nconst sandbox = {")
    sub("URL, URLSearchParams, encodeURIComponent,", "URL, URLSearchParams, encodeURIComponent, open: (u) => { opened.push(String(u)); return null; },")
    sub("set href(v) { const m", "set href(v) { if (!/^#/.test(String(v))) opened.push(String(v)); const m")
    sub("  focus() {}", "  focus() {}\n  reset() {}\n  showModal() {}\n  close() {}\n  requestSubmit() {}\n  checkValidity() { return true; }\n  reportValidity() { return true; }")
    sub("    if (step.back &&", """    if (step.connect) {
      const fire = (el, type) => {
        const ev = { type, target: el, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; } };
        for (let n = el; n && n.nodeType === 1 && !ev.stopped; n = n.parentNode) { ev.currentTarget = n; for (const f of n.listeners[type] || []) guard(() => f(ev)); }
        return ev;
      };
      const btn = document.getElementById("connect-open");
      if (!btn) flags.errors.push("no #connect-open"); else fire(btn, "click");
      const form = document.getElementById("connect-form");
      const repo = document.getElementById("connect-repo");
      const ship = document.getElementById("connect-ship");
      if (!form || !repo || !ship) flags.errors.push("no form or controls");
      else {
        repo.value = step.connect.repo; repo.attrs.value = step.connect.repo;
        ship.value = step.connect.ship; ship.attrs.value = step.connect.ship;
        fire(form, "submit");
      }
      await flush();
    }
    if (step.back &&""")
    sub("fetches: fetchLog.slice(),", "fetches: fetchLog.slice(), opened: opened.slice(),")
    p = tmp_path / "dom_harness_129.js"
    p.write_text(t, encoding="utf-8")
    return p


def run_connect_page(tmp_path: Path, repo: str, ship: str) -> dict:
    node = shutil.which("node")
    assert node, "node is required for the page exam"
    out_dir, snap = build_world(tmp_path / "w")
    scenario = tmp_path / "scenario.json"
    step = {"now": NOW, "live": live("running", (LF, FACTORY)), "connect": {"repo": repo, "ship": ship}}
    scenario.write_text(json.dumps({"now": NOW, "hash": "", "snapshot": snap, "steps": [step]}), encoding="utf-8")
    h = harness_129(tmp_path)
    p = subprocess.run([node, str(h), str(out_dir / "index.html"), str(STATIC / "app.js"), str(scenario)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    s = json.loads(p.stdout.strip().splitlines()[-1])["steps"][0]
    assert not [e for e in s["errors"] if not e.startswith("no tab")], s["errors"]
    return s


def walk(n, path=()):
    if isinstance(n, str):
        return
    yield n, path
    for c in n["c"]:
        yield from walk(c, (*path, n))


def flat(n) -> str:
    return n if isinstance(n, str) else "".join(flat(c) for c in n["c"])


def test_c1_the_connect_button_is_in_the_top_bar_beside_but_not_among_the_tabs(tmp_path):
    s = run_connect_page(tmp_path, "acme/app", "main-ci")
    found = [(n, path) for n, path in walk(s["page"]) if n["t"] == "button" and n["a"].get("id") == "connect-open"]
    assert found, "no <button id=connect-open> on the page"
    node, path = found[0]
    assert "connect repository" in flat(node).lower()
    assert not any(p["t"] == "main" for p in path), "the button is inside <main>, it belongs in the top bar"
    assert not any(p["a"].get("id") == "repo-tabs" for p in path), "the button is inside the repository tab bar"
    forms = [n for n, _ in walk(s["page"]) if n["t"] == "form" and n["a"].get("id") == "connect-form"]
    assert forms, "no <form id=connect-form>"
    names = {n["a"].get("name") for n, _ in walk(forms[0]) if n["t"] in ("input", "select")}
    assert {"repo", "ship"} <= names
    options = {n["a"].get("value") for n, _ in walk(forms[0]) if n["t"] == "option"}
    assert {"main-ci", "deploy-smoke"} <= options


@pytest.mark.parametrize("ship", ["main-ci", "deploy-smoke"])
def test_c1_submitting_opens_the_prefilled_github_issue_and_nothing_else(tmp_path, ship):
    s = run_connect_page(tmp_path, "acme/app", ship)
    assert len(s["opened"]) == 1, s["opened"]
    u = urlparse(s["opened"][0])
    assert (u.scheme, u.netloc, u.path) == ("https", "github.com", "/Shashkist/factory/issues/new")
    q = parse_qs(u.query, keep_blank_values=True)
    assert q.get("labels") == ["connect-repo"]
    assert "acme/app" in q["title"][0]
    body = q["body"][0]
    assert re.search(r"(?m)^repo: acme/app\s*$", body), body
    assert re.search(rf"(?m)^ship: {ship}\s*$", body), body
    assert set(q) <= {"title", "body", "labels"}, q.keys()
    for f in s["fetches"]:
        assert "://" not in f["url"] and re.match(r"(snapshot|live|feeds|live-[a-z0-9-]{1,24})\.json(\?[^#]*)?(#.*)?$", f["url"]), f"other address: {f['url']}"


@pytest.mark.parametrize("bad", ["not-a-repo", "a/b/c", "", "acme/app&labels=bug", "acme/app\nship: x", "/app", "acme/"])
def test_c1_a_value_that_is_not_owner_slash_name_opens_nothing(tmp_path, bad):
    s = run_connect_page(tmp_path, bad, "main-ci")
    for url in s["opened"]:   # a failing variant must at least not smuggle a parameter
        q = parse_qs(urlparse(url).query)
        assert q.get("labels") == ["connect-repo"] and set(q) <= {"title", "body", "labels"}
    assert not s["opened"], f"opened {s['opened']} for {bad!r}"


def test_c1_the_page_holds_no_token_and_reaches_no_other_address():
    token = re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}|github_pat_|sb_secret_|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", re.I)
    for name in PAGE_FILES:
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not token.search(text), f"{name} holds a token-like string"
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "connect-form" in html + app, "no connect form on the page"
    for m in re.finditer(r"<(form|script|link|img|iframe)\b[^>]*>", html, re.I):
        assert not re.search(r"(action|src|href)\s*=\s*[\"']?(https?:)?//", m.group(0), re.I), m.group(0)
    assert not re.search(r"fetch\(\s*[\"'`]https?:", app), "app.js fetches an absolute address"
    assert "XMLHttpRequest" not in app and "sendBeacon" not in app


# ---------------------------------------------------------------- Part B: the command

SITECUSTOMIZE = '''\
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in ("gh", "gh.exe"):
        args = [sys.executable, _FAKE, *args[1:]]
    _init(self, args, *a, **k)


def _which_gh(cmd, *a, **k):
    found = _which(cmd, *a, **k)
    return found or ("gh" if str(cmd) in ("gh", "gh.exe") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_gh
'''

IDENT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
         "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
LIST_HEAD = ("# Repositories the factory works on. Read by scripts/issue_lock.py.\n"
             "# docker_check: false turns off a merge gate rule.\n")


def git(cwd: Path, *a: str) -> str:
    p = subprocess.run(["git", *a], cwd=cwd, env=env(IDENT), capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, f"git {a}: {p.stderr}"
    return p.stdout


def git_ok(cwd: Path, *a: str) -> bool:
    return subprocess.run(["git", *a], cwd=cwd, env=env(IDENT), capture_output=True).returncode == 0


def https(slug: str) -> str:
    return f"https://github.com/{slug}.git"


def point_at(repo_dir: Path, slug: str, bare: Path) -> None:
    """Make `origin` of repo_dir read as https://github.com/<slug>.git, served by the local bare repository."""
    git(repo_dir, "config", "core.autocrlf", "false")
    git(repo_dir, "config", f"url.{bare.as_posix()}.insteadOf", https(slug))


def block(slug: str, clone: str, ship: str = "main-ci", default: bool = False, heading: str | None = None) -> str:
    return (f"# {heading}\n" if heading else "") + f"- repo: {slug}\n  default: {str(default).lower()}\n  clone: {clone}\n  ship: {ship}\n"


def read_back(text: str, tmp_path: Path):
    """The edited list as the factory's own reader sees it: (repositories, default, clone path per repository)."""
    p = tmp_path / "read-back-repos.yaml"
    p.write_bytes(text.encode("utf-8"))
    return claims.read_repos(p, here=LF)


class World:
    """`work` stands for the checkout of the repository that RUNS the factory (here Shashkist/Learning_factory):
    it holds the list and the members, and its origin is a local bare repository that reads as
    https://github.com/Shashkist/Learning_factory.git. Requests are issues of Shashkist/factory (`--repo`)."""

    def __init__(self, base: Path, members: tuple[str, ...] = ("friend",), connected: tuple[str, ...] = (),
                 ghost: tuple[str, ...] = ()) -> None:
        self.base = base
        self.remotes = base / "remotes"
        self.remotes.mkdir()
        self.clones = base / "clones"
        self.clones.mkdir()
        self.origin = base / "lf-origin.git"
        self.work = base / "lf"
        self.state_path = base / "state.json"
        self.home = base / "home"
        self.home.mkdir()
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8")
        self.site = site
        text = LIST_HEAD + block(LF, str(self.work), "deploy-smoke", True, None).replace("  ship: deploy-smoke\n", "  ship: deploy-smoke\n  docker_check: true\n")
        text += block(FACTORY, str(base / "factory"), heading="the tooling repository")
        for slug in connected + ghost:
            clone = self.clones / slug.split("/")[1]
            text += block(slug, str(clone), heading=f"{slug}: client work")
            if slug in connected:
                clone.mkdir()
                (clone / "keep.txt").write_text("mine", encoding="utf-8")
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(self.origin)], check=True)
        self.harden(self.origin)
        self.work.mkdir()
        git(self.work, "init", "-q", "-b", "main")
        git(self.work, "config", "core.autocrlf", "false")
        (self.work / "docs" / "factory").mkdir(parents=True)
        (self.work / "docs" / "factory" / "repos.yaml").write_bytes(text.encode("utf-8"))
        if members:
            (self.work / "docs" / "factory" / "members.yaml").write_text(yaml.safe_dump({"members": list(members)}), encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "seed")
        git(self.work, "remote", "add", "origin", https(LF))
        point_at(self.work, LF, self.origin)
        git(self.work, "push", "-q", "origin", "main")
        self.state = {"issues": {}, "repos": {LF: "ADMIN", FACTORY: "ADMIN"}, "remotes": str(self.remotes),
                      "here": LF, "bares": {LF: str(self.origin)}, "visibility": {}, "defaults": {},
                      "comments": {}, "closes": {}, "prs": [], "labels": {}, "calls": []}
        self.save()
        self.repos_before = self.repos_text(self.work)
        self.main_before = self.rev(self.origin, "main")

    @staticmethod
    def harden(bare: Path) -> None:
        """A bare repository that, like GitHub with a protected branch, refuses a rewrite or a delete."""
        git(bare, "config", "receive.denyNonFastForwards", "true")
        git(bare, "config", "receive.denyDeletes", "true")

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def load(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def update(self, fn) -> None:
        self.state = self.load()
        fn(self.state)
        self.save()

    def repos_text(self, d: Path) -> str:
        return (d / "docs" / "factory" / "repos.yaml").read_text(encoding="utf-8")

    def remote(self, slug: str, perm: str = "WRITE", profile: bool = False, claude: str | None = None,
               default: str = "main", side: tuple[str, bool] | None = None, visibility: str = "PUBLIC",
               labels: tuple[str, ...] = ()) -> Path:
        """A bare repository the fake `gh repo clone` serves, with one commit on `default`; `side` adds a branch
        (name, has_profile) with one more commit."""
        bare = self.remotes / (slug.replace("/", "__") + ".git")
        subprocess.run(["git", "init", "--bare", "-q", "-b", default, str(bare)], check=True)
        self.harden(bare)
        seed = self.base / ("seed-" + slug.replace("/", "__"))
        seed.mkdir()
        git(seed, "init", "-q", "-b", default)
        git(seed, "config", "core.autocrlf", "false")
        (seed / "README.md").write_text("hello\n", encoding="utf-8")
        prof = seed / ".factory" / "factory.yaml"
        if profile:
            prof.parent.mkdir()
            prof.write_text("methodology: factory\n", encoding="utf-8")
        if claude is not None:
            (seed / "CLAUDE.md").write_bytes(claude.encode("utf-8"))
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "seed")
        git(seed, "remote", "add", "origin", str(bare))
        git(seed, "push", "-q", "origin", default)
        if side:
            git(seed, "checkout", "-q", "-b", side[0])
            if side[1]:
                prof.parent.mkdir(exist_ok=True)
                prof.write_text("methodology: factory\n", encoding="utf-8")
            elif prof.exists():
                git(seed, "rm", "-q", "-r", ".factory")
            (seed / "side.txt").write_text("x", encoding="utf-8")
            git(seed, "add", "-A")
            git(seed, "commit", "-q", "-m", "side")
            git(seed, "push", "-q", "origin", side[0])
        self.state["repos"][slug] = perm
        self.state["bares"][slug] = str(bare)
        self.state["defaults"][slug] = default
        self.state["visibility"][slug] = visibility
        if labels:
            self.state["labels"][slug] = list(labels)
        self.save()
        return bare

    def preclone(self, slug: str, folder: str, branch: str | None = None, keep: bool = True) -> str:
        """An existing clone of `slug` in the clone root (as `gh repo clone` makes it); with `branch`, the clone
        sits on that branch holding one commit that is not pushed. Returns that commit (or the HEAD)."""
        bare = self.remotes / (slug.replace("/", "__") + ".git")
        dest = self.clones / folder
        git(self.base, "clone", "-q", "-c", "core.autocrlf=false", str(bare), str(dest))
        git(dest, "remote", "set-url", "origin", https(slug))
        point_at(dest, slug, bare)
        if branch:
            git(dest, "checkout", "-q", "-b", branch)
            (dest / "wip.txt").write_text("not pushed", encoding="utf-8")
            git(dest, "add", "wip.txt")
            git(dest, "commit", "-q", "-m", "wip")
        if keep:
            (dest / "keep.txt").write_text("mine", encoding="utf-8")
        return git(dest, "rev-parse", "HEAD").strip()

    def local_commit(self, branch: str, name: str) -> str:
        """A commit on a new local branch of the running checkout that is not pushed anywhere."""
        git(self.work, "checkout", "-q", "-b", branch)
        (self.work / name).write_text("local work\n", encoding="utf-8")
        git(self.work, "add", name)
        git(self.work, "commit", "-q", "-m", "local work")
        return git(self.work, "rev-parse", "HEAD").strip()

    def upstream(self, branch: str, files: dict[str, str]) -> None:
        """Someone else pushes `files` to origin: on main, or on a new branch."""
        look = self.base / ("up-" + branch.replace("/", "-"))
        git(self.base, "clone", "-q", "-c", "core.autocrlf=false", str(self.origin), str(look))
        git(look, "config", "core.autocrlf", "false")
        if branch != "main":
            git(look, "checkout", "-q", "-b", branch)
        for name, text in files.items():
            target = look / name
            target.parent.mkdir(parents=True, exist_ok=True)
            old = target.read_bytes() if target.exists() else b""
            target.write_bytes(old + text.encode("utf-8"))
        git(look, "add", "-A")
        git(look, "commit", "-q", "-m", "upstream")
        git(look, "push", "-q", "origin", branch)

    def issue(self, n: int, author: str, slug: str, ship: str = "main-ci", label: str | None = "connect-repo",
              state: str = "open", body: str | None = None) -> None:
        self.state = self.load()
        self.state["issues"][str(n)] = {"title": f"{label} {slug}", "state": state, "author": author,
                                        "body": body if body is not None else f"repo: {slug}\nship: {ship}\n",
                                        "labels": [label] if label else []}
        self.save()

    def cmd(self, verb: str, n: int, issue_repo: str = FACTORY) -> subprocess.CompletedProcess[str]:
        e = env({"FAKE_GH_STATE": str(self.state_path), "HOME": str(self.home), "USERPROFILE": str(self.home), **IDENT})
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        return subprocess.run([sys.executable, "-m", "factory_tools", "repos", verb, str(n), "--repo", issue_repo,
                               "--clone-root", str(self.clones)], cwd=self.work, env=e, capture_output=True,
                              text=True, encoding="utf-8", timeout=180)

    def heads(self, bare: Path) -> set[str]:
        return {ln.split()[-1].removeprefix("refs/heads/") for ln in git(bare, "for-each-ref", "refs/heads").splitlines()}

    def rev(self, bare: Path, branch: str) -> str:
        return git(bare, "rev-parse", f"refs/heads/{branch}").strip()

    def has(self, bare: Path, sha: str) -> bool:
        return git_ok(bare, "cat-file", "-e", sha + "^{commit}")

    def files(self, bare: Path, branch: str) -> list[str]:
        return git(bare, "ls-tree", "-r", "--name-only", branch).splitlines()

    def show(self, bare: Path, branch: str, path: str) -> str:
        return git(bare, "show", f"{branch}:{path}")

    def closing_text(self, n: int) -> str:
        s = self.load()
        return "\n".join(s["comments"].get(str(n), []) + s["closes"].get(str(n), []))

    def pr(self, repo: str) -> dict | None:
        found = [p for p in self.load()["prs"] if p["repo"] == repo]
        return found[0] if found else None

    def public_text(self) -> str:
        s = self.load()
        parts = [c for cs in s["comments"].values() for c in cs] + [c for cs in s["closes"].values() for c in cs]
        return "\n".join(parts + [p["title"] + "\n" + p["body"] for p in s["prs"]])

    def assert_no_local_path(self) -> None:
        t = self.public_text()
        for p in {str(self.base), self.base.as_posix(), str(self.base).replace("\\", "\\\\")}:
            assert p not in t, f"a public comment or PR text holds the local path {p!r}:\n{t}"

    def assert_checkout_untouched(self, branch: str = "main") -> None:
        assert git(self.work, "rev-parse", "--abbrev-ref", "HEAD").strip() == branch
        assert git(self.work, "status", "--porcelain").strip() == ""
        assert self.repos_text(self.work) == self.repos_before

    def assert_nothing_changed(self, slug: str = NEW) -> None:
        s = self.load()
        assert s["prs"] == [], s["prs"]
        assert s["labels"] == {}, s["labels"]
        assert not [c for c in s["calls"] if c[:2] == ["repo", "clone"]], "cloned"
        clone = self.clones / slug.split("/")[1]
        assert not clone.exists() or (clone / "keep.txt").exists(), "a clone appeared"
        assert self.heads(self.origin) == {"main"}
        assert self.repos_text(self.work) == self.repos_before
        assert git(self.work, "status", "--porcelain").strip() == ""

    def assert_nothing_done(self, n: int, state: str) -> None:
        s = self.load()
        assert s["comments"] == {} and s["closes"] == {}, "the command spoke on an issue it must leave alone"
        assert s["issues"][str(n)]["state"] == state
        assert not [c for c in s["calls"] if c[:2] in (["issue", "comment"], ["issue", "close"])]
        self.assert_nothing_changed()

    def assert_refused(self, n: int, needle: str | None = None) -> str:
        """The issue stays open and carries a comment (returned)."""
        s = self.load()
        assert s["issues"][str(n)]["state"] == "open" and not s["closes"].get(str(n)), "the issue was closed"
        said = "\n".join(s["comments"].get(str(n), []))
        assert said.strip(), "refused without a comment"
        if needle:
            assert needle.lower() in said.lower(), said
        return said


@pytest.fixture(scope="module")
def happy(tmp_path_factory):
    w = World(tmp_path_factory.mktemp("happy"))
    bare = w.remote(NEW)
    w.issue(7, "Shashkist", NEW, "deploy-smoke")
    p = w.cmd("connect", 7)
    return w, bare, p


def test_c2_help_lists_connect_and_disconnect():
    for verb in ("connect", "disconnect"):
        p = subprocess.run([sys.executable, "-m", "factory_tools", "repos", verb, "--help"], env=env(),
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert p.returncode == 0, p.stderr


def test_c2_owner_request_exits_zero(happy):
    _, _, p = happy
    assert p.returncode == 0, p.stdout + p.stderr


def test_c2_the_list_pr_goes_to_the_running_checkouts_origin_and_names_the_request_without_closing_it(happy):
    w, _, _ = happy
    pr = w.pr(LF)
    assert pr is not None, "no list PR on the repository that runs the factory (the checkout's origin)"
    assert pr["head"] == "f/connect-app"
    assert w.pr(FACTORY) is None, "a PR was opened on the repository the request issue lives in"
    assert f"{FACTORY}#7" in pr["body"], pr["body"]
    assert "closes" not in pr["body"].lower()
    assert not re.search(r"(?i)\b(close[sd]?|fix(es|ed)?|resolve[sd]?)\b:?\s+[\w./-]*#\d+", pr["body"]), pr["body"]


def test_c2_the_entry_is_appended_to_the_real_list_format_and_the_factorys_reader_gets_the_new_clone(happy, tmp_path):
    w, _, _ = happy
    text = w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml")
    old = w.repos_before.rstrip("\n")
    assert text.startswith(old + "\n"), "the old list (comments and all) is not kept as it was"
    new = text[len(old):]
    assert re.search(r"(?m)^- repo: acme/app\s*$", new), new
    assert re.search(r"(?m)^\s+ship: deploy-smoke\s*$", new), new
    assert re.search(r"(?m)^\s+default: false\s*$", new), new
    assert re.search(r"(?m)^\s+clone: [^\"'\s][^\"'\r\n]*$", new), "the clone path must be there, unquoted: " + new
    assert "path:" not in text
    repos, default, clones = read_back(text, tmp_path)
    assert repos == [LF, FACTORY, NEW] and default == LF
    assert Path(clones[NEW]) == w.clones / "app"
    assert Path(clones[LF]) == w.work


def test_c2_owner_request_clones_next_to_the_others(happy):
    w, _, _ = happy
    assert (w.clones / "app" / ".git").exists()
    assert (w.clones / "app" / "README.md").is_file()


def test_c2_the_checkout_is_left_on_its_branch_and_clean(happy):
    w, _, _ = happy
    assert "f/connect-app" in w.heads(w.origin), "the change was not pushed on its branch"
    w.assert_checkout_untouched()


def test_c2_missing_profile_opens_a_pr_with_a_valid_starter_profile(happy, tmp_path):
    w, bare, _ = happy
    pr = w.pr(NEW)
    assert pr is not None, "no profile PR on the new repository"
    assert pr["head"] == "f/factory-profile"
    assert "f/factory-profile" in w.heads(bare)
    look = tmp_path / "look"
    git(tmp_path, "clone", "-q", "--branch", "f/factory-profile", str(bare), str(look))
    prof = look / ".factory" / "factory.yaml"
    assert prof.is_file()
    p = subprocess.run([sys.executable, "-m", "factory_tools", "profile", "check", str(prof)], cwd=look, env=env(),
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0 and p.stdout.strip() == "ok", p.stdout + p.stderr
    assert "smoke" in yaml.safe_load(prof.read_text(encoding="utf-8")), "deploy-smoke needs a smoke section"
    claude = (look / "CLAUDE.md").read_text(encoding="utf-8")
    assert re.search(r"(?m)^## Rules", claude), claude


def test_c2_the_factory_labels_are_created_on_the_new_repository_without_force(happy):
    w, _, _ = happy
    s = w.load()
    made = set(s["labels"].get(NEW, []))
    assert set(LABELS) <= made, set(LABELS) - made
    assert not s.get("forced"), "a label was created with --force"
    assert not [c for c in s["calls"] if c[:2] == ["label", "create"] and ("--force" in c or "-f" in c)]


def test_c2_the_issue_closes_with_the_evidence_and_the_request_issue_is_the_one_named_by_repo(happy):
    w, _, _ = happy
    s = w.load()
    assert s["issues"]["7"]["state"] == "closed"
    text = w.closing_text(7)
    assert w.pr(LF)["url"] in text and w.pr(NEW)["url"] in text
    assert "app" in text and "dashboard" in text.lower()
    for c in s["calls"]:
        if c[0] == "issue":
            assert c[c.index("-R") + 1] == FACTORY, c
        if c[:2] == ["pr", "create"]:
            assert c[c.index("-R") + 1] in (LF, NEW), c


def test_c2_public_text_names_the_clone_by_its_folder_never_by_its_local_path(happy):
    w, _, _ = happy
    w.assert_no_local_path()


def test_c2_a_listed_member_is_served_a_present_profile_means_no_profile_pr_and_ship_is_recorded(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, profile=True, claude="# app\n\n## Rules\n\nkeep\n")
    w.issue(8, "friend", NEW, "main-ci")
    p = w.cmd("connect", 8)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(LF) is not None
    assert w.pr(NEW) is None, "profile exists: no profile PR"
    text = w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml")
    assert re.search(r"(?m)^\s+ship: main-ci\s*$", text[len(w.repos_before.rstrip("\n")):])
    assert w.load()["issues"]["8"]["state"] == "closed"
    assert w.pr(LF)["url"] in w.closing_text(8)


def test_c2_a_stranger_is_closed_with_a_comment_and_nothing_changes(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(9, "mallory", NEW)
    p = w.cmd("connect", 9)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["9"]["state"] == "closed"
    assert w.closing_text(9).strip(), "closed without a comment"
    w.assert_nothing_changed()


def test_c2_a_repository_the_account_cannot_push_to_stays_open_with_the_collaborator_instruction(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, perm="READ")
    w.issue(10, "Shashkist", NEW)
    p = w.cmd("connect", 10)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(10, "collaborator")
    w.assert_nothing_changed()


def test_c2_a_repository_that_does_not_exist_stays_open_with_a_comment(tmp_path):
    w = World(tmp_path)
    w.issue(11, "Shashkist", "acme/ghost")
    p = w.cmd("connect", 11)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(11, "acme/ghost")
    w.assert_nothing_changed("acme/ghost")


def test_c2_an_already_connected_repository_gets_no_duplicate_entry(tmp_path):
    w = World(tmp_path)
    w.issue(12, "Shashkist", FACTORY)
    p = w.cmd("connect", 12)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["12"]["state"] == "closed"
    assert "already" in w.closing_text(12).lower()
    assert s["prs"] == [] and w.heads(w.origin) == {"main"}
    assert w.repos_text(w.work) == w.repos_before
    assert not [c for c in s["calls"] if c[:2] == ["repo", "clone"]]


# ---- D51 (3): the body

def test_c2_a_crlf_issue_body_from_the_web_form_is_read(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(16, "Shashkist", NEW, body="repo: acme/app\r\nship: deploy-smoke\r\n")
    p = w.cmd("connect", 16)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["16"]["state"] == "closed"
    text = w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml")
    repos, _, clones = read_back(text, tmp_path)
    assert repos == [LF, FACTORY, NEW] and Path(clones[NEW]) == w.clones / "app"
    assert re.search(r"(?m)^\s+ship: deploy-smoke$", text[len(w.repos_before.rstrip("\n")):]), "ship was lost with the CR"
    assert "\r" not in text.replace("\r\n", "\n"), "a stray carriage return reached the list"


def test_c2_a_body_with_two_repo_lines_is_refused_with_a_comment_and_stays_open(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.remote("acme/other")
    w.issue(17, "Shashkist", NEW, body="repo: acme/app\nship: main-ci\nrepo: acme/other\n")
    p = w.cmd("connect", 17)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(17)
    w.assert_nothing_changed()
    w.assert_nothing_changed("acme/other")


# ---- D51 (4): only an open issue with the verb's label

@pytest.mark.parametrize("what", ["closed", "no label", "disconnect label on connect", "connect label on disconnect"])
def test_c2_an_issue_that_is_closed_or_lacks_the_verbs_label_is_left_alone(tmp_path, what):
    w = World(tmp_path, connected=(NEW,) if what == "connect label on disconnect" else ())
    w.remote(NEW)
    verb = "disconnect" if what == "connect label on disconnect" else "connect"
    label = {"no label": None, "disconnect label on connect": "disconnect-repo"}.get(what, "connect-repo")
    state = "closed" if what == "closed" else "open"
    w.issue(40, "Shashkist", NEW, label=label, state=state)
    p = w.cmd(verb, 40)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_nothing_done(40, state)


# ---- D51 (5): case-insensitive logins and slugs; an open list PR means already requested

def test_c2_the_owner_login_compares_case_insensitively(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(41, "shashkist", NEW)
    p = w.cmd("connect", 41)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(LF) is not None and w.load()["issues"]["41"]["state"] == "closed"
    assert "mallory" not in w.closing_text(41)


def test_c2_a_members_login_compares_case_insensitively(tmp_path):
    w = World(tmp_path, members=("Friend",))
    w.remote(NEW)
    w.issue(42, "FRIEND", NEW)
    p = w.cmd("connect", 42)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(LF) is not None, "a member typed in another case was treated as a stranger"


def test_c2_already_connected_compares_the_slug_case_insensitively(tmp_path):
    w = World(tmp_path)
    w.issue(43, "Shashkist", "SHASHKIST/Factory")
    p = w.cmd("connect", 43)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["43"]["state"] == "closed" and "already" in w.closing_text(43).lower()
    assert w.load()["prs"] == [] and w.repos_text(w.work) == w.repos_before


def test_c2_a_rerun_while_the_list_pr_is_open_opens_no_second_pr(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(44, "Shashkist", NEW)
    assert w.cmd("connect", 44).returncode == 0
    first = w.load()["prs"]
    assert len(first) == 2
    w.update(lambda s: (s["issues"]["44"].update(state="open"), s.update(comments={}, closes={})))
    p = w.cmd("connect", 44)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["prs"] == first, "a second PR was opened (or the first changed)"
    assert first[0]["url"] in w.closing_text(44), "the comment does not point at the open list PR"


def test_c2_an_open_list_pr_for_the_repository_counts_as_already_requested(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(45, "Shashkist", NEW)
    url = "https://example.invalid/Shashkist/Learning_factory/pull/9"
    w.update(lambda s: s["prs"].append({"repo": LF, "head": "f/connect-app", "base": "main", "title": "connect acme/app",
                                        "body": f"{FACTORY}#12", "url": url, "number": 9, "state": "open"}))
    p = w.cmd("connect", 45)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert len(s["prs"]) == 1, "a second list PR was opened"
    assert url in w.closing_text(45)
    assert w.heads(w.origin) == {"main"} and not [c for c in s["calls"] if c[:2] == ["repo", "clone"]]


# ---- D51 (6): branches are cut from the fetched origin default and never forced

def test_c2_a_local_commit_that_is_not_pushed_does_not_ride_into_the_list_pr_branch(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(46, "Shashkist", NEW)
    sha = w.local_commit("work", "local.txt")
    p = w.cmd("connect", 46)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(LF) is not None and "f/connect-app" in w.heads(w.origin)
    assert "local.txt" not in w.files(w.origin, "f/connect-app")
    assert not w.has(w.origin, sha), "the unpushed local commit was pushed"
    assert w.rev(w.origin, "main") == w.main_before
    assert git(w.work, "rev-parse", "--abbrev-ref", "HEAD").strip() == "work", "the checkout was left on another branch"
    assert git(w.work, "rev-parse", "HEAD").strip() == sha and (w.work / "local.txt").is_file()
    assert git(w.work, "status", "--porcelain").strip() == ""


def test_c2_the_list_branch_is_cut_from_the_fetched_origin_not_a_stale_local_copy(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(47, "Shashkist", NEW)
    w.upstream("main", {"docs/factory/repos.yaml": block("other/thing", str(w.clones / "thing"))})
    p = w.cmd("connect", 47)
    assert p.returncode == 0, p.stdout + p.stderr
    repos, _, _ = read_back(w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml"), tmp_path)
    assert repos == [LF, FACTORY, "other/thing", NEW], "the branch was cut from a stale copy of the list"


def test_c2_an_existing_list_branch_on_the_remote_is_refused_and_not_rewritten(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(48, "Shashkist", NEW)
    w.upstream("f/connect-app", {"note.txt": "a person's branch\n"})
    theirs = w.rev(w.origin, "f/connect-app")
    p = w.cmd("connect", 48)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(48)
    assert w.rev(w.origin, "f/connect-app") == theirs, "the existing branch was rewritten"
    assert w.pr(LF) is None
    w.assert_checkout_untouched()


def test_c2_an_existing_profile_branch_on_the_new_repository_is_refused_and_not_rewritten(tmp_path):
    w = World(tmp_path)
    bare = w.remote(NEW, side=("f/factory-profile", False))
    w.issue(49, "Shashkist", NEW)
    theirs = w.rev(bare, "f/factory-profile")
    p = w.cmd("connect", 49)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(49)
    assert w.rev(bare, "f/factory-profile") == theirs, "the existing branch was rewritten"
    assert w.pr(NEW) is None
    w.assert_checkout_untouched()


def test_c2_the_profile_check_reads_the_new_repositorys_default_branch_not_main(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, default="develop", profile=True, side=("main", False))
    w.issue(50, "Shashkist", NEW)
    p = w.cmd("connect", 50)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(NEW) is None, "the profile on the default branch was not seen"
    assert w.load()["issues"]["50"]["state"] == "closed"


def test_c2_the_profile_branch_is_cut_from_the_new_repositorys_default_branch(tmp_path):
    w = World(tmp_path)
    bare = w.remote(NEW, default="develop", profile=False, side=("main", True))
    w.issue(51, "Shashkist", NEW)
    p = w.cmd("connect", 51)
    assert p.returncode == 0, p.stdout + p.stderr
    pr = w.pr(NEW)
    assert pr is not None, "the default branch has no profile, a PR was due"
    assert pr["base"] in (None, "develop")
    assert git_ok(bare, "merge-base", "--is-ancestor", "refs/heads/develop", "refs/heads/f/factory-profile")
    assert "side.txt" not in w.files(bare, "f/factory-profile"), "the profile branch was cut from main, not from develop"


def test_c2_an_existing_clone_of_the_same_repository_is_reused_and_its_unpushed_work_stays_put(tmp_path):
    w = World(tmp_path)
    bare = w.remote(NEW)
    sha = w.preclone(NEW, "app", branch="wip")
    w.issue(52, "Shashkist", NEW)
    p = w.cmd("connect", 52)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(LF) is not None and w.pr(NEW) is not None
    assert "wip.txt" not in w.files(bare, "f/factory-profile")
    assert not w.has(bare, sha), "the owner's unpushed work in the clone was pushed"
    clone = w.clones / "app"
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD").strip() == "wip"
    assert git(clone, "rev-parse", "HEAD").strip() == sha
    assert (clone / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_c2_a_failing_push_leaves_the_checkout_clean_and_on_its_branch(tmp_path):
    w = World(tmp_path)
    w.remote(NEW)
    w.issue(53, "Shashkist", NEW)
    hook = w.origin / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_bytes(b"#!/bin/sh\necho 'rejected by the exam' >&2\nexit 1\n")
    hook.chmod(0o755)
    p = w.cmd("connect", 53)
    assert "Traceback" not in p.stderr, p.stderr
    assert w.heads(w.origin) == {"main"}
    w.assert_checkout_untouched()
    assert w.pr(LF) is None
    s = w.load()
    assert s["issues"]["53"]["state"] == "open" and not s["closes"].get("53"), "closed with evidence that does not exist"


# ---- D51 (7): another repository's clone folder, a clone path already listed

def test_c2_a_clone_folder_of_another_repository_is_refused_and_nothing_is_pushed(tmp_path):
    w = World(tmp_path)
    other = w.remote("other/app")
    bare = w.remote(NEW)
    w.preclone("other/app", "app")
    mine = w.rev(other, "main")
    w.issue(54, "Shashkist", NEW)
    p = w.cmd("connect", 54)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(54)
    w.assert_nothing_changed()
    assert w.heads(bare) == {"main"} and w.heads(other) == {"main"} and w.rev(other, "main") == mine
    assert git(w.clones / "app", "config", "--get", "remote.origin.url").strip() == https("other/app")
    w.assert_no_local_path()


def test_c2_a_clone_path_that_is_already_in_the_list_is_refused_and_nothing_is_pushed(tmp_path):
    w = World(tmp_path, ghost=("other/app",))
    bare = w.remote(NEW)
    w.issue(55, "Shashkist", NEW)
    p = w.cmd("connect", 55)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(55)
    w.assert_nothing_changed()
    assert w.heads(bare) == {"main"} and not (w.clones / "app").exists()


# ---- D51 (8), loosened by D59 (#147): a private repository is connected like a public one

def test_c2_a_private_repository_is_connected_like_a_public_one_and_its_entry_records_visibility_private(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, perm="ADMIN", visibility="PRIVATE")
    w.issue(56, "Shashkist", NEW)
    p = w.cmd("connect", 56)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["56"]["state"] == "closed", w.closing_text(56)
    pr = w.pr(LF)
    assert pr is not None and pr["head"] == "f/connect-app", pr
    text = w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml")
    new = text[len(w.repos_before.rstrip("\n")):]
    assert re.search(r"(?m)^- repo: acme/app\s*$", new), new
    assert re.search(r"(?m)^\s+visibility: private\s*$", new), new
    repos, default, _ = read_back(text, tmp_path)
    assert repos == [LF, FACTORY, NEW] and default == LF


# ---- D51 (9): labels

def test_c2_labels_that_already_exist_are_fine_and_none_is_repainted(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, labels=("status:ready", "priority:p0"))
    w.issue(57, "Shashkist", NEW)
    p = w.cmd("connect", 57)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["57"]["state"] == "closed", w.closing_text(57)
    assert set(LABELS) <= set(s["labels"][NEW])
    assert not s.get("forced"), "an existing label was repainted with --force"


# ---- D51 (11): slugs

@pytest.mark.parametrize("slug", ["acme/..", "../..", "-x/y", "acme/.git"])
def test_c2_a_slug_that_could_leave_the_clone_root_or_is_not_a_name_is_refused(tmp_path, slug):
    w = World(tmp_path)
    w.state["repos"][slug] = "ADMIN"
    w.save()
    w.issue(58, "Shashkist", slug)
    tree_before = sorted(p.name for p in w.base.iterdir()), sorted(p.name for p in w.clones.iterdir())
    p = w.cmd("connect", 58)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert "\n".join(s["comments"].get("58", []) + s["closes"].get("58", [])).strip(), "refused without a word"
    assert s["prs"] == [] and s["labels"] == {} and not [c for c in s["calls"] if c[:2] == ["repo", "clone"]]
    assert (sorted(p.name for p in w.base.iterdir()), sorted(p.name for p in w.clones.iterdir())) == tree_before
    assert w.heads(w.origin) == {"main"}
    w.assert_checkout_untouched()


def test_c2_an_ordinary_name_with_dots_underscores_and_digits_is_accepted(tmp_path):
    slug = "a1/my.app-2_x"
    w = World(tmp_path)
    w.remote(slug)
    w.issue(59, "Shashkist", slug)
    p = w.cmd("connect", 59)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(LF) is not None and (w.clones / "my.app-2_x" / ".git").exists()


# ---- D51 (12): CLAUDE.md

def test_c2_a_claude_md_without_a_rules_section_keeps_its_content_and_gains_the_section(tmp_path):
    original = "# app\n\nSome notes the team wrote.\n\n## Build\n\nmake all\n"
    w = World(tmp_path)
    bare = w.remote(NEW, claude=original)
    w.issue(60, "Shashkist", NEW)
    p = w.cmd("connect", 60)
    assert p.returncode == 0, p.stdout + p.stderr
    got = w.show(bare, "f/factory-profile", "CLAUDE.md")
    assert got.startswith(original.rstrip("\n")), "the existing CLAUDE.md was overwritten"
    assert re.search(r"(?m)^## Rules", got), got


def test_c2_a_claude_md_that_has_rules_is_kept_as_is(tmp_path):
    original = "# app\n\n## Rules\n\n1. Never push to main.\n"
    w = World(tmp_path)
    bare = w.remote(NEW, claude=original)
    w.issue(61, "Shashkist", NEW)
    p = w.cmd("connect", 61)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.show(bare, "f/factory-profile", "CLAUDE.md") == original


# ---- disconnect

def test_c3_disconnect_removes_the_entry_keeps_the_clone_and_says_so_by_folder_name(tmp_path):
    w = World(tmp_path, connected=(NEW,))
    w.remote(NEW)
    w.issue(13, "Shashkist", NEW, label="disconnect-repo")
    p = w.cmd("disconnect", 13)
    assert p.returncode == 0, p.stdout + p.stderr
    pr = w.pr(LF)
    assert pr is not None and pr["head"] == "f/disconnect-app" and w.pr(FACTORY) is None
    assert f"{FACTORY}#13" in pr["body"] and "closes" not in pr["body"].lower()
    got, _, _ = read_back(w.show(w.origin, "f/disconnect-app", "docs/factory/repos.yaml"), tmp_path)
    assert got == [LF, FACTORY]
    assert (w.clones / "app" / "keep.txt").read_text(encoding="utf-8") == "mine"
    assert w.load()["issues"]["13"]["state"] == "closed"
    text = w.closing_text(13)
    # D51 (10) changes this case: it used to look for the full local path of the clone in the text
    assert pr["url"] in text and "clone" in text.lower() and "app" in text
    assert str(w.clones / "app") not in text
    w.assert_no_local_path()
    w.assert_checkout_untouched()


def test_c3_disconnect_keeps_the_other_entries_and_their_comments_and_drops_its_own_heading(tmp_path):
    w = World(tmp_path, connected=(NEW, "acme/other"))
    w.issue(18, "Shashkist", NEW, label="disconnect-repo")
    p = w.cmd("disconnect", 18)
    assert p.returncode == 0, p.stdout + p.stderr
    text = w.show(w.origin, "f/disconnect-app", "docs/factory/repos.yaml")
    assert LIST_HEAD.splitlines()[0] in text and "# the tooling repository" in text
    assert "# acme/other: client work" in text, "the comment of the entry that follows was dropped"
    assert "# acme/app: client work" not in text, "the removed entry's own heading comment stayed behind"
    repos, _, clones = read_back(text, tmp_path)
    assert repos == [LF, FACTORY, "acme/other"] and Path(clones["acme/other"]) == w.clones / "other"


def test_c3_disconnecting_a_repository_that_is_not_connected_changes_nothing(tmp_path):
    w = World(tmp_path)
    w.issue(14, "Shashkist", NEW, label="disconnect-repo")
    p = w.cmd("disconnect", 14)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "not connected" in w.closing_text(14).lower()
    w.assert_nothing_changed()


def test_c3_a_stranger_cannot_disconnect(tmp_path):
    w = World(tmp_path, connected=(NEW,))
    w.issue(15, "mallory", NEW, label="disconnect-repo")
    p = w.cmd("disconnect", 15)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["15"]["state"] == "closed" and w.closing_text(15).strip()
    assert s["prs"] == [] and w.heads(w.origin) == {"main"} and w.repos_text(w.work) == w.repos_before


def test_c3_the_default_entry_cannot_be_disconnected(tmp_path):
    w = World(tmp_path)
    w.issue(19, "Shashkist", LF, label="disconnect-repo")
    p = w.cmd("disconnect", 19)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(19)
    w.assert_nothing_changed()


def test_c4_after_a_connect_the_dashboard_builder_lists_the_new_repository_with_no_page_change(happy, tmp_path):
    w, _, _ = happy
    pages_before = {n: (STATIC / n).read_bytes() for n in PAGE_FILES}
    listed = tmp_path / "repos.yaml"
    listed.write_bytes(w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml").encode("utf-8"))
    fx = tmp_path / "fx"
    for slug in (LF, FACTORY, NEW):
        d = fx / slug.replace("/", "__")
        d.mkdir(parents=True)
        for name in ("issues", "prs", "runs"):
            write_json(d / f"{name}.json", [])
    out = tmp_path / "site"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    p = build(cwd, listed, out, fx)
    assert p.returncode == 0, p.stdout + p.stderr
    snap = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    assert list(snap["repos"]) == [LF, FACTORY, NEW]
    assert {n: (STATIC / n).read_bytes() for n in PAGE_FILES} == pages_before


# ---------------------------------------------------------------- Part C: the skill

def test_c5_the_manager_skill_names_the_orient_step_for_connect_and_disconnect():
    assert SKILL.is_file()
    text = SKILL.read_text(encoding="utf-8")
    for word in ("repos connect", "repos disconnect", "connect-repo", "disconnect-repo"):
        assert word in text, f"the skill does not mention {word!r}"
    at = text.index("repos connect")
    assert "orient" in text[max(0, at - 1500): at + 1500].lower(), "the connect command is not placed in the orient step"
