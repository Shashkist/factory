"""``deploy-status`` and ``wait-budget``: has a commit shipped, and may the pass keep waiting.

Both are read-only. ``deploy-status`` says green, red or pending from the workflow runs of the
default branch; ``wait-budget`` says wait or stop from the clock.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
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


def _runs(
    gh: Gh, workflow_id: Any, branch: str | None, event: str | None = None
) -> Iterator[dict[str, Any]]:
    """The runs of one workflow on ``branch`` (every branch when None), newest first.

    Read page by page and only on demand; ``event`` narrows them to one trigger.
    """
    for page in range(1, MAX_PAGES + 1):
        query = (f"branch={branch}&" if branch else "") + (f"event={event}&" if event else "")
        query += f"per_page={PAGE}&page={page}"
        runs = _api(gh, f"actions/workflows/{workflow_id}/runs?{query}")["workflow_runs"]
        yield from runs
        if len(runs) < PAGE:
            return


def _workflows(gh: Gh) -> dict[str, Any]:
    """Workflow name to id, read 100 to a page (at most ``MAX_PAGES`` pages)."""
    found: dict[str, Any] = {}
    for page in range(1, MAX_PAGES + 1):
        listed = _api(gh, f"actions/workflows?per_page={PAGE}&page={page}")["workflows"]
        found.update({w["name"]: w["id"] for w in listed})
        if len(listed) < PAGE:
            break
    return found


def _ours(run: dict[str, Any], repo: str | None) -> bool:
    """A run whose head commit lives in ``repo`` (a fork's runs are not this repository's)."""
    if not repo:
        return True
    head = (run.get("head_repository") or {}).get("full_name") or ""
    return bool(head.lower() == repo.lower())


class _Memo:
    """An iterable that can be walked again, pulling from ``source`` only when it must."""

    def __init__(self, source: Iterable[dict[str, Any]]) -> None:
        self._it = iter(source)
        self._seen: list[dict[str, Any]] = []

    def __iter__(self) -> Iterator[dict[str, Any]]:
        i = 0
        while True:
            if i == len(self._seen):
                try:
                    self._seen.append(next(self._it))
                except StopIteration:
                    return
            yield self._seen[i]
            i += 1


def _ci_before(
    ci_runs: Iterable[dict[str, Any]], created: datetime, sha: str, branch: str,
    repo: str | None, gh: Gh,
) -> str | None:
    """D63: the newest CI run created before ``created`` is at ``sha`` or later and was green.

    Returns that run's head, or None when the test fails.
    """
    for run in ci_runs:
        if run.get("head_branch") != branch or run.get("event") in _PR_EVENTS:
            continue
        if not _ours(run, repo) or _parse(run["created_at"]) >= created:
            continue
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            return None
        if _parse(run["updated_at"]) > created:
            return None
        head = str(run["head_sha"])
        return head if head == sha or _compare(gh, sha, head) in _AHEAD else None
    return None


def _usable_ci(
    ci_runs: Iterable[dict[str, Any]], branch: str, repo: str | None
) -> Iterator[dict[str, Any]]:
    for run in ci_runs:
        if run.get("head_branch") == branch and run.get("event") not in _PR_EVENTS:
            if _ours(run, repo):
                yield run


def _last_ci_is_newest(
    ci_runs: Iterable[dict[str, Any]], deploy: dict[str, Any], branch: str, repo: str | None
) -> bool:
    """#180: the CI that completed last before the Deploy is the newest one created for its head.

    A rerun of an older CI run completes last without being the newest created, so the Deploy
    it fires carries the head of main but deploys nothing new.
    """
    created = _parse(deploy["created_at"])
    usable = list(_usable_ci(ci_runs, branch, repo))
    done = [
        r for r in usable if r.get("status") == "completed" and _parse(r["updated_at"]) <= created
    ]
    if not done:
        return False
    last = max(done, key=lambda r: (_parse(r["updated_at"]), _parse(r["created_at"])))
    before = [r for r in usable if _parse(r["created_at"]) < created]
    same = [r for r in before if r.get("head_sha") == deploy.get("head_sha")]
    if not same:  # no CI ran at the Deploy's head: the newest created before the Deploy stands in
        same = before
    return max(same, key=lambda r: _parse(r["created_at"])) is last


_TITLE = re.compile(r"Deploy ([0-9a-f]{40})")
_DISPATCH_TITLE = re.compile(r"Deploy ([0-9a-f]{7,40})")


def _titled(run: dict[str, Any], pattern: re.Pattern[str] = _TITLE) -> str | None:
    match = pattern.fullmatch(str(run.get("name") or run.get("display_title") or "").strip())
    return match.group(1) if match else None


def _not_older(sha: str, commit: str, gh: Gh, known: dict[str, bool]) -> bool:
    """``commit`` is ``sha`` or a descendant of it; a failed compare counts as not (cached)."""
    if commit not in known:
        try:
            known[commit] = commit == sha or _compare(gh, sha, commit) in _AHEAD
        except RuntimeError:
            known[commit] = False
    return known[commit]


def _dispatch_counts(
    run: dict[str, Any], sha: str, gh: Gh, known: dict[str, bool] | None = None
) -> bool:
    """#250: a dispatched Deploy naming a commit counts only for the asked commit or a descendant.

    The title may carry a short sha (7 to 40 hex). A commit that is older, diverged or that
    GitHub does not know does not count, and the caller stops the scan.
    """
    named = _titled(run, _DISPATCH_TITLE)
    return named is None or _not_older(sha, named, gh, {} if known is None else known)


def _names_commit(run: dict[str, Any], ci_head: str, gh: Gh) -> bool:
    """#180: the run title ``Deploy <full sha>`` names ``ci_head`` or a descendant of it.

    ``ci_head`` is the head of the newest CI run created before the Deploy, itself at or after
    the asked commit: a title naming an older commit is a stale rerun's Deploy.
    """
    named = _titled(run)
    return named is not None and (named == ci_head or _compare(gh, ci_head, named) in _AHEAD)


def _counts(
    ci_runs: Iterable[dict[str, Any]], run: dict[str, Any], sha: str, branch: str,
    repo: str | None, gh: Gh,
) -> bool:
    ci_head = _ci_before(ci_runs, _parse(run["created_at"]), sha, branch, repo, gh)
    if ci_head is None:
        return False
    if _titled(run) is not None:  # #253: a titled Deploy is decided by its title alone
        return _names_commit(run, ci_head, gh)
    return _last_ci_is_newest(ci_runs, run, branch, repo)


def _started(run: dict[str, Any]) -> datetime:
    """#275: when the run last ran: a re-run moves ``run_started_at``, never ``created_at``."""
    return _parse(run.get("run_started_at") or run["updated_at"])


