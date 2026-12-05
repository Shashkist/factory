"""Exam for #286: flaky scan follow-ups (review of #171). Spec: section 20, item 4 and Ledger.

Reuses the #171 fixtures (`Hist`, `World`, the fake `gh` in fake_gh_flaky.py, which this issue's
exam extends: `repo view`, `--search in:title "..."`, and `run list` that prints only the
`--json` fields it is asked for). Contract fixed here where the issue leaves it open (each one is
a revertible decision of this exam; the scan keeps every #171 behaviour that is not named):

1. Default branch. The scan reads it with `gh repo view <owner/name> --json defaultBranchRef`
   (`-R owner/name` is as good) and takes it where #171 took the branch `main`: a flake whose
   failing run is on the default branch is `blocked` (p1). A branch named `main` that is not the
   default branch is no longer special. The `Deploy` workflow stays blocking.
2. Gate jobs. No new profile key. `gh run view --json jobs` gives every job `startedAt` and
   `completedAt`. A failure of job J in an attempt is a REPEAT, and is skipped, when another job
   of the same attempt failed and completed at or before J's `startedAt` (J ran after it: a
   gate that `needs` the shards). Jobs that failed side by side (overlapping times), a gate that
   failed with no other job failing, and jobs without timestamps are all still counted.
3. Deploy SHA. A run whose `event` is `workflow_run` is grouped by the SHA it deployed: the first
   whole word of 7 to 40 hex digits in its `displayTitle`, compared as written. No such word:
   its `headSha`, as before. `run list` must ask for `displayTitle` and `event`.
4. Events. Runs of one workflow on one SHA are grouped per `event` (a `pull_request` run and a
   `push` run of one SHA are not one history); `run list` must ask for `event`.
5. Incidents. Either the scan no longer reads incident issues, or it keeps reading them and
   (a) an incident that names a run of a flake it already counted (its body holds
   `/actions/runs/<id>`) is not one more flake, (b) the methodology documents the `flake` label
   and the `Test:` line. Both outcomes pass; counting twice, or counting undocumented, does not.
6. Duplicates. Every read of open issues passes `--search` with `in:title "flaky:"`.
7. Quarantine age. The age of a quarantine is the number of COMPLETE retro reports
   (`status: complete`, in the retros folder beside the decisions file, dated by file name) dated
   after the day its open `flaky: <test>` issue was created (`createdAt`). With the profile key
   `flaky.quarantine` set, a quarantined test (open `flaky:` issue whose body names the marker)
   with 2 or more such retros is raised: the `--json` result gets the top-level key
   `retro_actions`, a list of candidates for `retro actions --candidates`: {title (holds the test
   name), priority ("p0"|"p1"|"p2"), verify_by ("<metric> <op> <value>")}. Younger quarantines,
   a quarantine whose issue is closed, and a profile without the key raise nothing.
8. JUnit. Either the docs declare the test-level path out of scope (a paragraph naming JUnit,
   flaky and a scope word), or the scan reads it (not covered here: that outcome needs its own
   exam round).
"""

import json
import re
from pathlib import Path
from typing import Any

from helpers import ROOT
from test_issue_171_flaky_scan import REPO, Hist, World, created, z

MARKER = "lf_quarantine"
RETROS = Path("docs") / "factory" / "retros"


class W(World):
    """A #171 world whose fake gh has a default branch and honours --json fields."""

    def __init__(self, base: Path, profile: str | None = "", default_branch: str = "main") -> None:
        super().__init__(base, profile)
        self.default_branch = default_branch

    def set_repo(self, hist: Hist, issues: list[dict[str, Any]] | None = None) -> None:
        super().set_repo(hist, issues)
        state = json.loads(self.state_path.read_text("utf-8"))
        state["honor_json_fields"] = True
        state["repos"][REPO]["default_branch"] = self.default_branch
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def go(self, hist: Hist, issues: list[dict[str, Any]] | None = None, *extra: str) -> None:
        self.set_repo(hist, issues)
        p = self.scan(*extra)
        assert p.returncode == 0, p.stdout + p.stderr


def tag(h: Hist, rid: int, **fields: Any) -> None:
    """Set run fields (event, displayTitle, ...) on run `rid`."""
    (run,) = [r for r in h.runs if r["databaseId"] == rid]
    run.update(fields)


# --- 1: the default branch ---


