"""Exam for #438: Hub sign-in on the dashboard with GitHub or Google; members see their own projects.

Spec section 18 (accounts: sign in with GitHub or Google, connecting a repository needs GitHub),
D136 amendment 1 and D150 (the Hub tables and the rules #437 put on them), #147 (a private
repository shows counts only on the public page), D157 and D158 (D158 governs). The page is judged the way
the dashboard's other page exams do it: the index.html the real build writes and the real app.js run in node
against a fake browser (dashboard/dom_harness_438.js, a copy of the #481 harness that also answers a fake
Supabase address and records every request and every location change).

Interface this exam fixes (everything else is the builder's)
    build           `python -m factory_tools.dashboard build` reads FACTORY_HUB_URL (an https origin: scheme
                    https, a host, optional port, no path, query, fragment or credentials) and
                    FACTORY_HUB_PUBLISHABLE_KEY (starts with `sb_publishable_`). With both valid it writes into
                    index.html `<meta name="factory-hub-url" content="<origin>">` and
                    `<meta name="factory-hub-key" content="<key>">` and widens the Content-Security-Policy with
                    a `connect-src` that lists 'self' and that origin (default-src stays 'self'). With either
                    value missing or invalid it writes no tag, leaves index.html byte-identical to the build
                    without them, and still exits 0. No hub.json is written, and the page never requests one.
                    The other page files are copied unchanged.
    session         localStorage key `factory-hub-session`, a JSON object
                    {"access_token", "refresh_token", "expires_at" (epoch s), "user": {"id",
                    "app_metadata": {"provider", "providers": [...]}}}. No such key: signed out.
    sign in         with the two tags present and no session, the page offers a button or link with the text
                    "Sign in with GitHub" and one with "Sign in with Google". Clicking one sends the browser
                    to `<url>/auth/v1/authorize?provider=github` (or `google`) with a `redirect_to`.
    reads           signed in, the page reads GET `<url>/rest/v1/{projects,members,repo_state,events}`
                    (query strings are the builder's) with `apikey: <publishable key>`,
                    `Authorization: Bearer <the session's access_token>` and `Accept-Profile: factory`.
                    The user's projects are the projects whose id appears in the members rows (row-level
                    security only returns members rows of the caller's own projects). For each: the
                    repository name, the repo_state counts, the issue titles of repo_state.issues when
                    present, and the detail text of its events, as plain text on the page.
    GitHub line     a signed-in user whose app_metadata.providers has no "github" sees a line that says
                    connecting a repository needs GitHub.
The fake Supabase applies the #437 rules: a project is readable when it is public or the bearer token's user
is a member; members rows only for the caller's own projects; an unknown or missing token is anonymous. The
live check against the real project needs owner item O5 and is not part of this exam.
"""
# ruff: noqa: E501
from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from test_issue_6_dashboard import NOW as BUILD_NOW
from test_issue_147_private_repos import build_env, make_fixtures

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "dashboard" / "dom_harness_438.js"
STATIC = HERE.parents[1] / "src" / "factory_tools" / "dashboard" / "static"
INDEX = STATIC / "index.html"
APP = STATIC / "app.js"

HUB = {"url": "https://hubfake.supabase.test", "publishable_key": "sb_publishable_EXAM438KEY"}
SESSION_KEY = "factory-hub-session"
VAULT = "acme/vault"
VAULT_DETAIL = "Rotate the vault signing keys before launch"
VAULT_ISSUE = "Zebra payroll export fails"
PUBLIC_MINE = "acme/website"
PUBLIC_MINE_ISSUE = "Fix the pricing page typo"
PUBLIC_OTHER = "stranger/widgets"
TOKEN_MEMBER = "member-access-token-438"
TOKEN_STRANGER = "stranger-access-token-438"
TOKEN_GOOGLE = "google-access-token-438"
P_VAULT, P_WEB, P_OTHER = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000a2", "00000000-0000-0000-0000-0000000000a3"
PRIVATE_TEXTS = (VAULT, VAULT_DETAIL, VAULT_ISSUE)
NOW = "2026-12-11T10:00:00Z"

