"""Issue #434 (D136): private repositories are read through a read-only GitHub App, and the page has an
"Authorize repository" button.

The issue leaves the wiring open, so this module fixes it. The implementer follows these interfaces; the
exam checks behaviour only (the built page, what the build prints and publishes, the `gh` calls it makes,
and the documentation).

INTERFACES FIXED BY THE EXAM

 1. App slug. The build step's environment variable `FACTORY_APP_SLUG` (an Actions variable, not a secret)
    is read by `python -m factory_tools.dashboard build` and written into the BUILT `index.html` (not
    read by the page at run time, not taken from snapshot.json). With a slug that is non-blank after
    stripping and made only of ASCII letters, digits and hyphens, the header's `.actions` row gets one link:
    an `<a>` whose visible text is exactly `Authorize repository`, whose `href` is exactly
    `https://github.com/apps/<slug>/installations/new`, `target="_blank"` and `rel` containing `noopener`,
    placed directly next to the `Connect repository` button (adjacent sibling elements in one parent). Next
    to it the page says, in text, that the App is read-only, that it is needed only for private repositories
    (the words `only for private repositories`), and that it can be removed in the user's `GitHub settings`.
    No slug (unset, empty, blank) or a slug with any other character (quotes, angle brackets, slash, dot,
    space) means no button, no `apps/` address anywhere in the built files, no markup injected, and the
    build still exits 0. The page references no network address other than the two it has today (the issue
    form of the factory repository and the SVG namespace) plus that install address, and its
    Content-Security-Policy stays `default-src 'self'`.
 2. Installation tokens. The build step receives the installation tokens that an earlier step minted in the
    environment variable `FACTORY_APP_TOKENS`: one JSON object mapping an owner login to that owner's
    installation token, for example `{"acme": "<token>"}`. Owner keys are matched case-insensitively. The
    private key is never given to the build (the minting step alone has it). For a private repository
    `owner/name` of the repositories list:
      * if `FACTORY_APP_TOKENS` holds a non-empty string token for `owner`, every `gh` call that names the
        repository is made with `GH_TOKEN` set to THAT token (never to another owner's token, never to the
        legacy token `FACTORY_PRIVATE_READ_TOKEN` when both are present, never in an argument), and the
        tab shows `private repository, N open / N in progress` as today;
      * otherwise (owner missing, token empty, map malformed) and without a working legacy token, the tab
        shows `n/a`, NO `gh` call names the repository (the job's own token is never tried on it), and the
        build prints a warning: a stderr line containing `warning`, the repository name `owner/name`, and the
        word `installation`. A malformed map is also a warning, never a crash. No output, log line or
        published file ever holds a token, the key, or any part of the map text;
      * the environment of every `gh` child process holds none of `FACTORY_APP_TOKENS`,
        `FACTORY_PRIVATE_READ_TOKEN` or `FACTORY_APP_PRIVATE_KEY` (one call sees one token, as `GH_TOKEN`);
      * calls that name a public repository keep the caller's own `GH_TOKEN`.
    With neither `FACTORY_APP_TOKENS` (unset, empty or blank) nor `FACTORY_APP_SLUG`, everything behaves as
    before #434: the `FACTORY_PRIVATE_READ_TOKEN` path (D59) and its `n/a` without it.
    What is published for a private repository does not change: its name and two counts.
 3. Documentation of the workflow. The section `### Private repositories on the dashboard` of
    `docs/tools.md` names the Actions variables `FACTORY_APP_ID` and `FACTORY_APP_SLUG`, the secret
    `FACTORY_APP_PRIVATE_KEY` and the build variable `FACTORY_APP_TOKENS`, and holds a fenced `yaml` block
    with the job's steps: a minting step (`id`, `uses: owner/repo@<40 hex>`) whose `with:` references
    `${{ secrets.FACTORY_APP_PRIVATE_KEY }}`, then the build step (`run:` holding
    `factory_tools.dashboard build`) whose `env:` sets `FACTORY_APP_SLUG` and sets `FACTORY_APP_TOKENS` from
    an earlier step's output (`${{ steps.<id>... }}`). The key name occurs nowhere else in the block (no
    workflow-level, job-level or build-step `env`), and every `uses:` in a block that names the App
    variables is pinned by a full 40-character SHA. The same rules hold for any workflow file under
    `.github/workflows/` that names the key (none today).
 4. Guide for a new repository. The `### factory-tools repos connect` section of `docs/tools.md` (the
    section that tells a new repository how it is connected) holds one paragraph with the words
    `Authorize repository`, `private`, `read-only`, `install` and `settings`: when (a private repository)
    and how (the button, install on the owner's account, chosen repositories; removable in settings).

All values are synthetic: fake repositories, titles that start with PRIV or PUB, sentinel tokens and a
sentinel key that are not token-shaped. The exam never uses a real secret.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml
from helpers import ROOT, env
from test_issue_6_dashboard import NOW
from test_issue_147_private_repos import SITECUSTOMIZE, build_env, make_fixtures, page_of, tab_text
from test_issue_164_private_followups import FAKE_GH, private_repo, public_repo, repos_yaml

STATIC = ROOT / "src" / "factory_tools" / "dashboard" / "static"
TOOLS_MD = ROOT / "docs" / "tools.md"

PUB = "Shashkist/Learning_factory"
ACME = "acme/vault"       # private, installed
ZETA = "zeta/box"         # private, installed (another owner)
GHOST = "gone/ghost"      # private, no installation
SLUG = "factory-reader-434"
INSTALL_URL = f"https://github.com/apps/{SLUG}/installations/new"

TOKEN_VAR = "FACTORY_PRIVATE_READ_TOKEN"
MAP_VAR = "FACTORY_APP_TOKENS"
KEY_VAR = "FACTORY_APP_PRIVATE_KEY"
READ_TOKEN = "SENTINEL-READ-TOKEN-434a"
JOB_TOKEN = "SENTINEL-JOB-TOKEN-434b"
TOKEN_ACME = "SENTINEL-INSTALL-ACME-434c"
TOKEN_ZETA = "SENTINEL-INSTALL-ZETA-434d"
FAKE_KEY = "SENTINEL-APP-KEY-434e"
SECRETS = [READ_TOKEN, JOB_TOKEN, TOKEN_ACME, TOKEN_ZETA, FAKE_KEY]

TOKENS = {"acme": TOKEN_ACME, "zeta": TOKEN_ZETA}


# ---- the page: criterion 1 ----------------------------------------------------------------------------

class El:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: El | None) -> None:
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.kids: list[El | str] = []

    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(k if isinstance(k, str) else k.text() for k in self.kids)).strip()

    def walk(self):
        yield self
        for k in self.kids:
            if isinstance(k, El):
                yield from k.walk()

    def siblings(self) -> list[El]:
        return [k for k in self.parent.kids if isinstance(k, El)] if self.parent else []


class Dom(HTMLParser):
    VOID = {"meta", "link", "input", "br", "img", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = El("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        el = El(tag, dict(attrs), self.cur)
        self.cur.kids.append(el)
        if tag not in self.VOID:
            self.cur = el

    def handle_endtag(self, tag):
        e = self.cur
        while e.parent and e.tag != tag:
            e = e.parent
        if e.parent and e.tag == tag:
            self.cur = e.parent

    def handle_data(self, data):
        self.cur.kids.append(data)


def parse(html: str) -> El:
    d = Dom()
    d.feed(html)
    return d.root


def build_site(root: Path, extra: dict[str, str] | None = None):
    repos, fx = make_fixtures(root)
    out, cwd = root / "site", root / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out", str(out),
                        "--fixtures", str(fx), "--now", NOW], cwd=cwd, env=build_env(None, extra), capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    return p, out


def site_text(out: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in sorted(out.rglob("*")) if f.is_file())


def authorize_links(out: Path) -> list[El]:
    dom = parse((out / "index.html").read_text(encoding="utf-8"))
    return [e for e in dom.walk() if e.tag == "a" and e.text() == "Authorize repository"]


def addresses(out: Path) -> set[str]:
    found = set()
    for name in ("index.html", "app.js", "styles.css", "theme.js"):
        found |= set(re.findall(r"""https?://[^\s"'<>)`?]+""", (out / name).read_text(encoding="utf-8")))
    return found


