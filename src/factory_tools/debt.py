"""The tech-debt budget (D118): what a debt issue is, and how many claims since the last one."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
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


def claims_since_debt(
    repos: list[str], claim_rows: list[claims.Row], label: str, run: claims.Run
) -> int:
    """K: claims since the last debt claim across `repos`. Raises RuntimeError when a list
    cannot be read (the caller then runs without the budget)."""
    closed: list[dict[str, Any]] = []
    for repo in repos:
        try:
            closed += json.loads(run([
                "issue", "list", "-R", repo, "--state", "closed", "--limit", str(CLOSED_LIMIT),
                "--json", "number,title,labels,closedAt,stateReason",
            ]))
        except (RuntimeError, ValueError) as exc:
            raise RuntimeError(f"cannot read the closed issues of {repo}") from exc
    live = 0
    for row in claim_rows:
        try:
            view = json.loads(run([
                "issue", "view", str(row["number"]), "-R", row["repo"], "--json", "title,labels",
            ]))
            names = [lab.get("name", "") for lab in view.get("labels") or []]
            title = str(view.get("title", ""))
        except (RuntimeError, ValueError, AttributeError) as exc:
            raise RuntimeError(f"cannot read claimed {row['repo']}#{row['number']}") from exc
        if is_debt(title, names, label):
            return 0
        live += 1
    return since_last_debt(closed, label) + live
