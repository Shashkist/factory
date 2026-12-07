"""Exam for #169: `factory-tools retro collect`, the deterministic numbers of a retrospective.

Spec: section 20 (Inputs: "the collector's numbers"). Read-only: `gh` reads and the repository.

Command line (run in the checkout; the profile defaults to `.factory/factory.yaml`, a missing
profile means the defaults, as for `retro due`):

    factory-tools retro collect --since <YYYY-MM-DD|last> --repo owner/name
                                [--profile PATH] [--out DIR] [--today YYYY-MM-DD]

`--out` defaults to the working directory; it is created when missing. `--today` replaces the clock
(default: today, UTC). A bad date is a usage error (exit 2). Exit 0 = facts written, exactly two
files in `--out` (nothing else written anywhere, no other file in `--out`): `retro-facts.json` and
`retro-facts.md`. Exit 4 = no verdict (gh failed, or `--since last` with no complete report and no
README start date): reason on stderr, nothing on stdout, nothing written.

The window. `since` is a UTC date, inclusive: a record counts when the UTC date of its time stamp
is on or after it. `--since last` = the date in the file name of the newest report marked
`status: complete` (first 15 lines) in the retros folder, else the first YYYY-MM-DD of the
folder's `README.md`, as in `retro due` (retros folder = `<folder of the profile's
owner_files.decisions>/retros/`, resolved from the repository root = parent of `.factory/`).
`until` = `--today`; its whole day counts.

retro-facts.json (UTF-8 JSON object), key set pinned here; every count is an integer, hours and
days are numbers, a median or worst of nothing is null:

  repo, since, until                       strings (since, until as YYYY-MM-DD)
  issues.closed                            issues (all kinds) with closedAt in the window
  issues.closed_numbers                    their numbers, ascending
  issues.lead_time_hours.{count,median,worst}
        claim to close, in hours, for the closed issues that have a claim comment. The claim is
        the EARLIEST comment whose body holds the marker `pulsesign-issue-claim`; its createdAt
        is the claim time. Median of an even count = mean of the middle two.
  prs.merged                               PRs with mergedAt in the window
  prs.past_limit_merges                    of those, the ones with review_rounds > 2
  prs.items[]                              one per merged PR: number, review_rounds,
        red_ci_rounds, decides_lines, past_limit (bool)
        review_rounds = comments with a line that STARTS with `Review round <k>:` (k a number),
        counted once per comment; red_ci_rounds = runs of the repository on the PR's head branch
        with conclusion `failure` (any time); decides_lines = lines of the CURRENT decisions file
        that start with `Decides: #<number of the PR>` followed by a space or the end of line.
  ci.runs                                  runs (workflow runs) with createdAt in the window
  ci.red_runs_on_main                      of those, headBranch `main`, conclusion `failure`
  ci.flake_candidates                      distinct (workflowName, headSha) pairs, runs in the
        window, with a `failure` run and a LATER (createdAt) `success` run
  ci.slowest_jobs[]                        {name, seconds}: jobs of the NEWEST 50 runs in the
        window only (newest by createdAt, ties by run id descending; D85), one entry per job name
        (its longest completedAt - startedAt), descending by seconds (ties by name), at most 5;
        job names pass through the same scrub as all output text. `run view <id> --json jobs` is
        called only for those runs; older runs in the window are not read for jobs.
  ci.slowest_jobs_runs                     the number of runs whose jobs were read:
        min(50, ci.runs). `ci.runs` and every other CI count still cover all runs in the window.
        The tool may run independent gh calls of the same shapes concurrently; the facts do not
        depend on call order.
  passes.count                             `pass-start` events of the progress file
        ($LF_PROGRESS_FILE, else ~/.lf-factory/progress.jsonl) whose `at` is in the window
  passes.timeouts                          of those passes, the ones whose `pass-end` result is
        `timeout`
  passes.empty                             passes with no `step` event before the next pass-start
  passes.merges_per_pass                   per pass in file order, the `step` events with substep
        `merge` and status `done` between its pass-start and the next one
  incidents.opened / incidents.closed      issues labelled `type:incident` created / closed in the
                                           window
  incidents.time_to_close_hours.{count,median,worst}   closedAt - createdAt of the closed ones
  decisions.new_entries / amendments / reverts
        diff of the decisions file (profile owner_files.decisions) between its content at the last
        git commit whose committer date is BEFORE `since` 00:00 UTC (empty when none) and the
        working tree: new `## D<n>` headings; new lines that start with `**D<n> amendment`; new
        lines that start with `Reverts: D<n>`. The `**Revert.**` field of an entry is not a revert.
  owner.added / owner.ticked
        the same baseline for the owner file (owner_files.owner): checklist items
        `- [ ] **O<n>` / `- [x] **O<n>` by id; added = ids not in the baseline; ticked = ids
        checked now that were not checked in the baseline (absent or open)
  needs_owner.issue_days                   sum over issues of the days clipped to
        [since 00:00, until + 1 day 00:00) in which the issue carried `status:needs-owner`, from
        `gh api repos/<repo>/issues/<n>/events` (`labeled` / `unlabeled`); a label still on runs
        to the end of the window, and to closedAt when the issue closed with it on
  previous_retro.report                    file name of the previous retro report, or null
  previous_retro.actions_open / actions_closed / actions[]
        previous retro = the newest complete report dated on or before `since`; an action is a
        line of it with an issue reference `#<n>` and a `Verify by: <metric> <op> <value>` part
        (op one of < <= > >= == !=, value a number, metric a dotted path into this file);
        {issue, state "open"|"closed"|"unknown" (the issue list of the repository),
        verify_by: {metric, op, value, current, met}} with current = the metric's value now (null
        when the path is not a number here) and met = the comparison (null without a current).

retro-facts.md: a short Markdown table (at most 60 lines) with the header `| Metric | Value |` and
one row `| <dotted key path> | <value> |` per scalar number of the facts above.

Read only: the only `gh` calls are `issue list|view`, `pr list|view`, `run list|view` and
`api repos/.../issues/<n>/events` (no write flag); no file outside `--out` changes.

Privacy: neither output file nor stdout/stderr holds a token-shaped string (ghp_, gho_, ghs_,
github_pat_, sk-, AKIA, xox) or an email address, whatever the history holds.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import env
from test_issue_12_claims import SITECUSTOMIZE

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

FAKE = Path(__file__).resolve().parent / "fake_gh_retro_collect.py"
REPO = "Shashkist/factory"
TODAY = "2026-12-01"
SINCE = "2026-11-20"
RETROS = Path("docs") / "factory" / "retros"

TOKEN_RX = re.compile(
    r"ghp_[A-Za-z0-9]{10,}|gho_[A-Za-z0-9]{10,}|ghs_[A-Za-z0-9]{10,}|github_pat_[A-Za-z0-9_]{10,}"
    r"|sk-[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{12,}|xox[bp]-[A-Za-z0-9-]{10,}"
)
EMAIL_RX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
# built by concatenation so that no scanner mistakes this file for a leak
GH_TOKEN = "ghp_" + "Q1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6J7k8"
SK_TOKEN = "sk-" + "Zx9Cv8Bn7Mq6We5Rt4Yu3Io2Pa1Sd0Fg"
MAIL_PR = "pr.author" + "@" + "example.com"
MAIL_COMMENT = "reviewer.name" + "@" + "example.org"
MAIL_COMMIT = "dev.one" + "@" + "example.com"
MAIL_FILE = "ops.team" + "@" + "example.net"


def z(day: str, hm: str = "00:00") -> str:
    return f"2026-{day}T{hm}:00Z"


def claim(at: str) -> dict[str, str]:
    body = '<!-- pulsesign-issue-claim\n{"session": "s1", "branch": "f/1-x"}\n-->\nClaimed by s1'
    return {"body": body, "createdAt": at}


def note(body: str, at: str) -> dict[str, str]:
    return {"body": body, "createdAt": at}


def issue(
    n: int,
    state: str = "closed",
    created: str = "2026-11-01T00:00:00Z",
    closed: str | None = None,
    labels: list[str] | None = None,
    comments: list[dict[str, str]] | None = None,
    events: list[dict[str, Any]] | None = None,
    body: str = "",
    title: str | None = None,
) -> dict[str, Any]:
    return {
        "number": n,
        "title": title or f"Issue {n}",
        "state": state,
        "labels": labels or [],
        "createdAt": created,
        "closedAt": closed,
        "body": body,
        "comments": comments or [],
        "events": events or [],
    }


def label_event(kind: str, name: str, at: str) -> dict[str, Any]:
    return {"event": kind, "label": {"name": name}, "created_at": at}


def run(
    rid: int, sha: str, branch: str, conclusion: str, at: str, wf: str = "CI"
) -> dict[str, Any]:
    return {
        "databaseId": rid,
        "workflowName": wf,
        "headSha": sha,
        "headBranch": branch,
        "event": "push",
        "status": "completed",
        "conclusion": conclusion,
        "createdAt": at,
        "attempt": 1,
    }


def job(name: str, seconds: int) -> dict[str, Any]:
    start = "2026-11-25T00:00:00Z"
    end = f"2026-11-25T{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}Z"
    return {"name": name, "conclusion": "success", "startedAt": start, "completedAt": end}


def pr(n: int, head: str, merged: str | None, comments: list[dict[str, str]], **kw: Any) -> dict:
    return {
        "number": n,
        "title": kw.get("title", f"PR {n}"),
        "state": "MERGED" if merged else kw.get("state", "OPEN"),
        "headRefName": head,
        "body": kw.get("body", ""),
        "createdAt": "2026-11-01T00:00:00Z",
        "mergedAt": merged,
        "closedAt": merged,
        "comments": comments,
    }


def default_issues() -> list[dict[str, Any]]:
    needs = "status:needs-owner"
    incident = ["type:incident"]
    return [
        issue(1, closed=z("11-25", "12:00"), comments=[claim(z("11-25", "06:00"))]),
        issue(2, closed=z("11-26", "10:00"), comments=[claim(z("11-25", "10:00"))]),
        issue(
            3,
            closed=z("11-27"),
            comments=[
                note("Starting on this", z("11-23")),
                claim(z("11-24")),
                claim(z("11-26")),
            ],
        ),
        issue(4, closed=z("11-22", "08:00")),
        issue(5, closed=z("11-10", "08:00"), comments=[claim(z("11-09"))]),
        issue(6, state="open"),
        issue(
            20,
            created=z("11-21"),
            closed=z("11-21", "02:00"),
            labels=incident,
            title="Incident: CI failed " + GH_TOKEN,
            body="trace for " + MAIL_PR,
        ),
        issue(21, created=z("11-28"), closed=z("11-28", "10:00"), labels=incident),
        issue(22, state="open", created=z("11-30"), labels=incident),
        issue(23, created=z("11-10", "05:00"), closed=z("11-21", "05:00"), labels=incident),
        issue(
            30,
            state="open",
            events=[
                label_event("labeled", needs, z("11-25")),
                label_event("labeled", "status:ready", z("11-25", "01:00")),
                label_event("unlabeled", needs, z("11-28")),
            ],
        ),
        issue(
            31,
            state="open",
            labels=[needs],
            events=[label_event("labeled", needs, z("11-30"))],
        ),
        issue(
            32,
            state="open",
            events=[
                label_event("labeled", needs, z("11-15")),
                label_event("unlabeled", needs, z("11-21", "12:00")),
            ],
        ),
        issue(
            33,
            closed=z("11-27"),
            labels=[needs],
            events=[label_event("labeled", needs, z("11-26"))],
        ),
        issue(
            34,
            state="open",
            labels=[needs],
            events=[label_event("labeled", needs, z("11-05"))],
        ),
        issue(
            35,
            closed=z("11-10"),
            events=[
                label_event("labeled", needs, z("11-01")),
                label_event("unlabeled", needs, z("11-10")),
            ],
        ),
    ]


def default_prs() -> list[dict[str, Any]]:
    old = [note(f"Review round {k}: CHANGES", z("11-11")) for k in (1, 2, 3, 4, 5)]
    return [
        pr(
            100,
            "f/1-a",
            z("11-25"),
            [
                note("Review round 1: CHANGES at abc1234", z("11-24")),
                note("Review round 2: APPROVE at def5678", z("11-25")),
            ],
            body="uses " + GH_TOKEN,
        ),
        pr(
            101,
            "f/2-b",
            z("11-26"),
            [
                note("Review round 1: CHANGES at a1", z("11-25")),
                note("Review round 2: CHANGES at a2\nReview round 2: CHANGES at a2", z("11-26")),
                note("I think Review round 4: is a joke, contact " + MAIL_COMMENT, z("11-26")),
                note("Review round 3: APPROVE at a3", z("11-26", "12:00")),
            ],
        ),
        pr(102, "f/9-old", z("11-12"), old),
        pr(103, "f/8-open", None, [note("Review round 1: CHANGES at x", z("11-30"))]),
        pr(104, "f/7-closed", None, [], state="CLOSED"),
    ]


def default_runs() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    runs = [
        run(1, "sha-a", "main", "failure", z("11-25", "10:00")),
        run(2, "sha-a", "main", "success", z("11-25", "10:30")),
        run(3, "sha-b", "main", "failure", z("11-26", "09:00")),
        run(4, "sha-c", "main", "success", z("11-26", "11:00")),
        run(5, "sha-d", "f/1-a", "failure", z("11-24", "09:00")),
        run(6, "sha-e", "f/1-a", "success", z("11-24", "10:00")),
        run(7, "sha-f", "f/2-b", "failure", z("11-25", "09:00")),
        run(8, "sha-f", "f/2-b", "failure", z("11-25", "09:30")),
        run(9, "sha-g", "f/2-b", "success", z("11-26", "08:00")),
        run(10, "sha-f", "f/2-b", "success", z("11-25", "11:00"), wf="Deploy"),
        run(11, "sha-old", "main", "failure", z("11-10", "09:00")),
        run(12, "sha-h", "main", "success", z("11-27", "10:00")),
        run(13, "sha-h", "main", "failure", z("11-27", "11:00")),
    ]
    jobs = {
        "1": [job("build", 120), job("test", 600)],
        "2": [job("test", 300)],
        "3": [job("test", 900), job("lint", 30)],
        "4": [job("deploy", 45), job("e2e", 500)],
        "5": [job("docs", 20)],
        "6": [job("package", 10)],
        "7": [job("test", 100)],
        "11": [job("legacy", 9999)],
        "12": [job("test", 10)],
    }
    return runs, jobs


def step(at: str, substep: str, status: str = "done") -> dict[str, Any]:
    return {
        "kind": "step", "at": at, "issue": 1, "repo": REPO, "agent": "m", "role": "manager",
        "station": "ship", "substep": substep, "status": status, "detail": "",
    }  # fmt: skip


def default_events() -> list[str]:
    ev: list[Any] = [
        {"kind": "pass-start", "at": "2026-11-19T23:00:00+00:00", "pass_no": 1},
        step("2026-11-19T23:10:00+00:00", "merge"),
        {"kind": "pass-end", "at": "2026-11-19T23:50:00+00:00", "result": "done"},
        {"kind": "pass-start", "at": "2026-11-25T08:00:00+00:00", "pass_no": 2},
        step("2026-11-25T08:10:00+00:00", "merge"),
        step("2026-11-25T08:20:00+00:00", "merge"),
        step("2026-11-25T08:30:00+00:00", "claim"),
        {"kind": "worker", "at": "2026-11-25T08:31:00+00:00", "worker": "w", "role": "manager"},
        {"kind": "pass-end", "at": "2026-11-25T09:00:00+00:00", "result": "done"},
        {"kind": "pass-start", "at": "2026-11-26T08:00:00+00:00", "pass_no": 3},
        {"kind": "runner-state", "at": "2026-11-26T08:01:00+00:00", "state": "idle"},
        {"kind": "pass-end", "at": "2026-11-26T08:05:00+00:00", "result": "done"},
        {"kind": "pass-start", "at": "2026-11-27T08:00:00+00:00", "pass_no": 4},
        step("2026-11-27T08:10:00+00:00", "merge", "start"),
        step("2026-11-27T08:20:00+00:00", "merge", "done"),
        {"kind": "pass-end", "at": "2026-11-27T10:00:00+00:00", "result": "timeout"},
        {"kind": "pass-start", "at": "2026-11-28T08:00:00+00:00", "pass_no": 5},
        step("2026-11-28T08:10:00+00:00", "claim"),
        {"kind": "pass-end", "at": "2026-11-28T09:00:00+00:00", "result": "done"},
        {"kind": "pass-start", "at": "2026-11-29T08:00:00+00:00", "pass_no": 6},
    ]
    lines = [json.dumps(e) for e in ev]
    lines.insert(4, "{this line is not json")
    return lines


DECISIONS_1 = """# Decisions