BASELINE_ADDRESSES = {"http://www.w3.org/2000/svg", "https://github.com/Shashkist/factory/issues/new"}


@pytest.fixture(scope="module")
def with_slug(tmp_path_factory):
    p, out = build_site(tmp_path_factory.mktemp("slug"), {"FACTORY_APP_SLUG": SLUG})
    assert p.returncode == 0, p.stdout + p.stderr
    return p, out


@pytest.fixture(scope="module")
def without_slug(tmp_path_factory):
    p, out = build_site(tmp_path_factory.mktemp("noslug"))
    assert p.returncode == 0, p.stdout + p.stderr
    return p, out


def test_c1_with_a_slug_the_authorize_button_links_exactly_to_the_install_page_in_a_new_tab(with_slug):
    _, out = with_slug
    links = authorize_links(out)
    assert len(links) == 1, f"expected one 'Authorize repository' link in the built index.html, got {len(links)}"
    a = links[0].attrs
    assert a.get("href") == INSTALL_URL, a
    assert a.get("target") == "_blank", a
    assert "noopener" in (a.get("rel") or ""), a


def test_c1_the_authorize_button_sits_next_to_connect_repository_in_the_top_bar(with_slug):
    _, out = with_slug
    dom = parse((out / "index.html").read_text(encoding="utf-8"))
    link = [e for e in dom.walk() if e.tag == "a" and e.text() == "Authorize repository"][0]
    connect = [e for e in dom.walk() if e.tag == "button" and e.text() == "Connect repository"]
    assert len(connect) == 1
    assert link.parent is connect[0].parent, "the two buttons are not in one container"
    sib = link.siblings()
    assert abs(sib.index(link) - sib.index(connect[0])) == 1, "the buttons are not adjacent"
    header = link.parent
    while header and header.tag != "header":
        header = header.parent
    assert header is not None, "the button is not in the top bar (header)"