def test_a_flake_on_the_default_branch_is_blocking_when_it_is_not_called_main(
    tmp_path: Path,
) -> None:
    h = Hist()
    h.pair(101, "CI", "test", "t1", "trunk", "11-22")
    h.pair(103, "CI", "test", "t2", "trunk", "11-24")
    w = W(tmp_path, default_branch="trunk")
    w.go(h)
    t = w.by_test()["CI / test"]
    assert t["blocked"] is True and t["priority"] == "p1"
    assert "priority:p1" in created(w)["flaky: CI / test"]["labels"]


def test_a_branch_called_main_is_not_blocking_when_the_default_branch_is_another(
    tmp_path: Path,
) -> None:
    h = Hist()
    h.pair(101, "CI", "lint", "m1", "main", "11-22")
    h.pair(103, "CI", "lint", "m2", "main", "11-24")
    w = W(tmp_path, default_branch="trunk")
    w.go(h)
    t = w.by_test()["CI / lint"]
    assert t["blocked"] is False and t["priority"] == "p2"
    assert "priority:p2" in created(w)["flaky: CI / lint"]["labels"]


def test_the_scan_asks_gh_for_the_default_branch_of_the_repository(tmp_path: Path) -> None:
    h = Hist()
    h.pair(101, "CI", "test", "t1", "trunk", "11-22")
    w = W(tmp_path, default_branch="trunk")
    w.go(h)
    views = [c for c in w.calls() if c[:2] == ["repo", "view"]]
    assert views, w.calls()
    assert any("defaultBranchRef" in " ".join(c) for c in views), views
    assert any(REPO in c for c in views), views


def test_a_deploy_flake_is_still_blocking_with_another_default_branch(tmp_path: Path) -> None:
    h = Hist()
    h.pair(101, "Deploy", "smoke", "d1", "f/x", "11-22")
    h.pair(103, "Deploy", "smoke", "d2", "f/y", "11-24")
    w = W(tmp_path, default_branch="trunk")
    w.go(h)
    assert w.by_test()["Deploy / smoke"]["priority"] == "p1"


# --- 2: a gate job that only repeats another job's failure ---


def job(name: str, concl: str, start: str | None = None, end: str | None = None) -> dict[str, Any]:
    j: dict[str, Any] = {"name": name, "conclusion": concl}
    if start:
        j["startedAt"] = f"2026-11-22T{start}:00Z"
    if end:
        j["completedAt"] = f"2026-11-22T{end}:00Z"
    return j


def rerun_jobs(
    h: Hist, rid: int, wf: str, sha: str, day: str, *attempts: list[dict[str, Any]]
) -> None:
    """A re-run run with exact jobs (timestamps included) in every attempt."""
    h.rerun(rid, wf, sha, "f/g", z(day), *[{} for _ in attempts])
    h.jobs[str(rid)] = attempts[-1]
    h.attempt_jobs[str(rid)] = {str(i): a for i, a in enumerate(attempts, 1)}
    for r in h.runs:
        if r["databaseId"] == rid:
            r["conclusion"] = "success"


def sharded(start_gate: str = "09:11") -> list[list[dict[str, Any]]]:
    """Attempt 1: shard-7 fails, the gate fails after it; attempt 2: all green."""
    return [
        [
            job("shard-1", "success", "09:00", "09:08"),
            job("shard-7", "failure", "09:00", "09:10"),
            job("gate", "failure", start_gate, "09:12"),
        ],
        [
            job("shard-1", "success", "10:00", "10:08"),
            job("shard-7", "success", "10:00", "10:10"),
            job("gate", "success", "10:11", "10:12"),
        ],
    ]


def test_a_gate_that_only_repeats_a_shard_failure_is_not_reported(tmp_path: Path) -> None:
    h = Hist()
    rerun_jobs(h, 301, "CI", "s1", "11-22", *sharded())
    rerun_jobs(h, 303, "CI", "s2", "11-24", *sharded())
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / shard-7"]["flakes"] == 2
    assert "CI / gate" not in w.by_test()
    assert "flaky: CI / gate" not in created(w)
    assert "flaky: CI / shard-7" in created(w)


def test_the_gate_is_skipped_across_separate_runs_of_one_sha_too(tmp_path: Path) -> None:
    h = Hist()
    for rid, sha, day in ((301, "s1", "11-22"), (303, "s2", "11-24")):
        h.add(rid, "CI", sha, "f/g", z(day, "09:00"), a="x")
        h.jobs[str(rid)] = sharded()[0]
        h.runs[-1]["conclusion"] = "failure"
        h.add(rid + 1, "CI", sha, "f/g", z(day, "10:00"), a="x")
        h.jobs[str(rid + 1)] = sharded()[1]
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / shard-7"]["flakes"] == 2
    assert "CI / gate" not in w.by_test()


