"""Exam for #171: `factory-tools flaky scan`, flaky tests found from CI history, handled by a rule.

Spec: section 20, agenda item 4 (Flaky tests) and Limits. Contract fixed here (the issue leaves
the details open; each one is a revertible decision of this exam):

    factory-tools flaky scan --since <YYYY-MM-DD> --repo owner/name
                             [--profile PATH] [--today YYYY-MM-DD] [--json FILE] [--dry-run]

Run in the checkout. The profile defaults to `.factory/factory.yaml`; a missing profile means the
defaults. `--today` replaces the clock (default: today, UTC); the window is `since` to `today`,
both days whole, UTC dates of the run's `createdAt`. A bad date or a missing `--repo`/`--since`
is a usage error (exit 2). Exit 0 = the scan ran (flakes found or not). Exit 4 = no verdict (a
`gh` read failed, or the run listing was TRUNCATED, see below): reason on stderr, no issue
opened. With `--json FILE` the scan result is
written to FILE (also with --dry-run).

Detection, job-conclusion path (the profile names no JUnit artifacts here; the JUnit path is not
part of this exam). The `gh` reads are `run list` (the tool must pass a --limit that covers the
window), `run view <id> --json jobs`, and `issue list`. A test is named `<workflowName> / <job
name>`. One FLAKE = one (workflow, head SHA, job name) where a run of the workflow on that SHA in
the window has the job `failure` and a LATER run (createdAt) of the same workflow on the same SHA
has the job `success`. `gh run list` shows a re-run run once, with its latest attempt
(`attempt: N`); the scan reads the earlier attempts with
`run view <id> --attempt <k> --json jobs`: a job that failed in an earlier
attempt of a run and passed in a later attempt of the SAME run is a flake, its runs are that run's
id. The run listing is date-filtered (`run list --created ">=<since>"`). When the listing is full
(as many runs as the --limit asked for) and its oldest run is still inside the window, runs may be
missing: the scan makes no verdict (exit 4, a stderr line with the word `truncated`, no write).
Failures on two different SHAs are two failures, not a flake; success then
failure on one SHA is not a flake. A closed issue labelled `type:incident` and `flake`, closed in
the window, whose body has a line `Test: <test name>` is one more flake of that test.

The rule. A test with 2 or more flakes in the window gets ONE open issue: title `flaky: <test
name>`, labels `type:bug` and `priority:p1` or `priority:p2`, body naming the ids of the flake's
runs. p1 when a flake of that test blocked a merge or a deploy, taken as: its failing run is on
branch `main` or its workflow is named `Deploy`; else p2. An open issue with that exact title
already there means no new issue (also on a second scan). One flake opens nothing. Writes are
only `issue create` (+ `label create`); `--dry-run` makes no write call at all and prints one
`would open <title>` line instead of the `opened <owner/name>#<n> <title>` line.

Quarantine is opt-in: the profile key `flaky: {quarantine: <marker-name>}` (a string; `profile
check` accepts it). With the key, a test that reaches the threshold is `quarantined` in the
result and its issue body names the marker; without the key, or below the threshold, nothing is
quarantined.

The result (`--json FILE`), a JSON object: `repo`, `since`, `until`, and `tests`: one entry per
test with at least one flake: {test, flakes (int), runs (ids of the flake's runs), blocked (bool),
priority ("p1"|"p2" at the threshold, else null), action ("opened"|"would-open"|"exists"|"none"),
issue (number or null), quarantined (bool)}.

Retro report. `retro report init --facts FILE` takes the scan result as the facts key `flaky`;
section "4. Flaky tests" then lists every test of `tests` with its flake count and, where there
is one, its issue as `#<n>`. The same result file can be given as `--flaky FILE` instead (the
retro role passes the scan's `--json` file so). Without a scan section 4 says "Not yet automated".
The retro role (plugin and OpenCode copy) runs `flaky scan` before `report init`.
"""

import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE

FAKE = Path(__file__).resolve().parent / "fake_gh_flaky.py"
REPO = "Shashkist/factory"
SINCE = "2026-11-20"
TODAY = "2026-12-01"
MARKER = "lf_quarantine"


def z(day: str, hm: str = "10:00") -> str:
    return f"2026-{day}T{hm}:00Z"