def test_c1_a_line_next_to_the_button_says_read_only_private_only_and_removable_in_github_settings(with_slug):
    _, out = with_slug
    link = authorize_links(out)[0]
    scope = link.parent.parent if link.parent and link.parent.parent else link.parent
    shown = scope.text().lower()
    for phrase in ("read-only", "only for private repositories", "github settings"):
        assert phrase in shown, f"{phrase!r} is missing next to the button: {shown!r}"


def test_c1_the_page_calls_no_network_address_but_the_install_page_more_than_before(with_slug):
    _, out = with_slug
    assert addresses(out) == BASELINE_ADDRESSES | {f"https://github.com/apps/{SLUG}/installations/new"}
    dom = parse((out / "index.html").read_text(encoding="utf-8"))
    for e in dom.walk():
        for k in ("src", "href", "action"):
            v = e.attrs.get(k)
            if v is not None:
                assert not re.match(r"(?i)(https?:)?//", v) or v == INSTALL_URL, f"<{e.tag} {k}={v!r}>"
    assert "default-src 'self'" in (out / "index.html").read_text(encoding="utf-8")


def test_c1_without_a_slug_there_is_no_authorize_button_and_no_other_address(without_slug):
    _, out = without_slug
    assert authorize_links(out) == []
    blob = site_text(out)
    assert "Authorize repository" not in blob and "apps/" not in blob and "installations" not in blob
    assert addresses(out) == BASELINE_ADDRESSES
    assert "Connect repository" in blob, "the Connect repository button must stay"


@pytest.mark.parametrize("value", ["", "   "])
def test_c1_an_empty_or_blank_slug_means_no_button(tmp_path, value):
    p, out = build_site(tmp_path, {"FACTORY_APP_SLUG": value})
    assert p.returncode == 0, p.stdout + p.stderr
    assert authorize_links(out) == []
    assert "installations" not in site_text(out)


@pytest.mark.parametrize("value", ['x"><script>alert(1)</script>', "a b", "../x", "app.name", "x/y", "<b>"])
def test_c1_a_slug_with_unsafe_characters_gives_no_button_and_injects_nothing(tmp_path, value):
    p, out = build_site(tmp_path, {"FACTORY_APP_SLUG": value})
    assert p.returncode == 0, p.stdout + p.stderr
    blob = site_text(out)
    assert authorize_links(out) == []
    assert "installations" not in blob and "alert(1)" not in blob and "apps/" not in blob