def test_jobs_that_failed_side_by_side_are_both_reported(tmp_path: Path) -> None:
    both = [
        [job("test", "failure", "09:00", "09:05"), job("lint", "failure", "09:00", "09:08")],
        [job("test", "success", "10:00", "10:05"), job("lint", "success", "10:00", "10:08")],
    ]
    h = Hist()
    rerun_jobs(h, 301, "CI", "s1", "11-22", *both)
    rerun_jobs(h, 303, "CI", "s2", "11-24", *both)
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / test"]["flakes"] == 2
    assert w.by_test()["CI / lint"]["flakes"] == 2


def test_a_job_that_fails_alone_is_reported_even_when_it_looks_like_a_gate(
    tmp_path: Path,
) -> None:
    alone = [
        [job("shard-1", "success", "09:00", "09:08"), job("gate", "failure", "09:11", "09:12")],
        [job("shard-1", "success", "10:00", "10:08"), job("gate", "success", "10:11", "10:12")],
    ]
    h = Hist()
    rerun_jobs(h, 301, "CI", "s1", "11-22", *alone)
    rerun_jobs(h, 303, "CI", "s2", "11-24", *alone)
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / gate"]["flakes"] == 2


def test_failures_without_timestamps_are_all_reported(tmp_path: Path) -> None:
    bare = [
        [job("shard-7", "failure"), job("gate", "failure")],
        [job("shard-7", "success"), job("gate", "success")],
    ]
    h = Hist()
    rerun_jobs(h, 301, "CI", "s1", "11-22", *bare)
    rerun_jobs(h, 303, "CI", "s2", "11-24", *bare)
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / gate"]["flakes"] == 2
    assert w.by_test()["CI / shard-7"]["flakes"] == 2


# --- 3: a workflow_run Deploy is grouped by the SHA it deployed ---


def deploy_run(h: Hist, rid: int, sha: str, title: str, at: str, **jobs: str) -> None:
    h.add(rid, "Deploy", sha, "main", at, **jobs)
    tag(h, rid, event="workflow_run", displayTitle=title)


def test_deploys_of_different_shas_are_not_one_history_whatever_their_head_sha(
    tmp_path: Path,
) -> None:
    h = Hist()
    # main's head (headSha) is the same for all four runs; the deployed SHAs differ
    deploy_run(h, 101, "head1", "Deploy aaaaaaa1", z("11-22", "10:00"), ship="failure")
    deploy_run(h, 102, "head1", "Deploy bbbbbbb2", z("11-22", "10:30"), ship="success")
    deploy_run(h, 103, "head1", "Deploy ccccccc3", z("11-24", "10:00"), ship="failure")
    deploy_run(h, 104, "head1", "Deploy ddddddd4", z("11-24", "10:30"), ship="success")
    w = W(tmp_path)
    w.go(h)
    assert "Deploy / ship" not in w.by_test()
    assert "flaky: Deploy / ship" not in created(w)


def test_deploys_of_one_deployed_sha_are_one_history_whatever_their_head_sha(
    tmp_path: Path,
) -> None:
    h = Hist()
    deploy_run(h, 101, "head1", "Deploy aaaaaaa1", z("11-22", "10:00"), smoke="failure")
    deploy_run(h, 102, "head2", "Deploy aaaaaaa1", z("11-22", "10:30"), smoke="success")
    deploy_run(h, 103, "head3", "Deploy ccccccc3", z("11-24", "10:00"), smoke="failure")
    deploy_run(h, 104, "head4", "Deploy ccccccc3", z("11-24", "10:30"), smoke="success")
    w = W(tmp_path)
    w.go(h)
    t = w.by_test()["Deploy / smoke"]
    assert t["flakes"] == 2 and set(t["runs"]) == {101, 102, 103, 104}
    assert t["blocked"] is True and t["priority"] == "p1"
    assert "flaky: Deploy / smoke" in created(w)