def _ended(run: dict[str, Any]) -> datetime:
    return _parse(run["updated_at"])


def _is_rival(
    run: dict[str, Any], done: dict[str, Any], sha: str, branch: str, repo: str | None,
    gh: Gh, known: dict[str, bool],
) -> bool:
    """#275 (D94 amendment 3): ``run`` may have deployed older code after or while ``done`` did.

    A rival is a Deploy run other than ``done`` that (a) may have deployed a commit that is
    neither ``sha`` nor a descendant (a dispatch titled ``Deploy <sha>``: that commit; any other
    run: its head), and (b) is unfinished, started after ``done`` started, or ended after it
    ended, whatever its conclusion. Dispatches count from any branch; other runs only on the
    default branch (not pull requests). Skipped runs deployed nothing.
    """
    if run.get("id") == done.get("id") or not _ours(run, repo):
        return False
    if run.get("event") != "workflow_dispatch" and (
        run.get("head_branch") != branch or run.get("event") in _PR_EVENTS
    ):
        return False
    if run.get("status") == "completed" and (
        run.get("conclusion") == "skipped"
        or (_started(run) <= _started(done) and _ended(run) <= _ended(done))
    ):
        return False
    named = _titled(run, _DISPATCH_TITLE) if run.get("event") == "workflow_dispatch" else None
    return not _not_older(sha, named or str(run["head_sha"]), gh, known)


