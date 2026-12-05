"""``factory-tools flaky scan``: flaky tests found from CI history, handled by a rule (spec 20).

A pure decision core (``find_flakes``, ``decide``) and a thin ``gh`` layer. Reads runs, the jobs
of the runs that could hold a flake, and issues; the only writes are ``issue create``. Issue
bodies hold test names, counts and run ids, never log text.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from factory_tools import profile as profile_mod
from factory_tools import retro, retro_collect

THRESHOLD = 2
LIMIT = "1000"
TITLE = "flaky: "
RUN_FIELDS = (
    "databaseId,workflowName,headSha,headBranch,status,conclusion,createdAt,attempt,"
    "event,displayTitle"
)
SEARCH = 'in:title "flaky:"'
QUARANTINE_RETROS = 2
_SHA = re.compile(r"\b[0-9a-fA-F]{7,40}\b")
_RUN_URL = re.compile(r"/actions/runs/(\d+)")
DEPLOY = "Deploy"
MAIN = "main"
NAME_MAX = 100


@dataclass
class Flake:
    runs: list[int] = field(default_factory=list)
    blocked: bool = False
    incident: int | None = None


def _day(value: Any) -> date | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC).date()
    except ValueError:
        return None


def _name(text: str) -> str:
    """A test name safe for a public title: scrubbed and capped."""
    return retro_collect.scrub(text).strip()[:NAME_MAX]


def _attempts(run: dict[str, Any]) -> int:
    try:
        return max(1, int(run.get("attempt") or 1))
    except (TypeError, ValueError):
        return 1


def _when(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _sha(run: dict[str, Any]) -> str:
    """The commit a run is about: a ``workflow_run`` run (a Deploy) names the commit it deployed
    in its title, the first whole word of 7 to 40 hex digits; else its head SHA."""
    if run.get("event") == "workflow_run":
        found = _SHA.search(str(run.get("displayTitle") or ""))
        if found:
            return found.group(0)
    return str(run.get("headSha"))


def _repeats(job: dict[str, Any], run_jobs: list[dict[str, Any]]) -> bool:
    """A failure that only repeats another job's: that job failed and completed before this one
    started (a gate that needs it)."""
    start = _when(job.get("startedAt"))
    if job.get("conclusion") != "failure" or start is None:
        return False
    return any(
        o is not job and o.get("conclusion") == "failure" and (end := _when(o.get("completedAt")))
        and end <= start
        for o in run_jobs
    )  # fmt: skip


Key = tuple[str, str, str]


def candidate_groups(runs: list[dict[str, Any]]) -> dict[Key, list[dict[str, Any]]]:
    """Attempts grouped by (workflow, SHA, event), oldest first; only groups that can hold a flake.

    A run that was re-run counts as one entry per attempt (``attempt`` 1..N, the same id,
    ``runs`` keeps the latest attempt's number as ``latest``); the earlier attempts have no known
    conclusion. A group is a candidate when it has a re-run, or when a run failed before the last.
    """
    groups: dict[Key, list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        n = _attempts(r)
        for k in range(1, n + 1):
            e = dict(r, attempt=k, latest=n)
            if k < n:
                e["conclusion"] = None
            groups[(str(r.get("workflowName")), _sha(r), str(r.get("event")))].append(e)
    out = {}
    for key, rs in groups.items():
        rs.sort(key=lambda r: (str(r.get("createdAt")), int(r["databaseId"]), r["attempt"]))
        rerun = any(r["latest"] > 1 for r in rs)
        if len(rs) > 1 and (rerun or any(r.get("conclusion") == "failure" for r in rs[:-1])):
            out[key] = rs
    return out


def find_flakes(
    groups: dict[Key, list[dict[str, Any]]],
    jobs: dict[tuple[int, int], list[dict[str, Any]]],
    deploy: str = DEPLOY,
    default_branch: str = MAIN,
) -> dict[str, list[Flake]]:
    """Per test name, its flakes: a job failed, then passed in a later run (or attempt) of the
    same SHA and event. ``jobs`` is keyed by (run id, attempt). A failure that only repeats another
    job's (see ``_repeats``) is not a failure."""
    found: dict[str, list[Flake]] = defaultdict(list)
    for (workflow, _, _), rs in groups.items():

        def of(r: dict[str, Any]) -> list[dict[str, Any]]:
            return jobs.get((int(r["databaseId"]), r["attempt"]), [])

        names = {str(j.get("name")) for r in rs for j in of(r)}
        for name in sorted(names):
            seq = [
                (r, j.get("conclusion"))
                for r in rs
                for j in of(r)
                if j.get("name") == name and not _repeats(j, of(r))
            ]
            fail = next((i for i, (_, c) in enumerate(seq) if c == "failure"), None)
            if fail is None:
                continue
            ok = next((i for i in range(fail + 1, len(seq)) if seq[i][1] == "success"), None)
            if ok is None:
                continue
            failed = seq[fail][0]
            blocked = workflow == deploy or failed.get("headBranch") == default_branch
            found[_name(f"{workflow} / {name}")].append(
                Flake([int(failed["databaseId"]), int(seq[ok][0]["databaseId"])], blocked)
            )
    return found


def decide(
    found: dict[str, list[Flake]],
    open_issues: dict[str, int],
    quarantine: str | None,
) -> list[dict[str, Any]]:
    """One entry per test with a flake; its action is ``open`` (to do), ``exists`` or ``none``."""
    out = []
    for test in sorted(found):
        flakes = found[test]
        over = len(flakes) >= THRESHOLD
        blocked = any(f.blocked for f in flakes)
        issue = open_issues.get(TITLE + test) if over else None
        out.append({
            "test": test,
            "flakes": len(flakes),
            "runs": [rid for f in flakes for rid in f.runs],
            "blocked": blocked,
            "priority": ("p1" if blocked else "p2") if over else None,
            "action": "none" if not over else "exists" if issue else "open",
            "issue": issue,
            "quarantined": over and quarantine is not None,
        })  # fmt: skip
    return out


def issue_body(entry: dict[str, Any], flakes: list[Flake], quarantine: str | None) -> str:
    lines = [
        f"Test: {entry['test']}",
        f"{entry['flakes']} flakes: a failure that passed on a later run of the same commit.",
        "",
    ]
    for f in flakes:
        if f.incident is not None:
            lines.append(f"- incident #{f.incident}")
        elif f.runs[0] == f.runs[1]:
            lines.append(f"- run {f.runs[0]} (failed, then passed on a re-run)")
        else:
            lines.append(f"- runs {f.runs[0]} (failed), {f.runs[1]} (passed)")
    if entry["blocked"]:
        lines += ["", "A flake blocked a merge or a deploy."]
    if quarantine:
        lines += ["", f"Quarantine: mark the test with `{quarantine}` until it is fixed."]
    return "\n".join(lines) + "\n"


def _write(repo: str, title: str, labels: list[str], body: str) -> int:
    cmd = ["gh", "issue", "create", "-R", repo, "--title", title, "--body-file", "-"]
    for lb in labels:
        cmd += ["--label", lb]
    try:
        r = subprocess.run(
            cmd, input=body, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
    except OSError as exc:
        raise retro.NoVerdict(f"gh issue create failed: {exc}") from exc
    if r.returncode != 0:
        raise retro.NoVerdict(f"gh issue create failed: {(r.stderr or '').strip()}")
    tail = r.stdout.strip().rsplit("/", 1)[-1]
    if not tail.isdigit():
        raise retro.NoVerdict("gh issue create: no issue number in the answer")
    return int(tail)


def _default_branch(repo: str) -> str:
    """The default branch of the repository; ``main`` (with a line on stderr) when unread."""
    try:
        got = retro_collect._gh("repo", "view", repo, "--json", "defaultBranchRef")
    except retro.NoVerdict:
        print("default branch unread, counting main", file=sys.stderr)
        return MAIN
    ref = got.get("defaultBranchRef") if isinstance(got, dict) else None
    name = ref.get("name") if isinstance(ref, dict) else None
    return str(name) if name else MAIN


def aged_quarantines(
    issues: list[dict[str, Any]], marker: str | None, retros: Path | None
) -> list[dict[str, str]]:
    """Retro action candidates for the quarantines that outlived ``QUARANTINE_RETROS`` retros.

    A quarantine is an open ``flaky: <test>`` issue whose body names the marker; its age is the
    number of complete retro reports dated after the day the issue was created."""
    if not marker or retros is None:
        return []
    done = sorted(d for d, _n, f in retro._reports(retros) if retro._status(f) == "complete")
    out = []
    for i in issues:
        title, created = str(i.get("title")), _day(i.get("createdAt"))
        if not title.startswith(TITLE) or created is None or marker not in str(i.get("body")):
            continue
        if sum(1 for d in done if d > created) >= QUARANTINE_RETROS:
            out.append({
                "title": f"Fix or remove the quarantined flaky test {_name(title[len(TITLE):])}",
                "priority": "p1",
                "verify_by": "ci.flake_candidates <= 0",
            })  # fmt: skip
    return out


def scan(
    repo: str,
    since: date,
    today: date,
    quarantine: str | None,
    dry: bool,
    deploy: str = DEPLOY,
    retros: Path | None = None,
) -> dict[str, Any]:
    gh = retro_collect._gh
    default = _default_branch(repo)
    listed_runs = gh(
        "run", "list", "-R", repo, "--limit", LIMIT, "--created", f">={since.isoformat()}",
        "--json", RUN_FIELDS,
    )  # fmt: skip
    if len(listed_runs) >= int(LIMIT):
        oldest = min((d for r in listed_runs if (d := _day(r.get("createdAt")))), default=None)
        if oldest is not None and oldest >= since:
            raise retro.NoVerdict(
                f"the run listing is truncated at {LIMIT} runs inside the window: "
                "runs may be missing, use a shorter window"
            )
    runs = [r for r in listed_runs if (d := _day(r.get("createdAt"))) and since <= d <= today]
    groups = candidate_groups(runs)
    keys = sorted(
        {(int(r["databaseId"]), r["attempt"], r["latest"]) for rs in groups.values() for r in rs}
    )

    def view(key: tuple[int, int, int]) -> list[dict[str, Any]]:
        rid, attempt, latest = key
        cmd = ["run", "view", str(rid), "-R", repo]
        if attempt < latest:
            cmd += ["--attempt", str(attempt)]
        got = gh(*cmd, "--json", "jobs")
        return list(got.get("jobs", [])) if isinstance(got, dict) else []

    jobs = {
        (k[0], k[1]): v for k, v in zip(keys, retro_collect._side_by_side(view, keys), strict=True)
    }
    found = find_flakes(groups, jobs, deploy, default)
    incidents = gh(
        "issue", "list", "-R", repo, "--state", "closed", "--label", "type:incident",
        "--label", "flake", "--limit", LIMIT, "--json", "number,body,closedAt",
    )  # fmt: skip
    counted = {rid for fl in found.values() for f in fl for rid in f.runs}
    for i in incidents:
        d = _day(i.get("closedAt"))
        body = str(i.get("body") or "")
        if counted & {int(n) for n in _RUN_URL.findall(body)}:
            continue  # its red run is a flake already counted
        if d and since <= d <= today:
            for line in body.splitlines():
                if line.startswith("Test:") and _name(line[5:]):
                    found[_name(line[5:])].append(Flake([], False, int(i["number"])))
    listed = gh(
        "issue", "list", "-R", repo, "--state", "open", "--search", SEARCH, "--limit", LIMIT,
        "--json", "number,title,body,createdAt",
    )  # fmt: skip
    open_issues = {str(i["title"]): int(i["number"]) for i in listed}
    tests = decide(found, open_issues, quarantine)
    failed = 0
    for t in tests:
        if t["action"] != "open":
            continue
        title = TITLE + t["test"]
        if dry:
            t["action"] = "would-open"
            print(f"would open {title}")
            continue
        body = issue_body(t, found[t["test"]], quarantine)
        try:
            t["issue"] = _write(repo, title, ["type:bug", f"priority:{t['priority']}"], body)
        except retro.NoVerdict as exc:
            failed += 1
            t["action"] = "failed"
            print(f"not opened {title}: {exc}", file=sys.stderr)
            continue
        t["action"] = "opened"
        print(f"opened {repo}#{t['issue']} {title}")
    return {
        "repo": repo, "since": since.isoformat(), "until": today.isoformat(), "tests": tests,
        "failed": failed, "retro_actions": aged_quarantines(listed, quarantine, retros),
    }  # fmt: skip


def run_command(args: Any) -> int:
    today = args.today or datetime.now(UTC).date()
    prof, root, problems = retro.load_context(args.profile)
    if problems:
        for p in problems:
            print(p, file=sys.stderr)
        return 4
    marker = prof.flaky.quarantine if prof and prof.flaky else None
    try:
        deploy = prof.ship.deploy if prof and prof.ship and prof.ship.deploy else DEPLOY
        decisions = prof.owner_files.decisions if prof else profile_mod.OwnerFiles().decisions
        retros = root / Path(decisions).parent / "retros"
        result = scan(args.repo, args.since, today, marker, args.dry_run, deploy, retros)
    except retro.NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, indent=2)
    return 1 if result["failed"] else 0


def add_commands(groups: Any) -> None:
    g = groups.add_parser("flaky", help="flaky tests from CI history")
    cmds = g.add_subparsers(dest="command", required=True)
    s = cmds.add_parser("scan", help="open one issue per test with 2+ flakes in the window")
    s.add_argument("--since", type=retro._iso_date, required=True, help="YYYY-MM-DD")
    s.add_argument("--repo", required=True, help="owner/name")
    s.add_argument("--profile", default=profile_mod.DEFAULT_PATH)
    s.add_argument("--today", type=retro._iso_date, help="YYYY-MM-DD, replaces the clock (UTC)")
    s.add_argument("--json", help="write the scan result to this file")
    s.add_argument("--dry-run", action="store_true", help="make no write; print what would open")
    s.set_defaults(func=run_command)
