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
            got = json.loads(run([
                "issue", "list", "-R", repo, "--state", "closed", "--limit", str(CLOSED_LIMIT),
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


def claims_since_debt(
    repos: list[str], claim_rows: list[claims.Row], label: str, run: claims.Run
) -> int:
    """K: claims since the last debt claim across `repos`, with one anchor for both sources.
    The anchor is the newest debt event: the newest completed debt closure (`closedAt`) or the
    newest live debt claim (`claimed`). K counts every non-debt event after it: completed
    closures by `closedAt` and live claims by `claimed`; with no debt event, all of them.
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
                "issue", "view", str(row["number"]), "-R", row["repo"], "--json", "title,labels",
            ]))
            flagged = is_debt(str(view.get("title", "")), _names(view), label)
            claim = row.get("claim")
            taken = _when(claim.get("claimed")) if isinstance(claim, dict) else None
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
