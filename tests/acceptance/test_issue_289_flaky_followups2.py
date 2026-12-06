"""Exam for #289: flaky scan follow-ups 2 (review of #171). Spec: section 20, item 4.

The readings are fixed by D140 (docs/factory/DECISIONS.md). The interface contract the
implementation builds to:

1. `retro collect`: `ci.flake_candidates` counts distinct (workflowName, headSha) pairs with a
   `failure` run and a LATER `success` run (as before, #169), plus every pair whose LATEST run is a
   re-run (`attempt` > 1) that ended `success`: its earlier attempt is read as the failure, as the
   scan's candidate groups do. A pair is counted once. A run record without an `attempt` field
   reads attempt 1, so the #169 and #225 counts do not change. The run listing asks `gh` for the
   field: the `--json` list of every `run list --created` call names `attempt` (the real `gh`
   prints only the fields it is asked for).
2. `factory-tools flaky scan` lists the runs of the window in day-sized slices: ONE
   `gh run list --created <YYYY-MM-DD>` call per UTC day from `--since` to `--today`, both days
   included, each with `--limit 1000`, and no other `run list` call. A slice that comes back full
   (1000 runs) makes the scan refuse: exit 4, a stderr line with the word `truncated` that names
   that day, no write (no `issue create`, no `would open` line). Any other day, however busy, is a
   verdict: a 7-day window of about 300 runs a day gives exit 0. Runs of one SHA on two days are one
   history (the slices are merged before grouping). A day outside the window is never listed.
3. `plugin/skills/retro/SKILL.md` and its OpenCode copy: the `--dry-run` step lists `flaky scan`
   among the commands that take `--dry-run`; step 2 mentions the `flaky:` issues the scan opens.
4. The retro role (plugin and OpenCode copy): passes `--flaky` to `retro report init` only when
   this run's scan exited 0 or 1; on exit 4 item 4 of the report says "no verdict" with the
   scan's reason; passes the `until` of retro-facts.json as `--today` to the scan.
5. `retro report init --flaky FILE` with a `tests` that is not a list of objects: exit 2, ONE
   stderr line naming `--flaky`, no traceback, no report written.
6. D140 exists, with its seven readings.

Mutation check, per case: each test says in a comment `Refuses:` which wrong implementation it
catches. Cases about dates move the clock (`--today`) to show the window is read from it. Every
fake-setup shape (run records, the `--flaky` file, the facts file) is replayed through the real
tool in the cases themselves: the end-to-end cases at the bottom feed real `retro collect` output
to the real scan and to `retro report init`.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import test_issue_225_retro_runs_window as t225
from helpers import ROOT, env
from test_issue_171_flaky_scan import (
    REPO,
    ROLE_FILES,
    SCAN_RESULT,
    TODAY,
    Hist,
    World,
    created,
    rerun_history,
    z,
)

SKILLS = (
    ROOT / "plugin" / "skills" / "retro" / "SKILL.md",
    ROOT / "plugin" / "opencode" / ".opencode" / "skills" / "retro" / "SKILL.md",
)
DECISIONS = ROOT / "docs" / "factory" / "DECISIONS.md"
COPIES = ["plugin", "opencode"]


# --- the scan: day slices ---


class Scan(World):
    """A #171 world whose scan window can be moved."""

    def between(self, since: str, today: str, *extra: str) -> subprocess.CompletedProcess[str]:
        self.proc = self.tool(
            "flaky", "scan", "--since", since, "--repo", REPO, "--today", today,
            "--json", str(self.result_path), *extra,
        )  # fmt: skip
        return self.proc


def day_filler(h: Hist, day: str, count: int, first_id: int, tag: str = "d") -> None:
    """`count` green runs of one UTC day (`MM-DD`), each on its own SHA, minute by minute."""
    for k in range(count):
        at = f"2026-{day}T{k // 60:02d}:{k % 60:02d}:00Z"
        h.add(first_id + k, "Docs", f"{tag}{day}-{k}", "main", at, x="success")


