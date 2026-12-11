"""Exam for #446: flaky scan follow-ups 3 (review of #289). Spec: section 20, item 4.

The readings are fixed by D140 and D156 (docs/factory/DECISIONS.md). The interface contract the
implementation builds to:

1. `retro collect`: `ci.flake_candidates` counts a (workflowName, headSha) pair when
   (D156, criterion 1) a run of it with attempt n > 1 ended `success`, the attempt n - 1 of that
   same run ended `failure`, and no run of the pair created LATER ended `failure`. A later run of
   the pair that is green, cancelled or still running does not cancel it. The red-then-green rule
   of D140 stays (a `failure` run and a LATER `success` run of the pair count, with no attempts
   call needed). A pair is counted once.
2. (D156, criterion 2) The attempt before a green re-run is read with
   `gh api repos/<repo>/actions/runs/<id>/attempts/<n-1>` (its `conclusion`); a green re-run of
   an attempt that passed or was cancelled is not a candidate. When that attempt cannot be read
   the pair still counts and ONE stderr line names the run id (exit 0).
3. `flaky scan` and `retro collect` list the runs of a window with one shared helper: the same
   `run list --created <day> --limit 1000` calls for the same window, 8 days at a time, merged by
   run id. The scan keeps its refusal on top (a full day: exit 4, `truncated`); the collector does
   not refuse (`ci.runs_capped`).
4. `retro report init --flaky FILE` whose top level is not a JSON object, or an object without
   `tests`: exit 2 and the line the older usage error prints
   (`retro report init: cannot use --flaky <FILE>: tests is not a list of objects`).
5. The unused `filler()` of the #171 exam is removed (the cases of that file are unchanged).

Mutation check, per case: each test says in a comment `Refuses:` which wrong implementation it
catches. The fake `gh` (fake_gh_446.py) stands on the #171 and #225 fakes; it times the run
listings, answers the attempts API from a table, and can list one run on two days.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import test_issue_171_flaky_scan as t171
import test_issue_225_retro_runs_window as t225
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE
from test_issue_171_flaky_scan import REPO, Hist, z
from test_issue_289_flaky_followups2 import day_filler, rec

WRAP = Path(__file__).resolve().parent / "fake_gh_446.py"
SRC = ROOT / "src" / "factory_tools"
FLAKY_FAKE = Path(__file__).resolve().parent / "fake_gh_flaky.py"
WINDOW_FAKE = Path(__file__).resolve().parent / "fake_gh_retro_window.py"


def fake_env(base: Path, under: Path, **extra: str) -> dict[str, str]:
    home = str(base / "home")
    e = env({
        "HOME": home,
        "USERPROFILE": home,
        "LF_PROGRESS_FILE": str(base / "progress.jsonl"),
        "FAKE_GH_BASE": str(under),
        "FAKE_GH_LOG": str(base / "timed.log"),
        **extra,
    })  # fmt: skip
    return e


def reads(log: Path) -> list[dict[str, Any]]:
    if not log.exists():
        return []
    return [json.loads(ln) for ln in log.read_text("utf-8").splitlines() if ln.strip()]


def listings(log: Path) -> list[dict[str, Any]]:
    return [c for c in reads(log) if c["args"][:2] == ["run", "list"] and "--created" in c["args"]]


def option(call: list[str], name: str) -> str:
    return call[call.index(name) + 1]


def peak(calls: list[dict[str, Any]]) -> int:
    """The most calls that were under way at the same moment."""
    moments = sorted([(c["start"], 1) for c in calls] + [(c["end"], -1) for c in calls],
                     key=lambda m: (m[0], m[1]))  # fmt: skip
    now = most = 0
    for _, step in moments:
        now += step
        most = max(most, now)
    return most


def attempt_paths(log: Path) -> list[str]:
    out = []
    for c in reads(log):
        if c["args"][:1] == ["api"]:
            out += [a.strip("/") for a in c["args"] if "/attempts/" in a]
    return out


# --- the two worlds, over the wrapping fake ---


class Scan(t171.World):
    """The #171 world, its `gh` the timing fake over the #171 fake."""

    def __init__(self, base: Path) -> None:
        super().__init__(base)
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(WRAP)), encoding="utf-8"
        )
        self.extra: dict[str, str] = {}
        self.log = base / "timed.log"

    def tool(self, *argv: str) -> subprocess.CompletedProcess[str]:
        e = fake_env(self.base, FLAKY_FAKE, FAKE_GH_STATE=str(self.state_path), **self.extra)
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", *argv],
            cwd=self.cwd, env=e, capture_output=True, text=True, timeout=300,
        )  # fmt: skip

    def between(self, since: str, today: str) -> subprocess.CompletedProcess[str]:
        return self.tool(
            "flaky", "scan", "--since", since, "--repo", REPO, "--today", today,
            "--json", str(self.result_path),
        )  # fmt: skip