def test_c1_a_slug_with_surrounding_blanks_is_trimmed(tmp_path):
    p, out = build_site(tmp_path, {"FACTORY_APP_SLUG": f"  {SLUG}\n"})
    assert p.returncode == 0, p.stdout + p.stderr
    links = authorize_links(out)
    assert len(links) == 1 and links[0].attrs.get("href") == INSTALL_URL


# ---- the snapshot against a fake API: criterion 2 -----------------------------------------------------

def repo_set() -> dict:
    return {PUB: public_repo(), ACME: private_repo(), ZETA: private_repo(extra_open=2), GHOST: private_repo()}


ENTRIES = [(PUB, "public"), (ACME, "private"), (ZETA, "private"), (GHOST, "private")]
PATCHED_FAKE = FAKE_GH.replace(
    '"gh_token": os.environ.get("GH_TOKEN")}',
    '"gh_token": os.environ.get("GH_TOKEN"), "factory_env": sorted(k for k in os.environ if k.startswith("FACTORY_"))}',
)
assert PATCHED_FAKE != FAKE_GH


def build_with_gh(root: Path, extra: dict[str, str] | None = None, entries=ENTRIES, repos=None):
    (root / "list.yaml").write_text(repos_yaml(entries), encoding="utf-8")
    fake = root / "fake_gh.py"
    fake.write_text(PATCHED_FAKE, encoding="utf-8")
    data = root / "data.json"
    data.write_text(json.dumps({"repos": {k.lower(): v for k, v in (repos or repo_set()).items()}}), encoding="utf-8")
    site = root / "site_py"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
    log = root / "gh_calls.jsonl"
    e = env({"GH_TOKEN": JOB_TOKEN, "FAKE_GH_LOG": str(log), "FAKE_GH_DATA": str(data), "HOME": str(root),
             "USERPROFILE": str(root)})
    for k in [k for k in e if k.startswith("FACTORY_")]:
        del e[k]
    e.update(extra or {})
    e["PYTHONPATH"] = str(site) + os.pathsep + e["PYTHONPATH"]
    out, cwd = root / "site", root / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(root / "list.yaml"),
                        "--out", str(out), "--now", NOW], cwd=cwd, env=e, capture_output=True, text=True,
                       encoding="utf-8", timeout=180)
    calls = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    return p, out, calls


def names(call: dict, repo: str) -> bool:
    return any(repo.lower() in a.lower() for a in call["args"])


def tab(tmp_path: Path, out: Path, short: str) -> str:
    return tab_text(page_of(tmp_path, out), short)


def warnings_naming(p, repo: str) -> list[str]:
    return [ln for ln in p.stderr.splitlines() if repo.lower() in ln.lower() and "warning" in ln.lower()]


def assert_no_secret_anywhere(p, out: Path):
    blob = p.stdout + "\n" + p.stderr + "\n" + site_text(out)
    leaked = [s for s in SECRETS if s in blob]
    assert not leaked, f"secret text reached the output, log or published files: {leaked}"


@pytest.fixture(scope="module")
def app_world(tmp_path_factory):
    root = tmp_path_factory.mktemp("app")
    p, out, calls = build_with_gh(root, {MAP_VAR: json.dumps(TOKENS), KEY_VAR: FAKE_KEY, "FACTORY_APP_SLUG": SLUG})
    return root, p, out, calls


def test_c2_a_private_repository_read_with_its_owners_installation_token_gives_the_two_counts(app_world, tmp_path):
    _, p, out, _ = app_world
    assert p.returncode == 0, p.stdout + p.stderr
    assert "private repository, 3 open / 1 in progress" in tab(tmp_path, out, "vault")


def test_c2_each_owner_gets_its_own_token_on_every_call_that_names_its_repository(app_world, tmp_path):
    _, p, out, calls = app_world
    assert p.returncode == 0, p.stdout + p.stderr
    assert "private repository, 5 open / 2 in progress" in tab(tmp_path, out, "box")
    for repo, token in ((ACME, TOKEN_ACME), (ZETA, TOKEN_ZETA)):
        mine = [c for c in calls if names(c, repo)]
        assert any(c["args"][:2] == ["issue", "list"] for c in mine), f"{repo} was never read"
        assert all(c["gh_token"] == token for c in mine), [(c["args"], c["gh_token"]) for c in mine]


