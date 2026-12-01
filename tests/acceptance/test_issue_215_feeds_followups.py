"""Issue #215 (follow-ups of the review of #212, the second runner's live lane, decision D79).

Run under node in the fake browser of `dashboard/dom_harness_215.js`, a copy of `dom_harness_140.js` whose files
may also be `{"abort": true}` (the fetch rejects with an AbortError, as the page's own 10 s abort does; the
existing `{"error": true}` rejects with a TypeError, a network error).

1. A rejected `feeds.json` fetch (network error, abort) keeps the last good feed lane, like an HTTP error status
   already does (D79 amendment 3, item 3). A well-formed non-list `feeds.json` still means "no feeds".
2. A feed issue in the second runner's own default repository is labelled with that runner's repository. The
   fixture shape: the feed's `source` carries the default repository as `source.repo`, a full name
   `owner/name`, next to `agent` and `host`; its issues of the default repository keep `repo: ""` (what the
   renderer writes for the default repository). The schema number stays 1. The label is the short repository
   name before the number ("factory#7 ..."). A feed whose default repository is the page's first one keeps the
   bare "#7"; an issue with its own full `repo` keeps that repository's short name (both already true today).
   The exam pins the observable label, not how the producer fills `source.repo`; an issue whose `repo` is
   filled in with the full name shows the same label (also pinned, true today).
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import ROOT
from test_issue_45_repo_tabs import FA, LF, build_world

HERE = Path(__file__).resolve().parent
HARNESS = HERE / "dashboard" / "dom_harness_215.js"
STATIC = ROOT / "src" / "factory_tools" / "dashboard" / "static"
INDEX = STATIC / "index.html"
APP_JS = STATIC / "app.js"
T1 = "2026-11-24T12:00:00Z"
T2 = "2026-11-24T12:00:05Z"
GEN = "2026-11-24T11:59:30+00:00"
FEEDS_OK = {"feeds.json": ["live-vps.json"]}


def feed(title: str, issue: int = 7, source_repo=None, repo: str = "") -> dict:
    src = {"agent": "opencode", "host": "vps-1"}
    if source_repo is not None:
        src["repo"] = source_repo
    return {"generated_at": GEN, "schema": 1, "source": src,
            "runner": {"state": "running", "pass_no": 2, "budget": 5},
            "issues": [{"issue": issue, "repo": repo, "title": title, "station": "build"}],
            "agents": [], "workers": [], "crew": [], "log": []}


LAPTOP = {"generated_at": GEN, "schema": 1, "source": {"agent": "claude", "host": "laptop-1"},
          "runner": {"state": "running", "pass_no": 2, "budget": 5},
          "issues": [{"issue": 3, "repo": "", "title": "LAPTOPMARK one", "station": "build"}],
          "agents": [], "workers": [], "crew": [], "log": []}
VPS1 = feed("VPSMARK one")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return build_world(tmp_path_factory.mktemp("w215"))[1]


def run_steps(tmp_path: Path, snapshot: dict, steps: list[dict]) -> list[dict]:
    node = shutil.which("node")
    assert node, "node is required for the page exam"
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps({"now": T1, "hash": "", "snapshot": snapshot, "steps": steps}), encoding="utf-8")
    p = subprocess.run([node, str(HARNESS), str(INDEX), str(APP_JS), str(scenario)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])["steps"]
    for s in out:
        assert not s["errors"], s["errors"]
    return out


def text(n) -> str:
    return n if isinstance(n, str) else "".join(text(c) for c in n["c"])


def walk(n):
    if isinstance(n, str):
        return
    yield n
    for c in n["c"]:
        yield from walk(c)


def page(s: dict) -> str:
    return text(s["page"])


def lane_with(s: dict, *marks: str) -> bool:
    """Some element holds the lane head and every mark."""
    return any("opencode @ vps-1" in text(n) and all(m in text(n) for m in marks) for n in walk(s["page"]))


def two_steps(tmp_path, world, second_files: dict, second_live=LAPTOP):
    return run_steps(tmp_path, world, [
        {"now": T1, "live": LAPTOP, "files": {**FEEDS_OK, "live-vps.json": VPS1}},
        {"now": T2, "live": second_live, "files": second_files}])


# ---- criterion 1: a rejected fetch keeps the last good feed list ---------------------------------------------


def test_c1_step1_good_shows_the_lane(tmp_path, world):
    s = two_steps(tmp_path, world, {**FEEDS_OK, "live-vps.json": VPS1})
    assert lane_with(s[0], "VPSMARK one") and lane_with(s[1], "VPSMARK one")


def test_c1_a_feeds_json_fetch_that_fails_with_a_network_error_keeps_the_lane_and_its_data(tmp_path, world):
    s = two_steps(tmp_path, world, {"feeds.json": {"error": True}, "live-vps.json": VPS1})
    assert lane_with(s[1], "VPSMARK one"), "the lane is gone after a network error on feeds.json"
    assert "LAPTOPMARK" in page(s[1])


def test_c1_a_feeds_json_fetch_that_aborts_keeps_the_lane_and_its_data(tmp_path, world):
    s = two_steps(tmp_path, world, {"feeds.json": {"abort": True}, "live-vps.json": VPS1})
    assert lane_with(s[1], "VPSMARK one"), "the lane is gone after an aborted feeds.json fetch"


def test_c1_the_lane_keeps_its_last_data_when_feeds_json_and_the_feed_both_fail(tmp_path, world):
    s = two_steps(tmp_path, world, {"feeds.json": {"error": True}, "live-vps.json": {"error": True}})
    assert lane_with(s[1], "VPSMARK one"), "the lane lost its last data when both fetches were rejected"


def test_c1_the_lane_is_kept_when_feeds_json_aborts_and_the_feed_has_news(tmp_path, world):
    s = two_steps(tmp_path, world, {"feeds.json": {"abort": True}, "live-vps.json": feed("VPSMARK two")})
    assert lane_with(s[1], "VPSMARK"), "the lane is gone"
    # the feed list is kept, so its feed is still polled and may update; it shows one of the two states
    assert "VPSMARK one" in page(s[1]) or "VPSMARK two" in page(s[1])


@pytest.mark.parametrize("failure", [{"error": True}, {"abort": True}], ids=["network", "abort"])
def test_c1_a_rejected_feed_fetch_keeps_that_feeds_last_good_state(tmp_path, world, failure):
    s = two_steps(tmp_path, world, {**FEEDS_OK, "live-vps.json": failure})
    assert lane_with(s[1], "VPSMARK one")


@pytest.mark.parametrize("failure", [{"http": 500}, {"http": 404}, "{ not json"], ids=["500", "404", "bad-json"])
def test_c1_an_http_error_or_bad_json_on_feeds_json_keeps_the_lane(tmp_path, world, failure):
    s = two_steps(tmp_path, world, {"feeds.json": failure, "live-vps.json": VPS1})
    assert lane_with(s[1], "VPSMARK one")


def test_c1_a_well_formed_feeds_json_that_is_not_a_list_still_means_no_feeds(tmp_path, world):
    s = two_steps(tmp_path, world, {"feeds.json": {"feeds": ["live-vps.json"]}, "live-vps.json": VPS1})
    assert "VPSMARK" not in page(s[1]) and "LAPTOPMARK" in page(s[1])


def test_c1_an_empty_list_removes_the_lane(tmp_path, world):
    s = two_steps(tmp_path, world, {"feeds.json": [], "live-vps.json": VPS1})
    assert "VPSMARK" not in page(s[1])


def test_c1_the_lane_updates_normally_after_the_failure(tmp_path, world):
    s = run_steps(tmp_path, world, [
        {"now": T1, "live": LAPTOP, "files": {**FEEDS_OK, "live-vps.json": VPS1}},
        {"now": T2, "live": LAPTOP, "files": {"feeds.json": {"error": True}, "live-vps.json": VPS1}},
        {"now": "2026-11-24T12:00:10Z", "live": LAPTOP, "files": {**FEEDS_OK, "live-vps.json": feed("VPSMARK three")}}])
    assert lane_with(s[1], "VPSMARK one")
    assert lane_with(s[2], "VPSMARK three") and "VPSMARK one" not in page(s[2])


# ---- criterion 2: a feed issue of the runner's own default repository carries that repository's name ----------


def one(tmp_path, world, d: dict) -> dict:
    return run_steps(tmp_path, world, [{"now": T1, "live": LAPTOP, "files": {**FEEDS_OK, "live-vps.json": d}}])[0]


def test_c2_premise_the_page_is_on_a_repository_other_than_the_feeds(world):
    assert next(iter(world["repos"])) == LF and FA != LF


def test_c2_a_feed_issue_of_the_runners_default_repository_shows_its_repository_name(tmp_path, world):
    s = one(tmp_path, world, feed("VPSMARK one", 7, source_repo=FA))
    assert lane_with(s, "factory#7 VPSMARK one"), "the issue is not labelled with the runner's repository"
    assert "Learning_factory#7 VPSMARK" not in page(s)


def test_c2_the_feed_stays_schema_1_and_is_read(tmp_path, world):
    d = feed("VPSMARK one", 7, source_repo=FA)
    assert d["schema"] == 1
    s = one(tmp_path, world, d)
    assert lane_with(s, "VPSMARK one")


def test_c2_an_issue_with_its_full_repository_name_shows_the_same_label(tmp_path, world):
    s = one(tmp_path, world, feed("VPSMARK one", 7, repo=FA))
    assert lane_with(s, "factory#7 VPSMARK one")


def test_c2_a_feed_whose_default_repository_is_the_pages_first_one_keeps_the_bare_number(tmp_path, world):
    s = one(tmp_path, world, feed("VPSMARK one", 7, source_repo=LF))
    assert lane_with(s, "#7 VPSMARK one")
    assert "Learning_factory#7" not in page(s)


def test_c2_an_issue_of_another_repository_keeps_its_own_short_name(tmp_path, world):
    d = feed("VPSMARK one", 7, source_repo=FA)
    d["issues"].append({"issue": 8, "repo": "Shashkist/charlie", "title": "VPSMARK other", "station": "plan"})
    s = one(tmp_path, world, d)
    assert lane_with(s, "charlie#8 VPSMARK other")


@pytest.mark.parametrize("junk", [7, None, {"x": 1}, ["a"], True, ""], ids=["number", "null", "object", "list", "bool", "empty"])
def test_c2_a_source_repo_that_is_not_a_name_breaks_nothing(tmp_path, world, junk):
    s = one(tmp_path, world, feed("VPSMARK one", 7, source_repo=junk))
    assert lane_with(s, "VPSMARK one")
    assert "LAPTOPMARK" in page(s)