DB = {
    "projects": [
        {"id": P_VAULT, "repository": VAULT, "visibility": "private"},
        {"id": P_WEB, "repository": PUBLIC_MINE, "visibility": "public"},
        {"id": P_OTHER, "repository": PUBLIC_OTHER, "visibility": "public"},
    ],
    "members": [
        {"project_id": P_VAULT, "github_user_id": 4242, "role": "owner"},
        {"project_id": P_WEB, "github_user_id": 4242, "role": "owner"},
    ],
    "repo_state": [
        {"project_id": P_VAULT, "open_count": 7, "ready_count": 2, "in_progress_count": 1, "issues": None},
        {"project_id": P_WEB, "open_count": 3, "ready_count": 1, "in_progress_count": 0,
         "issues": [{"number": 12, "title": PUBLIC_MINE_ISSUE}]},
        {"project_id": P_OTHER, "open_count": 9, "ready_count": 0, "in_progress_count": 0, "issues": None},
    ],
    "events": [
        {"id": 1, "project_id": P_VAULT, "agent": "builder", "role": "implementer", "station": "build", "substep": "tests", "status": "start", "detail": VAULT_DETAIL},
        {"id": 2, "project_id": P_VAULT, "agent": "builder", "role": "implementer", "station": "build", "substep": "docs", "status": "start", "detail": VAULT_ISSUE},
    ],
}
TOKENS = {TOKEN_MEMBER: [P_VAULT, P_WEB], TOKEN_STRANGER: [], TOKEN_GOOGLE: []}


def snapshot() -> dict:
    """Today's published snapshot: one public repository and the private one as counts only (#147)."""
    pub = {"open": 4, "closed": 6, "by_status": {"ready": 2}}
    return {
        "generated_at": NOW, "claim": None, "issues": pub,
        "queue": [{"repo": "acme/website", "number": 12, "title": "Queue line for the public site", "priority": "p1", "url": "https://x.test/12"}],
        "prs": {"open": [], "merged": []}, "owner_open": [], "decisions": [], "runs": {}, "server": {},
        "throughput": {"closed_per_day": [0] * 14, "median_lead_time_hours": 1.5, "open_incidents": 0},
        "repos": {
            PUBLIC_MINE: {"visibility": "public", "issues": pub, "claim": None},
            VAULT: {"visibility": "private", "private_counts": {"open": 7, "in_progress": 1}},
        },
    }


def session(token: str, providers: list[str]) -> dict[str, str]:
    value = {
        "access_token": token, "refresh_token": "r-" + token, "expires_at": 4102444800,
        "user": {"id": "11111111-1111-1111-1111-111111111111",
                 "app_metadata": {"provider": providers[0], "providers": providers}},
    }
    return {SESSION_KEY: json.dumps(value)}


HUB_ENV = {"FACTORY_HUB_URL": HUB["url"], "FACTORY_HUB_PUBLISHABLE_KEY": HUB["publishable_key"]}
OTHER = {"url": "https://other-hub.supabase.test", "publishable_key": "sb_publishable_OTHERKEY438"}
OTHER_ENV = {"FACTORY_HUB_URL": OTHER["url"], "FACTORY_HUB_PUBLISHABLE_KEY": OTHER["publishable_key"]}


def build_site(root: Path, extra: dict[str, str] | None = None):
    """The real dashboard build with the given environment; returns (process, output folder)."""
    repos, fx = make_fixtures(root)
    out, cwd = root / "site", root / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out", str(out),
                        "--fixtures", str(fx), "--now", BUILD_NOW], cwd=cwd, env=build_env(None, extra), capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    return p, out


@functools.cache
def built(kind: str) -> Path:
    """A built site, once per run: kind is 'hub', 'other' or 'none' (no Hub variables)."""
    env = {"hub": HUB_ENV, "other": OTHER_ENV, "none": {}}[kind]
    p, out = build_site(Path(tempfile.mkdtemp(prefix="exam438-" + kind + "-")), env)
    assert p.returncode == 0, p.stdout + p.stderr
    return out


def run(tmp_path: Path, *, index: Path | None = None, hub: dict = HUB, storage: dict | None = None, clicks: list[str] | None = None) -> dict:
    """Run a page in the fake browser. `index` defaults to the index.html a build with HUB_ENV writes; the fake
    Supabase at `hub` answers whoever reaches it, whether or not the page was told its address."""
    index = index if index is not None else built("hub") / "index.html"
    node = shutil.which("node")
    assert node, "node is required for the dashboard page exams"
    scenario = {
        "now": NOW, "hub": hub, "storage": storage or {}, "db": DB, "tokens": TOKENS,
        "steps": [{"now": NOW, "live": {"live": {}}, "snapshot": snapshot(), "click_text": clicks or []}],
    }
    path = tmp_path / "scenario438.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    p = subprocess.run([node, str(HARNESS), str(index), str(APP), str(path)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])["steps"][0]
    assert not out["errors"], out["errors"]
    return out