def week_history() -> Hist:
    """Seven days (24 to 30 Nov) of 300 runs a day, two CI / test flakes among them."""
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-24")
    h.pair(103, "CI", "test", "a2", "f/y", "11-27")
    for n, day in enumerate(["11-24", "11-25", "11-26", "11-27", "11-28", "11-29", "11-30"]):
        day_filler(h, day, 300, 10_000 + n * 1000)
    return h


WEEK = ["2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28", "2026-11-29",
        "2026-11-30"]  # fmt: skip


def listings(w: World) -> list[list[str]]:
    return [c for c in w.calls() if c[:2] == ["run", "list"]]


def opt(call: list[str], name: str) -> str:
    return call[call.index(name) + 1]


def test_a_seven_day_window_of_300_runs_a_day_gives_a_verdict(tmp_path: Path) -> None:
    # Refuses: one `>=since` listing capped at 1000 (2100 runs are in the window), a slice
    # listing without --limit 1000 (the default 20 runs a day hides the flakes), and any refusal
    # when no single day is full.
    w = Scan(tmp_path)
    w.set_repo(week_history())
    p = w.between("2026-11-24", "2026-11-30")
    assert p.returncode == 0, p.stdout + p.stderr
    assert "truncated" not in p.stderr.lower()
    t = w.by_test()["CI / test"]
    assert t["flakes"] == 2 and {101, 102, 103, 104} <= set(t["runs"])
    assert "flaky: CI / test" in created(w)


def test_the_scan_makes_one_run_list_call_per_day_each_with_limit_1000(tmp_path: Path) -> None:
    # Refuses: a single listing, a missing day (the first or the last), a day listed twice, a
    # listing of a day outside the window, a slice without `--limit 1000`, a `--created` that is
    # a range or a datetime instead of one whole day.
    w = Scan(tmp_path)
    w.set_repo(week_history())
    assert w.between("2026-11-24", "2026-11-30").returncode == 0
    calls = listings(w)
    assert all("--created" in c for c in calls), calls
    assert sorted(opt(c, "--created") for c in calls) == WEEK
    for c in calls:
        assert "--limit" in c and int(opt(c, "--limit")) == 1000, c


def test_a_single_full_day_refuses_and_names_the_day(tmp_path: Path) -> None:
    # Refuses: a verdict from a day that comes back full, a refusal that does not name the day
    # (or names all days), a refusal that still writes an issue or prints `would open`.
    h = week_history()
    day_filler(h, "11-26", 1200, 50_000, "full")  # 26 Nov holds more than a listing returns
    w = Scan(tmp_path)
    w.set_repo(h)
    p = w.between("2026-11-24", "2026-11-30")
    assert p.returncode == 4, p.stdout + p.stderr
    assert "truncated" in p.stderr.lower()
    assert "2026-11-26" in p.stderr
    for other in ("2026-11-25", "2026-11-27"):
        assert other not in p.stderr, p.stderr
    assert w.writes() == []
    assert w.flaky_issues() == []
    assert "would open" not in p.stdout and "opened" not in p.stdout


def test_a_day_of_exactly_1000_runs_is_full_and_refuses(tmp_path: Path) -> None:
    # Refuses: a `>` instead of `>=` against the limit: 1000 returned runs may be the first
    # 1000 of more, so the scan cannot give a verdict.
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-24")
    day_filler(h, "11-26", 1000, 10_000)
    w = Scan(tmp_path)
    w.set_repo(h)
    p = w.between("2026-11-24", "2026-11-30")
    assert p.returncode == 4, p.stdout + p.stderr
    assert "truncated" in p.stderr.lower() and "2026-11-26" in p.stderr
    assert w.writes() == []


def test_a_day_of_999_runs_is_a_verdict(tmp_path: Path) -> None:
    # Refuses: a refusal threshold below the cap (for example 900 runs a day).
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-24")
    h.pair(103, "CI", "test", "a2", "f/y", "11-25")
    day_filler(h, "11-26", 999, 10_000)
    w = Scan(tmp_path)
    w.set_repo(h)
    p = w.between("2026-11-24", "2026-11-30")
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.by_test()["CI / test"]["flakes"] == 2


