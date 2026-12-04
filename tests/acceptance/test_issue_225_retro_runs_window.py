"""Exam for #225: `retro collect` counts CI runs (and issues, PRs) beyond the 1000-item listing cap.

Spec: section 20 (Inputs: "the collector's numbers"); the key set and definitions are pinned in
test_issue_169_retro_collect.py. #225 adds, on top of them:

1. The runs of the WHOLE window are listed, within the 2-minute bound of #169: `ci.runs`,
   `ci.red_runs_on_main` and `ci.flake_candidates` cover every run of the window, also when the
   window holds more runs than one `gh run list --limit 1000` returns. How the tool lists is its
   own business (`gh run list --created` per day, `gh api --paginate .../actions/runs?created=`,
   a bigger `--limit`): the fake gh in fake_gh_retro_window.py answers each of those forms the way
   GitHub does, including GitHub's cap of 1000 results on a filtered listing, so a capped single
   listing is caught.
2. When a listing is capped anyway (one day holds more runs than a filtered listing can return),
   the facts carry `ci.runs_capped: true` and the Markdown table says so (a row
   `| ci.runs_capped | true |`). When every listing fitted, `ci.runs_capped` is `false`, written
   explicitly (not absent), and the table never says true.
3. The widened scope (comment of review round 1 of #224): the issue and PR lists have the same cap
   (one call, `--limit 1000`, newest created first), so an old issue closed in the window falls
   out once the repository holds more than 1000 issues. Criteria 1 and 2 apply to every list:
   the numbers derived from the issue and PR lists are counted in full, or a boolean fact whose
   key holds `capped` (outside `ci`, for example `issues.capped`) is true and the Markdown table
   says so. The name of that flag is left to the implementation.

Not pinned (choice of this exam): the per-branch run lists of `prs.items[].red_ci_rounds` are not
tested beyond the cap; "CI counts" is read as the window listing of `ci`. The value of
`red_ci_rounds` of an old merged PR is checked, because that PR must be listed at all.

The three worlds start from the state production is in: Learning Factory's history holds more
than 1000 runs in a week.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from helpers import env
from test_issue_12_claims import SITECUSTOMIZE

FAKE = Path(__file__).resolve().parent / "fake_gh_retro_window.py"
REPO = "Shashkist/factory"
SINCE = "2026-11-24"
TODAY = "2026-12-01"
TRUE_WORDS = ("true", "yes", "capped")


def run_rec(rid: int, sha: str, branch: str, conclusion: str, at: str) -> dict[str, Any]:
    return {
        "databaseId": rid, "workflowName": "CI", "headSha": sha, "headBranch": branch,
        "event": "push", "status": "completed", "conclusion": conclusion, "createdAt": at,
        "attempt": 1,
    }  # fmt: skip


def stamp(day: str, minute: int, second: int = 0) -> str:
    return f"2026-{day}T{minute // 60:02d}:{minute % 60:02d}:{second:02d}Z"


def fillers(days: list[str], per_day: int, step: int, first_id: int) -> list[dict[str, Any]]:
    out = []
    for d, day in enumerate(days):
        for i in range(per_day):
            rid = first_id + d * per_day + i
            out.append(run_rec(rid, f"fill-{rid}", "f/fill", "success", stamp(day, i * step)))
    return out


def special(rid: int, sha: str, branch: str, conclusion: str, day: str, minute: int) -> dict:
    return run_rec(rid, sha, branch, conclusion, stamp(day, minute, 30))


def in_window(runs: list[dict[str, Any]]) -> int:
    return sum(1 for r in runs if SINCE <= "2026-" + r["createdAt"][5:10] <= "2026-12-01")


WINDOW_DAYS = ["11-24", "11-25", "11-26", "11-27", "11-28", "11-29", "11-30", "12-01"]


def big_week_runs() -> list[dict[str, Any]]:
    """1280 runs in the window (160 a day), 200 older ones. The red and flaky runs of the OLDEST
    part of the window are the ones a newest-1000 listing loses."""
    runs = fillers(WINDOW_DAYS, 160, 8, 10_000)
    runs += fillers(["11-10", "11-12", "11-14", "11-16", "11-18"], 40, 30, 50_000)
    runs += [
        special(1, "m1", "main", "failure", "11-24", 180),
        special(2, "m1", "main", "success", "11-24", 240),
        special(3, "m2", "main", "failure", "11-24", 300),
        special(4, "m3", "f/x", "failure", "11-25", 180),
        special(5, "m3", "f/x", "success", "11-25", 240),
        special(6, "m4", "main", "failure", "11-29", 180),
        special(7, "m4", "main", "success", "11-29", 240),
        special(8, "old1", "main", "failure", "11-20", 180),
        special(9, "old1", "main", "success", "11-20", 240),
    ]
    return runs


def heavy_day_runs() -> list[dict[str, Any]]:
    """One day (26 Nov) holds 1100 runs: more than any filtered listing returns."""
    runs = fillers(["11-26"], 1100, 1, 10_000)
    runs += [
        special(1, "h1", "main", "failure", "11-24", 180),
        special(2, "h1", "main", "success", "11-24", 240),
        special(3, "h2", "main", "failure", "11-28", 180),
    ]
    return runs


def small_runs() -> list[dict[str, Any]]:
    return [
        special(1, "s1", "main", "failure", "11-25", 100),
        special(2, "s1", "main", "success", "11-25", 160),
        special(3, "s2", "main", "failure", "11-26", 100),
        special(4, "s3", "f/y", "success", "11-26", 200),
        special(5, "s4", "main", "success", "11-10", 100),
    ]


def issue_rec(n: int, state: str, created: str, closed: str | None, updated: str,
              labels: list[str] | None = None, body: str = "",
              comments: list[dict[str, str]] | None = None,
              events: list[dict[str, Any]] | None = None) -> dict[str, Any]:  # fmt: skip
    return {
        "number": n, "title": f"Issue {n}", "state": state, "labels": labels or [],
        "createdAt": created, "closedAt": closed, "updatedAt": updated, "body": body,
        "comments": comments or [], "events": events or [],
    }  # fmt: skip


def pr_rec(n: int, head: str, created: str, merged: str,
           comments: list[dict[str, str]] | None = None) -> dict[str, Any]:  # fmt: skip
    return {
        "number": n, "title": f"PR {n}", "state": "MERGED", "headRefName": head, "body": "",
        "createdAt": created, "mergedAt": merged, "closedAt": merged, "updatedAt": merged,
        "comments": comments or [],
    }  # fmt: skip


CLAIM = '<!-- pulsesign-issue-claim\n{"session": "s1", "branch": "f/7-x"}\n-->\nClaimed by s1'


def old_item_issues() -> list[dict[str, Any]]:
    """Three issues created in January and 1100 closed ones created in November: the three old
    ones are beyond the newest 1000 by creation."""
    needs = "status:needs-owner"
    out = [
        issue_rec(7, "closed", "2026-01-05T00:00:00Z", "2026-11-26T10:00:00Z",
                  "2026-11-26T10:00:00Z",
                  comments=[{"body": CLAIM, "createdAt": "2026-11-26T04:00:00Z"}]),
        issue_rec(8, "open", "2026-01-06T00:00:00Z", None, "2026-11-30T00:00:00Z",
                  labels=[needs],
                  events=[{"event": "labeled", "label": {"name": needs},
                           "created_at": "2026-11-30T00:00:00Z"}]),
        issue_rec(9, "open", "2026-01-07T00:00:00Z", None, "2026-01-07T00:00:00Z",
                  labels=["type:error"], body="Count: 5"),
        issue_rec(10, "closed", "2026-11-27T00:00:00Z", "2026-11-28T00:00:00Z",
                  "2026-11-28T00:00:00Z"),
    ]  # fmt: skip
    for i in range(1100):
        made = f"2026-11-01T{(i // 60) % 24:02d}:{i % 60:02d}:00Z"
        out.append(issue_rec(1000 + i, "closed", made, "2026-11-02T05:00:00Z",
                             "2026-11-02T05:00:00Z"))  # fmt: skip
    return out


def old_item_prs() -> list[dict[str, Any]]:
    rounds = [
        {"body": "Review round 1: CHANGES at a1", "createdAt": "2026-11-26T08:00:00Z"},
        {"body": "Review round 2: APPROVE at a2", "createdAt": "2026-11-27T08:00:00Z"},
    ]
    out = [
        pr_rec(200, "f/old-pr", "2026-01-10T00:00:00Z", "2026-11-27T12:00:00Z", rounds),
        pr_rec(201, "f/new-pr", "2026-11-27T00:00:00Z", "2026-11-28T12:00:00Z"),
    ]
    for i in range(1100):
        made = f"2026-11-01T{(i // 60) % 24:02d}:{i % 60:02d}:00Z"
        out.append(pr_rec(3000 + i, f"f/fill-{i}", made, "2026-11-02T06:00:00Z"))
    return out


def old_item_runs() -> list[dict[str, Any]]:
    return [
        special(1, "o1", "f/old-pr", "failure", "11-25", 100),
        special(2, "o2", "f/old-pr", "success", "11-26", 100),
        special(3, "o3", "main", "success", "11-27", 100),
    ]


class World:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.cwd = base / "work"
        (self.cwd / ".factory").mkdir(parents=True)
        (self.cwd / ".factory" / "factory.yaml").write_text(
            'methodology: "0.1"\nowner_files:\n  decisions: docs/factory/DECISIONS.md\n'
            "  owner: docs/factory/OWNER.md\n",
            encoding="utf-8",
        )
        (base / "home").mkdir()
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        self.state_path = base / "state.json"
        self.calls_path = base / "calls.log"
        self.out = base / "out"
        self.elapsed = 0.0

    def set_repo(self, issues: list, prs: list, runs: list) -> None:
        repo = {"issues": issues, "prs": prs, "runs": runs, "jobs": {}}
        self.state_path.write_text(json.dumps({"repos": {REPO: repo}}), encoding="utf-8")
        self.calls_path.write_text("", encoding="utf-8")

    def collect(self) -> subprocess.CompletedProcess[str]:
        home = str(self.base / "home")
        e = env({
            "FAKE_GH_STATE": str(self.state_path),
            "FAKE_GH_CALLS": str(self.calls_path),
            "HOME": home,
            "USERPROFILE": home,
            "LF_PROGRESS_FILE": str(self.base / "progress.jsonl"),
        })  # fmt: skip
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        argv = [sys.executable, "-m", "factory_tools", "retro", "collect", "--repo", REPO,
                "--since", SINCE, "--today", TODAY, "--out", str(self.out)]  # fmt: skip
        t0 = time.monotonic()
        proc = subprocess.run(argv, cwd=self.cwd, env=e, capture_output=True, text=True,
                              timeout=300)  # fmt: skip
        self.elapsed = time.monotonic() - t0
        return proc

    def facts(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads((self.out / "retro-facts.json").read_text("utf-8"))
        return data

    def table(self) -> dict[str, str]:
        rows = {}
        for ln in (self.out / "retro-facts.md").read_text("utf-8").splitlines():
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) == 2:
                rows[cells[0]] = cells[1]
        return rows

    def calls(self) -> list[list[str]]:
        text = self.calls_path.read_text("utf-8")
        return [json.loads(ln) for ln in text.splitlines() if ln.strip()]


class Outcome:
    def __init__(self, world: World, facts: dict[str, Any]) -> None:
        self.world = world
        self.facts = facts
        self.table = world.table()
        self.elapsed = world.elapsed
        self.calls = world.calls()


def build(base: Path, issues: list, prs: list, runs: list) -> Outcome:
    w = World(base)
    w.set_repo(issues, prs, runs)
    proc = w.collect()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return Outcome(w, w.facts())


@pytest.fixture(scope="module")
def big_week(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    return build(tmp_path_factory.mktemp("big"), [], [], big_week_runs())


@pytest.fixture(scope="module")
def heavy_day(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    return build(tmp_path_factory.mktemp("heavy"), [], [], heavy_day_runs())


@pytest.fixture(scope="module")
def old_items(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    return build(
        tmp_path_factory.mktemp("old"), old_item_issues(), old_item_prs(), old_item_runs()
    )


@pytest.fixture(scope="module")
def small(tmp_path_factory: pytest.TempPathFactory) -> Outcome:
    return build(tmp_path_factory.mktemp("small"), [], [], small_runs())


def capped_flags(node: Any, prefix: str = "") -> list[str]:
    """Dotted paths of the boolean facts named `...capped...` that are true."""
    out: list[str] = []
    if isinstance(node, dict):
        for k in sorted(node):
            out += capped_flags(node[k], f"{prefix}{k}.")
    elif node is True and "capped" in prefix[:-1].rsplit(".", 1)[-1]:
        out.append(prefix[:-1])
    return out


def says_true(table: dict[str, str], path: str) -> bool:
    return any(w in table.get(path, "").lower() for w in TRUE_WORDS)


def list_flag_ok(out: Outcome) -> bool:
    """The issue and PR lists are flagged as capped (outside ci) and the table says so."""
    flags = [p for p in capped_flags(out.facts) if not p.startswith("ci.")]
    return bool(flags) and all(says_true(out.table, p) for p in flags)


# --- criterion 1: the whole window is listed, also beyond 1000 runs ---


def test_runs_of_the_whole_window_are_counted_beyond_one_thousand(big_week: Outcome) -> None:
    total = in_window(big_week_runs())
    assert total > 1000
    assert big_week.facts["ci"]["runs"] == total


def test_red_runs_on_main_cover_the_whole_window(big_week: Outcome) -> None:
    # m1, m2 on the first day (beyond the newest 1000) and m4 on 29 Nov; old1 is before the window
    assert big_week.facts["ci"]["red_runs_on_main"] == 3


def test_flake_candidates_cover_the_whole_window(big_week: Outcome) -> None:
    # (CI, m1), (CI, m3) in the oldest part of the window and (CI, m4); old1 is before the window
    assert big_week.facts["ci"]["flake_candidates"] == 3


def test_window_counts_come_with_the_markdown_numbers(big_week: Outcome) -> None:
    rows = big_week.table
    assert rows.get("ci.runs") == str(in_window(big_week_runs()))
    assert rows.get("ci.red_runs_on_main") == "3"
    assert rows.get("ci.flake_candidates") == "3"


def test_job_reads_stay_at_the_newest_fifty_runs(big_week: Outcome) -> None:
    views = [c for c in big_week.calls if c[:2] == ["run", "view"]]
    assert len(views) <= 50
    assert big_week.facts["ci"]["slowest_jobs_runs"] == 50


def test_whole_window_listing_stays_inside_two_minutes(big_week: Outcome) -> None:
    assert big_week.elapsed < 120, f"collect took {big_week.elapsed:.0f} s"


# --- criterion 2: the flag ---


def test_runs_capped_is_false_when_every_listing_fits(big_week: Outcome) -> None:
    # 1280 runs in the window, at most 160 a day: nothing was cut off
    assert big_week.facts["ci"].get("runs_capped") is False
    assert not says_true(big_week.table, "ci.runs_capped")


def test_runs_capped_is_false_in_a_small_window(small: Outcome) -> None:
    ci = small.facts["ci"]
    assert ci.get("runs_capped") is False
    assert not says_true(small.table, "ci.runs_capped")
    assert capped_flags(small.facts) == []
    assert (ci["runs"], ci["red_runs_on_main"], ci["flake_candidates"]) == (4, 2, 1)


def test_a_day_beyond_the_cap_is_counted_in_full_or_flagged(heavy_day: Outcome) -> None:
    ci = heavy_day.facts["ci"]
    total = in_window(heavy_day_runs())
    assert total == 1103
    if ci.get("runs_capped") is True:
        assert ci["runs"] <= total
    else:
        assert ci.get("runs_capped") is False
        assert ci["runs"] == total, "runs were cut off at the listing cap and nothing says so"
        assert ci["red_runs_on_main"] == 2
        assert ci["flake_candidates"] == 1


def test_a_capped_listing_says_so_in_the_markdown_table(heavy_day: Outcome) -> None:
    ci = heavy_day.facts["ci"]
    if ci.get("runs_capped") is True:
        assert says_true(heavy_day.table, "ci.runs_capped"), heavy_day.table
    else:
        assert ci["runs"] == in_window(heavy_day_runs())
        assert not says_true(heavy_day.table, "ci.runs_capped")


def test_a_capped_listing_still_counts_what_it_read(heavy_day: Outcome) -> None:
    ci = heavy_day.facts["ci"]
    assert ci["runs"] >= 1000
    assert ci["runs"] <= in_window(heavy_day_runs())


# --- criterion 3: the issue and PR lists have the same cap ---


def test_old_issue_closed_in_the_window_is_counted_or_the_list_is_flagged(
    old_items: Outcome,
) -> None:
    issues = old_items.facts["issues"]
    exact = issues["closed_numbers"] == [7, 10] and issues["closed"] == 2
    assert exact or list_flag_ok(old_items), (issues, old_items.facts)
    if exact:
        lead = issues["lead_time_hours"]
        assert (lead["count"], lead["median"]) == (1, 6.0)


def test_old_open_issue_with_the_needs_owner_label_is_counted_or_flagged(
    old_items: Outcome,
) -> None:
    days = old_items.facts["needs_owner"]["issue_days"]
    assert abs(days - 2.0) < 0.02 or list_flag_ok(old_items), old_items.facts["needs_owner"]


def test_old_open_error_issue_is_listed_or_flagged(old_items: Outcome) -> None:
    rows = old_items.facts["errors"]["open"]
    assert [r["issue"] for r in rows] == [9] or list_flag_ok(old_items), rows


def test_old_pr_merged_in_the_window_is_counted_or_the_list_is_flagged(
    old_items: Outcome,
) -> None:
    prs = old_items.facts["prs"]
    numbers = sorted(i["number"] for i in prs["items"])
    exact = numbers == [200, 201] and prs["merged"] == 2
    assert exact or list_flag_ok(old_items), prs
    if exact:
        by = {i["number"]: i for i in prs["items"]}
        assert by[200]["review_rounds"] == 2
        assert by[200]["red_ci_rounds"] == 1
        assert by[201]["red_ci_rounds"] == 0


def test_a_flag_on_the_lists_shows_in_the_markdown_table(old_items: Outcome) -> None:
    for path in capped_flags(old_items.facts):
        assert says_true(old_items.table, path), (path, old_items.table)


def test_ci_is_not_flagged_when_only_the_issue_and_pr_lists_are_big(old_items: Outcome) -> None:
    ci = old_items.facts["ci"]
    assert ci.get("runs_capped") is False
    assert ci["runs"] == 3
    assert not says_true(old_items.table, "ci.runs_capped")