def test_c2_calls_for_a_public_repository_keep_the_jobs_own_token(app_world):
    _, _, _, calls = app_world
    mine = [c for c in calls if names(c, PUB)]
    assert mine, "the public repository was never read"
    assert all(c["gh_token"] == JOB_TOKEN for c in mine), [(c["args"], c["gh_token"]) for c in mine]


def test_c2_a_private_repository_with_no_installation_shows_n_a_and_no_call_names_it(app_world, tmp_path):
    _, p, out, calls = app_world
    t = tab(tmp_path, out, "ghost")
    assert "private repository" in t and "n/a" in t, t
    assert "3 open" not in t and "1 in progress" not in t, t
    assert [c["args"] for c in calls if names(c, GHOST)] == []


def test_c2_the_missing_installation_gets_a_warning_that_names_the_repository_and_nothing_secret(app_world):
    _, p, out, _ = app_world
    lines = warnings_naming(p, GHOST)
    assert lines, f"no warning line names {GHOST}; stderr was: {p.stderr!r}"
    assert any("installation" in ln.lower() for ln in lines), lines
    for ln in lines:
        assert not any(s in ln for s in SECRETS) and "SENTINEL" not in ln, ln
    assert warnings_naming(p, ACME) == [] and warnings_naming(p, ZETA) == [], "a repository that is read got a warning"


def test_c2_no_token_and_no_key_appear_in_output_logs_or_published_files(app_world):
    _, p, out, _ = app_world
    assert_no_secret_anywhere(p, out)


def test_c2_no_token_is_ever_an_argument_and_no_gh_call_sees_the_map_the_legacy_token_or_the_key(app_world):
    _, _, _, calls = app_world
    assert calls
    for c in calls:
        assert not any(s in a for s in SECRETS for a in c["args"]), c["args"]
        assert not ({MAP_VAR, TOKEN_VAR, KEY_VAR} & set(c["factory_env"])), (c["args"], c["factory_env"])


def test_c2_published_files_of_the_private_repositories_hold_only_their_names_and_counts(app_world):
    _, _, out, _ = app_world
    blob = site_text(out)
    leaked = [w for w in ("PRIVTITLE", "PRIVLANE", "PRIVCLOSED", "PRIVPR", "PRIVDECISION", "PRIVOWNER") if w in blob]
    assert not leaked, f"text of a private repository was published: {leaked}"
    assert "PUBTITLE-ready-164" in blob


def test_c2_owner_names_are_matched_case_insensitively(tmp_path):
    p, out, calls = build_with_gh(tmp_path, {MAP_VAR: json.dumps({"ACME": TOKEN_ACME})},
                                  entries=[(PUB, "public"), (ACME, "private")], repos={PUB: public_repo(), ACME: private_repo()})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "private repository, 3 open / 1 in progress" in tab(tmp_path, out, "vault")
    assert all(c["gh_token"] == TOKEN_ACME for c in calls if names(c, ACME))


def test_c2_an_empty_token_for_an_owner_is_no_installation(tmp_path):
    p, out, calls = build_with_gh(tmp_path, {MAP_VAR: json.dumps({"acme": ""})},
                                  entries=[(PUB, "public"), (ACME, "private")], repos={PUB: public_repo(), ACME: private_repo()})
    assert p.returncode == 0, p.stdout + p.stderr
    t = tab(tmp_path, out, "vault")
    assert "n/a" in t and "3 open" not in t, t
    assert [c["args"] for c in calls if names(c, ACME)] == []
    assert any("installation" in ln.lower() for ln in warnings_naming(p, ACME)), p.stderr


@pytest.mark.parametrize("bad", ['{"acme": "SENTINEL-INSTALL-ACME-434c', "[1, 2]", '"just a string"', '{"acme": 5}'])
def test_c2_a_malformed_token_map_is_a_warning_never_a_crash_and_never_echoed(tmp_path, bad):
    p, out, calls = build_with_gh(tmp_path, {MAP_VAR: bad}, entries=[(PUB, "public"), (ACME, "private")],
                                  repos={PUB: public_repo(), ACME: private_repo()})
    assert p.returncode == 0, p.stdout + p.stderr
    t = tab(tmp_path, out, "vault")
    assert "n/a" in t and "3 open" not in t, t
    assert [c["args"] for c in calls if names(c, ACME)] == []
    assert warnings_naming(p, ACME), f"no warning names {ACME}: {p.stderr!r}"
    assert_no_secret_anywhere(p, out)
    assert bad not in p.stdout + p.stderr + site_text(out)