## D1 · first
in force · factory · 2026-11-01 · revertible

**Decision.** one.
**Revert.** undo it.

## D2 · second
in force · factory · 2026-11-02 · revertible

**Decision.** two.
**D2 amendment 1 (old).** earlier change.
**Revert.** undo it. Contact {mail}.
"""

DECISIONS_2 = (
    DECISIONS_1
    + """
**D1 amendment 2 (new).** changed in the window.

## D3 · third
in force · factory · 2026-11-22 · revertible

**Decision.** three.
**Revert.** undo it.

## D4 · fourth
in force · factory · 2026-11-22 · revertible

**Decision.** four replaces two.
Reverts: D2
Decides: #101 round 3
**Revert.** undo it.
**D3 amendment 1 (new).** also changed.
"""
)

DECISIONS_3 = (
    DECISIONS_2
    + """
## D5 · fifth
in force · factory · 2026-11-28 · revertible

**Decision.** five.
Decides: #1015 round 3
Decides: #101
**Revert.** undo it.
"""
)

OWNER_1 = "# Owner\n\n- [ ] **O1 (#10): first.** do it.\n- [x] **O2 (#11): second.** done.\n"
OWNER_2 = (
    OWNER_1.replace("- [ ] **O1", "- [x] **O1")
    + "- [ ] **O3 (#12): third.** do it.\n- [x] **O4 (#13): fourth.** done at once.\n"
)

REPORT = """# Retro 2026-11-20