@pytest.mark.parametrize("day", ["11-10", "12-05"], ids=["before the window", "after the window"])
def test_a_full_day_outside_the_window_is_never_listed(tmp_path: Path, day: str) -> None:
    # Refuses: a listing that reaches outside `since..today` (a `>=since` listing sees the busy
    # day after the window and refuses), and a slice loop that is wider than the window.
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-24")
    h.pair(103, "CI", "test", "a2", "f/y", "11-25")
    day_filler(h, day, 1200, 10_000)
    w = Scan(tmp_path)
    w.set_repo(h)
    p = w.between("2026-11-24", "2026-11-30")
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.by_test()["CI / test"]["flakes"] == 2
    assert f"2026-{day}" not in [opt(c, "--created") for c in listings(w)]


def test_a_sha_that_fails_late_on_one_day_and_passes_early_on_the_next_is_one_flake(
    tmp_path: Path,
) -> None:
    # Refuses: grouping runs per slice (the two runs of the SHA sit in two different listings).
    h = Hist()
    h.add(101, "CI", "a1", "f/x", z("11-25", "23:50"), test="failure")
    h.add(102, "CI", "a1", "f/x", z("11-26", "00:10"), test="success")
    h.pair(103, "CI", "test", "a2", "f/y", "11-28")
    w = Scan(tmp_path)
    w.set_repo(h)
    p = w.between("2026-11-24", "2026-11-30")
    assert p.returncode == 0, p.stdout + p.stderr
    t = w.by_test()["CI / test"]
    assert t["flakes"] == 2 and {101, 102} <= set(t["runs"])


def test_the_window_end_moves_the_slices_and_the_verdict_with_the_clock(tmp_path: Path) -> None:
    # Time passes: the second flake of CI / test is on 27 Nov. Refuses: slices (or a window)
    # that ignore `--today`: the first scan would list 27 Nov and count both flakes, or the second
    # would not list it.
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-25")
    h.pair(103, "CI", "test", "a2", "f/y", "11-27")
    w = Scan(tmp_path)
    w.set_repo(h)
    assert w.between("2026-11-22", "2026-11-26").returncode == 0
    first = [opt(c, "--created") for c in listings(w)]
    assert sorted(first) == ["2026-11-22", "2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26"]
    assert w.by_test()["CI / test"]["flakes"] == 1
    assert w.flaky_issues() == []
    seen = len(w.calls())
    assert w.between("2026-11-22", "2026-11-27").returncode == 0
    second = [opt(c, "--created") for c in listings(w)[len(first) :]]
    assert "2026-11-27" in second and len(second) == 6
    assert w.by_test()["CI / test"]["flakes"] == 2
    assert "flaky: CI / test" in created(w)
    assert len(w.calls()) > seen


# --- retro collect: an attempt-aware ci.flake_candidates ---


class Collect(t225.World):
    """The #225 world with a window that can be moved."""

    def window(self, since: str, today: str) -> subprocess.CompletedProcess[str]:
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
                "--since", since, "--today", today, "--out", str(self.out)]  # fmt: skip
        return subprocess.run(
            argv, cwd=self.cwd, env=e, capture_output=True, text=True, timeout=300
        )


def rec(
    rid: int, wf: str, sha: str, concl: str, day: str, hm: str = "10:00", attempt: int | None = 1
) -> dict[str, Any]:
    run = t225.run_rec(rid, sha, "f/x", concl, z(day, hm))
    run["workflowName"] = wf
    if attempt is None:
        del run["attempt"]  # a run record from a source that does not know re-runs
    else:
        run["attempt"] = attempt
    return run


def gather(
    base: Path, runs: list[dict[str, Any]], since: str = "2026-11-24", today: str = "2026-12-01"
) -> Collect:
    w = Collect(base)
    w.set_repo([], [], runs)
    p = w.window(since, today)
    assert p.returncode == 0, p.stdout + p.stderr
    return w


