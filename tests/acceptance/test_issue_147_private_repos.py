"""Issue #147 (D51, D59): private repositories are connected, and the public dashboard shows counts only.

The dashboard (factory.shashkist.com) has no sign-in, so it is public. A private repository may be
connected, but nothing from it except two counts may reach a published file.

CHOICES FOR THE MANAGER TO RECORD (the issue leaves them open; D59 fixes the first four, the exam fixes the rest)

 1. The read token's environment variable is `FACTORY_PRIVATE_READ_TOKEN` (D59). Unset, empty or blank means
    "no token".
 2. `visibility` is written in lower case, `public` or `private`, as a key of the repository's entry in
    `docs/factory/repos.yaml` (D59). `repos connect` takes it from `gh repo view --json visibility` (which
    answers in upper case) and writes it for every new entry. An entry with no `visibility` key is public
    (the older exams' lists have none).
 3. The placeholder reads "private repository, N open / N in progress" (D59), shown in the repository's TAB
    (the element of the tab bar that carries the repository's short name).
 4. Without the token the counts read "n/a" and the build still exits 0 (D59): the tab says "private
    repository" and shows "n/a" in place of the numbers.
 5. N open = the repository's open issues; N in progress = its open issues labelled `status:in-progress`
    (the exam's data holds no `status:in-review` issue in the private repository, so that is not pinned).
 6. How a private repository's data is read:
    * `python -m factory_tools.dashboard build --repos R --out O [--fixtures F]` reads the repository's
      `visibility` from R. With `--fixtures`, the private repository's fixture folder is read ONLY when the
      token is set (the fixture stands in for the read the token allows); otherwise it is not read at all.
    * Without `--fixtures`, every `gh` call that names the private repository (an argument holding
      `owner/name`) is made with `GH_TOKEN` set to the read token, and the token is never in an argument;
      a call about any other repository keeps the caller's own `GH_TOKEN`. Without the token NO `gh` call
      names the private repository (the job's token is not tried on it).
 7. What is published for a private repository: its name (the tab) and the two counts, and nothing else of
    its own text. The exam pins the absence of every seeded issue title, lane title, pull request title,
    decision title, owner item, claim session, claim step and claim branch from every file the build
    writes. It does not pin where the counts sit in snapshot.json (only that the page shows them in the tab).
 8. Live view: `python -m factory_tools progress render --out live.json`, with the repository list in
    $LF_REPOS_FILE marking the repository `visibility: private`, writes no issue title, step detail or agent
    name (the crew name) of an event whose `--repo` is that repository. Events of a public repository, in
    the same file, are shown as before. (Crew nodes come from transcripts and carry no repository; the exam
    does not read transcripts, so it does not pin them.)
 9. The "issue form" (D59) is the connect request body the dashboard's connect form pre-fills: it keeps its
    one `repo:` line and `ship:` line and holds a line saying private repositories are shown as counts
    only, and a line saying CI minutes for private repositories are limited by GitHub's plan.

All values are synthetic: fake repositories, titles that start with PRIV or PUB, a sentinel in place of a token
(the sentinel is not token-shaped on purpose; the exam never uses a real secret).
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from helpers import env
from test_issue_6_dashboard import (
    NOW,
    bare_env,
    claim_comment,
    decisions_md,
    issue,
    owner_md,
    pr,
    run,
    state_md,
    write_json,
)
from test_issue_45_repo_tabs import run_page, tabs_of, text
from test_issue_129_connect_repo import FACTORY, LF, NEW, World, read_back, run_connect_page

PUB = "Shashkist/Learning_factory"   # public, first in the list: the host
PRIV = "acme/vault"                  # private
PRIV_SHORT = "vault"
TOKEN_VAR = "FACTORY_PRIVATE_READ_TOKEN"
READ_TOKEN = "SENTINEL-READ-TOKEN-5d2f81c4"   # not token-shaped, never a real secret
JOB_TOKEN = "SENTINEL-JOB-TOKEN-77ab09e1"

# Text that exists only in the private repository's data. None of it may reach a published file.
PRIV_TEXT = {
    "ready issue title": "PRIVTITLE-ready-2f",
    "ready issue title 2": "PRIVTITLE-ready-3k",
    "in-progress issue and lane title": "PRIVLANE-inprogress-9a",
    "closed issue title": "PRIVCLOSED-issue-5m",
    "open PR title": "PRIVPR-open-4c",
    "merged PR title": "PRIVPR-merged-8d",
    "decision title": "PRIVDECISION-e1",
    "owner item": "PRIVOWNER-b7",
    "claim session (crew name)": "PRIVSESSION-zz",
    "claim step": "PRIVSTEP-w4",
    "claim branch": "PRIVBRANCH-q3",
}
PUB_TITLES = ["PUBTITLE-ready", "PUBLANE-inprogress", "PUBPR-open", "PUBDECISION-1", "PUBOWNER-1"]
PUB_PAGE_TITLES = [t for t in PUB_TITLES if t != "PUBLANE-inprogress"]   # lanes are drawn from live.json
PLACEHOLDER = "private repository, 3 open / 1 in progress"


# ---- data ---------------------------------------------------------------------------------------------

def priv_issues() -> list[dict]:
    return [
        issue(1, PRIV_TEXT["in-progress issue and lane title"], "OPEN", ["status:in-progress", "priority:p1"]),
        issue(2, PRIV_TEXT["ready issue title"], "OPEN", ["status:ready", "priority:p1"]),
        issue(3, PRIV_TEXT["ready issue title 2"], "OPEN", ["status:ready", "priority:p2"]),
        issue(4, PRIV_TEXT["closed issue title"], "CLOSED", ["status:done"], created="2026-11-20T03:00:00Z",
              closed="2026-11-20T10:00:00Z", reason="COMPLETED"),
    ]


def make_fixtures(root: Path) -> tuple[Path, Path]:
    fx = root / "fx"
    pub, priv = fx / PUB.replace("/", "__"), fx / PRIV.replace("/", "__")
    pub.mkdir(parents=True)
    priv.mkdir(parents=True)
    write_json(pub / "issues.json", [
        issue(7, "PUBTITLE-ready", "OPEN", ["status:ready", "priority:p1"]),
        issue(8, "PUBLANE-inprogress", "OPEN", ["status:in-progress", "priority:p1"]),
    ])
    write_json(pub / "prs.json", [pr(20, "PUBPR-open", "OPEN")])
    write_json(pub / "runs.json", [run("CI", "success", "2026-11-24T10:00:00Z", n=1)])
    (pub / "DECISIONS.md").write_text(decisions_md([("D1", "PUBDECISION-1")]), encoding="utf-8")
    (pub / "OWNER.md").write_text(owner_md([("O1", "PUBOWNER-1")], []), encoding="utf-8")
    write_json(priv / "issues.json", priv_issues())
    write_json(priv / "prs.json", [pr(30, PRIV_TEXT["open PR title"], "OPEN"),
                                   pr(31, PRIV_TEXT["merged PR title"], "MERGED", "2026-11-14T09:00:00Z")])
    write_json(priv / "runs.json", [run("CI", "success", "2026-11-24T10:00:00Z", n=2)])
    write_json(priv / "comments-1.json", {"comments": [claim_comment(
        PRIV_TEXT["claim session (crew name)"], PRIV_TEXT["claim step"], "2026-11-24T11:00:00+00:00",
        PRIV_TEXT["claim branch"])]})
    (priv / "DECISIONS.md").write_text(decisions_md([("D1", PRIV_TEXT["decision title"])]), encoding="utf-8")
    (priv / "OWNER.md").write_text(owner_md([("O1", PRIV_TEXT["owner item"])], []), encoding="utf-8")
    (priv / "STATE.md").write_text(state_md(), encoding="utf-8")
    repos = root / "repos.yaml"
    repos.write_text(f"- repo: {PUB}\n  default: true\n  visibility: public\n"
                     f"- repo: {PRIV}\n  default: false\n  visibility: private\n  note: ignored\n", encoding="utf-8")
    return repos, fx


def build_env(token: str | None, extra: dict[str, str] | None = None) -> dict[str, str]:
    e = bare_env()
    if token is not None:
        e[TOKEN_VAR] = token
    e.update(extra or {})
    return e


def build_fixture_world(root: Path, token: str | None):
    repos, fx = make_fixtures(root)
    out = root / "site"
    cwd = root / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out", str(out),
                        "--fixtures", str(fx), "--now", NOW], cwd=cwd, env=build_env(token), capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    return p, out


def all_text(out: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in sorted(out.rglob("*")) if f.is_file())


@pytest.fixture(scope="module")
def with_token(tmp_path_factory):
    p, out = build_fixture_world(tmp_path_factory.mktemp("tok"), READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    return p, out


@pytest.fixture(scope="module")
def without_token(tmp_path_factory):
    p, out = build_fixture_world(tmp_path_factory.mktemp("notok"), None)
    return p, out


def live_json() -> dict:
    return {"generated_at": "2026-11-24T11:59:30+00:00", "schema": 1, "runner": {"state": "idle"}, "issues": [],
            "agents": [], "workers": [], "crew": [], "log": []}


def page_of(tmp_path: Path, out: Path, hash_: str = "") -> dict:
    snap = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    return run_page(tmp_path, snap, [{"now": NOW, "live": live_json()}], hash_)[0]["page"]


def tab_text(page: dict, short: str) -> str:
    found = [t for t in tabs_of(page) if short in re.findall(r"[\w.-]+", text(t))]
    assert len(found) == 1, f"expected one tab carrying {short!r}, got {len(found)}"
    return re.sub(r"\s+", " ", text(found[0])).strip()


# ---- criterion 3: `repos connect` accepts a private repository and records visibility --------------

def entry_text(w: World, tmp_path: Path) -> tuple[str, str]:
    text_ = w.show(w.origin, "f/connect-app", "docs/factory/repos.yaml")
    return text_, text_[len(w.repos_before.rstrip("\n")):]


def test_c3_connecting_a_private_repository_records_visibility_private(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, perm="ADMIN", visibility="PRIVATE")
    w.issue(70, "Shashkist", NEW)
    p = w.cmd("connect", 70)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["70"]["state"] == "closed", w.closing_text(70)
    full, new = entry_text(w, tmp_path)
    assert re.search(r"(?m)^- repo: acme/app\s*$", new), new
    assert re.search(r"(?m)^\s+visibility: private\s*$", new), new
    assert "visibility: public" not in new
    repos, default, clones = read_back(full, tmp_path)   # the factory's own reader still reads the list
    assert repos == [LF, FACTORY, NEW] and default == LF
    assert Path(clones[NEW]) == w.clones / "app"


def test_c3_connecting_a_public_repository_records_visibility_public(tmp_path):
    w = World(tmp_path)
    w.remote(NEW, perm="ADMIN", visibility="PUBLIC")
    w.issue(71, "Shashkist", NEW)
    p = w.cmd("connect", 71)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["71"]["state"] == "closed", w.closing_text(71)
    full, new = entry_text(w, tmp_path)
    assert re.search(r"(?m)^\s+visibility: public\s*$", new), new
    assert "visibility: private" not in new
    assert read_back(full, tmp_path)[0] == [LF, FACTORY, NEW]


# ---- criterion 1: the published files hold no text of a private repository ---------------------------

def test_c1_no_file_the_build_writes_holds_any_text_of_the_private_repository(with_token):
    _, out = with_token
    files = [f for f in out.rglob("*") if f.is_file()]
    assert (out / "snapshot.json") in files
    blob = all_text(out)
    leaked = [name for name, needle in PRIV_TEXT.items() if needle in blob]
    assert not leaked, f"published files hold private text: {leaked}"


def test_c1_the_tab_of_a_private_repository_shows_the_placeholder_with_its_counts(with_token, tmp_path):
    _, out = with_token
    t = tab_text(page_of(tmp_path, out), PRIV_SHORT)
    assert PLACEHOLDER in t, f"tab says {t!r}"


def test_c1_the_private_repositorys_own_view_shows_no_text_of_it(with_token, tmp_path):
    _, out = with_token
    page = page_of(tmp_path, out, f"#/{PRIV_SHORT}")
    shown = text(page)
    leaked = [name for name, needle in PRIV_TEXT.items() if needle in shown]
    assert not leaked, f"the private view shows: {leaked}"
    assert PLACEHOLDER in tab_text(page, PRIV_SHORT)


def test_c1_a_public_repository_next_to_it_still_shows_its_titles(with_token, tmp_path):
    _, out = with_token
    snap = (out / "snapshot.json").read_text(encoding="utf-8")
    for title in PUB_TITLES:
        assert title in snap, f"{title} is missing from snapshot.json"
    page = page_of(tmp_path, out, "#/Learning_factory")
    shown = text(page)
    for title in PUB_PAGE_TITLES:
        assert title in shown, f"{title} is missing from the public repository's view"
    assert "private repository" not in tab_text(page, "Learning_factory")


# ---- criterion 1, live view: progress events are redacted before publishing --------------------------

LIVE_PRIV = {"title": "PRIVLIVETITLE-ship-6x", "detail": "PRIVLIVEDETAIL-checks-2y", "agent": "crew-zebra-priv"}
LIVE_PUB = {"title": "PUBLIVETITLE-ship-6x", "detail": "PUBLIVEDETAIL-checks-2y", "agent": "crew-otter-pub"}


@pytest.fixture(scope="module")
def live_world(tmp_path_factory):
    base = tmp_path_factory.mktemp("live")
    repos = base / "repos.yaml"
    repos.write_text(f"- repo: {PUB}\n  default: true\n  visibility: public\n"
                     f"- repo: {PRIV}\n  default: false\n  visibility: private\n", encoding="utf-8")
    e = env({"LF_PROGRESS_FILE": str(base / "progress.jsonl"), "LF_REPOS_FILE": str(repos)})
    e.pop("LF_CREW_DIR", None)

    def cli(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        r = subprocess.run([sys.executable, "-m", "factory_tools", "progress", *args], cwd=base, env=e, input=stdin,
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 0, r.stderr
        return r

    cli("pass-start", "--pass-no", "1")
    for repo, n, d in ((PUB, 7, LIVE_PUB), (PRIV, 3, LIVE_PRIV)):
        cli("add", "--repo", repo, "--issue", str(n), "--title", d["title"], "--agent", d["agent"], "--role", "implementer",
            "--station", "build", "--substep", "unit tests", "--status", "start", "--detail-file", "-", stdin=d["detail"])
    out = base / "live.json"
    cli("render", "--out", str(out))
    raw = out.read_text(encoding="utf-8")
    return raw, json.loads(raw)


def test_c1_live_progress_events_of_a_private_repository_are_redacted(live_world):
    raw, _ = live_world
    leaked = [k for k, v in LIVE_PRIV.items() if v in raw]
    assert not leaked, f"live.json holds the private repository's {leaked}"


def test_c1_live_progress_events_of_a_public_repository_are_shown_as_before(live_world):
    raw, data = live_world
    for k, v in LIVE_PUB.items():
        assert v in raw, f"live.json lost the public repository's {k}"
    assert data["schema"] == 1 and data["runner"]["state"] in ("running", "idle")


# ---- criterion 2: without the read token the counts are n/a and the build succeeds -------------------

def test_c2_without_the_token_the_build_succeeds(without_token):
    p, out = without_token
    assert p.returncode == 0, p.stdout + p.stderr
    assert (out / "snapshot.json").is_file()


def test_c2_without_the_token_the_private_tab_shows_n_a(without_token, tmp_path):
    p, out = without_token
    assert p.returncode == 0, p.stdout + p.stderr
    t = tab_text(page_of(tmp_path, out), PRIV_SHORT)
    assert "private repository" in t and "n/a" in t, f"tab says {t!r}"
    assert "3 open" not in t and "1 in progress" not in t, f"counts shown without the token: {t!r}"


def test_c2_without_the_token_no_text_of_the_private_repository_is_published(without_token):
    _, out = without_token
    blob = all_text(out)
    assert not [name for name, needle in PRIV_TEXT.items() if needle in blob]


def test_c2_with_the_token_the_tab_does_not_say_n_a(with_token, tmp_path):
    _, out = with_token
    assert "n/a" not in tab_text(page_of(tmp_path, out), PRIV_SHORT)


@pytest.mark.parametrize("blank", ["", "   "])
def test_c2_an_empty_token_counts_as_no_token(tmp_path, blank):
    p, out = build_fixture_world(tmp_path, blank)
    assert p.returncode == 0, p.stdout + p.stderr
    t = tab_text(page_of(tmp_path, out), PRIV_SHORT)
    assert "n/a" in t and "3 open" not in t, t


def test_c2_the_token_never_appears_in_output_files_or_messages(with_token):
    p, out = with_token
    for what, blob in (("a built file", all_text(out)), ("stdout", p.stdout), ("stderr", p.stderr)):
        assert READ_TOKEN not in blob, f"the read token is in {what}"


# ---- criteria 1 and 2 against `gh`: the token reaches only the private repository's calls ------------

FAKE_GH = '''\
import json, os, sys

args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "gh_token": os.environ.get("GH_TOKEN")}) + "\\n")
priv = json.load(open(os.environ["FAKE_GH_DATA"], encoding="utf-8"))
named = " ".join(args)
if args[:2] == ["issue", "list"]:
    print(json.dumps(priv if "%(priv)s" in named else []))
elif args[:2] == ["issue", "view"]:
    print(json.dumps({"comments": []}))
elif args[:1] == ["api"]:
    print("")
else:
    print("[]")
'''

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
    return _which(cmd, *a, **k) or ("gh" if str(cmd) in ("gh", "gh.exe") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_gh
'''


def build_with_gh(root: Path, token: str | None):
    repos, _ = make_fixtures(root)
    fake = root / "fake_gh.py"
    fake.write_text(FAKE_GH % {"priv": PRIV}, encoding="utf-8")
    data = root / "priv_issues.json"
    data.write_text(json.dumps(priv_issues()), encoding="utf-8")
    site = root / "site_py"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
    log = root / "gh_calls.jsonl"
    e = env({"GH_TOKEN": JOB_TOKEN, "FAKE_GH_LOG": str(log), "FAKE_GH_DATA": str(data),
             "HOME": str(root), "USERPROFILE": str(root)})
    e.pop(TOKEN_VAR, None)
    if token is not None:
        e[TOKEN_VAR] = token
    e["PYTHONPATH"] = str(site) + os.pathsep + e["PYTHONPATH"]
    out = root / "site"
    cwd = root / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out", str(out),
                        "--now", NOW], cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8", timeout=180)
    calls = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    return p, out, calls


def names_private(call: dict) -> bool:
    return any(PRIV in a for a in call["args"])


def test_c1_the_read_token_is_used_for_the_private_repositorys_gh_calls_only_and_never_in_an_argument(tmp_path):
    p, out, calls = build_with_gh(tmp_path, READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    private = [c for c in calls if names_private(c)]
    assert private, "the private repository was not read although the token is set"
    for c in private:
        assert c["gh_token"] == READ_TOKEN, f"a call about the private repository does not carry the read token: {c['args']}"
    for c in calls:
        assert not any(READ_TOKEN in a for a in c["args"]), f"the token is in an argument: {c['args']}"
        assert not any(JOB_TOKEN in a for a in c["args"])
        if not names_private(c):
            assert c["gh_token"] == JOB_TOKEN, f"the read token went to a call about another repository: {c['args']}"
    assert PLACEHOLDER in tab_text(page_of(tmp_path, out), PRIV_SHORT)
    blob = all_text(out) + p.stdout + p.stderr
    assert READ_TOKEN not in blob and JOB_TOKEN not in blob
    assert not [n for n, needle in PRIV_TEXT.items() if needle in all_text(out)]


def test_c2_without_the_token_no_gh_call_names_the_private_repository_and_the_tab_says_n_a(tmp_path):
    p, out, calls = build_with_gh(tmp_path, None)
    assert p.returncode == 0, p.stdout + p.stderr
    assert calls, "the public repository was not read either"
    assert not [c["args"] for c in calls if names_private(c)], "the private repository was read without its token"
    t = tab_text(page_of(tmp_path, out), PRIV_SHORT)
    assert "private repository" in t and "n/a" in t, t
    assert JOB_TOKEN not in all_text(out) + p.stdout + p.stderr


# ---- criterion 4 (D59): the connect request body says what the owner asked --------------------------

@pytest.fixture(scope="module")
def request_body(tmp_path_factory):
    s = run_connect_page(tmp_path_factory.mktemp("form"), "acme/app", "main-ci")
    assert len(s["opened"]) == 1, s["opened"]
    return parse_qs(urlparse(s["opened"][0]).query)["body"][0]


def test_c4_the_request_body_says_private_repositories_are_shown_as_counts_only(request_body):
    lines = [ln for ln in request_body.splitlines() if re.search(r"(?i)\bprivate\b", ln)]
    assert any(re.search(r"(?i)\bcounts only\b", ln) for ln in lines), request_body


def test_c4_the_request_body_says_ci_minutes_of_private_repositories_depend_on_githubs_plan(request_body):
    lines = [ln for ln in request_body.splitlines() if re.search(r"(?i)\bprivate\b", ln)]
    assert any(re.search(r"(?i)\bminutes\b", ln) and re.search(r"(?i)\bplan\b", ln) and "GitHub" in ln for ln in lines), request_body


def test_c4_the_request_body_keeps_exactly_one_repo_line_and_the_ship_line(request_body):
    assert len(re.findall(r"(?m)^repo:", request_body)) == 1, request_body
    assert re.search(r"(?m)^repo: acme/app\s*$", request_body), request_body
    assert re.search(r"(?m)^ship: main-ci\s*$", request_body), request_body