def mk_run(rid: int, wf: str, sha: str, branch: str, conclusion: str, at: str) -> dict[str, Any]:
    return {
        "databaseId": rid, "workflowName": wf, "headSha": sha, "headBranch": branch,
        "event": "push", "status": "completed", "conclusion": conclusion, "createdAt": at,
        "attempt": 1,
    }  # fmt: skip


class Hist:
    """Runs and jobs of a fixture repository."""

    def __init__(self) -> None:
        self.runs: list[dict[str, Any]] = []
        self.jobs: dict[str, list[dict[str, Any]]] = {}
        self.attempt_jobs: dict[str, dict[str, list[dict[str, Any]]]] = {}

    def add(
        self, rid: int, wf: str, sha: str, branch: str, at: str, **job_conclusions: str
    ) -> None:
        concl = "failure" if "failure" in job_conclusions.values() else "success"
        self.runs.append(mk_run(rid, wf, sha, branch, concl, at))
        self.jobs[str(rid)] = [{"name": n, "conclusion": c} for n, c in job_conclusions.items()]

    def rerun(
        self, rid: int, wf: str, sha: str, branch: str, at: str, *attempts: dict[str, str]
    ) -> None:
        """One run, re-run: `gh run list` shows it once, with its LAST attempt only."""
        last = attempts[-1]
        concl = "failure" if "failure" in last.values() else "success"
        run = mk_run(rid, wf, sha, branch, concl, at)
        run["attempt"] = len(attempts)
        self.runs.append(run)
        self.jobs[str(rid)] = [{"name": n, "conclusion": c} for n, c in last.items()]
        self.attempt_jobs[str(rid)] = {
            str(i): [{"name": n, "conclusion": c} for n, c in a.items()]
            for i, a in enumerate(attempts, 1)
        }

    def pair(self, rid: int, wf: str, job: str, sha: str, branch: str, day: str) -> None:
        """Run `rid` fails the job, run `rid + 1` on the same SHA, later, passes it."""
        self.add(rid, wf, sha, branch, z(day, "10:00"), **{job: "failure"})
        self.add(rid + 1, wf, sha, branch, z(day, "10:30"), **{job: "success"})


def incident(n: int, labels: list[str], test: str, closed: str) -> dict[str, Any]:
    return {
        "number": n, "title": f"Incident {n}", "state": "closed", "labels": labels,
        "createdAt": z("11-25", "00:00"), "closedAt": closed, "body": f"CI red.\nTest: {test}\n",
    }  # fmt: skip


def open_issue(n: int, title: str, labels: list[str]) -> dict[str, Any]:
    return {
        "number": n, "title": title, "state": "open", "labels": labels,
        "createdAt": z("11-21", "00:00"), "closedAt": None, "body": "",
    }  # fmt: skip


class World:
    def __init__(self, base: Path, profile: str | None = "") -> None:
        self.base = base
        self.cwd = base / "work"
        (self.cwd / ".factory").mkdir(parents=True)
        if profile is not None:
            (self.cwd / ".factory" / "factory.yaml").write_text(
                'methodology: "0.1"\nowner_files:\n  decisions: docs/factory/DECISIONS.md\n'
                "  owner: docs/factory/OWNER.md\n" + profile,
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
        self.result_path = base / "scan.json"
        self.proc: subprocess.CompletedProcess[str] | None = None

    def set_repo(self, hist: Hist, issues: list[dict[str, Any]] | None = None) -> None:
        repo = {
            "issues": issues or [], "runs": hist.runs, "jobs": hist.jobs,
            "attempt_jobs": hist.attempt_jobs,
        }  # fmt: skip
        self.state_path.write_text(
            json.dumps({"calls": [], "next": 900, "repos": {REPO: repo}}), encoding="utf-8"
        )

    def tool(self, *argv: str) -> subprocess.CompletedProcess[str]:
        home = str(self.base / "home")
        e = env({"FAKE_GH_STATE": str(self.state_path), "HOME": home, "USERPROFILE": home})
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", *argv],
            cwd=self.cwd, env=e, capture_output=True, text=True, timeout=120,
        )  # fmt: skip

    def scan(self, *extra: str, since: str = SINCE) -> subprocess.CompletedProcess[str]:
        self.proc = self.tool(
            "flaky", "scan", "--since", since, "--repo", REPO, "--today", TODAY,
            "--json", str(self.result_path), *extra,
        )  # fmt: skip
        return self.proc

    def result(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.result_path.read_text("utf-8"))
        return data

    def by_test(self) -> dict[str, dict[str, Any]]:
        return {t["test"]: t for t in self.result()["tests"]}

    def state(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.state_path.read_text("utf-8"))
        return data

    def calls(self) -> list[list[str]]:
        calls: list[list[str]] = self.state()["calls"]
        return calls

    def writes(self) -> list[list[str]]:
        return [c for c in self.calls() if c[:2] in (["issue", "create"], ["label", "create"])]

    def flaky_issues(self) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = self.state()["repos"][REPO]["issues"]
        return [i for i in issues if i["title"].startswith("flaky:")]


