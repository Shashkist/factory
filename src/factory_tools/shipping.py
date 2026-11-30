"""``deploy-status`` and ``wait-budget``: has a commit shipped, and may the pass keep waiting.

Both are read-only. ``deploy-status`` says green, red or pending from the workflow runs of the
default branch; ``wait-budget`` says wait or stop from the clock.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from factory_tools import claims, profile

GREEN, RED, PENDING = "green", "red", "pending"
CODES = {GREEN: 0, RED: 1, PENDING: 3}
NO_VERDICT = 4
_RED = {"failure", "timed_out", "startup_failure"}
_AHEAD = {"identical", "ahead"}
_PR_EVENTS = {"pull_request", "pull_request_target"}

Gh = Callable[[list[str]], str]


EARLIEST = datetime.min.replace(tzinfo=UTC)
NEVER = datetime.max.replace(tzinfo=UTC)
PAGE = 100
MAX_PAGES = 10


def _api(gh: Gh, path: str) -> Any:
    return json.loads(gh(["api", "repos/{owner}/{repo}" + (f"/{path}" if path else "")]))


def _runs(gh: Gh, workflow_id: Any, branch: str) -> Iterator[dict[str, Any]]:
    """The runs of one workflow on ``branch``, newest first, page by page and only on demand."""
    for page in range(1, MAX_PAGES + 1):
        query = f"branch={branch}&per_page={PAGE}&page={page}"
        runs = _api(gh, f"actions/workflows/{workflow_id}/runs?{query}")["workflow_runs"]
        yield from runs
        if len(runs) < PAGE:
            return


def decide(
    runs: Iterable[dict[str, Any]],
    sha: str,
    branch: str,
    gh: Gh,
    not_before: datetime = EARLIEST,
) -> tuple[str, str | None]:
    """The verdict of one workflow for ``sha`` and the completion time of its deciding green run.

    The newest completed relevant run decides; cancelled and skipped runs prove nothing. A run
    is relevant when it ran on the default branch at ``sha`` or at a later commit (``sha`` is
    an ancestor of its head, by compare), and was not started by a pull request. The scan stops
    at the first run whose head is older than ``sha``. A run of a later head counts only when it
    was created at or after ``not_before`` (by default any does).
    """
    for run in runs:
        if run.get("head_branch") != branch or run.get("status") != "completed":
            continue
        if run.get("event") in _PR_EVENTS:  # a fork's pull request from its own `main`
            continue
        if run["conclusion"] != "success" and run["conclusion"] not in _RED:
            continue
        head = run["head_sha"]
        if head != sha:
            if _parse(run["created_at"]) < not_before:
                continue
            relation = _compare(gh, sha, head)
            if relation == "behind":  # runs come newest first: every later one is older too
                break
            if relation not in _AHEAD:
                continue
        green = run["conclusion"] == "success"
        return (GREEN, run["updated_at"]) if green else (RED, None)
    return PENDING, None


def _compare(gh: Gh, base: str, head: str) -> str:
    return str(_api(gh, f"compare/{base}...{head}").get("status"))


def overall(verdicts: list[str]) -> str:
    """Red if any workflow is red, else green if all are green, else pending."""
    if RED in verdicts:
        return RED
    return GREEN if all(v == GREEN for v in verdicts) else PENDING


def status(sha: str, ci: str, deploy: str | None, gh: Gh) -> tuple[str, dict[str, str]]:
    branch = _api(gh, "")["default_branch"]
    ids = {w["name"]: w["id"] for w in _api(gh, "actions/workflows")["workflows"]}

    def runs(name: str) -> Iterable[dict[str, Any]]:
        return _runs(gh, ids[name], branch) if name in ids else []

    per = {}
    per["ci"], done = decide(runs(ci), sha, branch, gh)
    if deploy:
        floor = _parse(done) if done else NEVER
        per["deploy"], _ = decide(runs(deploy), sha, branch, gh, floor)
    return overall(list(per.values())), per


def _deploy_status(args: argparse.Namespace) -> int:
    ship = profile.Ship()  # no --profile and no .factory/factory.yaml: the documented defaults
    if args.profile or Path(profile.DEFAULT_PATH).is_file():
        prof, problems = profile.load_profile(args.profile or profile.DEFAULT_PATH)
        if prof is None:
            print("no verdict: profile " + "; ".join(f"{p.path}: {p.message}" for p in problems))
            return NO_VERDICT
        ship = prof.ship
    try:
        verdict, per = status(args.sha, ship.ci, ship.deploy, claims.scoped(claims._run, args.repo))
    except (RuntimeError, ValueError, KeyError, TypeError, OSError) as e:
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
    if not all(math.isfinite(x) for x in (expected, budget_min, limit_min)):
        raise ValueError("minutes must be finite numbers")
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
    ds.add_argument("--profile", help=f"default {profile.DEFAULT_PATH}, else the defaults")
    ds.set_defaults(func=_deploy_status)

    wb = groups.add_parser("wait-budget", help="wait or stop: is there time to wait for CI/Deploy")
    wb.add_argument("--pass-start", required=True, help="ISO 8601 UTC start of the pass")
    wb.add_argument("--expected-minutes", required=True, type=float, help="CI plus Deploy time")
    wb.add_argument("--now", help="ISO 8601 UTC (default: the current time)")
    wb.add_argument("--budget-minutes", type=float, default=75)
    wb.add_argument("--run-limit-minutes", type=float, default=110)
    wb.set_defaults(func=_wait_budget)
