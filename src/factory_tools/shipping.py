"""``deploy-status`` and ``wait-budget``: has a commit shipped, and may the pass keep waiting.

Both are read-only. ``deploy-status`` says green, red or pending from the workflow runs of the
default branch; ``wait-budget`` says wait or stop from the clock.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from factory_tools import claims, profile

GREEN, RED, PENDING = "green", "red", "pending"
CODES = {GREEN: 0, RED: 1, PENDING: 3}
NO_VERDICT = 4
_RED = {"failure", "timed_out", "startup_failure"}
_AHEAD = {"identical", "ahead"}

Gh = Callable[[list[str]], str]


def decide(runs: list[dict[str, Any]], sha: str, workflow: str, branch: str, gh: Gh) -> str:
    """The verdict of one workflow for ``sha``: the newest completed relevant run decides.

    Cancelled and skipped runs prove nothing. A run is relevant when it ran on the default
    branch at ``sha`` or at a later commit (``sha`` is an ancestor of its head, by compare).
    """
    mine = [r for r in runs if r.get("name") == workflow and r.get("head_branch") == branch]
    for run in sorted(mine, key=lambda r: (r["created_at"], r["id"]), reverse=True):
        if run["status"] != "completed":
            continue
        if run["conclusion"] != "success" and run["conclusion"] not in _RED:
            continue
        head = run["head_sha"]
        if head == sha or _compare(gh, sha, head) in _AHEAD:
            return GREEN if run["conclusion"] == "success" else RED
    return PENDING


def _compare(gh: Gh, base: str, head: str) -> str:
    out = json.loads(gh(["api", f"repos/{{owner}}/{{repo}}/compare/{base}...{head}"]))
    return str(out.get("status"))


def overall(verdicts: list[str]) -> str:
    """Red if any workflow is red, else green if all are green, else pending."""
    if RED in verdicts:
        return RED
    return GREEN if all(v == GREEN for v in verdicts) else PENDING


def status(sha: str, workflows: dict[str, str | None], gh: Gh) -> tuple[str, dict[str, str]]:
    branch = json.loads(gh(["api", "repos/{owner}/{repo}"]))["default_branch"]
    listed = json.loads(
        gh(["api", f"repos/{{owner}}/{{repo}}/actions/runs?branch={branch}&per_page=100"])
    )
    runs = listed["workflow_runs"]
    per = {
        label: decide(runs, sha, name, branch, gh) for label, name in workflows.items() if name
    }
    return overall(list(per.values())), per


def _deploy_status(args: argparse.Namespace) -> int:
    prof, problems = profile.load_profile(args.profile)
    if prof is None:
        print("no verdict: profile " + "; ".join(f"{p.path}: {p.message}" for p in problems))
        return NO_VERDICT
    try:
        verdict, per = status(
            args.sha,
            {"ci": prof.ship.ci, "deploy": prof.ship.deploy},
            claims.scoped(claims._run, args.repo),
        )
    except (RuntimeError, ValueError, KeyError, TypeError) as e:
        print("no verdict: " + str(e)[:200])
        return NO_VERDICT
    print(verdict)
    for label, v in per.items():
        print(f"{label}: {v}")
    return CODES[verdict]


def budget(
    pass_start: str, now: str | None, expected: float, budget_min: float, limit_min: float
) -> str:
    """``wait`` or ``stop``. Raises ValueError on a bad timestamp or a clock before the start."""
    start = _parse(pass_start)
    at = _parse(now) if now else datetime.now(UTC)
    elapsed = (at - start).total_seconds() / 60
    if elapsed < 0 or expected < 0:
        raise ValueError("the pass cannot start in the future, nor expect negative time")
    return "stop" if elapsed >= budget_min or limit_min - elapsed < expected else "wait"


def _parse(text: str) -> datetime:
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        raise ValueError(f"{text!r} has no UTC offset")
    return when


def _wait_budget(args: argparse.Namespace) -> int:
    try:
        word = budget(
            args.pass_start, args.now, args.expected_minutes,
            args.budget_minutes, args.run_limit_minutes,
        )
    except ValueError as e:
        print("bad input: " + str(e))
        return NO_VERDICT
    print(word)
    return 0 if word == "wait" else 1


def add_commands(groups: Any) -> None:
    ds = groups.add_parser("deploy-status", help="green, red or pending: has <sha> shipped")
    ds.add_argument("sha")
    ds.add_argument("--repo", help="owner/name, when not this checkout's")
    ds.add_argument("--profile", default=profile.DEFAULT_PATH)
    ds.set_defaults(func=_deploy_status)

    wb = groups.add_parser("wait-budget", help="wait or stop: is there time to wait for CI/Deploy")
    wb.add_argument("--pass-start", required=True, help="ISO 8601 UTC start of the pass")
    wb.add_argument("--expected-minutes", required=True, type=float, help="CI plus Deploy time")
    wb.add_argument("--now", help="ISO 8601 UTC (default: the current time)")
    wb.add_argument("--budget-minutes", type=float, default=75)
    wb.add_argument("--run-limit-minutes", type=float, default=110)
    wb.set_defaults(func=_wait_budget)