def big_history() -> tuple[Hist, list[dict[str, Any]]]:
    h = Hist()
    # A: two flakes on two SHAs, feature branches; lint is green in the same runs
    h.add(101, "CI", "a1", "f/x", z("11-22", "10:00"), test="failure", lint="success")
    h.add(102, "CI", "a1", "f/x", z("11-22", "10:30"), test="success", lint="success")
    h.pair(103, "CI", "test", "a2", "f/y", "11-24")
    # B: a single flake, on main
    h.pair(105, "CI", "lint", "b1", "main", "11-23")
    # C: failures on different SHAs, a success only on a third SHA
    h.add(107, "CI", "c1", "f/c", z("11-23"), e2e="failure")
    h.add(108, "CI", "c2", "f/c", z("11-24"), e2e="failure")
    h.add(109, "CI", "c3", "f/c", z("11-25"), e2e="success")
    # D: Deploy workflow, two flakes
    h.pair(110, "Deploy", "smoke", "d1", "main", "11-26")
    h.pair(112, "Deploy", "smoke", "d2", "main", "11-27")
    # E: two flakes, one of them on main (blocked), one on a feature branch
    h.pair(114, "CI", "docs", "e1", "main", "11-26")
    h.pair(116, "CI", "docs", "e2", "f/z", "11-27")
    # F: two flakes, an open issue for it exists
    h.pair(118, "CI", "unit", "f1", "f/u", "11-26")
    h.pair(120, "CI", "unit", "f2", "f/v", "11-27")
    # G: two flakes, before the window
    h.pair(122, "CI", "old", "g1", "f/o", "11-05")
    h.pair(124, "CI", "old", "g2", "f/o", "11-06")
    # H: success then failure on one SHA, twice: not flakes
    h.add(126, "CI", "h1", "f/h", z("11-26", "10:00"), order="success")
    h.add(127, "CI", "h1", "f/h", z("11-26", "10:30"), order="failure")
    h.add(128, "CI", "h2", "f/h", z("11-27", "10:00"), order="success")
    h.add(129, "CI", "h2", "f/h", z("11-27", "10:30"), order="failure")
    # I: one flake from the runs, one incident closed as a flake
    h.pair(130, "CI", "integration", "i1", "f/i", "11-28")
    # filler: 25 newer green runs, more than a default run list returns
    for k in range(25):
        at = z("11-30", f"{k // 2:02d}:{k % 2 * 30:02d}")
        h.add(200 + k, "Docs", f"z{k}", "main", at, x="success")
    issues = [
        open_issue(5, "flaky: CI / unit", ["type:bug", "priority:p2"]),
        incident(40, ["type:incident", "flake"], "CI / integration", z("11-29")),
        incident(41, ["type:incident"], "CI / lint", z("11-29")),
    ]
    return h, issues


def small_history() -> Hist:
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-22")
    h.pair(103, "CI", "test", "a2", "f/y", "11-24")
    return h


def one_flake_history() -> Hist:
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-22")
    return h


@pytest.fixture(scope="module")
def big(tmp_path_factory: pytest.TempPathFactory) -> World:
    w = World(tmp_path_factory.mktemp("big"))
    h, issues = big_history()
    w.set_repo(h, issues)
    p = w.scan()
    assert p.returncode == 0, p.stdout + p.stderr
    return w


def created(w: World) -> dict[str, dict[str, Any]]:
    return {i["title"]: i for i in w.flaky_issues() if i["number"] >= 900}


# --- criterion 1: detection ---


