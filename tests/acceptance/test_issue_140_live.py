"""Issue #140, criterion 4 (step 4, "live"): a second runner's lane on the live page (decision D79).

Two halves, both observed from outside:

* The renderer (`factory_tools progress render`, and so `publish`) adds a public `source` object,
  `{"agent", "host"}`, to the view. It uses the identity claims use (D72 item 1): FACTORY_RUNNER_AGENT else
  `claude`, FACTORY_RUNNER_HOST else the hashed `host-<8 hex>` label (compared with what the claims code
  produces on this machine, not re-derived). A value outside `[A-Za-z0-9._-]{1,32}` becomes `unknown`. The
  schema number stays 1. The raw machine name is never written.
* The page (`index.html` + `app.js`, run under node in the fake browser of `dashboard/dom_harness_140.js`, a
  copy of the #87 harness whose fetch also answers extra files by name) reads an optional `feeds.json`
  (a JSON list of file names), keeps only names matching `^live-[a-z0-9-]{1,24}\\.json$`, reads at most 4 of
  them, validates each (`schema == 1`) alone, and shows each as its own lane headed `<agent> @ <host>`.
  Every value is text.

SEMANTICS CHOSEN FOR THE EXAM (D79 leaves them open)

* "Its own lane": some element of the page holds the head `<agent> @ <host>` and that feed's issue title, and
  holds no other feed's title. The wrapper's class names are not pinned.
* The head text is `<agent> @ <host>` with single spaces; surrounding words are not pinned.
* "At most 4": offered 6 valid names, exactly 4 distinct extra files are fetched (which 4 is not pinned).
* An empty FACTORY_RUNNER_* value counts as unset (as in claims); it is not tested here.
* `publish` is checked through a stand-in `ssh` on PATH (skipped on Windows, where a shell script is not
  executable) and through its help text.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from helpers import ROOT, SRC, env
from test_issue_45_repo_tabs import build_world

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "dashboard" / "dom_harness_140.js"
STATIC = ROOT / "src" / "factory_tools" / "dashboard" / "static"
INDEX = STATIC / "index.html"
APP_JS = STATIC / "app.js"
NOW = "2026-11-24T12:00:00Z"
GEN = "2026-11-24T11:59:30+00:00"

SECRET_PATTERNS = [
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"sk-ant-[A-Za-z0-9_-]{10,}",
    r"AKIA[0-9A-Z]{16}",
    r"xox[abprs]-[A-Za-z0-9-]{10,}",
]
FAKE_TOKEN = "ghp_" + "e1x2a3m4" * 4  # a made-up value of the shape of a token, never a real one

# ---------------------------------------------------------------------------------------------------------
# the renderer
# ---------------------------------------------------------------------------------------------------------


def render_env(tmp_path: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    e = env({"LF_PROGRESS_FILE": str(tmp_path / "progress.jsonl")})
    for k in ("LF_CREW_DIR", "LF_REPOS_FILE", "FACTORY_RUNNER_AGENT", "FACTORY_RUNNER_HOST"):
        e.pop(k, None)
    if extra:
        e.update(extra)
    return e


def render_view(tmp_path: Path, extra: dict[str, str] | None = None) -> tuple[dict, str]:
    e = render_env(tmp_path, extra)
    out = tmp_path / "live.json"
    r = subprocess.run([sys.executable, "-m", "factory_tools", "progress", "pass-start", "--pass-no", "1", "--budget", "2"],
                       cwd=tmp_path, env=e, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([sys.executable, "-m", "factory_tools", "progress", "render", "--out", str(out)],
                       cwd=tmp_path, env=e, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert out.exists(), "render wrote no file: " + r.stderr
    raw = out.read_text(encoding="utf-8")
    return json.loads(raw), raw


def claims_default_host() -> str:
    sys.path.insert(0, str(SRC))
    try:
        from factory_tools import claims
        return claims.default_host()
    finally:
        sys.path.remove(str(SRC))


def test_c4_render_adds_a_source_with_the_default_identity_of_claims(tmp_path):
    view, _ = render_view(tmp_path)
    assert view.get("source") == {"agent": "claude", "host": claims_default_host()}, view.get("source")
    assert re.fullmatch(r"host-[0-9a-f]{8}", view["source"]["host"])


def test_c4_render_takes_agent_and_host_from_the_runner_environment(tmp_path):
    view, _ = render_view(tmp_path, {"FACTORY_RUNNER_AGENT": "opencode", "FACTORY_RUNNER_HOST": "vps-1"})
    assert view.get("source") == {"agent": "opencode", "host": "vps-1"}


def test_c4_each_half_of_the_identity_defaults_on_its_own(tmp_path):
    view, _ = render_view(tmp_path, {"FACTORY_RUNNER_AGENT": "opencode"})
    assert view.get("source") == {"agent": "opencode", "host": claims_default_host()}
    view, _ = render_view(tmp_path, {"FACTORY_RUNNER_HOST": "vps-1"})
    assert view.get("source") == {"agent": "claude", "host": "vps-1"}


def test_c4_values_of_the_full_allowed_shape_are_kept(tmp_path):
    agent, host = "A.b_c-9" + "x" * 25, "H.o_s-t" + "0" * 25  # both 32 characters
    assert len(agent) == len(host) == 32
    view, _ = render_view(tmp_path, {"FACTORY_RUNNER_AGENT": agent, "FACTORY_RUNNER_HOST": host})
    assert view.get("source") == {"agent": agent, "host": host}


@pytest.mark.parametrize("bad", ["two words", "x" * 33, "<b>bold</b>", "café", "a/b", "a;rm", "a\nb", "ghp_ x", "a:b"])
def test_c4_a_value_outside_the_allowed_shape_becomes_unknown(tmp_path, bad):
    view, raw = render_view(tmp_path, {"FACTORY_RUNNER_AGENT": bad, "FACTORY_RUNNER_HOST": bad})
    assert view.get("source") == {"agent": "unknown", "host": "unknown"}, view.get("source")
    assert bad not in raw and json.dumps(bad)[1:-1] not in raw, "the rejected value leaked into the view"


def test_c4_a_bad_agent_does_not_spoil_a_good_host(tmp_path):
    view, _ = render_view(tmp_path, {"FACTORY_RUNNER_AGENT": "no good", "FACTORY_RUNNER_HOST": "vps-1"})
    assert view.get("source") == {"agent": "unknown", "host": "vps-1"}


def test_c4_the_schema_stays_1_and_the_old_parts_stay(tmp_path):
    view, _ = render_view(tmp_path)
    assert view["schema"] == 1
    for key in ("generated_at", "runner", "issues", "agents", "workers", "log"):
        assert key in view, f"an old part of the view is gone: {key}"


def test_c4_the_raw_machine_name_is_never_in_the_rendered_view(tmp_path):
    raw_names = {n for n in (socket.gethostname(), os.environ.get("COMPUTERNAME", "")) if len(n) >= 4}
    _, raw = render_view(tmp_path)
    for n in raw_names:
        assert n not in raw, "the raw machine name is in the rendered view"
        assert n.lower() not in raw.lower()


def test_c4_no_secret_from_the_environment_reaches_the_rendered_view(tmp_path):
    tokens = {k: FAKE_TOKEN for k in ("GH_TOKEN", "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")}
    _, raw = render_view(tmp_path, tokens)
    assert FAKE_TOKEN not in raw
    for pat in SECRET_PATTERNS:
        assert not re.search(pat, raw), pat


# ---- publish does not change -----------------------------------------------------------------------------


def test_c4_publish_has_no_flag_to_pick_a_feed_or_a_path():
    r = subprocess.run([sys.executable, "-m", "factory_tools", "progress", "publish", "--help"],
                       env=render_env(Path(os.devnull).parent), capture_output=True, text=True, timeout=120)
    out = (r.stdout + r.stderr).lower()
    assert "--key" in out and "--host" in out, "premise: publish's help is readable: " + out
    assert "feed" not in out and "--name" not in out and "--path" not in out and "--file" not in out


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in ssh is a shell script")
def test_c4_publish_pushes_the_view_with_its_source_and_names_no_file(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    cap = tmp_path / "cap"
    cap.mkdir()
    ssh = bin_dir / "ssh"
    ssh.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{cap}/argv.txt"\ncat > "{cap}/stdin.json"\n', encoding="utf-8")
    ssh.chmod(0o755)
    e = render_env(tmp_path, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                              "FACTORY_RUNNER_AGENT": "opencode", "FACTORY_RUNNER_HOST": "vps-1"})
    key = tmp_path / "key"
    r = subprocess.run([sys.executable, "-m", "factory_tools", "progress", "publish", "--key", str(key),
                        "--host", "nobody@127.0.0.1", "--force"], cwd=tmp_path, env=e,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    pushed = json.loads((cap / "stdin.json").read_text(encoding="utf-8"))
    assert pushed["schema"] == 1 and pushed.get("source") == {"agent": "opencode", "host": "vps-1"}
    argv = (cap / "argv.txt").read_text(encoding="utf-8").split("\n")
    others = [a for a in argv if a != str(key)]
    assert not [a for a in others if re.search(r"(^|/)(live(-[^/]*)?|feeds)\.json", a)], f"the client names a feed file: {argv}"
    assert not [a for a in others if a.endswith(".json")], f"the client names a file: {argv}"


# ---------------------------------------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------------------------------------


def feed(agent: str | None, host: str | None, title: str, issue: int = 7, schema: int = 1) -> dict:
    d = {"generated_at": GEN, "schema": schema, "runner": {"state": "running", "pass_no": 2, "budget": 5},
         "issues": [{"issue": issue, "repo": "", "title": title, "station": "build"}],
         "agents": [], "workers": [], "crew": [], "log": []}
    if agent is not None:
        d["source"] = {"agent": agent, "host": host}
    return d


LAPTOP = feed("claude", "laptop-1", "LAPTOPMARK one", 3)
VPS = feed("opencode", "vps-1", "VPSMARK one", 7)
FILES_OK = {"feeds.json": ["live-vps.json"], "live-vps.json": VPS}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return build_world(tmp_path_factory.mktemp("w140"))


@pytest.fixture(autouse=True)
def _snapshot(world, request):
    request.module.SNAPSHOT = world[1]


SNAPSHOT: dict | None = None


def run_steps(tmp_path: Path, steps: list[dict]) -> list[dict]:
    node = shutil.which("node")
    assert node, "node is required for the page exam"
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps({"now": NOW, "hash": "", "snapshot": SNAPSHOT, "steps": steps}), encoding="utf-8")
    p = subprocess.run([node, str(HARNESS), str(INDEX), str(APP_JS), str(scenario)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])["steps"]


def one_step(tmp_path: Path, live: dict, files: dict | None = None) -> dict:
    s = run_steps(tmp_path, [{"now": NOW, "live": live, "files": files or {}}])[0]
    assert not s["errors"], s["errors"]
    return s


def text(n) -> str:
    return n if isinstance(n, str) else "".join(text(c) for c in n["c"])


def walk(n):
    if isinstance(n, str):
        return
    yield n
    for c in n["c"]:
        yield from walk(c)


def page_text(s: dict) -> str:
    return text(s["page"])


def fetched_files(s: dict) -> list[str]:
    return [f["url"].split("?")[0].split("#")[0].split("/")[-1] for f in s["fetches"]]


def extra_feeds_fetched(s: dict) -> set[str]:
    return {n for n in fetched_files(s) if n not in ("live.json", "feeds.json", "snapshot.json")}


def lane_holding(s: dict, head: str, own: str, others: tuple[str, ...]) -> bool:
    """Some element holds the head and this feed's title and none of the other feeds' titles."""
    return any(head in text(n) and own in text(n) and not any(o in text(n) for o in others) for n in walk(s["page"]))


# ---- a second runner is its own lane -----------------------------------------------------------------------


def test_c4_with_no_feeds_json_only_live_json_shows_and_nothing_breaks(tmp_path):
    s = one_step(tmp_path, LAPTOP)
    assert "LAPTOPMARK" in page_text(s)
    assert "VPSMARK" not in page_text(s)
    assert extra_feeds_fetched(s) == set(), "a feed was fetched that no feeds.json listed"


def test_c4_a_listed_feed_is_polled_like_live_json(tmp_path):
    s = one_step(tmp_path, LAPTOP, FILES_OK)
    assert "feeds.json" in fetched_files(s), "the page never asked for feeds.json"
    assert "live-vps.json" in fetched_files(s)
    live_get = [f for f in s["fetches"] if f["url"].split("?")[0].endswith("live-vps.json")][0]
    assert live_get["cache"] == "no-store", "a feed must not be served from the browser cache"


def test_c4_the_second_runner_has_its_own_lane_headed_agent_at_host(tmp_path):
    s = one_step(tmp_path, LAPTOP, FILES_OK)
    assert "opencode @ vps-1" in page_text(s), "the feed's lane head is missing"
    assert lane_holding(s, "opencode @ vps-1", "VPSMARK", ("LAPTOPMARK",)), "the feed's title is not in a lane of its own"


def test_c4_the_laptop_lane_stays_and_is_labelled_from_its_own_source(tmp_path):
    s = one_step(tmp_path, LAPTOP, FILES_OK)
    assert lane_holding(s, "claude @ laptop-1", "LAPTOPMARK", ("VPSMARK",)), "the laptop's lane is gone or not labelled"


def test_c4_the_laptop_lane_comes_first(tmp_path):
    s = one_step(tmp_path, LAPTOP, FILES_OK)
    t = page_text(s)
    assert 0 <= t.index("LAPTOPMARK") < t.index("VPSMARK")


def test_c4_a_live_json_without_source_still_shows(tmp_path):
    s = one_step(tmp_path, feed(None, None, "LAPTOPMARK old", 3), FILES_OK)
    assert "LAPTOPMARK old" in page_text(s)
    assert lane_holding(s, "opencode @ vps-1", "VPSMARK", ("LAPTOPMARK",))


def test_c4_two_extra_feeds_are_two_more_lanes(tmp_path):
    files = {"feeds.json": ["live-vps.json", "live-ci-2.json"], "live-vps.json": VPS,
             "live-ci-2.json": feed("opencode", "vps-2", "SECONDMARK one", 9)}
    s = one_step(tmp_path, LAPTOP, files)
    assert lane_holding(s, "opencode @ vps-1", "VPSMARK", ("LAPTOPMARK", "SECONDMARK"))
    assert lane_holding(s, "opencode @ vps-2", "SECONDMARK", ("LAPTOPMARK", "VPSMARK"))


def test_c4_a_feed_is_polled_again_and_its_lane_updates(tmp_path):
    t2 = "2026-11-24T12:00:05Z"
    v2 = feed("opencode", "vps-1", "VPSMARK two", 7)
    steps = run_steps(tmp_path, [{"now": NOW, "live": LAPTOP, "files": FILES_OK},
                                 {"now": t2, "live": LAPTOP, "files": {**FILES_OK, "live-vps.json": v2}}])
    assert not steps[1]["errors"], steps[1]["errors"]
    assert "VPSMARK two" in page_text(steps[1]) and "VPSMARK one" not in page_text(steps[1])


# ---- which feeds are read ----------------------------------------------------------------------------------


def test_c4_only_names_of_the_allowed_shape_are_read(tmp_path):
    bad = ["live.json", "feeds.json", "live-UP.json", "../live-up.json", "sub/live-a.json", "live-a.json.txt", "live-.json" + "x",
           "https://evil.test/live-a.json", "other.json", "live_a.json", "LIVE-a.json", "live-" + "a" * 25 + ".json",
           "live-a b.json", "live-a%2e.json", 7, None, {"x": 1}, ["live-n.json"]]
    files = {"feeds.json": bad + ["live-ok.json"], "live-ok.json": VPS}
    for n in ("other.json", "live_a.json", "live-UP.json", "LIVE-a.json", "live-a.json.txt"):
        files[n] = feed("evil", "evil-host", "EVILMARK " + n, 5)
    s = one_step(tmp_path, LAPTOP, files)
    assert extra_feeds_fetched(s) == {"live-ok.json"}, f"fetched: {fetched_files(s)}"
    assert "EVILMARK" not in page_text(s)
    assert "opencode @ vps-1" in page_text(s), "the one good name was not read"
    assert not [u for u in (f["url"] for f in s["fetches"]) if "evil.test" in u or ".." in u]


def test_c4_the_longest_allowed_name_is_read(tmp_path):
    name = "live-" + "a1-" * 8 + ".json"  # 24 characters between "live-" and ".json"
    assert re.fullmatch(r"^live-[a-z0-9-]{1,24}\.json$", name)
    s = one_step(tmp_path, LAPTOP, {"feeds.json": [name], name: VPS})
    assert "opencode @ vps-1" in page_text(s)


def test_c4_at_most_4_extra_feeds_are_read(tmp_path):
    names = [f"live-r{i}.json" for i in range(6)]
    files = {"feeds.json": names}
    for i, n in enumerate(names):
        files[n] = feed("opencode", f"vps-{i}", f"RUNMARK{i} one", 10 + i)
    s = one_step(tmp_path, LAPTOP, files)
    assert len(extra_feeds_fetched(s)) == 4, f"fetched: {fetched_files(s)}"
    shown = [i for i in range(6) if f"RUNMARK{i} one" in page_text(s)]
    assert len(shown) == 4, f"shown: {shown}"


def test_c4_the_same_name_listed_twice_is_one_lane(tmp_path):
    files = {"feeds.json": ["live-vps.json", "live-vps.json"], "live-vps.json": VPS}
    s = one_step(tmp_path, LAPTOP, files)
    assert page_text(s).count("opencode @ vps-1") == 1


@pytest.mark.parametrize("broken", [
    "{ not json", "", {"http": 404}, {"http": 500}, {"error": True},
    {"feeds": ["live-vps.json"]}, "live-vps.json", 5, None, [["live-vps.json"]],
], ids=["bad-json", "empty", "404", "500", "network", "object", "string", "number", "null", "nested"])
def test_c4_a_missing_or_broken_feeds_json_means_live_json_only(tmp_path, broken):
    files = {"feeds.json": broken, "live-vps.json": VPS}
    s = one_step(tmp_path, LAPTOP, files)
    assert "LAPTOPMARK" in page_text(s)
    assert "VPSMARK" not in page_text(s), "a feed shown although feeds.json was not a list"
    assert extra_feeds_fetched(s) == set()


# ---- validation and isolation of feeds --------------------------------------------------------------------


@pytest.mark.parametrize("bad", [
    feed("opencode", "vps-bad", "BADMARK", 8, schema=2), feed("opencode", "vps-bad", "BADMARK", 8, schema=0),
    {"schema": "1", "issues": [{"issue": 8, "repo": "", "title": "BADMARK", "station": "build"}]},
    [1, 2], "{ half written", "", {"http": 500}, {"http": 404}, {"error": True}, 3, None,
], ids=["schema-2", "schema-0", "schema-string", "list", "bad-json", "empty", "500", "404", "network", "number", "null"])
def test_c4_one_failing_feed_is_dropped_and_hides_nothing_else(tmp_path, bad):
    files = {"feeds.json": ["live-bad.json", "live-vps.json"], "live-bad.json": bad, "live-vps.json": VPS}
    s = one_step(tmp_path, LAPTOP, files)
    assert "BADMARK" not in page_text(s) and "vps-bad" not in page_text(s)
    assert lane_holding(s, "opencode @ vps-1", "VPSMARK", ("LAPTOPMARK",)), "the good feed was hidden by the bad one"
    assert "LAPTOPMARK" in page_text(s)


def test_c4_a_feed_that_is_not_listed_first_is_still_read_when_an_earlier_one_fails(tmp_path):
    files = {"feeds.json": ["live-a.json", "live-b.json", "live-c.json"], "live-a.json": {"http": 500},
             "live-b.json": feed("opencode", "vps-b", "BMARK", 8, schema=9), "live-c.json": feed("opencode", "vps-c", "CMARK", 9)}
    s = one_step(tmp_path, LAPTOP, files)
    assert lane_holding(s, "opencode @ vps-c", "CMARK", ("LAPTOPMARK", "BMARK"))


def test_c4_a_broken_live_json_does_not_hide_a_good_feed(tmp_path):
    s = one_step(tmp_path, {"http": 500}, FILES_OK)
    assert "opencode @ vps-1" in page_text(s) and "VPSMARK" in page_text(s)


# ---- untrusted text ----------------------------------------------------------------------------------------

EVIL_AGENT = '<img src=x onerror="pwned=1">'
EVIL_HOST = "<script>pwned=2</script>"
EVIL_TITLE = "<b onclick=pwned=3>TITLEMARK</b>"


def evil_page(tmp_path: Path) -> dict:
    evil = feed(EVIL_AGENT, EVIL_HOST, EVIL_TITLE, 7)
    evil["runner"] = {"state": "running", "pass_no": 2, "budget": 5, "note": "<i>note</i>"}
    return one_step(tmp_path, LAPTOP, {"feeds.json": ["live-vps.json"], "live-vps.json": evil})


def test_c4_html_in_a_feed_injects_no_element(tmp_path):
    s = evil_page(tmp_path)
    assert "TITLEMARK" in page_text(s), "premise: the feed was rendered"
    # the page always holds its own <script> and the sparkline <svg>, so compare with a plain feed in the same place
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    plain = one_step(plain_dir, LAPTOP, {"feeds.json": ["live-vps.json"], "live-vps.json": feed("opencode", "vps-1", "TITLEMARK", 7)})
    assert "TITLEMARK" in page_text(plain), "premise: the plain feed was rendered"
    risky = {"img", "script", "iframe", "object", "embed", "svg"}

    def counts(state):
        return Counter(n["t"] for n in walk(state["page"]) if n["t"] in risky)

    evil_counts, plain_counts = counts(s), counts(plain)
    assert set(evil_counts) <= set(plain_counts), f"an element came from a feed: {dict(evil_counts)} vs plain {dict(plain_counts)}"
    assert all(evil_counts[t] <= plain_counts[t] for t in evil_counts), f"more elements than with a plain feed: {dict(evil_counts)} vs {dict(plain_counts)}"
    assert not [n for n in walk(s["page"]) if any(k.lower().startswith("on") for k in n["a"])], "an on* attribute came from a feed"
    assert s["innerHTML"] == [], f"innerHTML-style insertion used: {s['innerHTML']}"
    assert s["pwned"] is None


def test_c4_html_looking_agent_and_host_show_as_text(tmp_path):
    s = evil_page(tmp_path)
    assert f"{EVIL_AGENT} @ {EVIL_HOST}" in page_text(s)
    assert "<b onclick=pwned=3>TITLEMARK</b>" in page_text(s), "a title from a feed is shown as its literal text"


# ---------------------------------------------------------------------------------------------------------
# no secret, no raw machine name, in the page sources and the docs
# ---------------------------------------------------------------------------------------------------------

DOCS = [ROOT / "docs" / "ci.md", ROOT / "docs" / "tools.md", ROOT / "docs" / "profile.md", ROOT / "docs" / "methodology.md",
        ROOT / "docs" / "factory" / "OWNER.md", ROOT / "docs" / "factory" / "DECISIONS.md"]


def source_files() -> list[Path]:
    return [INDEX, APP_JS, *sorted(STATIC.glob("*.css")), *[d for d in DOCS if d.exists()]]


@pytest.mark.parametrize("path", source_files(), ids=lambda p: p.name)
def test_c4_page_sources_and_docs_hold_no_secret_like_string(path):
    body = path.read_text(encoding="utf-8")
    for pat in SECRET_PATTERNS:
        m = re.search(pat, body)
        assert not m, f"{path.name} holds a secret-like string ({pat}): {m.group(0)[:8]}..."


@pytest.mark.parametrize("path", source_files(), ids=lambda p: p.name)
def test_c4_page_sources_and_docs_hold_no_raw_machine_name(path):
    names = {n for n in (socket.gethostname(), os.environ.get("COMPUTERNAME", "")) if len(n) >= 6}
    body = path.read_text(encoding="utf-8").lower()
    for n in names:
        assert n.lower() not in body, f"{path.name} holds the raw machine name"


def test_c4_the_owner_step_is_written_down_without_a_secret():
    owner = (ROOT / "docs" / "factory" / "OWNER.md").read_text(encoding="utf-8")
    assert "feeds.json" in owner and re.search(r"live-<?[\w-]*>?\.json", owner), (
        "OWNER.md names no step for the second runner's key and feeds.json (D79 items 2 and 5)")


# ---------------------------------------------------------------------------------------------------------
# review round 1 of PR #211: a feed's lane shows its agents; the second key is as safe as the first
# ---------------------------------------------------------------------------------------------------------

AGENT_ROLE = "rolemark-reviewer"
AGENT_STEP = "stepmark-latest"
AGENT_EARLY = "stepmark-early"


def agent_feed(role: str = AGENT_ROLE, early: str = AGENT_EARLY, latest: str = AGENT_STEP, issue: int = 7) -> dict:
    d = feed("opencode", "vps-1", "VPSMARK one", issue)
    d["agents"] = [{
        "id": "agentid-9", "role": role, "issue": issue, "repo": "", "station": "build", "state": "busy",
        "started": "2026-11-24T11:50:00+00:00", "last": "2026-11-24T11:59:20+00:00",
        "substeps": [
            {"station": "build", "substep": early, "status": "done", "issue": issue, "repo": "",
             "started": "2026-11-24T11:50:00+00:00", "at": "2026-11-24T11:55:00+00:00", "detail": ""},
            {"station": "build", "substep": latest, "status": "start", "issue": issue, "repo": "",
             "started": "2026-11-24T11:58:00+00:00", "at": "2026-11-24T11:59:20+00:00", "detail": ""},
        ],
    }]
    return d


def test_c4_a_feed_lane_shows_its_agent_and_its_latest_sub_step(tmp_path):
    files = {"feeds.json": ["live-vps.json"], "live-vps.json": agent_feed()}
    s = one_step(tmp_path, LAPTOP, files)
    t = page_text(s)
    assert AGENT_ROLE in t and AGENT_STEP in t, "the feed's agent and its latest sub-step are not on the page"
    for mark in (AGENT_ROLE, AGENT_STEP):
        assert lane_holding(s, "opencode @ vps-1", "VPSMARK", ("LAPTOPMARK",)) and any(
            "opencode @ vps-1" in text(n) and "VPSMARK" in text(n) and mark in text(n) and "LAPTOPMARK" not in text(n)
            for n in walk(s["page"])), f"{mark} is not inside the feed's own lane"


def test_c4_a_feed_agent_does_not_leak_into_the_laptop_lane(tmp_path):
    files = {"feeds.json": ["live-vps.json"], "live-vps.json": agent_feed()}
    s = one_step(tmp_path, LAPTOP, files)
    lanes = [n for n in walk(s["page"]) if "claude @ laptop-1" in text(n) and "LAPTOPMARK" in text(n) and "opencode @ vps-1" not in text(n)]
    assert lanes, "the laptop's lane was not found on its own (without the feed's head)"
    assert not any(AGENT_ROLE in text(n) or AGENT_STEP in text(n) for n in lanes), "the feed's agent shows in the laptop's lane"


def test_c4_html_in_a_feed_agent_shows_as_text(tmp_path):
    role, step = '<img src=x onerror="pwned=4">', "<b onclick=pwned=5>STEPEVIL</b>"
    files = {"feeds.json": ["live-vps.json"], "live-vps.json": agent_feed(role=role, latest=step)}
    s = one_step(tmp_path, LAPTOP, files)
    t = page_text(s)
    assert role in t and step in t, "the agent's role and sub-step are shown as their literal text"
    assert not [n for n in walk(s["page"]) if n["t"] == "img" or any(k.lower().startswith("on") for k in n["a"])]
    assert s["innerHTML"] == [] and s["pwned"] is None


def owner_o3() -> str:
    owner = (ROOT / "docs" / "factory" / "OWNER.md").read_text(encoding="utf-8")
    m = re.search(r"\*\*O3\b.*?(?=^- \[[ x]\] \*\*O\d|^## |\Z)", owner, re.S | re.M)
    assert m, "OWNER.md has no O3 item"
    return m.group(0)


def test_c4_the_o3_key_command_caps_the_bytes_and_renames_onto_the_feed_file():
    o3 = owner_o3()
    cmds = [ln for ln in o3.splitlines() if "command=" in ln]
    assert cmds, "O3 gives no forced command line"
    cmd = cmds[0]
    assert "restrict" in cmd, "the key line is not restricted"
    assert "head -c 262144" in cmd, f"the forced command does not cap the bytes: {cmd}"
    assert re.search(r"\.tmp\b", cmd), f"the forced command does not write to a .tmp first: {cmd}"
    assert "mv -f" in cmd, f"the forced command does not rename the .tmp into place: {cmd}"
    assert re.search(r"mv -f\s+\S*\.tmp\S*\s+\S*live-<name>\.json", cmd), f"the rename does not end on live-<name>.json: {cmd}"
    assert not re.search(r"cat\s*>\s*\S*live-<name>\.json", cmd), f"the command writes the feed file directly: {cmd}"