def vtext(n) -> str:
    """The text a person can see: nothing under a `hidden` attribute."""
    if isinstance(n, str):
        return n
    if "hidden" in n["a"]:
        return ""
    return " ".join(vtext(c) for c in n["c"])


def page(out: dict) -> str:
    return re.sub(r"\s+", " ", vtext(out["body"]))


def hub_calls(out: dict) -> list[dict]:
    return [c for c in out["calls"] if c["url"].startswith(HUB["url"])]


def local_calls(out: dict) -> list[str]:
    return sorted({c["url"].split("?")[0] for c in out["calls"] if not c["url"].startswith(HUB["url"])})


# ---- 1. signed out: today's page --------------------------------------------------------------------

def test_signed_out_without_hub_config_the_page_is_todays_page(tmp_path):
    """Production today has no Hub tags: the page makes exactly the requests it makes now (snapshot, live, feeds and the
    feeds it lists) and shows no sign-in, even when a stored session exists and a Hub answers at HUB's address.
    Catches: a page that needs the Hub to render, shows sign-in controls with nothing behind them, or asks for a file
    (hub.json) today's page does not."""
    for storage in ({}, session(TOKEN_MEMBER, ["github"])):
        out = run(tmp_path, index=INDEX, storage=storage)
        assert set(local_calls(out)) == {"feeds.json", "live.json", "snapshot.json"}, local_calls(out)
        assert hub_calls(out) == []
        assert "sign in" not in page(out).lower()
        assert "private repository, 7 open / 1 in progress" in page(out)
    assert out["navigations"] == []
    assert "sign in" not in page(out).lower()
    assert "private repository, 7 open / 1 in progress" in page(out)


def test_signed_out_with_hub_config_the_public_sections_are_unchanged(tmp_path):
    """The sections the public page already has render the same with and without the Hub tags.
    Catches: sign-in code that rewrites or clears the public sections."""
    ids = ["counts", "queue", "open-prs", "merged", "owner", "decisions", "health", "claim", "repo-tabs"]

    def sections(out: dict) -> dict:
        found: dict[str, str] = {}

        def walk(n):
            if isinstance(n, dict):
                if n["a"].get("id") in ids:
                    found[n["a"]["id"]] = vtext(n)
                for c in n["c"]:
                    walk(c)
        walk(out["body"])
        return found

    today = sections(run(tmp_path, index=INDEX))
    with_hub = sections(run(tmp_path))
    assert set(today) == set(ids)
    assert with_hub == today
    assert "Queue line for the public site" in today["queue"]


def test_signed_out_calls_no_supabase_address_except_the_public_read(tmp_path):
    """Signed out, the only requests to the Supabase address are plain GET reads under /rest/v1/ that carry the
    publishable key and nothing of a user (no sign-in, token or user call, no write, no bearer other than the key).
    Catches: a page that probes /auth/v1/user or refreshes a token while signed out, or that posts anything."""
    out = run(tmp_path)
    for c in hub_calls(out):
        path = c["url"][len(HUB["url"]):]
        assert c["method"] == "GET" and path.startswith("/rest/v1/"), (c["method"], path)
        assert c["headers"].get("apikey") == HUB["publishable_key"]
        assert c["headers"].get("authorization", "Bearer " + HUB["publishable_key"]) == "Bearer " + HUB["publishable_key"]


def test_signed_out_offers_sign_in_with_github_and_with_google(tmp_path):
    """With a Hub configured and no session, both sign-in choices are on the page.
    Catches: only one provider wired, or the controls hidden."""
    text = page(run(tmp_path)).lower()
    assert "sign in with github" in text
    assert "sign in with google" in text


def test_sign_in_buttons_send_the_browser_to_the_hub_auth_address_with_the_provider(tmp_path):
    """Each button leaves for <url>/auth/v1/authorize with its own provider and a redirect_to.
    Catches: Google wired to the GitHub provider (or the reverse), a missing redirect_to."""
    for label, provider in (("Sign in with GitHub", "github"), ("Sign in with Google", "google")):
        out = run(tmp_path, clicks=[label])
        assert len(out["navigations"]) == 1, out["navigations"]
        target = out["navigations"][0]
        assert target.startswith(HUB["url"] + "/auth/v1/authorize?"), target
        query = dict(q.split("=", 1) for q in target.split("?", 1)[1].split("&"))
        assert query.get("provider") == provider, target
        assert query.get("redirect_to"), target


