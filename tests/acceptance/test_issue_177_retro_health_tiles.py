"""Issue #177: a "Health" tile row per repository on the dashboard, from the retro facts.

Spec: section 20 (Outputs: "the collector's facts ... committed beside the report as `<date>.facts.json`,
for the dashboard (#177)"); private repositories as #147 (numbers only).

How the exam drives it: the facts files are made by the real collector (`factory-tools retro collect`, the
#169 world with its fake gh), once; each retro of a fixture repository is that real facts document with its
metric fields set, so the keys are the ones #169 writes, not an invented shape (L2). The real builder
(`python -m factory_tools.dashboard build --fixtures ...`) writes snapshot.json, and the real page
(index.html + app.js) is run in the fake browser of #45's exam, with the hash `#/<short name>` selecting a
repository. Nothing here fixes the shape of snapshot.json, only what the page shows.

ASSUMPTIONS (the issue leaves them open; the implementer follows these)

 1. Where the builder finds a repository's facts. With `--fixtures F`, in
    `F/<owner>__<name>/retros/<date>.facts.json` (the stand-in for the committed retros folder of the
    repository), one file per retro; the retro's date is its file name and the facts' `until`. Without
    `--fixtures` the same files are read from the repository (as DECISIONS.md and OWNER.md are). Retros are
    ordered by that date, not by file or directory order. A repository with no such file has no retro yet.
    A private repository's facts are read only when FACTORY_PRIVATE_READ_TOKEN is set (as #147).
 2. The row. It sits in the repository's view (`<main>`), carries the word "Health", and holds eight tiles.
    A tile is the element that holds its label and no other tile's label; its own text is what is checked.
    The page already has a "Health" card (CI lights) and a "Median lead time" caption, so the row is found by
    its eight labels, and the lead time label is the longer "Lead time per issue" (L3). The row heading
    ("Health" or "Retro health") is not pinned.
    Labels (case does not matter): "Review rounds per PR", "Red CI on main", "Pass timeouts", "Flakes",
    "Lead time per issue", "Open retro actions", "Lessons open", "Lessons enforced".
 3. The value of each tile is read from the NEWEST retro's facts:
      Review rounds per PR   mean of prs.items[].review_rounds
      Red CI on main         ci.red_runs_on_main / ci.runs, as a percentage (written like `30%`)
      Pass timeouts          passes.timeouts
      Flakes                 ci.flake_candidates
      Lead time              issues.lead_time_hours.median (hours; a unit may follow the number)
      Open retro actions     previous_retro.actions_open
      Lessons open           lessons.open      }  a `lessons` object {open, enforced} that the committed
      Lessons enforced       lessons.enforced  }  facts file holds (the collector does not write it today)
    A whole number is written without a decimal part (`12` or `12.0` both pass).
 4. The trend arrow compares the newest retro with the one before it, on the number as computed above, and
    says only which way the NUMBER moved, not whether that is good: up = `↑`, down = `↓`,
    flat = `→` (equal values). Exactly one of the three is in a tile with two or more retros.
 5. With one retro the tile shows the value and no arrow of the three; it shows `–` (en dash) in its
    place.
 6. A repository with no retro facts has no Health row: none of the eight labels is in its view. The page
    and every other repository still render.
 7. A private repository (with the token) has the same row with the same numbers and arrows. Nothing else
    of its facts is published: no title, no link (no `<a>`, no `href`, no URL), no issue or PR number or
    name, from any key, in any built file.

All values are synthetic. Titles that must not leak start with PRIV.
"""
# ruff: noqa: E501
from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_issue_6_dashboard import NOW, bare_env, write_json
from test_issue_45_repo_tabs import run_page, tabs_of, text, walk
from test_issue_169_retro_collect import full_world