class Collect(t225.World):
    """The #225 world, its `gh` the timing fake over the #225 fake."""

    def __init__(self, base: Path) -> None:
        super().__init__(base)
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(WRAP)), encoding="utf-8"
        )
        self.extra: dict[str, str] = {}
        self.log = base / "timed.log"

    def over(self, runs: list[dict[str, Any]], **tables: dict[str, Any]) -> None:
        """The repository's runs, and the JSON tables the fake reads (attempts, spill)."""
        self.set_repo([], [], runs)
        for name, table in tables.items():
            path = self.base / f"{name}.json"
            path.write_text(json.dumps(table), encoding="utf-8")
            self.extra[f"FAKE_GH_{name.upper()}"] = str(path)

    def window(self, since: str, today: str) -> subprocess.CompletedProcess[str]:
        e = fake_env(self.base, WINDOW_FAKE, FAKE_GH_STATE=str(self.state_path),
                     FAKE_GH_CALLS=str(self.calls_path), **self.extra)  # fmt: skip
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        argv = [sys.executable, "-m", "factory_tools", "retro", "collect", "--repo", REPO,
                "--since", since, "--today", today, "--out", str(self.out)]  # fmt: skip
        return subprocess.run(
            argv, cwd=self.cwd, env=e, capture_output=True, text=True, timeout=300
        )


def collect(
    base: Path,
    runs: list[dict[str, Any]],
    attempts: dict[str, dict[str, str]] | None = None,
    since: str = "2026-11-24",
    today: str = "2026-12-01",
) -> tuple[Collect, subprocess.CompletedProcess[str]]:
    w = Collect(base)
    w.over(runs, attempts=attempts or {})
    p = w.window(since, today)
    assert p.returncode == 0, p.stdout + p.stderr
    return w, p


# --- criteria 1 and 2: which re-runs are flake candidates (D156) ---

FAILED = {"1": "failure"}

CASES = {
    # the attempts API decides (criterion 2)
    "a green re-run of an attempt that failed": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=2)], {"1": FAILED}, 1),
    "a green re-run of an attempt that passed": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=2)], {"1": {"1": "success"}}, 0),
    "a green re-run of an attempt that was cancelled": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=2)], {"1": {"1": "cancelled"}}, 0),
    "a third attempt after a failed second one": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=3)],
        {"1": {"1": "cancelled", "2": "failure"}}, 1),
    "a third attempt after a passed second one (the first failed)": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=3)],
        {"1": {"1": "failure", "2": "success"}}, 0),
    # a pair with a passed earlier run
    "a pass and a later re-run that passed again": (
        [rec(1, "CI", "s1", "success", "11-25", "09:00"),
         rec(2, "CI", "s1", "success", "11-25", "10:00", attempt=2)],
        {"2": {"1": "success"}}, 0),
    # criterion 1: a later run that is not red does not cancel the candidate
    "a later green run of the pair": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         rec(2, "CI", "s1", "success", "11-25", "11:00")], {"1": FAILED}, 1),
    "a later cancelled run of the pair": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         rec(2, "CI", "s1", "cancelled", "11-25", "11:00")], {"1": FAILED}, 1),
    "a later run of the pair that is still running": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         {**rec(2, "CI", "s1", "success", "11-25", "11:00"), "conclusion": "",
          "status": "in_progress"}], {"1": FAILED}, 1),
    "a later failed run of the pair": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         rec(2, "CI", "s1", "failure", "11-25", "11:00")], {"1": FAILED}, 0),
    "a later green run, then a later failed one": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         rec(2, "CI", "s1", "success", "11-25", "11:00"),
         rec(3, "CI", "s1", "failure", "11-25", "12:00")], {"1": FAILED}, 0),
    # the red-then-green rule of D140 stays
    "a failure and a later green run": (
        [rec(1, "CI", "s1", "failure", "11-25", "09:00"),
         rec(2, "CI", "s1", "success", "11-25", "10:00")], {}, 1),
    "a failure and a later green re-run of a passed attempt": (
        [rec(1, "CI", "s1", "failure", "11-25", "09:00"),
         rec(2, "CI", "s1", "success", "11-25", "10:00", attempt=2)],
        {"2": {"1": "success"}}, 1),
    "both routes to one pair count it once": (
        [rec(1, "CI", "s1", "failure", "11-25", "09:00"),
         rec(2, "CI", "s1", "success", "11-25", "10:00", attempt=2)],
        {"2": FAILED}, 1),
    "a success that came before the failure": (
        [rec(1, "CI", "s1", "success", "11-25", "09:00"),
         rec(2, "CI", "s1", "failure", "11-25", "10:00")], {}, 0),
    # pairs are (workflow, SHA)
    "two workflows on one SHA, each re-run after a failure": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=2),
         rec(2, "Docs", "s1", "success", "11-25", attempt=2)],
        {"1": FAILED, "2": FAILED}, 2),
    "a re-run of a failed attempt, a later failure on another SHA": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         rec(2, "CI", "s2", "failure", "11-25", "11:00")], {"1": FAILED}, 1),
}  # fmt: skip