def test_c2_when_both_exist_the_owners_installation_token_wins_over_the_legacy_token(tmp_path):
    p, out, calls = build_with_gh(tmp_path, {MAP_VAR: json.dumps(TOKENS), TOKEN_VAR: READ_TOKEN},
                                  entries=[(PUB, "public"), (ACME, "private")], repos={PUB: public_repo(), ACME: private_repo()})
    assert p.returncode == 0, p.stdout + p.stderr
    mine = [c for c in calls if names(c, ACME)]
    assert mine and all(c["gh_token"] == TOKEN_ACME for c in mine), [(c["args"], c["gh_token"]) for c in mine]
    assert_no_secret_anywhere(p, out)


# controls: with no App variables the existing token path behaves as today (they pass before #434)

@pytest.mark.parametrize("map_value", [None, "", "   "])
def test_c2_control_with_no_app_variables_the_legacy_token_path_reads_the_private_repository(tmp_path, map_value):
    extra = {TOKEN_VAR: READ_TOKEN}
    if map_value is not None:
        extra[MAP_VAR] = map_value
    p, out, calls = build_with_gh(tmp_path, extra, entries=[(PUB, "public"), (ACME, "private")],
                                  repos={PUB: public_repo(), ACME: private_repo()})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "private repository, 3 open / 1 in progress" in tab(tmp_path, out, "vault")
    mine = [c for c in calls if names(c, ACME)]
    assert mine and all(c["gh_token"] == READ_TOKEN for c in mine), [(c["args"], c["gh_token"]) for c in mine]
    assert all(c["gh_token"] == JOB_TOKEN for c in calls if names(c, PUB))
    assert READ_TOKEN not in p.stdout + p.stderr + site_text(out)


def test_c2_control_with_no_app_variables_and_no_legacy_token_the_tab_is_n_a_and_the_build_succeeds(tmp_path):
    p, out, calls = build_with_gh(tmp_path, None, entries=[(PUB, "public"), (ACME, "private")],
                                  repos={PUB: public_repo(), ACME: private_repo()})
    assert p.returncode == 0, p.stdout + p.stderr
    t = tab(tmp_path, out, "vault")
    assert "private repository" in t and "n/a" in t and "3 open" not in t, t
    assert [c["args"] for c in calls if names(c, ACME)] == []


# ---- the workflow and the key: criterion 3 ------------------------------------------------------------

def section(text: str, heading: str) -> str:
    m = re.search(rf"(?m)^(#+) {re.escape(heading)}\s*$", text)
    assert m, f"docs/tools.md has no heading {heading!r}"
    rest = text[m.end():]
    nxt = re.search(rf"(?m)^#{{1,{len(m.group(1))}}} ", rest)
    return rest[: nxt.start()] if nxt else rest


def yaml_blocks(text: str) -> list[str]:
    return re.findall(r"(?ms)^```ya?ml\s*\n(.*?)^```", text)


def steps_of(doc) -> list[dict]:
    if isinstance(doc, list):
        return [s for s in doc if isinstance(s, dict)]
    found: list[dict] = []
    if isinstance(doc, dict):
        if isinstance(doc.get("steps"), list):
            found += [s for s in doc["steps"] if isinstance(s, dict)]
        for v in doc.values():
            if isinstance(v, dict):
                found += steps_of(v)
    return found


PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def check_workflow_text(raw: str, where: str) -> None:
    """The key is referenced by exactly one step (the minting step), which comes before the build step; nothing
    else in the document holds it; every action is pinned by a full SHA."""
    doc = yaml.safe_load(raw)
    steps = steps_of(doc)
    holders = [s for s in steps if KEY_VAR in json.dumps(s)]
    assert len(holders) == 1, f"{where}: {len(holders)} steps reference {KEY_VAR}, expected exactly one"
    mint = holders[0]
    assert f"secrets.{KEY_VAR}" in json.dumps(mint.get("with", {})), f"{where}: the minting step does not take the key in `with:`"
    assert PINNED.match(str(mint.get("uses", ""))), f"{where}: the minting action is not pinned by a 40-character SHA: {mint.get('uses')!r}"
    assert mint.get("id"), f"{where}: the minting step needs an id so its output can be used"
    rest = json.dumps(doc).replace(json.dumps(mint), "")
    assert KEY_VAR not in rest, f"{where}: {KEY_VAR} is referenced outside the minting step (job or workflow env, or a later step)"
    builds = [s for s in steps if "factory_tools.dashboard" in str(s.get("run", "")) and "build" in str(s.get("run", ""))]
    assert builds, f"{where}: no step runs `factory_tools.dashboard build`"
    for b in builds:
        assert steps.index(mint) < steps.index(b), f"{where}: the build step comes before the minting step"
        benv = b.get("env") or {}
        assert KEY_VAR not in json.dumps(b) and "toJSON(secrets)" not in json.dumps(b)
        assert "FACTORY_APP_SLUG" in benv, f"{where}: the build step does not get FACTORY_APP_SLUG"
        assert re.search(r"steps\.", str(benv.get(MAP_VAR, ""))), f"{where}: the build step's {MAP_VAR} does not come from an earlier step's output"
    for s in steps:
        u = str(s.get("uses", ""))
        if u and not u.startswith("./"):
            assert PINNED.match(u), f"{where}: action not pinned by a 40-character SHA: {u}"


@pytest.fixture(scope="module")
def private_section() -> str:
    return section(TOOLS_MD.read_text(encoding="utf-8"), "Private repositories on the dashboard")


def test_c3_the_docs_name_the_app_variables_the_secret_and_the_build_variable(private_section):
    for name in ("FACTORY_APP_ID", "FACTORY_APP_SLUG", KEY_VAR, MAP_VAR):
        assert name in private_section, f"the private repositories section does not mention {name}"


def test_c3_the_docs_show_the_key_only_in_the_minting_step_and_never_in_the_build_step(private_section):
    blocks = [b for b in yaml_blocks(private_section) if KEY_VAR in b]
    assert blocks, f"the private repositories section has no yaml block that shows {KEY_VAR}"
    for n, raw in enumerate(blocks):
        check_workflow_text(raw, f"docs/tools.md yaml block {n + 1}")


def test_c3_every_action_in_a_yaml_block_that_names_the_app_is_pinned_by_a_full_sha(private_section):
    blocks = [b for b in yaml_blocks(private_section) if "FACTORY_APP" in b]
    assert blocks, "no yaml block names the App variables"
    uses = [s["uses"] for b in blocks for s in steps_of(yaml.safe_load(b)) if isinstance(s.get("uses"), str)]
    assert uses, "the block shows no action"
    assert all(PINNED.match(u) for u in uses), [u for u in uses if not PINNED.match(u)]


def test_c3_the_prose_says_only_the_minting_step_sees_the_key(private_section):
    paras = [p for p in re.split(r"\n\s*\n", private_section) if "```" not in p]
    assert any(KEY_VAR in p and re.search(r"(?i)\b(only|alone)\b", p) and re.search(r"(?i)\bminting\b|\bmint", p) for p in paras), \
        "no paragraph says that only the minting step references the key"


def test_c3_control_no_workflow_file_in_the_repository_leaks_the_key():
    for f in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
        raw = f.read_text(encoding="utf-8")
        if KEY_VAR in raw:
            check_workflow_text(raw, str(f.relative_to(ROOT)))


# ---- the guide for a new repository: criterion 4 ------------------------------------------------------

def test_c4_the_guide_for_a_new_repository_says_when_and_how_to_authorize():
    sec = section(TOOLS_MD.read_text(encoding="utf-8"), "`factory-tools repos connect`")
    paras = [p for p in re.split(r"\n\s*\n", sec)]
    want = ("Authorize repository", "private", "read-only", "install", "settings")
    assert any(all(w.lower() in p.lower() for w in want) for p in paras), \
        f"no paragraph of the connect section holds all of {want}"


def test_c4_the_guide_does_not_ask_for_a_key_or_token_from_the_user():
    sec = section(TOOLS_MD.read_text(encoding="utf-8"), "`factory-tools repos connect`")
    paras = [p for p in re.split(r"\n\s*\n", sec) if "Authorize repository" in p]
    assert paras, "the connect section does not mention Authorize repository"
    assert not any(re.search(r"(?i)paste .*token|personal access token|private key", p) for p in paras)