def test_fail_then_pass_on_one_sha_is_a_flake(big: World) -> None:
    t = big.by_test()["CI / test"]
    assert t["flakes"] == 2
    assert set(t["runs"]) >= {101, 102, 103, 104}


def test_failure_on_two_different_shas_is_not_a_flake(big: World) -> None:
    assert "CI / e2e" not in big.by_test()
    assert "flaky: CI / e2e" not in created(big)


def test_success_then_failure_on_one_sha_is_not_a_flake(big: World) -> None:
    assert "CI / order" not in big.by_test()


def test_flake_is_per_job_not_per_run(big: World) -> None:
    # lint was green in the runs where test flaked
    assert big.by_test()["CI / lint"]["flakes"] == 1


def test_flakes_before_the_window_do_not_count(big: World) -> None:
    assert "CI / old" not in big.by_test()
    assert "flaky: CI / old" not in created(big)


def test_a_run_list_longer_than_the_default_limit_is_read_completely(big: World) -> None:
    # 25 newer runs sit in front of every flake: a default-limited run list would miss them all
    assert big.by_test()["CI / test"]["flakes"] == 2


def test_an_incident_closed_as_a_flake_counts_as_a_flake(big: World) -> None:
    t = big.by_test()["CI / integration"]
    assert t["flakes"] == 2  # one run pair plus incident 40
    assert "flaky: CI / integration" in created(big)


def test_an_incident_not_closed_as_a_flake_does_not_count(big: World) -> None:
    assert big.by_test()["CI / lint"]["flakes"] == 1