@pytest.mark.parametrize("case", list(CASES))
def test_flake_candidates_follow_d156(tmp_path: Path, case: str) -> None:
    # Refuses: counting every green re-run (the passed, cancelled and third-attempt-after-pass
    # cases), reading attempt 1 where attempt n - 1 is asked, a later green, cancelled or running
    # run that cancels the candidate (criterion 1), a later failure that does not, dropping the
    # red-then-green rule, counting a pair twice, and a key that is not (workflow, SHA).
    runs, attempts, expected = CASES[case]
    w, _ = collect(tmp_path, runs, attempts)
    assert w.facts()["ci"]["flake_candidates"] == expected
    assert w.table()["ci.flake_candidates"] == str(expected)


def test_the_attempt_before_the_green_one_is_read_with_the_attempts_api(tmp_path: Path) -> None:
    # Refuses: no attempts call at all, a call for every run of the window (runs 6 and 7 passed
    # first time or failed), a call for attempt n instead of n - 1, or for attempt 1 only.
    runs = [
        rec(5, "CI", "s1", "success", "11-25", "10:00", attempt=3),
        rec(6, "CI", "s2", "success", "11-25", "10:00"),
        rec(7, "CI", "s3", "failure", "11-25", "10:00"),
    ]
    w, _ = collect(tmp_path, runs, {"5": {"1": "cancelled", "2": "failure"}})
    assert attempt_paths(w.log) == [f"repos/{REPO}/actions/runs/5/attempts/2"]
    assert w.facts()["ci"]["flake_candidates"] == 1


def test_a_red_then_green_pair_needs_no_attempts_call(tmp_path: Path) -> None:
    # Refuses: reading the attempts of runs of attempt 1 (the listing already shows them), and
    # an attempts read for a pair that counts anyway is not pinned (only the runs of attempt 1).
    runs = [rec(1, "CI", "s1", "failure", "11-25", "09:00"),
            rec(2, "CI", "s1", "success", "11-25", "10:00")]  # fmt: skip
    w, _ = collect(tmp_path, runs)
    assert attempt_paths(w.log) == []
    assert w.facts()["ci"]["flake_candidates"] == 1


def test_an_unreadable_attempt_counts_the_pair_and_names_the_run_on_stderr(tmp_path: Path) -> None:
    # Refuses: dropping the pair (count 0), a traceback or a non-zero exit, no stderr line, a line
    # that does not name the run, and the same line twice.
    w, p = collect(tmp_path, [rec(777001, "CI", "s1", "success", "11-25", attempt=2)], {})
    assert w.facts()["ci"]["flake_candidates"] == 1
    assert "Traceback" not in p.stderr
    named = [ln for ln in p.stderr.splitlines() if "777001" in ln]
    assert len(named) == 1, p.stderr


def test_every_unreadable_attempt_gets_its_own_line_and_readable_ones_none(tmp_path: Path) -> None:
    # Refuses: one summary line for all runs, a line for a run whose attempt was read, a count that
    # takes the readable passed attempt (777003) for a candidate.
    runs = [
        rec(777001, "CI", "s1", "success", "11-25", attempt=2),
        rec(777002, "CI", "s2", "success", "11-25", attempt=2),
        rec(777003, "CI", "s3", "success", "11-25", attempt=2),
        rec(777004, "CI", "s4", "success", "11-25", attempt=2),
    ]
    attempts = {"777002": {"1": "failure"}, "777003": {"1": "success"}}
    w, p = collect(tmp_path, runs, attempts)
    assert w.facts()["ci"]["flake_candidates"] == 3  # 777001 and 777004 unread, 777002 failed
    for rid, lines in (("777001", 1), ("777004", 1), ("777002", 0), ("777003", 0)):
        assert len([ln for ln in p.stderr.splitlines() if rid in ln]) == lines, (rid, p.stderr)