def test_a_deploy_title_without_a_sha_falls_back_to_the_head_sha(tmp_path: Path) -> None:
    h = Hist()
    for rid, head, day in ((101, "head1", "11-22"), (103, "head2", "11-24")):
        deploy_run(h, rid, head, "Deploy to production", z(day, "10:00"), smoke="failure")
        deploy_run(h, rid + 1, head, "Deploy to production", z(day, "10:30"), smoke="success")
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["Deploy / smoke"]["flakes"] == 2


def test_the_title_sha_is_read_only_for_workflow_run_events(tmp_path: Path) -> None:
    h = Hist()
    for rid, head, day in ((101, "head1", "11-22"), (103, "head2", "11-24")):
        h.add(rid, "CI", head, "f/x", z(day, "10:00"), test="failure")
        h.add(rid + 1, "CI", head, "f/x", z(day, "10:30"), test="success")
        tag(h, rid, displayTitle="Fix aaaaaaa1")
        tag(h, rid + 1, displayTitle="Fix bbbbbbb2")
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / test"]["flakes"] == 2


def test_the_scan_asks_gh_for_the_title_and_the_event_of_each_run(tmp_path: Path) -> None:
    h = Hist()
    h.pair(101, "CI", "test", "s1", "f/x", "11-22")
    w = W(tmp_path)
    w.go(h)
    listing = next(c for c in w.calls() if c[:2] == ["run", "list"])
    fields = listing[listing.index("--json") + 1].split(",")
    assert "displayTitle" in fields and "event" in fields, fields


# --- 4: a pull_request run and a push run on one SHA ---


def test_a_pull_request_run_and_a_push_run_on_one_sha_are_not_fail_then_pass(
    tmp_path: Path,
) -> None:
    h = Hist()
    for rid, sha, day in ((101, "p1", "11-22"), (103, "p2", "11-24")):
        h.add(rid, "CI", sha, "f/x", z(day, "10:00"), test="failure")
        h.add(rid + 1, "CI", sha, "f/x", z(day, "10:30"), test="success")
        tag(h, rid, event="pull_request")
        tag(h, rid + 1, event="push")
    for rid, sha, day in ((111, "p3", "11-25"), (113, "p4", "11-26")):  # the other way round
        h.add(rid, "CI", sha, "f/x", z(day, "10:00"), lint="failure")
        h.add(rid + 1, "CI", sha, "f/x", z(day, "10:30"), lint="success")
        tag(h, rid, event="push")
        tag(h, rid + 1, event="pull_request")
    w = W(tmp_path)
    w.go(h)
    assert "CI / test" not in w.by_test()
    assert "CI / lint" not in w.by_test()
    assert w.flaky_issues() == []


def test_two_pull_request_runs_of_one_sha_are_still_fail_then_pass(tmp_path: Path) -> None:
    h = Hist()
    for rid, sha, day in ((101, "p1", "11-22"), (103, "p2", "11-24")):
        h.pair(rid, "CI", "unit", sha, "f/x", day)
        tag(h, rid, event="pull_request")
        tag(h, rid + 1, event="pull_request")
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / unit"]["flakes"] == 2


def test_two_push_runs_of_one_sha_are_still_fail_then_pass(tmp_path: Path) -> None:
    h = Hist()
    for rid, sha, day in ((101, "p1", "11-22"), (103, "p2", "11-24")):
        h.pair(rid, "CI", "integ", sha, "f/x", day)
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / integ"]["flakes"] == 2


def test_a_rerun_of_a_pull_request_run_is_still_a_flake(tmp_path: Path) -> None:
    h = Hist()
    h.rerun(301, "CI", "r1", "f/r", z("11-22"), {"test": "failure"}, {"test": "success"})
    h.rerun(303, "CI", "r2", "f/r", z("11-24"), {"test": "failure"}, {"test": "success"})
    tag(h, 301, event="pull_request")
    tag(h, 303, event="pull_request")
    w = W(tmp_path)
    w.go(h)
    assert w.by_test()["CI / test"]["flakes"] == 2


# --- 5: the incident path ---

DOC_FILES = [
    ROOT / "docs" / "methodology.md",
    ROOT / "docs" / "ci.md",
    ROOT / "docs" / "retro.md",
    *sorted((ROOT / "plugin" / "skills").glob("*/SKILL.md")),
    *sorted((ROOT / "plugin" / "agents").glob("*.md")),
    *sorted((ROOT / "plugin" / "opencode" / ".opencode").rglob("*.md")),
]


def paragraphs(files: list[Path]) -> list[tuple[Path, str]]:
    out = []
    for f in files:
        if f.is_file():
            out += [(f, p) for p in re.split(r"\n\s*\n", f.read_text("utf-8"))]
    return out