status: complete

## 1. Previous retro actions

## Actions
- #1 Fix the flaky deploy. Verify by: ci.red_runs_on_main < 3
- #2 Lower the lead time. Verify by: issues.lead_time_hours.median <= 10
- #6 An open one. Verify by: ci.flake_candidates == 0
- #50 Not in this list. Verify by: nosuch.metric > 1
- A line with no issue reference. Verify by: ci.runs > 0
- #7 No metric line here.
"""

UNFINISHED = "# Retro\n\nstatus: unfinished\n- #6 x. Verify by: ci.runs > 0\n"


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
        (self.base / "home").mkdir()
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        self.state_path = base / "state.json"
        self.progress = base / "progress.jsonl"
        self.out = base / "out"

    def set_repo(
        self,
        issues: list[dict[str, Any]],
        prs: list[dict[str, Any]],
        runs: list[dict[str, Any]],
        jobs: dict[str, list[dict[str, Any]]],
    ) -> None:
        repos = {REPO: {"issues": issues, "prs": prs, "runs": runs, "jobs": jobs}}
        self.state_path.write_text(json.dumps({"calls": [], "repos": repos}), encoding="utf-8")

    def git(self, *args: str, date: str | None = None) -> None:
        e = env()
        if date:
            e["GIT_AUTHOR_DATE"] = e["GIT_COMMITTER_DATE"] = date
        cmd = ["git", "-c", "user.name=Dev One", "-c", f"user.email={MAIL_COMMIT}",
               "-c", "commit.gpgsign=false", *args]  # fmt: skip
        r = subprocess.run(cmd, cwd=self.cwd, env=e, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    def commit_files(self, files: dict[str, str], date: str) -> None:
        for name, text in files.items():
            p = self.cwd / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        self.git("add", *files)
        self.git("commit", "-q", "-m", "state update", date=date)

    def history(self) -> None:
        self.git("init", "-q")
        mail = MAIL_FILE
        self.commit_files(
            {
                "docs/factory/DECISIONS.md": DECISIONS_1.format(mail=mail),
                "docs/factory/OWNER.md": OWNER_1,
            },
            "2026-11-15T10:00:00+00:00",
        )
        self.commit_files(
            {
                "docs/factory/DECISIONS.md": DECISIONS_2.format(mail=mail),
                "docs/factory/OWNER.md": OWNER_2,
            },
            "2026-11-22T09:00:00+00:00",
        )
        self.commit_files(
            {"docs/factory/DECISIONS.md": DECISIONS_3.format(mail=mail)},
            "2026-11-28T09:00:00+00:00",
        )

    def report(self, name: str, text: str) -> None:
        folder = self.cwd / RETROS
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")

    def run(self, *argv: str, repo: str = REPO) -> subprocess.CompletedProcess[str]:
        home = str(self.base / "home")
        e = env(
            {
                "FAKE_GH_STATE": str(self.state_path),
                "HOME": home,
                "USERPROFILE": home,
                "LF_PROGRESS_FILE": str(self.progress),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"  # the fake-gh site folder must not gain .pyc files
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "retro", "collect", "--repo", repo, *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def collect(self, since: str = SINCE) -> subprocess.CompletedProcess[str]:
        return self.run("--since", since, "--today", TODAY, "--out", str(self.out))

    def facts(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads((self.out / "retro-facts.json").read_text("utf-8"))
        return data

    def calls(self) -> list[list[str]]:
        calls: list[list[str]] = json.loads(self.state_path.read_text("utf-8"))["calls"]
        return calls

    def snapshot(self) -> dict[str, str]:
        out = {}
        for p in sorted(self.base.rglob("*")):
            rel = p.relative_to(self.base)
            if not p.is_file() or ".git" in rel.parts or rel.parts[0] == "out":
                continue
            if rel.name == "state.json":
                continue
            out[str(rel)] = hashlib.sha256(p.read_bytes()).hexdigest()
        return out


def full_world(base: Path, extra_jobs: bool = False) -> World:
    w = World(base)
    runs, jobs = default_runs()
    if extra_jobs:
        jobs["8"] = [job("push " + SK_TOKEN, 5000)]
    w.set_repo(default_issues(), default_prs(), runs, jobs)
    w.history()
    w.progress.write_text("\n".join(default_events()) + "\n", encoding="utf-8")
    w.report("2026-11-10.md", "# Retro\n\nstatus: complete\n")
    w.report("2026-11-20.md", REPORT)
    w.report("2026-11-30.md", UNFINISHED)
    return w


class Result:
    def __init__(self, world: World, proc: subprocess.CompletedProcess[str], before: dict) -> None:
        self.world = world
        self.proc = proc
        self.before = before
        self.after = world.snapshot()


@pytest.fixture(scope="module")
def main_run(tmp_path_factory: pytest.TempPathFactory) -> Result:
    w = full_world(tmp_path_factory.mktemp("main"))
    before = w.snapshot()
    proc = w.collect()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return Result(w, proc, before)


@pytest.fixture(scope="module")
def facts(main_run: Result) -> dict[str, Any]:
    return main_run.world.facts()


def approx(x: Any, y: float) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool) and abs(x - y) < 0.02


# --- command, files, key set ---


def test_collect_writes_exactly_the_two_files_into_out(main_run: Result) -> None:
    names = sorted(p.name for p in main_run.world.out.iterdir())
    assert names == ["retro-facts.json", "retro-facts.md"]


def test_facts_name_the_repository_and_the_window(facts: dict[str, Any]) -> None:
    assert facts["repo"] == REPO
    assert facts["since"] == SINCE
    assert facts["until"] == TODAY


def test_facts_hold_the_documented_key_set(facts: dict[str, Any]) -> None:
    top = {"issues", "prs", "ci", "passes", "incidents", "decisions", "owner", "needs_owner"}
    assert top | {"previous_retro"} <= set(facts)
    assert {"closed", "closed_numbers", "lead_time_hours"} <= set(facts["issues"])
    assert {"count", "median", "worst"} <= set(facts["issues"]["lead_time_hours"])
    assert {"merged", "past_limit_merges", "items"} <= set(facts["prs"])
    assert {"runs", "red_runs_on_main", "flake_candidates", "slowest_jobs"} <= set(facts["ci"])
    assert {"count", "timeouts", "empty", "merges_per_pass"} <= set(facts["passes"])
    assert {"opened", "closed", "time_to_close_hours"} <= set(facts["incidents"])
    assert {"new_entries", "amendments", "reverts"} <= set(facts["decisions"])
    assert {"added", "ticked"} <= set(facts["owner"])
    assert "issue_days" in facts["needs_owner"]
    assert {"report", "actions_open", "actions_closed", "actions"} <= set(facts["previous_retro"])


def test_markdown_is_a_short_table_of_the_numbers(main_run: Result) -> None:
    text = (main_run.world.out / "retro-facts.md").read_text("utf-8")
    lines = text.splitlines()
    assert len(lines) <= 60
    assert any(re.match(r"\|\s*Metric\s*\|\s*Value\s*\|", ln) for ln in lines), text
    rows = {}
    for ln in lines:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) == 2:
            rows[cells[0]] = cells[1]
    expected = {
        "issues.closed": 8,
        "issues.lead_time_hours.median": 24,
        "issues.lead_time_hours.worst": 72,
        "prs.merged": 2,
        "prs.past_limit_merges": 1,
        "ci.runs": 12,
        "ci.red_runs_on_main": 3,
        "ci.flake_candidates": 1,
        "passes.count": 5,
        "passes.timeouts": 1,
        "passes.empty": 2,
        "incidents.opened": 3,
        "incidents.closed": 3,
        "decisions.new_entries": 3,
        "owner.added": 2,
        "owner.ticked": 2,
        "needs_owner.issue_days": 19.5,
        "previous_retro.actions_open": 1,
    }
    for key, want in expected.items():
        assert key in rows, f"no row for {key}: {text}"
        assert approx(float(rows[key]), want), (key, rows[key], want)


# --- issues and lead time ---


def test_issues_closed_counts_the_window_only(facts: dict[str, Any]) -> None:
    assert facts["issues"]["closed"] == 8
    assert facts["issues"]["closed_numbers"] == [1, 2, 3, 4, 20, 21, 23, 33]


def test_lead_time_median_is_claim_to_close(facts: dict[str, Any]) -> None:
    lt = facts["issues"]["lead_time_hours"]
    assert lt["count"] == 3  # 6 h, 24 h, 72 h; issue 4 has no claim, 5 closed before the window
    assert approx(lt["median"], 24)


def test_lead_time_worst_uses_the_earliest_claim_comment(facts: dict[str, Any]) -> None:
    assert approx(facts["issues"]["lead_time_hours"]["worst"], 72)


def test_lead_time_median_of_an_even_count_is_the_mean_of_the_middle(tmp_path: Path) -> None:
    w = World(tmp_path)
    issues = [
        issue(1, closed=z("11-25", "12:00"), comments=[claim(z("11-25", "06:00"))]),
        issue(2, closed=z("11-26", "10:00"), comments=[claim(z("11-25", "10:00"))]),
    ]
    w.set_repo(issues, [], [], {})
    w.history()
    assert w.collect().returncode == 0
    lt = w.facts()["issues"]["lead_time_hours"]
    assert lt["count"] == 2
    assert approx(lt["median"], 15)
    assert approx(lt["worst"], 24)


# --- pull requests ---


def item(facts: dict[str, Any], n: int) -> dict[str, Any]:
    found = [i for i in facts["prs"]["items"] if i["number"] == n]
    assert len(found) == 1, facts["prs"]["items"]
    return dict(found[0])


def test_only_merged_prs_in_the_window_are_listed(facts: dict[str, Any]) -> None:
    assert facts["prs"]["merged"] == 2
    assert sorted(i["number"] for i in facts["prs"]["items"]) == [100, 101]


def test_review_rounds_count_the_comments_that_start_a_round(facts: dict[str, Any]) -> None:
    assert item(facts, 100)["review_rounds"] == 2


def test_review_rounds_ignore_prose_and_count_a_comment_once(facts: dict[str, Any]) -> None:
    # round 2 twice in one comment, and a sentence that mentions "Review round 4:"
    assert item(facts, 101)["review_rounds"] == 3


def test_red_ci_rounds_are_failed_runs_on_the_head_branch(facts: dict[str, Any]) -> None:
    assert item(facts, 100)["red_ci_rounds"] == 1
    assert item(facts, 101)["red_ci_rounds"] == 2


def test_past_limit_merges_count_prs_with_more_than_two_rounds(facts: dict[str, Any]) -> None:
    assert facts["prs"]["past_limit_merges"] == 1
    assert item(facts, 101)["past_limit"] is True
    assert item(facts, 100)["past_limit"] is False


def test_decides_lines_are_counted_per_pr_number_exactly(facts: dict[str, Any]) -> None:
    # `Decides: #101 round 3` and `Decides: #101`; `#1015` is another number
    assert item(facts, 101)["decides_lines"] == 2
    assert item(facts, 100)["decides_lines"] == 0


# --- CI ---


def test_ci_runs_are_those_created_in_the_window(facts: dict[str, Any]) -> None:
    assert facts["ci"]["runs"] == 12


def test_red_runs_on_main_count_failures_on_main_only(facts: dict[str, Any]) -> None:
    assert facts["ci"]["red_runs_on_main"] == 3


def test_flake_candidates_are_same_sha_reruns_that_turned_green(facts: dict[str, Any]) -> None:
    # sha-a CI failed then passed. Not: sha-f (the green run is another workflow), sha-h
    # (green then red), sha-b (never green)
    assert facts["ci"]["flake_candidates"] == 1


def test_slowest_jobs_are_the_five_longest_by_name(facts: dict[str, Any]) -> None:
    got = [(j["name"], j["seconds"]) for j in facts["ci"]["slowest_jobs"]]
    assert got == [("test", 900), ("e2e", 500), ("build", 120), ("deploy", 45), ("lint", 30)]


def test_slowest_jobs_runs_is_the_run_count_below_fifty(main_run: Result) -> None:
    assert main_run.world.facts()["ci"]["slowest_jobs_runs"] == 12


def viewed_ids(w: World) -> list[int]:
    ids = []
    for c in w.calls():
        if c[:2] == ["run", "view"]:
            ids.append(int(next(a for a in c[2:] if a.isdigit())))
    return sorted(ids)


def test_jobs_are_read_for_the_runs_in_the_window_only(main_run: Result) -> None:
    # runs 1..10, 12, 13 are in the window; run 11 is older
    assert sorted(set(viewed_ids(main_run.world))) == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13]


def many_runs_world(base: Path, count: int = 60) -> World:
    """`count` in-window runs, run i created i minutes after midnight on 11-25 (ids 1..count).

    Runs 10 and 11 share a createdAt (a tie at the cut of the newest 50 when count is 60), so the
    higher id (11) is read and the lower (10) is not. Every run i has a job `job-<i>` of 100+i
    seconds; the longest job of all (`ancient`, 7777 s) is in run 10 and the second longest
    (`oldest`, 6666 s) in run 1, both among the 10 oldest.
    """
    w = World(base)
    runs = []
    jobs: dict[str, list[dict[str, Any]]] = {}
    for i in range(1, count + 1):
        minute = 10 if i == 11 else i
        at = z("11-25", f"{minute // 60:02d}:{minute % 60:02d}")
        runs.append(run(i, f"sha-{i}", "main", "success", at))
        jobs[str(i)] = [job(f"job-{i}", 100 + i)]
    if count >= 10:
        jobs["10"].append(job("ancient", 7777))
        jobs["1"].append(job("oldest", 6666))
    w.set_repo([], [], runs, jobs)
    w.git("init", "-q")
    w.commit_files({"docs/factory/DECISIONS.md": "# Decisions\n"}, "2026-11-01T00:00:00+00:00")
    return w


def test_job_durations_come_from_the_newest_fifty_runs_only(tmp_path: Path) -> None:
    w = many_runs_world(tmp_path)
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    f = w.facts()
    names = [j["name"] for j in f["ci"]["slowest_jobs"]]
    assert "ancient" not in names and "oldest" not in names
    got = [(j["name"], j["seconds"]) for j in f["ci"]["slowest_jobs"]]
    assert got == [(f"job-{i}", 100 + i) for i in (60, 59, 58, 57, 56)]
    assert f["ci"]["slowest_jobs_runs"] == 50
    assert f["ci"]["runs"] == 60


def test_run_view_is_called_for_exactly_the_newest_fifty_run_ids(tmp_path: Path) -> None:
    w = many_runs_world(tmp_path)
    assert w.collect().returncode == 0
    # ids 1..10 are the oldest ten (10 loses the createdAt tie with 11 on the higher id)
    assert viewed_ids(w) == list(range(11, 61))


def test_exactly_fifty_runs_are_all_read(tmp_path: Path) -> None:
    w = many_runs_world(tmp_path, count=50)
    assert w.collect().returncode == 0
    f = w.facts()
    assert f["ci"]["runs"] == 50 and f["ci"]["slowest_jobs_runs"] == 50
    assert viewed_ids(w) == list(range(1, 51))
    assert f["ci"]["slowest_jobs"][0] == {"name": "ancient", "seconds": 7777}


def test_the_fake_gh_records_every_call_once_under_concurrent_invocations(tmp_path: Path) -> None:
    w = many_runs_world(tmp_path, count=5)
    e = env({"FAKE_GH_STATE": str(w.state_path)})
    procs = [
        subprocess.Popen(
            [sys.executable, str(FAKE), "run", "view", str(i % 5 + 1), "--json", "jobs",
             "-R", REPO],  # fmt: skip
            env=e,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for i in range(40)
    ]
    outs = [p.communicate(timeout=120) for p in procs]
    assert [p.returncode for p in procs] == [0] * 40, outs
    json.loads(w.state_path.read_text("utf-8"))  # not corrupted
    assert sorted(viewed_ids(w)) == sorted(i % 5 + 1 for i in range(40))
    assert not list(tmp_path.glob("state.json.*")), "no lock or temp file is left behind"


# --- passes ---


def test_passes_are_counted_from_the_progress_events(facts: dict[str, Any]) -> None:
    assert facts["passes"]["count"] == 5


def test_pass_timeouts(facts: dict[str, Any]) -> None:
    assert facts["passes"]["timeouts"] == 1


def test_empty_passes_have_no_step_event(facts: dict[str, Any]) -> None:
    assert facts["passes"]["empty"] == 2  # the idle one, and the last, which never ended


def test_merges_per_pass_in_file_order(facts: dict[str, Any]) -> None:
    assert facts["passes"]["merges_per_pass"] == [2, 0, 1, 0, 0]


def test_no_progress_file_means_no_passes(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    w.progress.unlink()
    assert w.collect().returncode == 0
    p = w.facts()["passes"]
    assert (p["count"], p["timeouts"], p["empty"], p["merges_per_pass"]) == (0, 0, 0, [])


# --- incidents ---


def test_incidents_opened_and_closed(facts: dict[str, Any]) -> None:
    assert facts["incidents"]["opened"] == 3  # 20, 21, 22 (23 was opened before the window)
    assert facts["incidents"]["closed"] == 3  # 20, 21, 23


def test_incident_time_to_close(facts: dict[str, Any]) -> None:
    t = facts["incidents"]["time_to_close_hours"]
    assert t["count"] == 3  # 2 h, 10 h, 264 h
    assert approx(t["median"], 10)
    assert approx(t["worst"], 264)


# --- decisions and the owner file ---


def test_new_decision_entries_since_the_date(facts: dict[str, Any]) -> None:
    assert facts["decisions"]["new_entries"] == 3  # D3, D4, D5


def test_decision_amendments_are_new_amendment_lines_only(facts: dict[str, Any]) -> None:
    assert facts["decisions"]["amendments"] == 2  # D1 amendment 2, D3 amendment 1; not D2's old one


def test_decision_reverts_are_reverts_lines_not_the_revert_field(facts: dict[str, Any]) -> None:
    assert facts["decisions"]["reverts"] == 1


def test_decision_baseline_moves_with_the_since_date(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    assert w.collect("2026-11-23").returncode == 0
    d = w.facts()["decisions"]
    assert (d["new_entries"], d["amendments"], d["reverts"]) == (1, 0, 0)
    assert w.facts()["owner"] == {"added": 0, "ticked": 0}


def test_a_commit_on_the_since_day_counts_as_since(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    assert w.collect("2026-11-22").returncode == 0
    assert w.facts()["decisions"]["new_entries"] == 3


def test_owner_items_added_and_ticked(facts: dict[str, Any]) -> None:
    assert facts["owner"]["added"] == 2  # O3, O4
    assert facts["owner"]["ticked"] == 2  # O1 ticked, O4 added already ticked; O2 was before


# --- needs-owner days ---


def test_needs_owner_issue_days(facts: dict[str, Any]) -> None:
    # 30: 3 d; 31: still on, 2 d to the end of 12-01; 32: clipped, 1.5 d; 33: closed with it, 1 d;
    # 34: on since before the window, 12 d; 35: ended before the window, 0
    assert approx(facts["needs_owner"]["issue_days"], 19.5)


# --- previous retro actions ---


def test_previous_retro_is_the_newest_complete_report(facts: dict[str, Any]) -> None:
    assert facts["previous_retro"]["report"] == "2026-11-20.md"


def test_previous_retro_actions_open_and_closed(facts: dict[str, Any]) -> None:
    p = facts["previous_retro"]
    assert p["actions_open"] == 1  # #6
    assert p["actions_closed"] == 2  # #1, #2; #50 is unknown; no-reference lines are not actions
    assert sorted(a["issue"] for a in p["actions"]) == [1, 2, 6, 50]


def test_previous_retro_verify_by_metric_now(facts: dict[str, Any]) -> None:
    by = {a["issue"]: a for a in facts["previous_retro"]["actions"]}
    v1 = by[1]["verify_by"]
    assert (v1["metric"], v1["op"], v1["value"]) == ("ci.red_runs_on_main", "<", 3)
    assert v1["current"] == 3
    assert v1["met"] is False
    v2 = by[2]["verify_by"]
    assert approx(v2["current"], 24) and v2["met"] is False
    v6 = by[6]["verify_by"]
    assert v6["current"] == 1 and v6["met"] is False
    assert by[1]["state"] == "closed" and by[6]["state"] == "open"


def test_unknown_issue_and_metric_are_null_not_errors(facts: dict[str, Any]) -> None:
    by = {a["issue"]: a for a in facts["previous_retro"]["actions"]}
    assert by[50]["state"] == "unknown"
    assert by[50]["verify_by"]["current"] is None
    assert by[50]["verify_by"]["met"] is None


# --- --since last and the README ---


def test_since_last_is_the_newest_complete_report_date(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    assert w.collect(SINCE).returncode == 0
    explicit = json.dumps(w.facts(), sort_keys=True)
    assert w.collect("last").returncode == 0
    assert w.facts()["since"] == SINCE  # the unfinished 11-30 report does not count
    assert json.dumps(w.facts(), sort_keys=True) == explicit


def test_since_last_falls_back_to_the_readme_start_date(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    for f in (w.cwd / RETROS).glob("20*.md"):
        f.unlink()
    (w.cwd / RETROS / "README.md").write_text("Retro clock started 2026-11-20.\n", "utf-8")
    assert w.collect("last").returncode == 0
    f = w.facts()
    assert f["since"] == SINCE
    assert f["issues"]["closed"] == 8
    assert f["previous_retro"]["actions"] == []
    assert f["previous_retro"]["report"] is None


def test_since_last_without_a_report_or_readme_gives_no_verdict(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    for f in (w.cwd / RETROS).glob("*.md"):
        f.unlink()
    r = w.collect("last")
    assert r.returncode == 4, r.stdout + r.stderr
    assert r.stdout.strip() == ""
    assert r.stderr.strip()
    assert not (w.out / "retro-facts.json").exists()


def test_a_bad_since_date_is_a_usage_error(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    for bad in ("2026-13-45", "yesterday", "26-11-20"):
        r = w.collect(bad)
        assert r.returncode == 2, (bad, r.stdout + r.stderr)
        assert "invalid choice" not in r.stderr, "the command must exist first"
        assert "date" in r.stderr.lower(), r.stderr
        assert not (w.out / "retro-facts.json").exists()


def test_since_is_required(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    r = w.run("--out", str(w.out))
    assert r.returncode == 2
    assert "invalid choice" not in r.stderr and "--since" in r.stderr, r.stderr


def test_a_failing_gh_gives_no_verdict(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    r = w.run("--since", SINCE, "--today", TODAY, "--out", str(w.out), repo="Shashkist/nope")
    assert r.returncode == 4, r.stdout + r.stderr
    assert r.stdout.strip() == ""
    assert not (w.out / "retro-facts.json").exists()


# --- an empty history ---


def test_an_empty_history_gives_zeros_and_nulls(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_repo([], [], [], {})
    w.git("init", "-q")
    w.commit_files({"docs/factory/DECISIONS.md": "# Decisions\n"}, "2026-11-01T00:00:00+00:00")
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    f = w.facts()
    assert f["issues"]["closed"] == 0
    assert f["issues"]["lead_time_hours"]["median"] is None
    assert f["issues"]["lead_time_hours"]["worst"] is None
    assert (f["prs"]["merged"], f["ci"]["runs"], f["ci"]["slowest_jobs"]) == (0, 0, [])
    assert f["ci"]["slowest_jobs_runs"] == 0
    assert f["incidents"]["opened"] == 0 and f["incidents"]["time_to_close_hours"]["median"] is None
    assert f["needs_owner"]["issue_days"] == 0
    assert f["previous_retro"]["actions_open"] == 0


# --- read only, privacy ---


def test_only_read_gh_calls_are_made(main_run: Result) -> None:
    calls = main_run.world.calls()
    assert calls
    allowed = {("issue", "list"), ("issue", "view"), ("pr", "list"), ("pr", "view"),
               ("run", "list"), ("run", "view"), ("api",)}  # fmt: skip
    for c in calls:
        key = tuple(c[:2]) if c[0] != "api" else ("api",)
        assert key in allowed, c
        assert not any(a in ("-X", "--method", "-f", "-F", "--field", "--input") for a in c), c


def test_nothing_changes_outside_out(main_run: Result) -> None:
    assert main_run.after == main_run.before


def test_the_command_creates_a_missing_out_directory(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    nested = tmp_path / "deep" / "er" / "out"
    r = w.run("--since", SINCE, "--today", TODAY, "--out", str(nested))
    assert r.returncode == 0, r.stdout + r.stderr
    assert (nested / "retro-facts.json").is_file() and (nested / "retro-facts.md").is_file()


def test_the_output_holds_no_token_and_no_email(tmp_path: Path) -> None:
    w = full_world(tmp_path, extra_jobs=True)
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    texts = [
        (w.out / "retro-facts.json").read_text("utf-8"),
        (w.out / "retro-facts.md").read_text("utf-8"),
        r.stdout,
        r.stderr,
    ]
    for t in texts:
        assert not TOKEN_RX.search(t), TOKEN_RX.search(t)
        assert not EMAIL_RX.search(t), EMAIL_RX.search(t)
    # the run still holds its numbers: the slow job with a token in its name is not dropped
    assert w.facts()["ci"]["runs"] == 12
    assert w.facts()["ci"]["slowest_jobs"][0]["seconds"] == 5000


def test_the_default_world_output_holds_no_secret_either(main_run: Result) -> None:
    for name in ("retro-facts.json", "retro-facts.md"):
        t = (main_run.world.out / name).read_text("utf-8")
        for needle in (GH_TOKEN, SK_TOKEN, MAIL_PR, MAIL_COMMENT, MAIL_COMMIT, MAIL_FILE):
            assert needle not in t, name


def test_output_is_identical_on_a_second_run(tmp_path: Path) -> None:
    w = full_world(tmp_path)
    assert w.collect().returncode == 0
    first = (w.out / "retro-facts.json").read_text("utf-8")
    md = (w.out / "retro-facts.md").read_text("utf-8")
    assert w.collect().returncode == 0
    assert (w.out / "retro-facts.json").read_text("utf-8") == first
    assert (w.out / "retro-facts.md").read_text("utf-8") == md
