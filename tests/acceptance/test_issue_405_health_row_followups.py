"""Issue #405: follow-ups of the dashboard Health row (review of #402, D128).

Spec: section 20 (the collector's facts committed beside each retro report for the dashboard, #177) and
D128 with its amendments.

How the exam drives it: the real builder (`python -m factory_tools.dashboard build`). Fixture mode
(`--fixtures`) for the file-name and denominator cases; live mode (no `--fixtures`, a fake `gh` on every
`gh` call, as #164 does) for the retros folder choice and the listing errors. The real collector
(`factory-tools retro collect`, the #169 world) makes the `ci.runs_on_main` fact. Only the Health tile
values in snapshot.json (`repos[<repo>]["health"]["tiles"][<key>]["value"|"trend"]`, as #177's
builder writes them) and stderr are read.

DECISIONS (the manager's calls on the points the issue leaves open; the implementer follows these)

 1. Criterion 1. Without `owner_files.decisions` in the profile the dashboard reads the retros folder
    beside the `OwnerFiles` default decisions file, which is `.factory/retros`, the folder
    `factory-tools retro` writes to; it does not read `docs/factory/retros` first. With
    `owner_files.decisions` set it reads the folder beside that file.
 2. Criterion 2. A listing error that is a 404 prints nothing. Any other listing error (rate limit,
    auth) prints exactly one stderr line, and it names the repository. The build still succeeds.
 3. Criterion 3. A facts file whose name has an impossible date is ignored (the rule of
    `retro._reports`: `date.fromisoformat`). For one date, `<date>-<k>` with a larger k is newer; the bare
    `<date>.facts.json` is k=1 and sorts before `<date>-2`; between the bare name and `-1` of the same
    date the bare name is the newer one (deterministic whatever order the listing comes in).
 4. Criterion 4. The collector adds `ci.runs_on_main` (runs of the default branch in the window, any
    status). The red CI tile divides `ci.red_runs_on_main` by `ci.runs_on_main` when the facts have it
    and by `ci.runs` when they do not (older facts).

All values are synthetic.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import env
from test_issue_6_dashboard import NOW, bare_env
from test_issue_147_private_repos import SITECUSTOMIZE
from test_issue_169_retro_collect import full_world, run, z

REPO = "o/a"
TOKEN_VAR = "FACTORY_PRIVATE_READ_TOKEN"


# ---- the facts -----------------------------------------------------------------------------------------

def facts(timeouts: int | None = None, red: int | None = None, runs: int | None = None,
          on_main: int | None = None) -> dict[str, Any]:
    ci: dict[str, Any] = {}
    if red is not None:
        ci["red_runs_on_main"] = red
    if runs is not None:
        ci["runs"] = runs
    if on_main is not None:
        ci["runs_on_main"] = on_main
    doc: dict[str, Any] = {"ci": ci}
    if timeouts is not None:
        doc["passes"] = {"timeouts": timeouts}
    return doc


def tile(snap: dict[str, Any], key: str) -> dict[str, Any] | None:
    health = snap["repos"][REPO].get("health")
    return None if health is None else health["tiles"][key]


# ---- fixture mode (names and denominators) ---------------------------------------------------------------

def build_fixtures(root: Path, files: dict[str, dict[str, Any]]) -> dict[str, Any]:
    fx = root / "fx"
    folder = fx / REPO.replace("/", "__") / "retros"
    folder.mkdir(parents=True)
    for name, doc in files.items():
        (folder / name).write_text(json.dumps(doc), encoding="utf-8")
    repos = root / "repos.yaml"
    repos.write_text(f"- repo: {REPO}\n  default: true\n  visibility: public\n", encoding="utf-8")
    cwd = root / "cwd"
    cwd.mkdir()
    p = subprocess.run(
        [sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out",
         str(root / "site"), "--fixtures", str(fx), "--now", NOW],
        cwd=cwd, env=bare_env(), capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    return json.loads((root / "site" / "snapshot.json").read_text(encoding="utf-8"))


# ---- live mode (a fake gh) ---------------------------------------------------------------------------------

FAKE_GH = '''\
import json
import os
import sys

args = sys.argv[1:]
data = json.load(open(os.environ["FAKE_GH_DATA"], encoding="utf-8"))
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\\n")


def fail(msg):
    sys.stderr.write(msg + "\\n")
    sys.exit(1)


def opt(*names):
    for i, a in enumerate(args):
        if a in names and i + 1 < len(args):
            return args[i + 1]
    return None


if args[:1] == ["api"]:
    path = next((a.lstrip("/") for a in args[1:] if a.lstrip("/").startswith("repos/")), "")
    marker = "/contents/"
    if marker not in path:
        fail("HTTP 404: Not Found")
    rel = path.split(marker, 1)[1]
    files = data["files"]
    if rel == ".factory/factory.yaml":
        if data["profile"] is None:
            fail(data["not_found"])
        print(data["profile"])
    elif rel in ("docs/factory/DECISIONS.md", "docs/factory/OWNER.md"):
        print("")
    elif rel in data["errors"]:
        fail(data["errors"][rel])
    elif rel in files:
        print(files[rel])
    else:
        names = [p.rsplit("/", 1)[1] for p in files if p.rsplit("/", 1)[0] == rel]
        if not names:
            fail(data["not_found"])
        if data["reverse"]:
            names.reverse()
        print(json.dumps([{"name": n, "type": "file"} for n in names]))
elif args[:2] == ["repo", "view"]:
    full = {"visibility": "PUBLIC", "isPrivate": False, "private": False,
            "defaultBranchRef": {"name": "main"}}
    jq = opt("--jq", "-q")
    if jq:
        key = jq.strip(". ")
        print(str(full.get(key, full)).lower() if key in ("isPrivate", "private") else full.get(key, json.dumps(full)))
    else:
        want = (opt("--json") or "").split(",")
        print(json.dumps({k: v for k, v in full.items() if k in want} or full))
elif args[:2] == ["issue", "view"]:
    print(json.dumps({"comments": []}))
else:
    print("[]")
'''


def build_live(root: Path, *, profile: str | None, files: dict[str, dict[str, Any]],
               errors: dict[str, str] | None = None, reverse: bool = False,
               not_found: str = "HTTP 404: Not Found") -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    """The real build against a fake gh. `files` maps a repository path to a facts document."""
    fake = root / "fake_gh.py"
    fake.write_text(FAKE_GH, encoding="utf-8")
    data = root / "data.json"
    data.write_text(json.dumps({
        "profile": profile, "files": {k: json.dumps(v) for k, v in files.items()},
        "errors": errors or {}, "reverse": reverse, "not_found": not_found}), encoding="utf-8")
    site = root / "site_py"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
    repos = root / "list.yaml"
    repos.write_text(f"- repo: {REPO}\n  default: true\n  visibility: public\n", encoding="utf-8")
    e = env({"FAKE_GH_DATA": str(data), "FAKE_GH_LOG": str(root / "calls.jsonl"),
             "HOME": str(root), "USERPROFILE": str(root)})
    e.pop(TOKEN_VAR, None)
    e["PYTHONPATH"] = str(site) + os.pathsep + e["PYTHONPATH"]
    cwd = root / "cwd"
    cwd.mkdir()
    p = subprocess.run(
        [sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out",
         str(root / "site"), "--now", NOW],
        cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8", timeout=180)
    snap_path = root / "site" / "snapshot.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else {}
    return p, snap


NO_DECISIONS = 'methodology: "0.1"\nowner_files:\n  owner: docs/factory/OWNER.md\n'
EMPTY_PROFILE = 'methodology: "0.1"\n'
SET_DECISIONS = 'methodology: "0.1"\nowner_files:\n  decisions: docs/custom/DEC.md\n'
DOCS_DECISIONS = 'methodology: "0.1"\nowner_files:\n  decisions: docs/factory/DECISIONS.md\n'

NEW = ".factory/retros/2026-12-01.facts.json"
OLD = "docs/factory/retros/2026-12-01.facts.json"
CUSTOM = "docs/custom/retros/2026-12-01.facts.json"


def live_timeouts(tmp_path: Path, **kw: Any) -> tuple[subprocess.CompletedProcess[str], Any]:
    p, snap = build_live(tmp_path, **kw)
    assert p.returncode == 0, p.stdout + p.stderr
    t = tile(snap, "timeouts")
    return p, None if t is None else t["value"]


# ---- criterion 1: the dashboard reads the folder the retro command writes to ----------------------------

@pytest.mark.parametrize("profile", [NO_DECISIONS, EMPTY_PROFILE], ids=["owner-key-only", "empty-profile"])
def test_c1_without_owner_files_decisions_the_retro_writers_folder_wins_over_docs_factory(
        tmp_path: Path, profile: str) -> None:
    # stale facts in docs/factory/retros (3), the writer's folder holds the fresh ones (7)
    _, value = live_timeouts(tmp_path, profile=profile, files={OLD: facts(3), NEW: facts(7)})
    assert value == 7, f"the retro command writes .factory/retros; the dashboard showed {value}"


def test_c1_without_owner_files_decisions_the_writers_folder_alone_is_read(tmp_path: Path) -> None:
    _, value = live_timeouts(tmp_path, profile=NO_DECISIONS, files={NEW: facts(7)})
    assert value == 7


def test_c1_without_owner_files_decisions_a_repository_with_only_docs_factory_retros_still_shows_them(
        tmp_path: Path) -> None:
    # the older default stays a fallback: nothing in .factory/retros, so the other folder is read
    _, value = live_timeouts(tmp_path, profile=NO_DECISIONS, files={OLD: facts(3)})
    assert value == 3


def test_c1_with_owner_files_decisions_set_the_folder_beside_that_file_is_read(tmp_path: Path) -> None:
    _, value = live_timeouts(
        tmp_path, profile=SET_DECISIONS, files={OLD: facts(3), NEW: facts(7), CUSTOM: facts(5)})
    assert value == 5


def test_c1_with_decisions_in_docs_factory_that_folder_is_read_not_the_writers_default(tmp_path: Path) -> None:
    # a profile that sets the key keeps the folder beside it: docs/factory/retros, as today
    _, value = live_timeouts(tmp_path, profile=DOCS_DECISIONS, files={OLD: facts(3), NEW: facts(7)})
    assert value == 3


def test_c1_without_a_profile_the_facts_are_still_found(tmp_path: Path) -> None:
    _, value = live_timeouts(tmp_path, profile=None, files={OLD: facts(3)})
    assert value == 3


# ---- criterion 2: listing errors ------------------------------------------------------------------------

LISTING_ERRORS = [
    pytest.param("HTTP 403: API rate limit exceeded for user ID 1. (HTTP 403)", id="rate-limit"),
    pytest.param("HTTP 401: Bad credentials (HTTP 401)", id="auth"),
]
NOT_FOUND = [
    pytest.param("HTTP 404: Not Found", id="404-http-first"),
    pytest.param("gh: Not Found (HTTP 404)", id="404-gh-style"),
]


def stderr_lines(p: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln for ln in p.stderr.splitlines() if ln.strip()]


@pytest.mark.parametrize("message", NOT_FOUND)
def test_c2_a_404_listing_prints_nothing(tmp_path: Path, message: str) -> None:
    p, snap = build_live(tmp_path, profile=SET_DECISIONS, files={}, not_found=message)
    assert p.returncode == 0, p.stdout + p.stderr
    assert stderr_lines(p) == [], f"a 404 is the normal 'no retros yet' case: {p.stderr!r}"
    assert snap["repos"][REPO].get("health") is None


@pytest.mark.parametrize("message", NOT_FOUND)
def test_c2_a_404_in_both_default_folders_prints_nothing(tmp_path: Path, message: str) -> None:
    p, snap = build_live(tmp_path, profile=NO_DECISIONS, files={}, not_found=message)
    assert p.returncode == 0, p.stdout + p.stderr
    assert stderr_lines(p) == [], p.stderr
    assert snap["repos"][REPO].get("health") is None


@pytest.mark.parametrize("message", LISTING_ERRORS)
def test_c2_a_non_404_listing_error_prints_one_line_naming_the_repository(tmp_path: Path, message: str) -> None:
    p, snap = build_live(tmp_path, profile=SET_DECISIONS, files={},
                         errors={"docs/custom/retros": message})
    assert p.returncode == 0, "the dashboard still builds: " + p.stdout + p.stderr
    lines = stderr_lines(p)
    assert len(lines) == 1, f"expected one stderr line, got {lines!r}"
    assert REPO in lines[0], f"the line does not name the repository: {lines[0]!r}"
    assert snap["repos"][REPO].get("health") is None


@pytest.mark.parametrize("message", LISTING_ERRORS)
@pytest.mark.parametrize("failing", [".factory/retros", "docs/factory/retros"])
def test_c2_one_failing_default_folder_and_one_missing_one_print_one_line(
        tmp_path: Path, message: str, failing: str) -> None:
    p, _ = build_live(tmp_path, profile=NO_DECISIONS, files={}, errors={failing: message})
    assert p.returncode == 0, p.stdout + p.stderr
    lines = stderr_lines(p)
    assert len(lines) == 1, f"expected one stderr line, got {lines!r}"
    assert REPO in lines[0]


def test_c2_a_listing_error_in_one_folder_does_not_hide_facts_found_in_the_other(tmp_path: Path) -> None:
    p, snap = build_live(
        tmp_path, profile=NO_DECISIONS, files={OLD: facts(3)},
        errors={".factory/retros": "HTTP 403: API rate limit exceeded (HTTP 403)"})
    assert p.returncode == 0, p.stdout + p.stderr
    assert tile(snap, "timeouts")["value"] == 3


# ---- criterion 3: impossible dates, and ties --------------------------------------------------------------

# each sorts after the valid names used below (2025-12-xx), so a reader that accepts it shows it as the newest
IMPOSSIBLE = ["2026-13-40", "2026-02-30", "2026-00-10", "2026-12-00", "2027-02-29", "2026-12-32"]


def timeouts_of(snap: dict[str, Any]) -> tuple[Any, Any]:
    t = tile(snap, "timeouts")
    assert t is not None, "no Health row"
    return t["value"], t["trend"]


def test_c3_valid_names_are_read_and_the_newest_wins(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2025-12-01.facts.json": facts(1), "2025-12-02.facts.json": facts(2)})
    assert timeouts_of(snap) == (2, "up")


@pytest.mark.parametrize("bad", IMPOSSIBLE)
def test_c3_a_name_with_an_impossible_date_is_ignored(tmp_path: Path, bad: str) -> None:
    snap = build_fixtures(tmp_path, {
        "2025-12-01.facts.json": facts(1), "2025-12-02.facts.json": facts(2), f"{bad}.facts.json": facts(99)})
    assert timeouts_of(snap) == (2, "up"), f"{bad}.facts.json was read as the newest retro"


@pytest.mark.parametrize("bad", ["2026-13-40-2", "2026-02-30-3"])
def test_c3_an_impossible_date_with_a_number_suffix_is_ignored(tmp_path: Path, bad: str) -> None:
    snap = build_fixtures(tmp_path, {
        "2025-12-01.facts.json": facts(1), "2025-12-02.facts.json": facts(2), f"{bad}.facts.json": facts(99)})
    assert timeouts_of(snap) == (2, "up")


def test_c3_a_leap_day_is_a_date(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {
        "2028-01-01.facts.json": facts(1), "2028-02-29.facts.json": facts(5), "2029-02-29.facts.json": facts(99)})
    assert timeouts_of(snap) == (5, "up")


def test_c3_with_only_impossible_names_there_is_no_health_row(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-13-40.facts.json": facts(99), "2026-02-30.facts.json": facts(98)})
    assert snap["repos"][REPO].get("health") is None


def test_c3_an_impossible_name_is_ignored_in_a_live_listing_too(tmp_path: Path) -> None:
    folder = ".factory/retros/"
    _, value = live_timeouts(tmp_path, profile=SET_DECISIONS.replace("docs/custom", ".factory"), files={
        folder + "2025-12-01.facts.json": facts(1), folder + "2025-12-02.facts.json": facts(2),
        folder + "2026-13-40.facts.json": facts(99)})
    assert value == 2


def test_c3_for_one_date_a_larger_suffix_is_newer(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {
        "2026-12-05.facts.json": facts(1), "2026-12-05-2.facts.json": facts(2),
        "2026-12-05-10.facts.json": facts(10), "2026-12-04.facts.json": facts(50)})
    assert timeouts_of(snap) == (10, "up")   # newest -10 against -2


def test_c3_the_bare_name_is_one_and_sorts_before_the_second(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-12-05.facts.json": facts(1), "2026-12-05-2.facts.json": facts(2)})
    assert timeouts_of(snap) == (2, "up")


@pytest.mark.parametrize("reverse", [False, True], ids=["listing-asc", "listing-desc"])
def test_c3_the_bare_name_beats_dash_one_of_the_same_date_whatever_the_listing_order(
        tmp_path: Path, reverse: bool) -> None:
    folder = ".factory/retros/"
    p, snap = build_live(
        tmp_path, profile=SET_DECISIONS.replace("docs/custom", ".factory"), reverse=reverse,
        files={folder + "2026-12-05.facts.json": facts(4), folder + "2026-12-05-1.facts.json": facts(8)})
    assert p.returncode == 0, p.stdout + p.stderr
    # the bare name is the newer of the two: newest 4 against the previous 8
    assert timeouts_of(snap) == (4, "down")


def test_c3_the_bare_name_beats_dash_one_in_fixture_mode(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-12-05-1.facts.json": facts(8), "2026-12-05.facts.json": facts(4)})
    assert timeouts_of(snap) == (4, "down")


# ---- criterion 4: the red CI denominator -----------------------------------------------------------------

def red_of(snap: dict[str, Any]) -> tuple[Any, Any]:
    t = tile(snap, "red")
    assert t is not None, "no Health row"
    return t["value"], t["trend"]


def test_c4_the_tile_divides_red_runs_on_main_by_runs_on_main_when_the_facts_have_it(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-12-01.facts.json": facts(red=5, runs=100, on_main=20)})
    assert red_of(snap)[0] == 25.0, "5 red of 20 runs on main is 25%, not 5 of all 100 runs"


def test_c4_older_facts_without_runs_on_main_still_divide_by_runs(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-12-01.facts.json": facts(red=5, runs=100)})
    assert red_of(snap)[0] == 5.0


def test_c4_runs_on_main_alone_is_enough(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-12-01.facts.json": facts(red=5, on_main=20)})
    assert red_of(snap)[0] == 25.0


def test_c4_no_runs_on_main_is_a_missing_value_not_a_crash(tmp_path: Path) -> None:
    snap = build_fixtures(tmp_path, {"2026-12-01.facts.json": facts(timeouts=1, red=0, runs=10, on_main=0)})
    assert red_of(snap)[0] is None, "no run on main: the rate cannot be told"


def test_c4_the_trend_compares_the_main_only_rates(tmp_path: Path) -> None:
    # older retro (no runs_on_main): 10 of 100 = 10%; newer: 5 of 10 on main = 50% (all-runs rate would be 5%, down)
    snap = build_fixtures(tmp_path, {
        "2026-12-01.facts.json": facts(red=10, runs=100),
        "2026-12-08.facts.json": facts(red=5, runs=100, on_main=10)})
    assert red_of(snap) == (50.0, "up")


# ---- criterion 4: the collector writes the main-only run count ---------------------------------------------

def collected(base: Path, extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    w = full_world(base)
    if extra:
        data = json.loads(w.state_path.read_text(encoding="utf-8"))
        data["repos"][next(iter(data["repos"]))]["runs"] += extra
        w.state_path.write_text(json.dumps(data), encoding="utf-8")
    proc = w.collect()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return w.facts()


def test_c4_the_collector_keeps_the_existing_run_counts(tmp_path: Path) -> None:
    ci = collected(tmp_path)["ci"]
    assert (ci["runs"], ci["red_runs_on_main"]) == (12, 3)


def test_c4_the_collector_counts_the_runs_on_the_default_branch_in_the_window(tmp_path: Path) -> None:
    # the #169 world: 12 runs in the window, 6 of them on main (ids 1-4, 12, 13); run 11 is older
    ci = collected(tmp_path)["ci"]
    assert ci["runs_on_main"] == 6


def test_c4_the_collector_counts_uncompleted_runs_on_main_and_leaves_other_branches_out(tmp_path: Path) -> None:
    running = {**run(14, "sha-z", "main", "", z("11-27", "12:00")), "status": "in_progress", "conclusion": None}
    other = {**run(15, "sha-y", "f/3-c", "", z("11-27", "12:30")), "status": "in_progress", "conclusion": None}
    ci = collected(tmp_path, [running, other])["ci"]
    assert ci["runs"] == 14
    assert ci["runs_on_main"] == 7