# ---- 2. signed in: the user's projects ---------------------------------------------------------------

def test_signed_in_member_sees_own_projects_private_ones_in_full(tmp_path):
    """A GitHub member lists the projects of their membership rows: the private one with its repository name,
    counts and event text, the public one with its issue titles; a public project they are not a member of
    is not in their list. The sign-in controls are gone.
    Catches: listing every readable project instead of the member rows, dropping repo_state or events,
    sending the publishable key instead of the user's token (the fake then returns public rows only)."""
    out = run(tmp_path, storage=session(TOKEN_MEMBER, ["github"]))
    text = page(out)
    for needle in (VAULT, VAULT_DETAIL, VAULT_ISSUE, PUBLIC_MINE, PUBLIC_MINE_ISSUE):
        assert needle in text, needle
    assert PUBLIC_OTHER not in text
    assert re.search(r"\b7\b[^.]{0,40}open", text, re.I), "the private project's open count (7) is not shown as a count"
    assert "sign in with github" not in text.lower()
    tables = {c["url"][len(HUB["url"]):].split("?")[0] for c in hub_calls(out)}
    assert {"/rest/v1/projects", "/rest/v1/members", "/rest/v1/repo_state", "/rest/v1/events"} <= tables


def test_signed_in_reads_use_the_publishable_key_and_the_users_session(tmp_path):
    """Every Hub request carries the publishable key and the user's access token as bearer, asks for schema
    factory, is a GET, and the access token goes to no other address.
    Catches: another key or secret in a header, a token sent to the public snapshot or live files, a read of the
    default schema (the fake answers 406)."""
    out = run(tmp_path, storage=session(TOKEN_MEMBER, ["github"]))
    calls = hub_calls(out)
    assert calls, "a signed-in page reads the Hub"
    for c in calls:
        h = c["headers"]
        assert h.get("apikey") == HUB["publishable_key"]
        assert h.get("authorization") in ("Bearer " + TOKEN_MEMBER, "Bearer " + HUB["publishable_key"])
        assert h.get("accept-profile") == "factory"
        assert c["method"] == "GET" or c["url"].split("?")[0].endswith("/auth/v1/token"), (c["method"], c["url"])
    assert any(c["headers"].get("authorization") == "Bearer " + TOKEN_MEMBER for c in calls)
    for c in out["calls"]:
        if not c["url"].startswith(HUB["url"]):
            assert TOKEN_MEMBER not in c["url"] + json.dumps(c["headers"]), c["url"]


# ---- 3. private titles only for members ----------------------------------------------------------------

def test_private_project_text_is_not_on_the_page_for_signed_out_or_non_members(tmp_path):
    """Signed out, and signed in as a user who is not a member, the private project shows counts only (#147):
    the tab note says 7 open / 1 in progress, and neither its event text, its issue title nor any Hub line
    about it appears.
    Catches: rendering the Hub's private rows without the member check, or from the wrong token."""
    for storage in ({}, session(TOKEN_STRANGER, ["github"])):
        out = run(tmp_path, storage=storage)
        text = page(out)
        assert "private repository, 7 open / 1 in progress" in text
        for secret in (VAULT_DETAIL, VAULT_ISSUE):
            assert secret not in text, secret


def test_private_titles_stay_out_of_the_page_source_and_the_snapshot_fetch(tmp_path):
    """The shipped page files hold no project text of the Hub: nothing of a private project is in index.html or
    app.js, so it can only arrive through the member's own session.
    Catches: fixture data or a sample private project baked into the page."""
    source = INDEX.read_text(encoding="utf-8") + APP.read_text(encoding="utf-8")
    for secret in PRIVATE_TEXTS:
        assert secret not in source


# ---- 4. connecting a repository needs GitHub ---------------------------------------------------------------

def test_google_only_user_sees_the_line_that_connecting_a_repository_needs_github(tmp_path):
    """A user whose only provider is Google sees the line; a GitHub user does not.
    Catches: the line shown to everyone, never shown, or decided from the email or user_metadata."""
    google = page(run(tmp_path, storage=session(TOKEN_GOOGLE, ["google"])))
    github = page(run(tmp_path, storage=session(TOKEN_MEMBER, ["github"])))
    line = re.compile(r"connecting a repository needs github", re.I)
    assert line.search(google), google[:300]
    assert not line.search(github)
    assert not line.search(page(run(tmp_path)))


