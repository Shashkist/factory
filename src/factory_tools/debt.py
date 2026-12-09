"""The tech-debt budget (D118): what a debt issue is, and how many claims since the last one."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from factory_tools import claims

DEFAULT_LABEL = "type:debt"
CLOSED_LIMIT = 50
_MARKER = re.compile(r"\((?:review of|from) #\d+\)", re.IGNORECASE)


def is_debt(title: str, labels: Iterable[str], label: str = DEFAULT_LABEL) -> bool:
    """A debt issue carries the debt label or a `(review of #n)` / `(from #n)` title marker."""
    return label in set(labels) or bool(_MARKER.search(title or ""))


def _when(value: Any) -> datetime | None:
    try:
        then = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return then if then.tzinfo else then.replace(tzinfo=UTC)


def _names(item: Any) -> list[str]:
    labels = item.get("labels") or []
    if not isinstance(labels, list) or not all(isinstance(lab, dict) for lab in labels):
        raise TypeError("labels")
    return [str(lab.get("name", "")) for lab in labels]


def _read_closed(repos: list[str], run: claims.Run) -> list[dict[str, Any]]:
    closed: list[dict[str, Any]] = []
    for repo in repos:
        try:
            # `gh issue list` alone sorts by creation, so an old issue closed today falls out of
            # the window; closing an issue bumps `updatedAt`, so this order keeps recent closes.
            got = json.loads(run([
                "issue", "list", "-R", repo, "--state", "closed", "--limit", str(CLOSED_LIMIT),
                "--search", "sort:updated-desc",
                "--json", "number,title,labels,closedAt,stateReason",
            ]))
            if not isinstance(got, list) or not all(isinstance(i, dict) for i in got):
                raise ValueError("not a list of issues")
            for i in got:
                _names(i)
                i["_repo"] = repo
        except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"cannot read the closed issues of {repo}") from exc
        closed += got
    return closed


def _first_claimed(claim: Any, comments: Any) -> Any:
    """When the issue was first claimed: a takeover resets `claimed` to its own time, so
    follow `stolen_from` back through the issue's older claim comments (by `createdAt`, oldest
    first) and keep the earliest readable time of that chain. A retraction has no `claimed`
    (it was edited in place), so its `createdAt` is when it was claimed. The chain ends at a
    `stolen_from` that is not a string, and at the stealer's release (a `released` comment that
    keeps `stolen_from` naming the session followed: the issue went back to ready, a plain claim
    starts anew). A stood-down retraction has no `stolen_from`; a superseded one keeps it (the
    session claimed again, the issue never went back to ready), so it is passed by its reason."""
    if not isinstance(claim, dict):
        return None
    if not isinstance(comments, list):
        raise TypeError("comments")
    parsed = [
        (claims.parse_claim(str(c.get("body", ""))), str(c.get("createdAt") or ""))
        if isinstance(c, dict) else (None, "")
        for c in comments
    ]
    chain = sorted(((p, at) for p, at in parsed if p is not None), key=lambda x: x[1])
    start = max((i for i, (p, _) in enumerate(chain) if p.get("session") == claim.get("session")),
                default=len(chain))
    first, best = claim.get("claimed"), _when(claim.get("claimed"))
    who = claim.get("stolen_from")
    while isinstance(who, str) and who:  # `start` strictly decreases, so this ends
        older = [i for i, (p, _) in enumerate(chain[:start]) if p.get("session") == who]
        if not older:
            break
        i = older[-1]
        between = chain[i + 1:start]
        if any(
            "released" in p and p.get("stolen_from") == who and p.get("reason") != "superseded"
            for p, _ in between
        ):
            break
        p, at = chain[i]
        raw = at if "released" in p and not _when(p.get("claimed")) else p.get("claimed")
        then = _when(raw)
        if then is not None and (best is None or then < best):
            first, best = raw, then
        start, who = i, p.get("stolen_from")
    return first


def claims_since_debt(
    repos: list[str], claim_rows: list[claims.Row], label: str, run: claims.Run
) -> int:
    """K: claims since the last debt claim across `repos`, with one anchor for both sources.
    The anchor is the newest debt event: the newest completed debt closure (`closedAt`) or the
    newest live debt claim (when it was first claimed, through takeovers). K counts every
    non-debt event after it: completed closures by `closedAt` (the closed list read newest
    update first) and live claims by when they were first claimed; with no debt event, all.
    A time that cannot be parsed is not counted after an anchor, and a live claim on an issue
    the closed list already holds is counted once. Raises RuntimeError when a list cannot be
    read or is malformed (the caller then runs without the budget)."""
    closed = _read_closed(repos, run)
    done = [i for i in closed if i.get("stateReason") == "COMPLETED"]
    closed_keys = {(str(i.get("_repo")), str(i.get("number"))) for i in closed}
    events: list[tuple[datetime | None, bool]] = [
        (_when(i.get("closedAt")), is_debt(str(i.get("title", "")), _names(i), label))
        for i in done
    ]
    for row in claim_rows:
        if (str(row["repo"]), str(row["number"])) in closed_keys:
            continue
        try:
            view = json.loads(run([
                "issue", "view", str(row["number"]), "-R", row["repo"],
                "--json", "title,labels,comments",
            ]))
            flagged = is_debt(str(view.get("title", "")), _names(view), label)
            taken = _when(_first_claimed(row.get("claim"), view.get("comments") or []))
        except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"cannot read claimed {row['repo']}#{row['number']}") from exc
        if taken is None and not flagged:
            continue  # a claim without a readable time cannot be shown to be a new claim
        events.append((taken, flagged))
    since = max((t for t, flagged in events if flagged and t is not None), default=None)
    if since is None and any(flagged for _, flagged in events):
        # Debt events exist but none has a readable time: nothing can be shown to be after them.
        return 0
    return sum(
        1 for t, flagged in events
        if not flagged and (since is None or (t is not None and t > since))
    )