def decide(
    runs: Iterable[dict[str, Any]],
    sha: str,
    branch: str,
    gh: Gh,
    not_before: datetime = EARLIEST,
    repo: str | None = None,
    ci_runs: Iterable[dict[str, Any]] | None = None,
    rivals: Iterable[dict[str, Any]] | None = None,
) -> tuple[str, str | None]:
    """The verdict of one workflow for ``sha`` and the completion time of its deciding green run.

    The newest completed relevant run decides; cancelled and skipped runs prove nothing. A run
    is relevant when it ran on the default branch at ``sha`` or at a later commit (``sha`` is
    an ancestor of its head, by compare), and was not started by a pull request. The scan stops
    at the first run whose head is older than ``sha``. A run of a later head counts only when it
    was created at or after ``not_before`` (by default any does). With ``repo``, only runs
    whose head repository is ``repo`` count. With ``ci_runs``, a ``workflow_run`` run counts only
    when the newest of them created before it was green at ``sha`` or later by its creation, and
    a Deploy titled ``Deploy <full sha>`` counts when the title names that CI run's head or a
    descendant, and only then (#253); an untitled one counts when the CI that completed last by
    then is the newest created for its head (#180: a stale rerun's Deploy). With ``rivals``
    (every run that may have deployed, any branch), a green answer needs none of them to be a
    rival of the deciding run (``_is_rival``, #275).
    """
    known: dict[str, bool] = {}  # commit: is it the asked commit or a descendant (one answer)
    for run in runs:
        if run.get("head_branch") != branch or run.get("status") != "completed":
            continue
        if not _ours(run, repo):
            continue
        if run.get("event") in _PR_EVENTS:  # a fork's pull request from its own `main`
            continue
        if run["conclusion"] != "success" and run["conclusion"] not in _RED:
            continue
        # #250: checked before the time and ancestry rules, so a rollback created before the
        # head's CI ended is not skipped; the server may run an older commit, and an older green
        # Deploy proves nothing.
        if run.get("event") == "workflow_dispatch" and not _dispatch_counts(run, sha, gh, known):
            break
        head = run["head_sha"]
        if head != sha:
            if _parse(run["created_at"]) < not_before:
                continue
            relation = _compare(gh, sha, head)
            if relation == "behind":  # runs come newest first: every later one is older too
                break
            if relation not in _AHEAD:
                continue
        if (  # last: only a run that passed every stop rule above is worth a CI history lookup
            ci_runs is not None
            and run.get("event") == "workflow_run"
            and not _counts(ci_runs, run, sha, branch, repo, gh)
        ):
            continue
        if run["conclusion"] != "success":
            return RED, None
        if rivals is not None:
            if any(_is_rival(r, run, sha, branch, repo, gh, known) for r in rivals):
                return PENDING, None
        return GREEN, run["updated_at"]
    return PENDING, None


def _compare(gh: Gh, base: str, head: str) -> str:
    return str(_api(gh, f"compare/{base}...{head}").get("status"))


def overall(verdicts: list[str]) -> str:
    """Red if any workflow is red, else green if all are green, else pending."""
    if RED in verdicts:
        return RED
    return GREEN if all(v == GREEN for v in verdicts) else PENDING


def status(
    sha: str, ci: str, deploy: str | None, gh: Gh, repo: str | None = None
) -> tuple[str, dict[str, str]]:
    info = _api(gh, "")
    branch = info["default_branch"]
    repo = info.get("full_name") or repo
    ids = _workflows(gh)
    for name in (ci, deploy):
        if name and name not in ids:
            raise RuntimeError(f"workflow {name} not found")

    ci_runs = _Memo(_runs(gh, ids[ci], branch))
    per = {}
    per["ci"], done = decide(ci_runs, sha, branch, gh, repo=repo)
    if deploy:
        floor = _parse(done) if done else NEVER
        deploys = _Memo(_runs(gh, ids[deploy], branch))
        dispatched = _runs(gh, ids[deploy], None, "workflow_dispatch")  # #275: every branch
        rivals = itertools.chain(deploys, dispatched)
        per["deploy"], _ = decide(deploys, sha, branch, gh, floor, repo, ci_runs, rivals)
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
        verdict, per = status(
            args.sha, ship.ci, ship.deploy, claims.scoped(claims._run, args.repo), args.repo
        )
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