# ---- 5. no other key or secret on the page ---------------------------------------------------------------------

def _jwt_roles(text: str) -> set[str]:
    import base64
    roles = set()
    for m in re.finditer(r"eyJ[A-Za-z0-9_-]{5,}\.([A-Za-z0-9_-]{5,})\.[A-Za-z0-9_-]{5,}", text):
        seg = m.group(1)
        try:
            roles.add(str(json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))).get("role")))
        except ValueError:
            roles.add("unreadable")
    return roles


def test_no_secret_key_is_in_the_shipped_page_files(tmp_path):
    """No file the dashboard ships holds a service role key, a secret key, a database address or a JWT whose
    role is not anon; the publishable key is the only key the page may name.
    Catches: a service key (new or legacy JWT form), SUPABASE_DB_URL or a postgres address pasted into the page."""
    assert STATIC.is_dir()
    for f in sorted(p for root in (STATIC, built("hub")) for p in root.rglob("*") if p.is_file()):
        text = f.read_text(encoding="utf-8", errors="replace")
        assert not re.search(r"sb_secret_|service_role|SERVICE_ROLE|SUPABASE_DB_URL|postgres(ql)?://", text), f.name
        assert _jwt_roles(text) <= {"anon"}, f.name


def test_the_page_never_requests_hub_json(tmp_path):
    """Configured or not, signed in or out, no request names hub.json and no hub.json is built.
    Catches: a page that looks for its address in a runtime file (D157's design), which #129's and #140's fetch lists forbid."""
    for kwargs in ({"index": INDEX}, {}, {"storage": session(TOKEN_MEMBER, ["github"])}):
        out = run(tmp_path, **kwargs)
        assert not [c["url"] for c in out["calls"] if "hub.json" in c["url"]]
    assert not list(built("hub").rglob("hub.json"))


def test_the_page_reads_its_hub_address_and_key_from_its_meta_tags_not_from_its_source(tmp_path):
    """The page code names the two tags and carries no address or key of its own: whatever the tags say is what every
    request uses (the exam's address and key appear in no shipped source file, and a build with other values makes
    the same page code talk to the other address).
    Catches: a key or address baked into app.js or index.html, a page that reads only one tag."""
    app = APP.read_text(encoding="utf-8")
    assert "factory-hub-url" in app and "factory-hub-key" in app
    assert "hub.json" not in app
    for f in STATIC.rglob("*"):
        if f.is_file():
            text = f.read_text(encoding="utf-8", errors="replace")
            for value in (HUB["publishable_key"], HUB["url"], OTHER["publishable_key"], OTHER["url"]):
                assert value not in text, (f.name, value)
    out = run(tmp_path, index=built("other") / "index.html", hub=OTHER, storage=session(TOKEN_MEMBER, ["github"]))
    assert [c for c in out["calls"] if c["url"].startswith(OTHER["url"])], "the page used another address than its tags'"
    assert not [c for c in out["calls"] if c["url"].startswith(HUB["url"])]
    assert all(c["headers"].get("apikey") == OTHER["publishable_key"] for c in out["calls"] if c["url"].startswith(OTHER["url"]))
    # one tag alone is not a configuration: the page stays today's page
    html = (built("hub") / "index.html").read_text(encoding="utf-8")
    for name in ("factory-hub-url", "factory-hub-key"):
        half = tmp_path / ("half-" + name) / "index.html"
        half.parent.mkdir()
        half.write_text(re.sub(r"<meta\s+name=[\"']" + name + r"[\"'][^>]*>", "", html), encoding="utf-8")
        o = run(tmp_path, index=half)
        assert hub_calls(o) == [] and "sign in" not in page(o).lower(), name


# ---- 6. the build writes the two tags (the same step that widens the CSP) --------------------------------------------