PUB = "Shashkist/Learning_factory"   # first in the list: the host
PRIV = "acme/vault"
SOLO = "Shashkist/solo"              # one retro only
NONE = "Shashkist/newrepo"           # no retro facts yet
SHORT = {PUB: "Learning_factory", PRIV: "vault", SOLO: "solo", NONE: "newrepo"}
TOKEN_VAR = "FACTORY_PRIVATE_READ_TOKEN"
READ_TOKEN = "SENTINEL-READ-TOKEN-177a"   # not token-shaped, never a real secret

UP, DOWN, FLAT, NONE_MARK = "↑", "↓", "→", "–"

LABELS = {
    "rounds": "Review rounds per PR",
    "red": "Red CI on main",
    "timeouts": "Pass timeouts",
    "flakes": "Flakes",
    "lead": "Lead time per issue",
    "actions": "Open retro actions",
    "lopen": "Lessons open",
    "lenf": "Lessons enforced",
}

# One retro = (date, per-PR review rounds, red runs on main of 20 runs, pass timeouts, flake candidates,
# median lead time in hours, open retro actions, lessons open, lessons enforced); oldest first.
PUB_RETROS = [
    ("2026-11-10", [1, 1], 4, 0, 5, 20, 3, 2, 1),
    ("2026-11-17", [3, 3], 2, 3, 3, 10, 0, 5, 2),
    ("2026-11-24", [1, 3], 6, 3, 1, 12, 2, 4, 6),
]
# newest vs previous (not vs first): rounds 3 -> 2 down (first 1: up), red 10% -> 30% up, timeouts 3 -> 3 flat
# (first 0: up), flakes 3 -> 1 down, lead 10 -> 12 up (first 20: down), actions 0 -> 2 up (first 3: down),
# lessons open 5 -> 4 down (first 2: up), lessons enforced 2 -> 6 up.
PUB_EXPECT = {
    "rounds": ("2", DOWN), "red": ("30", UP), "timeouts": ("3", FLAT), "flakes": ("1", DOWN),
    "lead": ("12", UP), "actions": ("2", UP), "lopen": ("4", DOWN), "lenf": ("6", UP),
}

# PRIV: leak seeds sit in the newest retro (numbers are 904xx, titles start with PRIV).
PRIV_RETROS = [
    ("2026-11-12", [2, 2], 2, 7, 9, 40, 6, 1, 10),
    ("2026-11-19", [2, 2], 2, 5, 9, 50, 6, 1, 12),
    ("2026-11-26", [4, 4], 2, 6, 3, 45, 8, 1, 13),
]
PRIV_EXPECT = {
    "rounds": ("4", UP), "red": ("10", FLAT), "timeouts": ("6", UP), "flakes": ("3", DOWN),
    "lead": ("45", DOWN), "actions": ("8", UP), "lopen": ("1", FLAT), "lenf": ("13", UP),
}
SOLO_RETROS = [("2026-11-20", [3], 10, 4, 77, 31, 5, 8, 9)]
SOLO_EXPECT = {
    "rounds": "3", "red": "50", "timeouts": "4", "flakes": "77", "lead": "31", "actions": "5",
    "lopen": "8", "lenf": "9",
}

PRIV_STRINGS = ["PRIVDEBT-title-x1", "PRIVERROR-title-x2", "PRIVFLAKE-test-x3", "PRIVREPO-other-x4", "PRIVPR-x5"]
LEAK_NUMBER = re.compile(r"\b904\d\d\b")


# ---- the facts ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The facts of the real collector (the #169 world)."""
    w = full_world(tmp_path_factory.mktemp("collector"))
    proc = w.collect()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return w.facts()


