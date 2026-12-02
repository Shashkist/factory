"""``factory-tools flaky scan``: flaky tests found from CI history, handled by a rule (spec 20).

A pure decision core (``find_flakes``, ``decide``) and a thin ``gh`` layer. Reads runs, the jobs
of the runs that could hold a flake, and issues; the only writes are ``issue create``. Issue
bodies hold test names, counts and run ids, never log text.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from factory_tools import profile as profile_mod
from factory_tools import retro, retro_collect

THRESHOLD = 2
LIMIT = "1000"
TITLE = "flaky: "
RUN_FIELDS = "databaseId,workflowName,headSha,headBranch,status,conclusion,createdAt"
DEPLOY = "Deploy"
MAIN = "main"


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


def candidate_groups(runs: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Runs grouped by (workflow, head SHA), oldest first; only groups that could hold a flake
    (two or more runs, one of them failed before the last)."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in runs:
        groups[(str(r.get("workflowName")), str(r.get("headSha")))].append(r)
    out = {}
    for key, rs in groups.items():
        rs.sort(key=lambda r: (str(r.get("createdAt")), int(r["databaseId"])))
        if len(rs) > 1 and any(r.get("conclusion") == "failure" for r in rs[:-1]):
            out[key] = rs
    return out


def find_flakes(
    groups: dict[tuple[str, str], list[dict[str, Any]]],
    jobs: dict[int, list[dict[str, Any]]],
) -> dict[str, list[Flake]]:
    """Per test name, its flakes: a job failed, then passed in a later run of the same SHA."""
    found: dict[str, list[Flake]] = defaultdict(list)
    for (workflow, _sha), rs in groups.items():
        names = {str(j.get("name")) for r in rs for j in jobs.get(int(r["databaseId"]), [])}
        for name in sorted(names):
            seq = [
                (r, j.get("conclusion"))
                for r in rs
                for j in jobs.get(int(r["databaseId"]), [])
                if j.get("name") == name
            ]
            fail = next((i for i, (_, c) in enumerate(seq) if c == "failure"), None)
            if fail is None:
                continue
            ok = next((i for i in range(fail + 1, len(seq)) if seq[i][1] == "success"), None)
            if ok is None:
                continue
            failed = seq[fail][0]
            blocked = workflow == DEPLOY or failed.get("headBranch") == MAIN
            found[f"{workflow} / {name}"].append(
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


def scan(repo: str, since: date, today: date, quarantine: str | None, dry: bool) -> dict[str, Any]:
    gh = retro_collect._gh
    runs = [
        r
        for r in gh("run", "list", "-R", repo, "--limit", LIMIT, "--json", RUN_FIELDS)
        if (d := _day(r.get("createdAt"))) and since <= d <= today
    ]
    groups = candidate_groups(runs)
    ids = [int(r["databaseId"]) for rs in groups.values() for r in rs]

    def view(rid: int) -> list[dict[str, Any]]:
        got = gh("run", "view", str(rid), "-R", repo, "--json", "jobs")
        return list(got.get("jobs", [])) if isinstance(got, dict) else []

    jobs = dict(zip(ids, retro_collect._side_by_side(view, ids), strict=True))
    found = find_flakes(groups, jobs)
    incidents = gh(
        "issue", "list", "-R", repo, "--state", "closed", "--label", "type:incident",
        "--label", "flake", "--limit", LIMIT, "--json", "number,body,closedAt",
    )  # fmt: skip
    for i in incidents:
        d = _day(i.get("closedAt"))
        if d and since <= d <= today:
            for line in str(i.get("body") or "").splitlines():
                if line.startswith("Test:") and line[5:].strip():
                    found[line[5:].strip()].append(Flake([], False, int(i["number"])))
    listed = gh(
        "issue", "list", "-R", repo, "--state", "open", "--limit", LIMIT, "--json", "number,title"
    )
    open_issues = {str(i["title"]): int(i["number"]) for i in listed}
    tests = decide(found, open_issues, quarantine)
    for t in tests:
        if t["action"] != "open":
            continue
        title = TITLE + t["test"]
        if dry:
            t["action"] = "would-open"
            print(f"would open {title}")
            continue
        body = issue_body(t, found[t["test"]], quarantine)
        t["issue"] = _write(repo, title, ["type:bug", f"priority:{t['priority']}"], body)
        t["action"] = "opened"
        print(f"opened {repo}#{t['issue']} {title}")
    return {"repo": repo, "since": since.isoformat(), "until": today.isoformat(), "tests": tests}


def run_command(args: Any) -> int:
    today = args.today or datetime.now(UTC).date()
    prof, _root, problems = retro.load_context(args.profile)
    if problems:
        for p in problems:
            print(p, file=sys.stderr)
        return 4
    marker = prof.flaky.quarantine if prof and prof.flaky else None
    try:
        result = scan(args.repo, args.since, today, marker, args.dry_run)
    except retro.NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, indent=2)
    return 0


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