def test_an_unreadable_attempt_of_a_pair_with_a_later_failure_is_still_cancelled(
    tmp_path: Path,
) -> None:
    # Refuses: an unknown that overrides the later-failure rule: the pair is not a candidate.
    runs = [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
            rec(2, "CI", "s1", "failure", "11-25", "11:00")]  # fmt: skip
    w, _ = collect(tmp_path, runs, {})
    assert w.facts()["ci"]["flake_candidates"] == 0


def test_a_rerun_of_a_failed_attempt_counts_only_once_the_window_reaches_its_day(
    tmp_path: Path,
) -> None:
    # Time passes: the re-run is on 1 Dec. Refuses: a count that ignores `--today`, and an
    # attempts read for a run outside the window.
    runs = [rec(1, "CI", "s1", "success", "12-01", attempt=2)]
    before, _ = collect(tmp_path / "before", runs, {"1": FAILED}, today="2026-11-30")
    assert before.facts()["ci"]["flake_candidates"] == 0
    assert attempt_paths(before.log) == []
    after, _ = collect(tmp_path / "after", runs, {"1": FAILED}, today="2026-12-01")
    assert after.facts()["ci"]["flake_candidates"] == 1


# --- criterion 3: one shared run-listing helper ---


def test_the_scan_and_the_collector_ask_gh_for_the_same_listings(tmp_path: Path) -> None:
    # Refuses: two listing loops that drifted apart: a different set of days, a different
    # limit, or a listing that is not one call per day.
    scan = Scan(tmp_path / "scan")
    scan.set_repo(Hist())
    assert scan.between("2026-11-24", "2026-11-30").returncode == 0
    w, _ = collect(tmp_path / "collect", [], since="2026-11-24", today="2026-11-30")
    both = {}
    for name, log in (("scan", scan.log), ("collect", w.log)):
        both[name] = sorted((option(c["args"], "--created"), option(c["args"], "--limit"))
                            for c in listings(log))  # fmt: skip
    days = [f"2026-11-{d}" for d in range(24, 31)]
    assert both["scan"] == both["collect"] == [(d, "1000") for d in days]


def test_the_two_run_listings_are_one_helper_in_the_source() -> None:
    # Refuses: a copy of the listing in each command: after the refactor exactly one module of
    # the tool still builds a `gh run list --created` call (the two commands call the helper).
    holders = sorted(p.name for p in SRC.rglob("*.py") if '"--created"' in p.read_text("utf-8"))
    assert len(holders) == 1, holders


WIDE = ("2026-11-10", "2026-11-26")  # 17 days: two full waves of 8 and one day over


def test_the_scan_lists_8_days_at_a_time(tmp_path: Path) -> None:
    # Refuses: a serial scan (one day at a time), a pool of another size (peak 4 or 17), and a
    # scan that is not parallel at all.
    w = Scan(tmp_path)
    w.set_repo(Hist())
    w.extra["FAKE_GH_DELAY"] = "1.5"
    assert w.between(*WIDE).returncode == 0
    calls = listings(w.log)
    assert len(calls) == 17
    assert peak(calls) == 8


def test_the_collector_lists_8_days_at_a_time(tmp_path: Path) -> None:
    # Refuses: a collector that left the shared helper's pool (serial, or a pool of another size).
    w = Collect(tmp_path)
    w.over([])
    w.extra["FAKE_GH_DELAY"] = "1.5"
    p = w.window(*WIDE)
    assert p.returncode == 0, p.stdout + p.stderr
    calls = listings(w.log)
    assert len(calls) == 17
    assert peak(calls) == 8


def test_a_run_listed_on_two_days_is_merged_by_id_in_the_collector(tmp_path: Path) -> None:
    # Refuses: concatenating the day listings (run 1 counted twice: ci.runs 3 instead of 2).
    runs = [rec(1, "CI", "s1", "failure", "11-24", "23:59"),
            rec(2, "CI", "s1", "success", "11-25", "00:01")]  # fmt: skip
    w = Collect(tmp_path)
    w.over(runs, spill={"2026-11-25": [runs[0]]})
    p = w.window("2026-11-24", "2026-12-01")
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.facts()["ci"]["runs"] == 2
    assert w.facts()["ci"]["flake_candidates"] == 1