CANDIDATE_CASES = {
    "a re-run that turned green": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=2)], 1),
    "a run that passed on its third attempt": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=3)], 1),
    "a failure and its re-run that turned green are one candidate": (
        [rec(1, "CI", "s1", "failure", "11-25", "09:00"),
         rec(2, "CI", "s1", "success", "11-25", "10:00", attempt=2)], 1),
    "a pass and a later re-run that passed": (
        [rec(1, "CI", "s1", "success", "11-25", "09:00"),
         rec(2, "CI", "s1", "success", "11-25", "10:00", attempt=2)], 1),
    "two workflows on one SHA, each re-run green, are two": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=2),
         rec(2, "Docs", "s1", "success", "11-25", attempt=2)], 2),
    "a re-run that is still red": (
        [rec(1, "CI", "s1", "failure", "11-25", attempt=2)], 0),
    "a run that passed first time": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=1)], 0),
    "a re-run green that a later red run follows": (
        [rec(1, "CI", "s1", "success", "11-25", "10:00", attempt=2),
         rec(2, "CI", "s1", "failure", "11-25", "11:00", attempt=1)], 0),
    "facts without attempt: a green run alone": (
        [rec(1, "CI", "s1", "success", "11-25", attempt=None)], 0),
    "facts without attempt: a failure then a success": (
        [rec(1, "CI", "s1", "failure", "11-25", "09:00", attempt=None),
         rec(2, "CI", "s1", "success", "11-25", "10:00", attempt=None)], 1),
    "a success that came before the failure": (
        [rec(1, "CI", "s1", "success", "11-25", "09:00"),
         rec(2, "CI", "s1", "failure", "11-25", "10:00")], 0),
    "a re-run green before the window": (
        [rec(1, "CI", "s1", "success", "11-23", attempt=2)], 0),
}  # fmt: skip


@pytest.mark.parametrize("case", list(CANDIDATE_CASES))
def test_flake_candidates_count_reruns_that_turned_green(tmp_path: Path, case: str) -> None:
    # Refuses: the old pairs-only count (a re-run that turned green is 0), counting every re-run
    # (still red, or a later red run), counting a pair twice (failure plus its re-run), keying
    # the pair by SHA alone, counting records without `attempt` as re-runs, and a window that
    # takes a run from before `since`.
    runs, expected = CANDIDATE_CASES[case]
    w = gather(tmp_path, runs)
    assert w.facts()["ci"]["flake_candidates"] == expected
    assert w.table()["ci.flake_candidates"] == str(expected)


def test_the_run_listing_asks_gh_for_the_attempt_field(tmp_path: Path) -> None:
    # Refuses: a listing that leaves `attempt` out of its --json fields: the real gh then prints
    # no attempt and every re-run reads as attempt 1.
    w = gather(tmp_path, [rec(1, "CI", "s1", "success", "11-25", attempt=2)])
    listed = [c for c in w.calls() if c[:2] == ["run", "list"] and "--created" in c]
    assert listed, w.calls()
    for c in listed:
        fields = opt(c, "--json").split(",")
        assert "attempt" in fields, c


def test_a_rerun_flake_counts_only_once_the_window_reaches_its_day(tmp_path: Path) -> None:
    # Time passes: the green re-run is on 1 Dec. Refuses: a count that ignores `--today`.
    runs = [rec(1, "CI", "s1", "success", "12-01", attempt=2)]
    before = gather(tmp_path / "before", runs, today="2026-11-30")
    assert before.facts()["ci"]["flake_candidates"] == 0
    after = gather(tmp_path / "after", runs, today="2026-12-01")
    assert after.facts()["ci"]["flake_candidates"] == 1


def test_on_a_window_where_the_scan_finds_rerun_flakes_the_metric_is_not_zero(
    tmp_path: Path,
) -> None:
    # Refuses: the metric staying 0 where the scan finds flakes (the review's complaint). The same
    # run records go through the real scan and the real collector.
    h = rerun_history()
    scan = Scan(tmp_path / "scan")
    scan.set_repo(h)
    p = scan.between("2026-11-20", "2026-12-01")
    assert p.returncode == 0, p.stdout + p.stderr
    assert sum(t["flakes"] for t in scan.result()["tests"]) > 0
    facts = gather(tmp_path / "collect", h.runs, "2026-11-20", "2026-12-01").facts()
    assert facts["ci"]["flake_candidates"] == 3  # runs 301, 303 and 307 turned green on a re-run