def make_facts(tpl: dict[str, Any], repo: str, retro: tuple, private: bool = False) -> dict[str, Any]:
    date, rounds, red, timeouts, flakes, lead, actions, lopen, lenf = retro
    f = copy.deepcopy(tpl)
    f["repo"] = repo
    f["until"] = date
    f["since"] = "2026-11-01"
    item = copy.deepcopy(f["prs"]["items"][0])
    base = 90420 if private else 100
    f["prs"]["items"] = [{**item, "number": base + k, "review_rounds": r} for k, r in enumerate(rounds)]
    f["prs"]["merged"] = len(rounds)
    f["ci"]["runs"] = 20
    f["ci"]["runs_on_main"] = 20   # the 20 runs are the runs on main (#405, D147)
    f["ci"]["red_runs_on_main"] = red
    f["ci"]["flake_candidates"] = flakes
    f["passes"]["timeouts"] = timeouts
    f["issues"]["lead_time_hours"] = {"count": 3, "median": lead, "worst": lead + 5}
    f["previous_retro"]["actions_open"] = actions
    f["lessons"] = {"open": lopen, "enforced": lenf}
    if private and date == PRIV_RETROS[-1][0]:
        f["debt"] = {"max_age_days": 30, "open": 1, "over_age": [
            {"issue": 90411, "title": PRIV_STRINGS[0], "age_days": 40}]}
        f["errors"] = {"open": [{"issue": 90412, "title": PRIV_STRINGS[1], "age_days": 3, "count": 2}]}
        f["flaky"] = {"repo": repo, "tests": [{"test": PRIV_STRINGS[2], "flakes": 2, "issue": 90416}]}
        f["issues"]["closed_numbers"] = [90414]
        f["prs"]["items"][0]["number"] = 90413
        f["prs"]["items"][1]["number"] = 90417
        f["previous_retro"]["actions"] = [{
            "issue": 90415, "repo": PRIV_STRINGS[3], "state": "open",
            "verify_by": {"metric": "ci.runs", "op": ">", "value": 1, "current": 20, "met": True}}]
        f["previous_retro"]["report"] = PRIV_STRINGS[4] + ".md"
    return f


def write_repo(fx: Path, repo: str, retros: list[tuple], tpl: dict[str, Any], private: bool = False,
               reverse: bool = False) -> None:
    folder = fx / repo.replace("/", "__")
    (folder / "retros").mkdir(parents=True)
    order = list(reversed(retros)) if reverse else retros
    for retro in order:   # written newest first for PUB: the order of the files must not matter
        write_json(folder / "retros" / f"{retro[0]}.facts.json", make_facts(tpl, repo, retro, private))


def make_world(root: Path, tpl: dict[str, Any]) -> tuple[Path, Path]:
    fx = root / "fx"
    for r in SHORT:
        (fx / r.replace("/", "__")).mkdir(parents=True)
    write_repo(fx, PUB, PUB_RETROS, tpl, reverse=True)
    write_repo(fx, PRIV, PRIV_RETROS, tpl, private=True)
    write_repo(fx, SOLO, SOLO_RETROS, tpl)
    repos = root / "repos.yaml"
    repos.write_text(
        f"- repo: {PUB}\n  default: true\n  visibility: public\n"
        f"- repo: {PRIV}\n  default: false\n  visibility: private\n"
        f"- repo: {SOLO}\n  default: false\n  visibility: public\n"
        f"- repo: {NONE}\n  default: false\n  visibility: public\n", encoding="utf-8")
    return repos, fx


