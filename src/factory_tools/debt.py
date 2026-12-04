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


def since_last_debt(closed: list[dict[str, Any]], label: str) -> int:
    """Completed closures newest first, counted until the first debt one (not counted)."""
    done = [i for i in closed if i.get("stateReason") == "COMPLETED"]
    done.sort(key=lambda i: str(i.get("closedAt") or ""), reverse=True)
    count = 0
    for i in done:
        names = [lab.get("name", "") for lab in i.get("labels") or []]
        if is_debt(str(i.get("title", "")), names, label):
            break
        count += 1
    return count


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
        except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"cannot read the closed issues of {repo}") from exc
        closed += got
    return closed


def claims_since_debt(
    repos: list[str], claim_rows: list[claims.Row], label: str, run: claims.Run
) -> int:
    """K: claims since the last debt claim across `repos`. A live claim counts only when taken
    after the newest completed debt closure and after the newest live debt claim. Raises
    RuntimeError when a list cannot be read or is malformed (the caller then runs without
    the budget)."""
    closed = _read_closed(repos, run)
    done = [i for i in closed if i.get("stateReason") == "COMPLETED"]
    debt_closed = [
        t for i in done
        if is_debt(str(i.get("title", "")), _names(i), label)
        if (t := _when(i.get("closedAt"))) is not None
    ]
    since = max(debt_closed, default=None)
    live: list[tuple[datetime | None, bool]] = []
    for row in claim_rows:
        try:
            view = json.loads(run([
                "issue", "view", str(row["number"]), "-R", row["repo"], "--json", "title,labels",
            ]))
            flagged = is_debt(str(view.get("title", "")), _names(view), label)
            claim = row.get("claim")
            taken = _when(claim.get("claimed")) if isinstance(claim, dict) else None
        except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"cannot read claimed {row['repo']}#{row['number']}") from exc
        live.append((taken, flagged))
    live_debt = [t for t, flagged in live if flagged and t is not None]
    if live_debt:
        since = max([*live_debt, *([since] if since else [])])
    count = 0 if any(f for _, f in live) else since_last_debt(closed, label)
    for taken, flagged in live:
        if not flagged and taken is not None and (since is None or taken > since):
            count += 1
    return count
