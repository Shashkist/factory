"""Issue #129: connect (and disconnect) a repository from the dashboard, with GitHub as the backend.

Part A, the page (static site, node fake browser). Part B, `factory-tools repos connect|disconnect <issue>`
against a fake `gh` (fake_gh_connect.py) and temporary git repositories: no network, no remote clone, no secret.
Part C, the manager skill names the orient step.

CONTRACT THE IMPLEMENTER MEETS (the issue leaves these open; the exam fixes them)

Page (src/factory_tools/dashboard/static, index.html + app.js)
* A `<button id="connect-open">` whose text holds "Connect repository", in the page's top area: not inside
  `<main>` and NOT inside `nav#repo-tabs` (the tab bar keeps one tab per repository, #45).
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
* Options: `--repo <owner/name>` the factory repository (default Shashkist/factory); `--clone-root <dir>`
  where clones go (default: the parent of the working directory, i.e. next to the other clones; the clone is
  `<clone-root>/<name>`); `--owner <login>` (default Shashkist). Files, relative to the working directory, which is
  a git checkout of the factory repository whose `origin` is where branches are pushed:
  `docs/factory/repos.yaml` (LF's format: a list of mappings `repo`, `path`, `ship`, `default`) and
  `docs/factory/members.yaml` (`members:` a list of GitHub logins; a missing file means no members).
* The issue is read with `gh issue view <n> -R <factory> --json ...`: author `author.login`, body lines
  `repo: <owner/name>` and `ship: <main-ci|deploy-smoke>` (ship defaults to main-ci). Only these `gh` forms
  are available (see fake_gh_connect.py): issue view/comment/close, repo view (`viewerPermission`; WRITE or
  ADMIN can push), repo clone `<slug> <path>`, pr create (always with -R), label create. The program is
  started as `gh` (a subprocess whose first argument is `gh`).
* Handled outcomes exit 0 and say what happened on stdout. The command never leaves the checkout on another
  branch or dirty: it makes its change on a branch, pushes it to `origin`, opens the PR, returns to where it was.
* connect, requester not the owner nor listed in members.yaml: the issue is closed with a comment; nothing
  else happens (no branch, no PR, no label, no clone, files untouched).
* connect, repository missing or not pushable: the issue stays open (no close) and gets a comment. For a
  repository that is not pushable the comment says to add the account as a **collaborator**; for a missing
  one it names the repository. Nothing else changes.
* connect, repository already in repos.yaml: no entry, no PR, no clone; the issue is closed with a comment that
  says it is **already** connected.
* connect, accepted: branch `f/connect-<name>` pushed to origin whose repos.yaml is the old list plus
  `{repo, path: <clone-root>/<name>, ship, default: false}`; a PR for it on the factory repository; the
  repository cloned with `gh repo clone <slug> <path>`; if the new repository has no `.factory/factory.yaml`: a
  branch `f/factory-profile` pushed to the clone's origin with `.factory/factory.yaml` (a starter that
  `factory-tools profile check` accepts; a `smoke:` section when ship is deploy-smoke), a `CLAUDE.md` with a
  `## Rules` heading (kept as is when present), and a PR on the new repository; labels `status:ready`,
  `status:in-progress`, `status:in-review`, `status:done`, `priority:p0`, `priority:p1`, `priority:p2`,
  `type:feature`, `type:bug` created with `gh label create` (every connect, profile or not). The issue is then
  closed, the closing text (comment on close, or a comment before it) holding the entry PR URL, the profile PR URL
  when there is one, the repository's short name and the word "dashboard" (its tab appears after the next
  snapshot).
* disconnect (issue labelled disconnect-repo, same body, same requester check): branch
  `f/disconnect-<name>` whose repos.yaml lacks the entry (others kept), a PR, the clone directory untouched, the
  closing text says the clone is left in place and names its path. A repository not in the list: closed with a
  comment saying it is not connected, nothing else changes.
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

HERE = Path(__file__).resolve().parent
FAKE = HERE / "fake_gh_connect.py"
HARNESS_45 = HERE / "dashboard" / "dom_harness_45.js"
STATIC = SRC / "factory_tools" / "dashboard" / "static"
PAGE_FILES = ("index.html", "app.js", "styles.css", "theme.js")
SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"

FACTORY = "Shashkist/factory"
LF = "Shashkist/Learning_factory"
NEW = "acme/app"
LABELS = ["status:ready", "status:in-progress", "status:in-review", "status:done",
          "priority:p0", "priority:p1", "priority:p2", "type:feature", "type:bug"]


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
        assert "://" not in f["url"] and re.search(r"snapshot\.json|live\.json", f["url"]), f"other address: {f['url']}"


@pytest.mark.parametrize("bad", ["not-a-repo", "a/b/c", "", "acme/app&labels=bug", "acme/app\nship: x", "/app", "acme/"])
def test_c1_a_value_that_is_not_owner_slash_name_opens_nothing(tmp_path, bad):
    s = run_connect_page(tmp_path, bad, "main-ci")
    for url in s["opened"]:   # a failing variant must at least not smuggle a parameter
        q = parse_qs(urlparse(url).query)
        assert q.get("labels") == ["connect-repo"] and set(q) <= {"title", "body", "labels"}
    assert not s["opened"], f"opened {s['opened']} for {bad!r}"


def test_c1_the_page_holds_no_token_and_reaches_no_other_address():
    token = re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}|github_pat_|authorization|bearer\s", re.I)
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


def git(cwd: Path, *a: str) -> str:
    p = subprocess.run(["git", *a], cwd=cwd, env=env(IDENT), capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, f"git {a}: {p.stderr}"
    return p.stdout


class World:
    def __init__(self, base: Path, members: tuple[str, ...] = ("friend",), connected: tuple[str, ...] = ()) -> None:
        self.base = base
        self.remotes = base / "remotes"
        self.remotes.mkdir()
        self.clones = base / "clones"
        self.clones.mkdir()
        self.origin = base / "factory-origin.git"
        self.work = base / "factory"
        self.state_path = base / "state.json"
        self.home = base / "home"
        self.home.mkdir()
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8")
        self.site = site
        entries = [{"repo": LF, "path": str(base / "Learning_factory"), "ship": "main-ci", "default": True},
                   {"repo": FACTORY, "path": str(base / "factory"), "ship": "main-ci", "default": False}]
        for slug in connected:
            clone = self.clones / slug.split("/")[1]
            entries.append({"repo": slug, "path": str(clone), "ship": "main-ci", "default": False})
            clone.mkdir()
            (clone / "keep.txt").write_text("mine", encoding="utf-8")
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(self.origin)], check=True)
        self.work.mkdir()
        git(self.work, "init", "-q", "-b", "main")
        (self.work / "docs" / "factory").mkdir(parents=True)
        (self.work / "docs" / "factory" / "repos.yaml").write_text(yaml.safe_dump(entries, sort_keys=False), encoding="utf-8")
        if members:
            (self.work / "docs" / "factory" / "members.yaml").write_text(yaml.safe_dump({"members": list(members)}), encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-q", "-m", "seed")
        git(self.work, "remote", "add", "origin", str(self.origin))
        git(self.work, "push", "-q", "origin", "main")
        self.state = {"issues": {}, "repos": {LF: "ADMIN", FACTORY: "ADMIN"}, "remotes": str(self.remotes),
                      "comments": {}, "closes": {}, "prs": [], "labels": {}, "calls": []}
        self.save()
        self.repos_before = self.repos_text(self.work)

    def save(self) -> None:
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def load(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def repos_text(self, d: Path) -> str:
        return (d / "docs" / "factory" / "repos.yaml").read_text(encoding="utf-8")

    def remote(self, slug: str, perm: str = "WRITE", profile: bool = False, claude: str | None = None) -> Path:
        """A bare repository the fake `gh repo clone` serves, with one commit on main."""
        bare = self.remotes / (slug.replace("/", "__") + ".git")
        subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(bare)], check=True)
        seed = self.base / ("seed-" + slug.replace("/", "__"))
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        (seed / "README.md").write_text("hello\n", encoding="utf-8")
        if profile:
            (seed / ".factory").mkdir()
            (seed / ".factory" / "factory.yaml").write_text("methodology: factory\n", encoding="utf-8")
        if claude is not None:
            (seed / "CLAUDE.md").write_text(claude, encoding="utf-8")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "seed")
        git(seed, "remote", "add", "origin", str(bare))
        git(seed, "push", "-q", "origin", "main")
        self.state["repos"][slug] = perm
        self.save()
        return bare

    def issue(self, n: int, author: str, slug: str, ship: str = "main-ci", label: str = "connect-repo") -> None:
        self.state["issues"][str(n)] = {"title": f"{label} {slug}", "body": f"repo: {slug}\nship: {ship}\n",
                                        "state": "open", "labels": [label], "author": author}
        self.save()

    def cmd(self, verb: str, n: int) -> subprocess.CompletedProcess[str]:
        e = env({"FAKE_GH_STATE": str(self.state_path), "HOME": str(self.home), "USERPROFILE": str(self.home), **IDENT})
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        return subprocess.run([sys.executable, "-m", "factory_tools", "repos", verb, str(n), "--repo", FACTORY,
                               "--clone-root", str(self.clones)], cwd=self.work, env=e, capture_output=True,
                              text=True, encoding="utf-8", timeout=180)

    def heads(self, bare: Path) -> set[str]:
        return {ln.split()[-1].removeprefix("refs/heads/") for ln in git(bare, "for-each-ref", "refs/heads").splitlines()}

    def show(self, bare: Path, branch: str, path: str) -> str:
        return git(bare, "show", f"{branch}:{path}")

    def closing_text(self, n: int) -> str:
        s = self.load()
        return "\n".join(s["comments"].get(str(n), []) + s["closes"].get(str(n), []))

    def pr(self, repo: str) -> dict | None:
        found = [p for p in self.load()["prs"] if p["repo"] == repo]
        return found[0] if found else None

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


def entries_of(text: str) -> list[dict]:
    return yaml.safe_load(text)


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


def test_c2_owner_request_adds_the_entry_through_a_pr_and_keeps_the_others(happy):
    w, _, _ = happy
    pr = w.pr(FACTORY)
    assert pr is not None, "no PR on the factory repository"
    assert pr["head"] == "f/connect-app"
    got = entries_of(w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml"))
    before = entries_of(w.repos_before)
    assert got[: len(before)] == before
    assert got[len(before):] == [{"repo": NEW, "path": str(w.clones / "app"), "ship": "deploy-smoke", "default": False}]


def test_c2_owner_request_clones_next_to_the_others(happy):
    w, _, _ = happy
    assert (w.clones / "app" / ".git").exists()
    assert (w.clones / "app" / "README.md").is_file()


def test_c2_the_checkout_is_left_on_its_branch_and_clean(happy):
    w, _, _ = happy
    assert "f/connect-app" in w.heads(w.origin), "the change was not pushed on its branch"
    assert git(w.work, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert w.repos_text(w.work) == w.repos_before
    assert git(w.work, "status", "--porcelain").strip() == ""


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


def test_c2_the_factory_labels_are_created_on_the_new_repository(happy):
    w, _, _ = happy
    made = set(w.load()["labels"].get(NEW, []))
    assert set(LABELS) <= made, set(LABELS) - made


def test_c2_the_issue_closes_with_the_evidence(happy):
    w, _, _ = happy
    s = w.load()
    assert s["issues"]["7"]["state"] == "closed"
    text = w.closing_text(7)
    assert w.pr(FACTORY)["url"] in text and w.pr(NEW)["url"] in text
    assert "app" in text and "dashboard" in text.lower()


def test_c2_a_listed_member_is_served_a_present_profile_means_no_profile_pr_and_ship_is_recorded(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, profile=True, claude="# app\n\n## Rules\n\nkeep\n")
    w.issue(8, "friend", NEW, "main-ci")
    p = w.cmd("connect", 8)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.pr(FACTORY) is not None
    assert w.pr(NEW) is None, "profile exists: no profile PR"
    assert entries_of(w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml"))[-1]["ship"] == "main-ci"
    assert w.load()["issues"]["8"]["state"] == "closed"
    assert w.pr(FACTORY)["url"] in w.closing_text(8)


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
    s = w.load()
    assert s["issues"]["10"]["state"] == "open" and not s["closes"].get("10")
    assert "collaborator" in "\n".join(s["comments"].get("10", [])).lower()
    w.assert_nothing_changed()


def test_c2_a_repository_that_does_not_exist_stays_open_with_a_comment(tmp_path):
    w = World(tmp_path)
    w.issue(11, "Shashkist", "acme/ghost")
    p = w.cmd("connect", 11)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["11"]["state"] == "open" and not s["closes"].get("11")
    assert "acme/ghost" in "\n".join(s["comments"].get("11", []))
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


def test_c3_disconnect_removes_the_entry_keeps_the_clone_and_says_so(tmp_path):
    w = World(tmp_path, connected=(NEW,))
    w.remote(NEW)
    w.issue(13, "Shashkist", NEW, label="disconnect-repo")
    p = w.cmd("disconnect", 13)
    assert p.returncode == 0, p.stdout + p.stderr
    pr = w.pr(FACTORY)
    assert pr is not None and pr["head"] == "f/disconnect-app"
    got = entries_of(w.show(w.origin, "f/disconnect-app", "docs/factory/repos.yaml"))
    assert [e["repo"] for e in got] == [LF, FACTORY]
    assert (w.clones / "app" / "keep.txt").read_text(encoding="utf-8") == "mine"
    assert w.load()["issues"]["13"]["state"] == "closed"
    text = w.closing_text(13)
    assert pr["url"] in text and "clone" in text.lower() and str(w.clones / "app") in text
    assert git(w.work, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"
    assert w.repos_text(w.work) == w.repos_before, "the checkout's own list changes only through the PR"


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


def test_c4_after_a_connect_the_dashboard_builder_lists_the_new_repository_with_no_page_change(happy, tmp_path):
    w, _, _ = happy
    pages_before = {n: (STATIC / n).read_bytes() for n in PAGE_FILES}
    listed = tmp_path / "repos.yaml"
    listed.write_text(w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml"), encoding="utf-8")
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