def metas(html: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        name = re.search(r"\bname\s*=\s*[\"']([^\"']*)[\"']", tag)
        content = re.search(r"\bcontent\s*=\s*[\"']([^\"']*)[\"']", tag)
        if name and name.group(1).startswith("factory-hub"):
            found.setdefault(name.group(1), []).append(content.group(1) if content else "")
    return found


def csp(html: str) -> str:
    m = re.search(r"<meta\b[^>]*http-equiv\s*=\s*[\"']Content-Security-Policy[\"'][^>]*\bcontent\s*=\s*\"([^\"]*)\"", html, re.I)
    assert m, "no Content-Security-Policy tag"
    return m.group(1)


def directive(policy: str, name: str) -> list[str]:
    for part in policy.split(";"):
        words = part.split()
        if words and words[0].lower() == name:
            return words[1:]
    return []


def test_build_with_valid_values_writes_both_tags_and_widens_the_csp_to_that_origin():
    """Valid FACTORY_HUB_URL and FACTORY_HUB_PUBLISHABLE_KEY: index.html holds exactly one tag of each name with those
    values, connect-src lists 'self' and the origin (and no wildcard), default-src stays 'self', and no other page file changes.
    Catches: tags with the wrong names or values, a CSP that blocks the Hub (the page could not reach it) or opens everything."""
    out = built("hub")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert metas(html) == {"factory-hub-url": [HUB["url"]], "factory-hub-key": [HUB["publishable_key"]]}
    policy = csp(html)
    assert directive(policy, "default-src") == ["'self'"], policy
    connect = directive(policy, "connect-src")
    assert HUB["url"] in connect and "'self'" in connect, policy
    assert not {"*", "https:", "http:", "data:"} & set(connect), policy
    for name in ("app.js", "styles.css", "theme.js"):
        assert (out / name).read_bytes() == (STATIC / name).read_bytes(), name


def test_build_without_hub_values_leaves_index_html_byte_identical_to_today():
    """No Hub variables: the built index.html is the shipped one, byte for byte (no tag, no widened policy).
    Catches: a page that changes when nothing is configured."""
    out = built("none")
    assert (out / "index.html").read_bytes() == INDEX.read_bytes()
    assert not metas(INDEX.read_text(encoding="utf-8"))
    assert directive(csp(INDEX.read_text(encoding="utf-8")), "connect-src") == []


BAD_URLS = ["http://hub.example.test", "https://hub.example.test/rest/v1", "https://user:pw@hub.example.test", "hub.example.test",
            "https://hub.example.test?x=1", "javascript:alert(1)", 'https://hub.example.test"><script>', "", "   "]
BAD_KEYS = ["sb_secret_EXAM438", "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoiYW5vbiJ9.c2ln", "publishable_key", "", "   ", "sb_publishable_ with space",
            'sb_publishable_x"><script>']


@pytest.mark.parametrize("url", BAD_URLS)
def test_build_with_an_invalid_hub_url_writes_no_tag_and_changes_nothing(tmp_path, url):
    """Anything but an https origin: no tags, no CSP change, index.html byte-identical to a build without the variables
    (even with a good key), and the build still succeeds.
    Catches: an injected attribute, a plain-http or path-carrying address trusted, tags written for half a configuration."""
    p, out = build_site(tmp_path, {"FACTORY_HUB_URL": url, "FACTORY_HUB_PUBLISHABLE_KEY": HUB["publishable_key"]})
    assert p.returncode == 0, p.stdout + p.stderr
    assert (out / "index.html").read_bytes() == INDEX.read_bytes()


@pytest.mark.parametrize("key", BAD_KEYS)
def test_build_with_a_key_that_is_not_publishable_writes_no_tag_and_changes_nothing(tmp_path, key):
    """A secret key, a JWT, a blank or malformed value: no tags, index.html byte-identical, and the value is not in any built file.
    Catches: a secret key or legacy JWT copied into a public page."""
    p, out = build_site(tmp_path, {"FACTORY_HUB_URL": HUB["url"], "FACTORY_HUB_PUBLISHABLE_KEY": key})
    assert p.returncode == 0, p.stdout + p.stderr
    assert (out / "index.html").read_bytes() == INDEX.read_bytes()
    if key.strip():
        assert key not in "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in out.rglob("*") if f.is_file())


@pytest.mark.parametrize("missing", ["FACTORY_HUB_URL", "FACTORY_HUB_PUBLISHABLE_KEY"])
def test_build_with_only_one_valid_value_writes_no_tag_and_changes_nothing(tmp_path, missing):
    """Half a configuration is no configuration.
    Catches: a lone address tag (a page with sign-in buttons and no key) or a lone key tag."""
    p, out = build_site(tmp_path, {k: v for k, v in HUB_ENV.items() if k != missing})
    assert p.returncode == 0, p.stdout + p.stderr
    assert (out / "index.html").read_bytes() == INDEX.read_bytes()