def build_site(root: Path, tpl: dict[str, Any], token: str | None) -> tuple[subprocess.CompletedProcess[str], Path]:
    repos, fx = make_world(root, tpl)
    out, cwd = root / "site", root / "cwd"
    cwd.mkdir()
    e = bare_env()
    if token:
        e[TOKEN_VAR] = token
    p = subprocess.run(
        [sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out", str(out),
         "--fixtures", str(fx), "--now", NOW],
        cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8", timeout=120)
    return p, out


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory, template: dict[str, Any]) -> Path:
    p, out = build_site(tmp_path_factory.mktemp("site"), template, READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    return out


@pytest.fixture(scope="module")
def site_no_token(tmp_path_factory: pytest.TempPathFactory, template: dict[str, Any]) -> Path:
    p, out = build_site(tmp_path_factory.mktemp("notoken"), template, None)
    assert p.returncode == 0, p.stdout + p.stderr
    return out


def all_text(out: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in sorted(out.rglob("*")) if f.is_file())


# ---- the page ----------------------------------------------------------------------------------------

def live_json() -> dict:
    return {"generated_at": "2026-11-24T11:59:30+00:00", "schema": 1, "runner": {"state": "idle"}, "issues": [],
            "agents": [], "workers": [], "crew": [], "log": []}


def page_of(tmp_path: Path, out: Path, repo: str) -> dict:
    snap = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    return run_page(tmp_path, snap, [{"now": NOW, "live": live_json()}], f"#/{SHORT[repo]}")[0]["page"]


@pytest.fixture(scope="module")
def pages(site: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    return {r: page_of(tmp_path_factory.mktemp("p" + SHORT[r]), site, r) for r in SHORT}


def main_of(page: dict) -> dict:
    mains = [n for n, _ in walk(page) if n["t"] == "main"]
    assert len(mains) == 1, "expected one <main>"
    return mains[0]


def has(n: Any, label: str) -> bool:
    return label.lower() in re.sub(r"\s+", " ", text(n)).lower()


def health_row(page: dict) -> dict:
    """The smallest element of the repository's view that holds all eight labels."""
    found = [(len(path), n) for n, path in walk(main_of(page)) if all(has(n, lb) for lb in LABELS.values())]
    assert found, "no Health row: no element of the view holds all eight tile labels"
    row = max(found, key=lambda x: x[0])[1]
    return row


def tile(page: dict, key: str) -> str:
    """The text of the highest element of the row that holds this label and no other tile's label."""
    row = health_row(page)
    others = [lb for k, lb in LABELS.items() if k != key]
    found = [(len(path), n) for n, path in walk(row)
             if n is not row and has(n, LABELS[key]) and not any(has(n, o) for o in others)]
    assert found, f"no tile for {LABELS[key]!r} inside the Health row"
    top = min(found, key=lambda x: x[0])[1]
    return re.sub(r"\s+", " ", text(top)).strip()


def number_in(s: str, value: str) -> bool:
    """The number as a whole token; a percentage may be written `30%` or `30 %`."""
    return re.search(rf"(?<![\d.]){re.escape(value)}(?:\.0)?(?![\d])", s) is not None


def arrows(s: str) -> set[str]:
    return {a for a in (UP, DOWN, FLAT) if a in s}


# ---- criterion 1: the page renders the tiles from the facts, with a trend arrow per metric --------------

@pytest.mark.parametrize("key", list(LABELS))
def test_c1_tile_shows_the_value_of_the_newest_retro(pages: dict, key: str) -> None:
    value = PUB_EXPECT[key][0]
    t = tile(pages[PUB], key)
    assert number_in(t, value), f"{LABELS[key]} tile {t!r} does not show {value}"
    if key == "red":
        assert re.search(r"30(?:\.0)?\s*%", t), f"red CI rate is a percentage: {t!r}"


@pytest.mark.parametrize("key", list(LABELS))
def test_c1_tile_arrow_is_computed_from_the_last_two_retros(pages: dict, key: str) -> None:
    want = PUB_EXPECT[key][1]
    t = tile(pages[PUB], key)
    assert arrows(t) == {want}, f"{LABELS[key]} tile {t!r}: expected only {want}"


def test_c1_the_row_is_called_health_and_has_eight_tiles(pages: dict) -> None:
    row = health_row(pages[PUB])
    assert all(has(row, lb) for lb in LABELS.values())


def test_c1_retros_are_ordered_by_date_not_by_file_order(pages: dict) -> None:
    # the PUB files are written newest first; the newest retro (2026-11-24) must still be the one shown
    assert number_in(tile(pages[PUB], "lenf"), "6")
    assert not number_in(tile(pages[PUB], "lenf"), "1")


def test_c1_a_single_retro_shows_the_value_and_no_arrow(pages: dict) -> None:
    for key, value in SOLO_EXPECT.items():
        t = tile(pages[SOLO], key)
        assert number_in(t, value), f"{LABELS[key]} tile {t!r} does not show {value}"
        assert not arrows(t), f"{LABELS[key]} tile {t!r} shows an arrow with one retro"
        assert NONE_MARK in t, f"{LABELS[key]} tile {t!r} shows no placeholder for the trend"


def test_c1_each_repository_shows_its_own_row(pages: dict) -> None:
    assert number_in(tile(pages[SOLO], "flakes"), "77")
    assert not number_in(tile(pages[PUB], "flakes"), "77")
    assert not number_in(tile(pages[PRIV], "flakes"), "77")
    assert number_in(tile(pages[PUB], "timeouts"), "3")
    assert number_in(tile(pages[PRIV], "timeouts"), "6")


# ---- criterion 2: a private repository's tile shows numbers only -----------------------------------------

@pytest.mark.parametrize("key", list(LABELS))
def test_c2_private_tile_shows_the_numbers_and_the_arrow(pages: dict, key: str) -> None:
    value, want = PRIV_EXPECT[key]
    t = tile(pages[PRIV], key)
    assert number_in(t, value), f"{LABELS[key]} tile {t!r} does not show {value}"
    assert arrows(t) == {want}, f"{LABELS[key]} tile {t!r}: expected only {want}"


def test_c2_private_row_has_no_link_and_no_url(pages: dict) -> None:
    row = health_row(pages[PRIV])
    for n, _ in walk(row):
        assert n["t"] != "a", "a link inside a private repository's Health row"
        assert "href" not in n["a"], f"href on <{n['t']}> in a private repository's Health row"
    assert not re.search(r"https?://|github\.com", text(row)), "a URL in a private repository's Health row"


def test_c2_private_row_holds_no_title_or_issue_name(pages: dict) -> None:
    body = text(main_of(pages[PRIV]))
    for s in PRIV_STRINGS:
        assert s not in body, f"{s!r} shows in the private repository's view"
    assert not LEAK_NUMBER.search(text(health_row(pages[PRIV]))), "an issue or PR number in the private row"
    assert not re.search(r"#\d{3,}", text(health_row(pages[PRIV]))), "an issue reference in the private row"


def test_c2_no_built_file_carries_a_private_title_or_number(site: Path) -> None:
    blob = all_text(site)
    for s in PRIV_STRINGS:
        assert s not in blob, f"{s!r} is in a published file"
    assert not LEAK_NUMBER.search(blob), "an issue or PR number of the private facts is in a published file"


def test_c2_without_the_token_nothing_of_the_private_facts_is_published(site_no_token: Path, tmp_path: Path) -> None:
    blob = all_text(site_no_token)
    for s in PRIV_STRINGS:
        assert s not in blob
    assert not LEAK_NUMBER.search(blob)
    page = page_of(tmp_path, site_no_token, PRIV)
    for s in PRIV_STRINGS:
        assert s not in text(page)
    body = text(main_of(page))
    assert not number_in(body, "13"), "the private numbers are shown without the read token"


# ---- no retro facts yet --------------------------------------------------------------------------------

def test_a_repository_without_facts_has_no_health_row(pages: dict) -> None:
    body = text(main_of(pages[NONE]))
    shown = [lb for lb in LABELS.values() if lb.lower() in re.sub(r"\s+", " ", body).lower()]
    assert not shown, f"tiles without facts: {shown}"


def test_a_repository_without_facts_does_not_break_the_page(pages: dict) -> None:
    names = [re.findall(r"[\w.-]+", text(t)) for t in tabs_of(pages[NONE])]
    for short in SHORT.values():
        assert any(short in w for w in names), f"tab {short} missing"
    assert number_in(tile(pages[PUB], "flakes"), "1")   # a neighbour still renders its row