def test_the_facts_until_is_the_window_end_the_scan_takes_as_today(tmp_path: Path) -> None:
    # Refuses: shapes that do not meet: facts whose `until` is not a date the scan accepts as
    # `--today`, a scan result whose `until` is not the facts' `until`, and a report that does not
    # list the scan's tests with their issues.
    w = gather(tmp_path / "collect", [], "2026-11-22", "2026-11-28")
    facts = w.facts()
    assert facts["until"] == "2026-11-28" and facts["since"] == "2026-11-22"
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-23")
    h.pair(103, "CI", "test", "a2", "f/y", "11-25")
    h.pair(105, "CI", "test", "a3", "f/z", "11-29")  # after the facts' `until`
    s = Scan(tmp_path / "scan")
    s.set_repo(h)
    p = s.between(facts["since"], facts["until"])
    assert p.returncode == 0, p.stdout + p.stderr
    assert s.result()["until"] == "2026-11-28"
    assert s.by_test()["CI / test"]["flakes"] == 2
    init = s.tool(
        "retro", "report", "init", "--repo", REPO, "--date", "2026-11-28",
        "--facts", str(w.out / "retro-facts.json"), "--flaky", str(s.result_path),
    )  # fmt: skip
    assert init.returncode == 0, init.stdout + init.stderr
    report = Path(init.stdout.strip().splitlines()[-1]).read_text("utf-8")
    assert "CI / test" in report and f"#{s.by_test()['CI / test']['issue']}" in report


# --- a malformed --flaky file ---

BAD_TESTS = {
    "a string": "CI / test",
    "an object": {"CI / test": 2},
    "a number": 5,
    "a list of numbers": [1, 2],
    "a list with one string": [{"test": "CI / test", "flakes": 2}, "CI / lint"],
    "a list with a null": [None],
}


def init_with(tmp_path: Path, scan: Any) -> tuple[World, subprocess.CompletedProcess[str]]:
    w = World(tmp_path)
    facts = tmp_path / "facts.json"
    facts.write_text(json.dumps({"since": "2026-11-20", "until": TODAY}), encoding="utf-8")
    flaky = tmp_path / "flaky.json"
    flaky.write_text(json.dumps(scan), encoding="utf-8")
    p = w.tool(
        "retro", "report", "init", "--repo", REPO, "--date", TODAY,
        "--facts", str(facts), "--flaky", str(flaky),
    )  # fmt: skip
    return w, p


@pytest.mark.parametrize("name", list(BAD_TESTS))
def test_a_malformed_flaky_file_is_a_usage_error_not_a_traceback(tmp_path: Path, name: str) -> None:
    # Refuses: a traceback (exit 1 with `AttributeError`/`TypeError` on stderr), exit 0 with a
    # half-built report, a multi-line message, and a report file left behind.
    w, p = init_with(tmp_path, {"repo": REPO, "since": "2026-11-20", "until": TODAY,
                                "tests": BAD_TESTS[name]})  # fmt: skip
    assert p.returncode == 2, p.stdout + p.stderr
    assert "Traceback" not in p.stderr
    lines = [ln for ln in p.stderr.splitlines() if ln.strip()]
    assert len(lines) == 1, p.stderr
    assert "--flaky" in lines[0]
    assert p.stdout.strip() == ""
    assert list(w.cwd.rglob("*.md")) == []


@pytest.mark.parametrize(
    "scan",
    [
        {"repo": REPO, "since": "2026-11-20", "until": TODAY, "tests": []},
        SCAN_RESULT,
    ],
    ids=["a clean scan", "a scan with tests"],
)
def test_a_well_formed_flaky_file_is_still_accepted(tmp_path: Path, scan: Any) -> None:
    # Refuses: a validation that rejects the scan's own result shape (control of the case above).
    _, p = init_with(tmp_path, scan)
    assert p.returncode == 0, p.stdout + p.stderr


# --- the retro skill and the retro role ---


def numbered(text: str, n: int) -> str:
    return next(ln for ln in text.splitlines() if ln.startswith(f"{n}. "))