def flake_incident(n: int, test: str, run: int | None, closed: str) -> dict[str, Any]:
    url = f"https://github.com/{REPO}/actions/runs/{run}" if run else "no run link"
    return {
        "number": n, "title": "Incident: CI failed", "state": "closed",
        "labels": ["type:incident", "flake"], "createdAt": z("11-25", "00:00"),
        "closedAt": closed, "body": f"The CI workflow failed: {url}\nTest: {test}\n",
    }  # fmt: skip


def test_a_red_run_with_its_own_incident_counts_once(tmp_path: Path) -> None:
    h = Hist()
    h.pair(101, "CI", "test", "i1", "main", "11-22")  # run 101 red, then green on the same SHA
    w = W(tmp_path)
    w.go(h, [flake_incident(40, "CI / test", 101, z("11-23"))])
    assert w.by_test()["CI / test"]["flakes"] == 1


def test_an_incident_counted_alone_is_documented_with_its_label_and_test_line(
    tmp_path: Path,
) -> None:
    h = Hist()
    h.pair(101, "CI", "other", "i1", "f/x", "11-22")
    w = W(tmp_path)
    w.go(h, [flake_incident(42, "CI / lonely", None, z("11-23"))])
    if "CI / lonely" not in w.by_test():
        return  # the incident path was removed: nothing to document
    assert w.by_test()["CI / lonely"]["flakes"] == 1
    hits = [
        f
        for f, p in paragraphs(DOC_FILES)
        if "incident" in p.lower() and "`flake`" in p and "Test:" in p
    ]
    assert hits, "the scan counts a closed incident labelled flake, but no methodology doc says so"


# --- 6: duplicate detection searches by title ---


def test_the_duplicate_check_finds_an_open_issue_beyond_the_first_thousand(
    tmp_path: Path,
) -> None:
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-22")
    h.pair(103, "CI", "test", "a2", "f/y", "11-24")
    issues = [
        {
            "number": 2000 + k, "title": f"Task {k}", "state": "open", "labels": ["type:bug"],
            "createdAt": z("11-21", "00:00"), "closedAt": None, "body": "",
        }
        for k in range(1100)
    ]
    issues.append(
        {
            "number": 5, "title": "flaky: CI / test", "state": "open",
            "labels": ["type:bug", "priority:p2"], "createdAt": z("11-21", "00:00"),
            "closedAt": None, "body": "",
        }
    )
    w = W(tmp_path)
    w.go(h, issues)
    t = w.by_test()["CI / test"]
    assert t["action"] == "exists" and t["issue"] == 5
    assert [i["title"] for i in w.flaky_issues()].count("flaky: CI / test") == 1
    assert [c for c in w.calls() if c[:2] == ["issue", "create"]] == []


def test_every_read_of_open_issues_is_a_title_search_for_flaky(tmp_path: Path) -> None:
    h = Hist()
    h.pair(101, "CI", "test", "a1", "f/x", "11-22")
    h.pair(103, "CI", "test", "a2", "f/y", "11-24")
    w = W(tmp_path)
    w.go(h)
    opened = []
    for c in w.calls():
        if c[:2] != ["issue", "list"]:
            continue
        state = c[c.index("--state") + 1] if "--state" in c else "open"
        if state in ("open", "all"):
            opened.append(c)
    assert opened, w.calls()
    for c in opened:
        assert "--search" in c, c
        query = c[c.index("--search") + 1]
        assert "in:title" in query and "flaky:" in query, c


# --- 7: a quarantine older than 2 retros is a retro action ---

VERIFY = re.compile(r"\w+(\.\w+)* (<=|>=|==|!=|<|>) -?\d+(\.\d+)?")
QUARANTINE_BODY = (
    "Test: CI / test\n2 flakes: a failure that passed on a later run of the same commit.\n\n"
    f"Quarantine: mark the test with `{MARKER}` until it is fixed.\n"
)


def quarantined(created_at: str = "2026-10-01T09:00:00Z", state: str = "open") -> dict[str, Any]:
    return {
        "number": 7, "title": "flaky: CI / test", "state": state, "labels": ["type:bug"],
        "createdAt": created_at, "closedAt": None if state == "open" else z("11-01"),
        "body": QUARANTINE_BODY,
    }  # fmt: skip