def test_the_window_start_cuts_older_flakes(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    assert w.scan(since="2026-11-23").returncode == 0
    assert w.by_test()["CI / test"]["flakes"] == 1  # only the 11-24 pair
    assert w.flaky_issues() == []


# --- criterion 2: threshold, priority, duplicates, quarantine ---


def test_two_flakes_open_a_bug_issue_with_the_flaky_prefix_and_the_runs(big: World) -> None:
    issue = created(big)["flaky: CI / test"]
    assert "type:bug" in issue["labels"]
    for rid in ("101", "102", "103", "104"):
        assert rid in issue["body"]


def test_one_flake_opens_nothing(big: World) -> None:
    t = big.by_test()["CI / lint"]
    assert t["action"] == "none" and t["issue"] is None
    assert "flaky: CI / lint" not in created(big)


def test_a_flake_that_blocked_a_deploy_is_p1(big: World) -> None:
    issue = created(big)["flaky: Deploy / smoke"]
    assert "priority:p1" in issue["labels"] and "priority:p2" not in issue["labels"]
    t = big.by_test()["Deploy / smoke"]
    assert t["blocked"] is True and t["priority"] == "p1"


def test_one_blocking_flake_among_two_makes_the_issue_p1(big: World) -> None:
    assert "priority:p1" in created(big)["flaky: CI / docs"]["labels"]


def test_a_flake_that_blocked_nothing_is_p2(big: World) -> None:
    issue = created(big)["flaky: CI / test"]
    assert "priority:p2" in issue["labels"] and "priority:p1" not in issue["labels"]
    t = big.by_test()["CI / test"]
    assert t["blocked"] is False and t["priority"] == "p2"


def test_an_open_issue_for_the_test_means_no_duplicate(big: World) -> None:
    titles = [i["title"] for i in big.flaky_issues()]
    assert titles.count("flaky: CI / unit") == 1
    t = big.by_test()["CI / unit"]
    assert t["action"] == "exists" and t["issue"] == 5


def test_exactly_the_right_issues_are_opened(big: World) -> None:
    assert sorted(created(big)) == [
        "flaky: CI / docs",
        "flaky: CI / integration",
        "flaky: CI / test",
        "flaky: Deploy / smoke",
    ]
    t = big.by_test()["CI / test"]
    assert t["action"] == "opened" and isinstance(t["issue"], int) and t["issue"] >= 900


def test_stdout_reports_each_opened_issue(big: World) -> None:
    assert big.proc is not None
    lines = [ln for ln in big.proc.stdout.splitlines() if ln.startswith("opened ")]
    assert len(lines) == 4
    assert any("flaky: Deploy / smoke" in ln and f"{REPO}#" in ln for ln in lines)


def test_the_scan_reads_and_only_creates_issues(big: World) -> None:
    allowed = (
        ["issue", "list"], ["run", "list"], ["run", "view"], ["issue", "view"],
        ["issue", "create"], ["label", "create"],
        ["repo", "view"],  # #286: the default branch is read
    )  # fmt: skip
    for call in big.calls():
        assert call[:2] in allowed, call


def test_a_second_scan_opens_no_duplicate(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    assert w.scan().returncode == 0
    assert len(w.flaky_issues()) == 1
    assert w.scan().returncode == 0
    assert len(w.flaky_issues()) == 1
    assert w.by_test()["CI / test"]["action"] == "exists"


def test_dry_run_makes_no_write_and_says_what_it_would_open(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    p = w.scan("--dry-run")
    assert p.returncode == 0, p.stderr
    assert w.writes() == []
    assert w.flaky_issues() == []
    assert any(
        ln.startswith("would open ") and "flaky: CI / test" in ln for ln in p.stdout.splitlines()
    )
    assert w.by_test()["CI / test"]["action"] == "would-open"


def test_quarantine_without_the_profile_key_quarantines_nothing(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    assert w.scan().returncode == 0
    assert w.by_test()["CI / test"]["quarantined"] is False
    assert MARKER not in w.flaky_issues()[0]["body"]


def test_quarantine_without_any_profile_quarantines_nothing(tmp_path: Path) -> None:
    w = World(tmp_path, profile=None)
    w.set_repo(small_history())
    assert w.scan().returncode == 0
    assert w.by_test()["CI / test"]["quarantined"] is False


def test_quarantine_with_the_profile_key_comes_with_its_issue(tmp_path: Path) -> None:
    w = World(tmp_path, profile=f"flaky:\n  quarantine: {MARKER}\n")
    w.set_repo(small_history())
    p = w.scan()
    assert p.returncode == 0, p.stderr
    t = w.by_test()["CI / test"]
    assert t["quarantined"] is True and t["action"] == "opened"
    assert MARKER in w.flaky_issues()[0]["body"]


def test_quarantine_below_the_threshold_quarantines_nothing(tmp_path: Path) -> None:
    w = World(tmp_path, profile=f"flaky:\n  quarantine: {MARKER}\n")
    w.set_repo(one_flake_history())
    assert w.scan().returncode == 0
    assert w.by_test()["CI / test"]["quarantined"] is False
    assert w.flaky_issues() == []


def test_the_profile_check_accepts_the_quarantine_key(tmp_path: Path) -> None:
    prof = tmp_path / "factory.yaml"
    base = (ROOT / ".factory" / "factory.yaml").read_text("utf-8")
    prof.write_text(base + f"flaky:\n  quarantine: {MARKER}\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check", str(prof)],
        cwd=ROOT, env=env(), capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr


# --- command contract ---


def test_a_bad_date_is_a_usage_error(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    p = w.scan(since="not-a-date")
    assert p.returncode == 2
    assert "invalid choice" not in p.stderr  # the command exists and rejects the date itself
    assert w.writes() == []


def test_a_missing_repo_is_a_usage_error(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    p = w.tool("flaky", "scan", "--since", SINCE, "--today", TODAY)
    assert p.returncode == 2
    assert "invalid choice" not in p.stderr
    assert "--repo" in p.stderr


def test_a_failing_gh_gives_no_verdict_and_opens_nothing(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    p = w.tool(
        "flaky", "scan", "--since", SINCE, "--repo", "Nobody/nothing", "--today", TODAY,
        "--json", str(w.result_path),
    )  # fmt: skip
    assert p.returncode == 4
    assert w.writes() == []
    assert w.flaky_issues() == []


# --- criterion 3: the retro report, section 4 ---

SCAN_RESULT = {
    "repo": REPO, "since": SINCE, "until": TODAY,
    "tests": [
        {"test": "CI / test", "flakes": 3, "runs": [101, 102], "blocked": False,
         "priority": "p2", "action": "opened", "issue": 901, "quarantined": False},
        {"test": "Deploy / smoke", "flakes": 2, "runs": [110, 111], "blocked": True,
         "priority": "p1", "action": "opened", "issue": 902, "quarantined": True},
        {"test": "CI / lint", "flakes": 1, "runs": [105, 106], "blocked": False,
         "priority": None, "action": "none", "issue": None, "quarantined": False},
    ],
}  # fmt: skip


def report_section_4(tmp_path: Path, facts: dict[str, Any], flaky_file: Path | None = None) -> str:
    w = World(tmp_path)
    f = tmp_path / "facts.json"
    f.write_text(json.dumps(facts), encoding="utf-8")
    extra = ["--flaky", str(flaky_file)] if flaky_file else []
    p = w.tool(
        "retro", "report", "init", "--repo", REPO, "--date", TODAY, "--facts", str(f), *extra
    )
    assert p.returncode == 0, p.stdout + p.stderr
    text = Path(p.stdout.strip().splitlines()[-1]).read_text("utf-8")
    head = "## 4. Flaky tests"
    assert head in text
    return text.split(head, 1)[1].split("\n## 5.", 1)[0]


def test_report_section_4_lists_the_scan_results(tmp_path: Path) -> None:
    sec = report_section_4(tmp_path, {"since": SINCE, "until": TODAY, "flaky": SCAN_RESULT})
    for test in ("CI / test", "Deploy / smoke", "CI / lint"):
        assert test in sec
    assert "#901" in sec and "#902" in sec
    assert "3" in sec


def test_report_section_4_without_a_scan_still_exists(tmp_path: Path) -> None:
    sec = report_section_4(tmp_path, {"since": SINCE, "until": TODAY})
    assert sec.strip() != ""
    assert "CI / test" not in sec


def test_report_section_4_with_a_clean_scan_lists_no_test(tmp_path: Path) -> None:
    clean = {"repo": REPO, "since": SINCE, "until": TODAY, "tests": []}
    sec = report_section_4(tmp_path, {"since": SINCE, "until": TODAY, "flaky": clean})
    assert sec.strip() != ""
    assert "CI / test" not in sec


# --- round 2: re-run attempts, truncated window, retro role, incident dates ---


def rerun_history() -> Hist:
    h = Hist()
    # run 301: attempt 1 failed `test`, attempt 2 passed it; `gh run list` shows attempt 2 only
    h.rerun(301, "CI", "r1", "f/r", z("11-22"), {"test": "failure"}, {"test": "success"})
    # run 303: the same on another SHA
    h.rerun(303, "CI", "r2", "f/r", z("11-24"), {"test": "failure"}, {"test": "success"})
    # run 305: failed twice: a failure, not a flake
    h.rerun(305, "CI", "r3", "f/r", z("11-25"), {"lint": "failure"}, {"lint": "failure"})
    # run 306: passed, then failed on the re-run: not a flake
    h.rerun(306, "CI", "r4", "f/r", z("11-25"), {"docs": "success"}, {"docs": "failure"})
    # run 307: the job failed in attempt 1 and 2 and passed in 3: one flake
    h.rerun(
        307, "CI", "r5", "f/r", z("11-26"),
        {"unit": "failure"}, {"unit": "failure"}, {"unit": "success"},
    )  # fmt: skip
    return h


def test_a_job_that_failed_in_an_earlier_attempt_and_passed_in_a_later_one_is_a_flake(
    tmp_path: Path,
) -> None:
    w = World(tmp_path)
    w.set_repo(rerun_history())
    p = w.scan()
    assert p.returncode == 0, p.stdout + p.stderr
    t = w.by_test()["CI / test"]
    assert t["flakes"] == 2
    assert {301, 303} <= set(t["runs"])
    # the earlier attempts are read with `run view`, per attempt
    views = [c for c in w.calls() if c[:2] == ["run", "view"]]
    assert any("--attempt" in c or "-a" in c for c in views), views


def test_two_rerun_flakes_of_one_test_open_the_issue_with_the_runs(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(rerun_history())
    assert w.scan().returncode == 0
    issue = created(w)["flaky: CI / test"]
    assert "type:bug" in issue["labels"] and "priority:p2" in issue["labels"]
    assert "301" in issue["body"] and "303" in issue["body"]
    assert w.by_test()["CI / test"]["action"] == "opened"


def test_a_failure_in_every_attempt_or_a_pass_then_a_failure_is_not_a_rerun_flake(
    tmp_path: Path,
) -> None:
    w = World(tmp_path)
    w.set_repo(rerun_history())
    assert w.scan().returncode == 0
    assert "CI / lint" not in w.by_test()
    assert "CI / docs" not in w.by_test()


def test_a_job_that_failed_twice_before_passing_on_the_third_attempt_is_one_flake(
    tmp_path: Path,
) -> None:
    w = World(tmp_path)
    w.set_repo(rerun_history())
    assert w.scan().returncode == 0
    assert w.by_test()["CI / unit"]["flakes"] == 1
    assert "CI / unit" not in {t for t, v in w.by_test().items() if v["action"] != "none"}


def filler(h: Hist, count: int, first_day: int = 22) -> None:
    """`count` green runs, every one inside the window, each on its own SHA."""
    for k in range(count):
        at = f"2026-11-{first_day + k % 9:02d}T{(k // 9) % 24:02d}:{(k // 216) % 60:02d}:00Z"
        h.add(1000 + k, "Docs", f"q{k}", "main", at, x="success")


def one_day_filler(h: Hist, count: int, day: str = "11-26") -> None:
    """`count` green runs, all on ONE day inside the window (D140), each on its own SHA."""
    for k in range(count):
        at = f"2026-{day}T{k // 60:02d}:{k % 60:02d}:00Z"
        h.add(1000 + k, "Docs", f"q{k}", "main", at, x="success")


def test_a_full_run_listing_that_reaches_into_the_window_gives_no_verdict(tmp_path: Path) -> None:
    h = small_history()  # the two flakes are on 11-22 and 11-24
    one_day_filler(h, 1200)  # one day of 1200 runs: no run list limit of GitHub covers it
    w = World(tmp_path)
    w.set_repo(h)
    p = w.scan()
    assert p.returncode == 4, p.stdout + p.stderr
    assert "truncated" in p.stderr.lower()
    assert w.writes() == []
    assert w.flaky_issues() == []


def test_a_truncated_window_gives_no_verdict_in_a_dry_run_too(tmp_path: Path) -> None:
    h = small_history()
    one_day_filler(h, 1200)
    w = World(tmp_path)
    w.set_repo(h)
    p = w.scan("--dry-run")
    assert p.returncode == 4, p.stdout + p.stderr
    assert "truncated" in p.stderr.lower()
    assert "would open" not in p.stdout


def test_a_full_run_listing_whose_oldest_run_is_before_the_window_is_complete(
    tmp_path: Path,
) -> None:
    h = small_history()
    for k in range(1100):  # old runs, all before the window
        at = f"2026-11-{1 + k % 18:02d}T{(k // 18) % 24:02d}:{(k // 432) % 60:02d}:00Z"
        h.add(5000 + k, "Docs", f"o{k}", "main", at, x="success")
    w = World(tmp_path)
    w.set_repo(h)
    p = w.scan()
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.by_test()["CI / test"]["flakes"] == 2
    assert "flaky: CI / test" in created(w)


def test_the_run_listing_is_date_filtered_from_the_window_start(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo(small_history())
    assert w.scan().returncode == 0
    listings = [c for c in w.calls() if c[:2] == ["run", "list"]]
    assert listings
    days = []
    for c in listings:
        assert "--created" in c, c
        day = c[c.index("--created") + 1]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", day), c  # one whole day, no range, no `>=`
        assert SINCE <= day <= TODAY, c
        days.append(day)
    start, end = date.fromisoformat(SINCE), date.fromisoformat(TODAY)
    window = {(start + timedelta(n)).isoformat() for n in range((end - start).days + 1)}
    assert set(days) == window, days  # together the calls cover every day of the window


# --- the retro role runs the scan ---

ROLE_FILES = (
    ROOT / "plugin" / "agents" / "retro.md",
    ROOT / "plugin" / "opencode" / ".opencode" / "agents" / "retro.md",
)


def scan_step(text: str) -> str:
    """The command line that runs the scan and the lines after it up to the next numbered step."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if "factory-tools flaky scan" in ln)
    block = [lines[start]]
    for ln in lines[start + 1 :]:
        if not ln.strip() or re.match(r"\s*\d+[.)] ", ln):
            break
        block.append(ln)
    return "\n".join(block)


@pytest.mark.parametrize("role", ROLE_FILES, ids=["plugin", "opencode"])
def test_the_retro_role_runs_the_flaky_scan_with_since_repo_and_json(role: Path) -> None:
    text = role.read_text("utf-8")
    assert "factory-tools flaky scan" in text, role
    command = next(ln for ln in text.splitlines() if "factory-tools flaky scan" in ln)
    for flag in ("--since", "--repo", "--json"):
        assert flag in command, (flag, command)


@pytest.mark.parametrize("role", ROLE_FILES, ids=["plugin", "opencode"])
def test_the_retro_role_scans_before_it_writes_the_report_skeleton(role: Path) -> None:
    text = role.read_text("utf-8")
    scan_at = text.index("factory-tools flaky scan")
    init_at = text.index("report init")
    assert scan_at < init_at


@pytest.mark.parametrize("role", ROLE_FILES, ids=["plugin", "opencode"])
def test_the_retro_role_passes_the_dry_run_through_to_the_scan(role: Path) -> None:
    step = scan_step(role.read_text("utf-8"))
    assert "--dry-run" in step, step


@pytest.mark.parametrize("role", ROLE_FILES, ids=["plugin", "opencode"])
def test_the_retro_role_feeds_the_scan_result_to_the_report(role: Path) -> None:
    text = role.read_text("utf-8")
    init = next(ln for ln in text.splitlines() if "report init" in ln and "--facts" in ln)
    assert "--flaky" in init, init


def test_report_init_flaky_file_fills_section_4_with_the_scan_results(tmp_path: Path) -> None:
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(SCAN_RESULT), encoding="utf-8")
    sec = report_section_4(tmp_path / "w", {"since": SINCE, "until": TODAY}, scan)
    for test in ("CI / test", "Deploy / smoke", "CI / lint"):
        assert test in sec
    assert "#901" in sec and "#902" in sec
    assert "Not yet automated" not in sec


def test_report_init_flaky_file_with_a_clean_scan_says_no_flaky_test(tmp_path: Path) -> None:
    scan = tmp_path / "scan.json"
    clean = {"repo": REPO, "since": SINCE, "until": TODAY, "tests": []}
    scan.write_text(json.dumps(clean), encoding="utf-8")
    sec = report_section_4(tmp_path / "w", {"since": SINCE, "until": TODAY}, scan)
    assert sec.strip() != "" and "Not yet automated" not in sec


def test_report_section_4_without_a_scan_is_not_yet_automated(tmp_path: Path) -> None:
    sec = report_section_4(tmp_path, {"since": SINCE, "until": TODAY})
    assert "Not yet automated" in sec


def test_the_scan_result_file_feeds_report_init_end_to_end(tmp_path: Path) -> None:
    w = World(tmp_path / "scan")
    w.set_repo(small_history())
    assert w.scan().returncode == 0
    n = w.by_test()["CI / test"]["issue"]
    sec = report_section_4(tmp_path / "report", {"since": SINCE, "until": TODAY}, w.result_path)
    assert "CI / test" in sec and f"#{n}" in sec


# --- the incident close date ---


def test_an_incident_closed_before_the_window_is_not_a_flake(tmp_path: Path) -> None:
    w = World(tmp_path)
    inc = incident(60, ["type:incident", "flake"], "CI / test", z("11-10"))
    w.set_repo(one_flake_history(), [inc])
    assert w.scan().returncode == 0
    assert w.by_test()["CI / test"]["flakes"] == 1
    assert w.flaky_issues() == []


def test_an_incident_closed_after_the_window_is_not_a_flake(tmp_path: Path) -> None:
    w = World(tmp_path)
    inc = incident(61, ["type:incident", "flake"], "CI / test", z("12-05"))
    w.set_repo(one_flake_history(), [inc])
    assert w.scan().returncode == 0
    assert w.by_test()["CI / test"]["flakes"] == 1
    assert w.flaky_issues() == []


def test_an_incident_closed_on_the_first_or_last_day_of_the_window_counts(tmp_path: Path) -> None:
    first = incident(62, ["type:incident", "flake"], "CI / test", z("11-20", "00:00"))
    last = incident(63, ["type:incident", "flake"], "CI / lint", z("12-01", "23:59"))
    h = one_flake_history()
    h.pair(110, "CI", "lint", "l1", "f/l", "11-28")
    w = World(tmp_path)
    w.set_repo(h, [first, last])
    assert w.scan().returncode == 0
    assert w.by_test()["CI / test"]["flakes"] == 2
    assert w.by_test()["CI / lint"]["flakes"] == 2