@pytest.mark.parametrize("skill", SKILLS, ids=COPIES)
def test_the_skill_lists_flaky_scan_among_the_commands_that_take_dry_run(skill: Path) -> None:
    # Refuses: a skill whose `--dry-run` step still names only `retro report init` and
    # `retro actions` (a dry-run pass would open `flaky:` issues), or a copy that was not updated.
    text = skill.read_text("utf-8")
    step = next(ln for ln in text.splitlines() if re.match(r"\d+\. `--dry-run`", ln))
    assert "flaky scan" in step, step


@pytest.mark.parametrize("skill", SKILLS, ids=COPIES)
def test_skill_step_2_mentions_the_flaky_issues_the_scan_opens(skill: Path) -> None:
    # Refuses: a step 2 that does not say the scan opens issues (the manager's pass would not
    # know that `flaky:` issues appear), or that mentions them in another step only.
    step = numbered(skill.read_text("utf-8"), 2)
    assert "flaky:" in step, step[:300]
    assert "scan" in step.lower(), step[:300]


def scan_paragraph(role: Path) -> str:
    return next(
        ln for ln in role.read_text("utf-8").splitlines() if "factory-tools flaky scan" in ln
    )


@pytest.mark.parametrize("role", ROLE_FILES, ids=COPIES)
def test_the_role_passes_flaky_only_when_the_scan_exited_0_or_1(role: Path) -> None:
    # Refuses: `--flaky` passed whenever a file exists (a stale flaky.json of an earlier retro
    # would fill item 4 after an exit 4), or only "when the scan wrote no file".
    text = scan_paragraph(role)
    exits = re.compile(r"exit(?:s| code)?\s+0\s*(?:or|and|/|,)\s*1", re.I)
    near = [
        m
        for m in re.finditer(r"--flaky", text)
        if exits.search(text[max(0, m.start() - 300) : m.end() + 300])
    ]
    assert near, text
    assert re.search(r"this (?:run|pass)|stale|earlier", text, re.I), text


@pytest.mark.parametrize("role", ROLE_FILES, ids=COPIES)
def test_on_exit_4_item_4_says_no_verdict_with_the_reason(role: Path) -> None:
    # Refuses: item 4 left as "Not yet automated" after an exit 4 (a failed scan reads as a
    # feature not built), and a "no verdict" without the scan's reason.
    text = scan_paragraph(role)
    at = text.index("exit 4")
    window = text[max(0, at - 100) : at + 350]
    assert "no verdict" in window, window
    assert "item 4" in window, window
    assert "reason" in window, window
    assert 'stays "Not yet automated"' not in window, window


@pytest.mark.parametrize("role", ROLE_FILES, ids=COPIES)
def test_the_role_passes_the_facts_until_as_the_scan_window_end(role: Path) -> None:
    # Refuses: a scan whose window end is the clock (a retro on a later day than its facts would
    # scan runs the facts never counted).
    command = scan_paragraph(role)
    cmd = command[command.index("factory-tools flaky scan") :]
    cmd = cmd.split("`")[0]
    assert "--today" in cmd, cmd
    assert re.search(r"--today\s+\S*until", cmd), cmd


# --- D140 ---

READINGS = {
    1: ("p1", "default branch", "Deploy", "blocked"),
    2: ("job", "needs"),
    3: ("UTC", "createdAt"),
    4: ("--limit 1000", "truncated", "exit 4"),
    5: ("type:incident", "flake", "Test:"),
    6: ("ci.flake_candidates", "attempt"),
    7: ("--flaky", "no verdict", "--today", "exit 2"),
}


def d140() -> str:
    text = DECISIONS.read_text("utf-8")
    start = text.index("## D140")
    rest = text[start + 5 :]
    nxt = re.search(r"^## D\d+", rest, re.M)
    return text[start : start + 5 + (nxt.start() if nxt else len(rest))]


def test_d140_records_the_seven_readings() -> None:
    # Refuses: a D-entry that is missing, or that drops one of the readings p1, test = job,
    # window, listing, incidents, facts metric, role.
    section = d140()
    assert "#289" in section
    for n, words in READINGS.items():
        item = next((ln for ln in section.splitlines() if re.match(rf"{n}\. ", ln)), None)
        assert item is not None, f"reading {n} missing"
        for word in words:
            assert word in item, (n, word, item)