def retros(w: W, *days: str, status: str = "complete") -> None:
    folder = w.cwd / RETROS
    folder.mkdir(parents=True, exist_ok=True)
    for d in days:
        (folder / f"{d}.md").write_text(f"# Retro {d}\n\nstatus: {status}\n", encoding="utf-8")


def quiet_history() -> Hist:
    h = Hist()
    h.add(101, "CI", "q1", "f/x", z("11-22"), test="success")
    return h


QUARANTINE_PROFILE = f"flaky:\n  quarantine: {MARKER}\n"


def raised(w: W) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = w.result().get("retro_actions") or []
    return out


def test_a_quarantine_older_than_two_retros_is_raised_as_a_retro_action(tmp_path: Path) -> None:
    w = W(tmp_path, profile=QUARANTINE_PROFILE)
    retros(w, "2026-09-10", "2026-10-15", "2026-11-05", "2026-11-20")  # three after 2026-10-01
    w.go(quiet_history(), [quarantined()])
    (action,) = raised(w)
    assert "CI / test" in action["title"]
    assert action["priority"] in ("p0", "p1", "p2")
    assert VERIFY.fullmatch(action["verify_by"]), action["verify_by"]


def test_the_raised_action_is_a_valid_candidate_for_retro_actions(tmp_path: Path) -> None:
    w = W(tmp_path, profile=QUARANTINE_PROFILE)
    retros(w, "2026-10-15", "2026-11-05", "2026-11-20")
    w.go(quiet_history(), [quarantined()])
    (action,) = raised(w)
    cand = tmp_path / "cand.json"
    cand.write_text(json.dumps([action]), encoding="utf-8")
    report = tmp_path / "report.md"
    report.write_text("# Retro\n\nstatus: unfinished\n\n## 9. Improvements\n", encoding="utf-8")
    p = w.tool(
        "retro", "actions", "--repo", REPO, "--candidates", str(cand), "--report", str(report),
        "--dry-run",
    )  # fmt: skip
    assert p.returncode == 0, p.stdout + p.stderr
    assert any(
        ln.startswith("would open ") and "CI / test" in ln for ln in p.stdout.splitlines()
    ), p.stdout


def test_a_quarantine_of_one_retro_is_not_raised(tmp_path: Path) -> None:
    w = W(tmp_path, profile=QUARANTINE_PROFILE)
    retros(w, "2026-09-10", "2026-09-20", "2026-11-20")  # only one after 2026-10-01
    w.go(quiet_history(), [quarantined()])
    assert raised(w) == []


def test_a_quarantine_younger_than_every_retro_is_not_raised(tmp_path: Path) -> None:
    w = W(tmp_path, profile=QUARANTINE_PROFILE)
    retros(w, "2026-09-10", "2026-09-20", "2026-09-30")  # three retros, all before the issue
    w.go(quiet_history(), [quarantined()])
    assert raised(w) == []


def test_unfinished_retro_reports_do_not_age_a_quarantine(tmp_path: Path) -> None:
    w = W(tmp_path, profile=QUARANTINE_PROFILE)
    retros(w, "2026-10-15", "2026-11-05", "2026-11-20", status="unfinished")
    w.go(quiet_history(), [quarantined()])
    assert raised(w) == []


def test_without_the_quarantine_key_an_old_flaky_issue_raises_nothing(tmp_path: Path) -> None:
    w = W(tmp_path)
    retros(w, "2026-10-15", "2026-11-05", "2026-11-20")
    w.go(quiet_history(), [quarantined()])
    assert raised(w) == []


def test_a_closed_quarantine_issue_raises_nothing(tmp_path: Path) -> None:
    w = W(tmp_path, profile=QUARANTINE_PROFILE)
    retros(w, "2026-10-15", "2026-11-05", "2026-11-20")
    w.go(quiet_history(), [quarantined(state="closed")])
    assert raised(w) == []


# --- 8: the JUnit path is declared out of scope (or scanned) ---

DOCS = sorted((ROOT / "docs").glob("*.md")) + DOC_FILES


def test_the_junit_path_is_declared_out_of_scope_in_the_docs() -> None:
    scope = re.compile(
        r"out of scope|not scanned|not read|does not (?:scan|read)|not covered|not part of",
        re.I,
    )
    hits = [
        f
        for f, p in paragraphs(DOCS)
        if "junit" in p.lower() and "flak" in p.lower() and scope.search(p)
    ]
    assert hits, "no doc says the test-level (JUnit) flake path is out of scope"