def test_a_run_listed_on_two_days_is_merged_by_id_in_the_scan(tmp_path: Path) -> None:
    # Refuses: a scan that groups the failing run twice (two flakes of one failure and one pass).
    h = Hist()
    h.add(101, "CI", "a1", "f/x", z("11-24", "23:59"), test="failure")
    h.add(102, "CI", "a1", "f/x", z("11-25", "00:01"), test="success")
    w = Scan(tmp_path)
    w.set_repo(h)
    spill = tmp_path / "spill.json"
    spill.write_text(json.dumps({"2026-11-25": [h.runs[0]]}), encoding="utf-8")
    w.extra["FAKE_GH_SPILL"] = str(spill)
    assert w.between("2026-11-22", "2026-11-28").returncode == 0
    t = {x["test"]: x for x in w.result()["tests"]}["CI / test"]
    assert t["flakes"] == 1
    assert sorted(t["runs"]) == [101, 102]


def test_the_scan_still_refuses_a_full_day_and_the_collector_does_not(tmp_path: Path) -> None:
    # Refuses: moving the refusal into the shared helper (the collector would stop with no facts),
    # and a scan that lost it. The scan names the day; the collector reports `runs_capped`.
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-24")
    day_filler(h, "11-26", 1000, 10_000)
    scan = Scan(tmp_path / "scan")
    scan.set_repo(h)
    p = scan.between("2026-11-24", "2026-11-30")
    assert p.returncode == 4, p.stdout + p.stderr
    assert "truncated" in p.stderr.lower() and "2026-11-26" in p.stderr
    assert scan.writes() == []
    w, _ = collect(tmp_path / "collect", h.runs, since="2026-11-24", today="2026-11-30")
    assert w.facts()["ci"]["runs_capped"] is True
    assert w.facts()["ci"]["runs"] == 1002


# --- criterion 4: the top level of a --flaky file ---

TOPS = {
    "an empty list": [],
    "a list of objects": [{"test": "CI / test", "flakes": 2}],
    "a string": "CI / test",
    "a number": 5,
    "null": None,
    "true": True,
    "an object without tests": {"repo": REPO, "since": "2026-11-20", "until": t171.TODAY},
    "an empty object": {},
}


def init_with(base: Path, top: Any) -> tuple[Path, Path, subprocess.CompletedProcess[str]]:
    w = t171.World(base)
    facts = base / "facts.json"
    facts.write_text(json.dumps({"since": "2026-11-20", "until": t171.TODAY}), encoding="utf-8")
    flaky = base / "flaky.json"
    flaky.write_text(json.dumps(top), encoding="utf-8")
    p = w.tool(
        "retro", "report", "init", "--repo", REPO, "--date", t171.TODAY,
        "--facts", str(facts), "--flaky", str(flaky),
    )  # fmt: skip
    return w.cwd, flaky, p


@pytest.mark.parametrize("name", list(TOPS))
def test_a_flaky_file_that_is_not_an_object_with_tests_is_a_usage_error(
    tmp_path: Path, name: str
) -> None:
    # Refuses: accepting a list or scalar (a traceback on `.get`, or a report that says "no flaky
    # tests"), accepting an object without `tests` as a clean scan, another message than the
    # older usage line, a second line, and a report written anyway.
    cwd, flaky, p = init_with(tmp_path, TOPS[name])
    assert p.returncode == 2, p.stdout + p.stderr
    assert "Traceback" not in p.stderr
    assert p.stderr.strip() == (
        f"retro report init: cannot use --flaky {flaky}: tests is not a list of objects"
    )
    assert p.stdout.strip() == ""
    assert list(cwd.rglob("*.md")) == []


def test_an_object_with_a_list_of_tests_is_still_accepted(tmp_path: Path) -> None:
    # Refuses: a validation that rejects the scan's own result (control of the cases above).
    clean = {"repo": REPO, "since": "2026-11-20", "until": t171.TODAY, "tests": []}
    _, _, p = init_with(tmp_path, clean)
    assert p.returncode == 0, p.stdout + p.stderr


# --- criterion 5: the unused filler() of the #171 exam is gone ---


def test_the_171_exam_has_no_unused_filler_helper() -> None:
    # Refuses: leaving the helper; and removing the cases that use `one_day_filler`.
    text = (Path(__file__).resolve().parent / "test_issue_171_flaky_scan.py").read_text("utf-8")
    assert not re.search(r"^def filler\(", text, re.M)
    assert re.search(r"^def one_day_filler\(", text, re.M)
