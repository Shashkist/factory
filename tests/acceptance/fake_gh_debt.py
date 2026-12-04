"""A fake `gh` for the #176 pick exam: several repositories, open and closed issues, claims.

Run as: python fake_gh_debt.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "repos": {"owner/name": {"fail_closed": false, "issues": {"5": {
        "title": "...", "labels": [], "state": "open", "created": "2026-11-01T00:00:00Z",
        "closed": null, "reason": null, "body": "", "comments": []}}}}}

Repository names match case-insensitively; an unknown one fails like GitHub does. Read-only: only
`issue list` and `issue view`, each with -R. Everything else, `gh auth ...` included, is recorded
and refused.

`issue list` honours --state (open by default, closed, all), --label (every one must be on the
issue) and --limit (default 30, a smaller limit than the number of matches truncates, as GitHub
does). The rows come NEWEST NUMBER FIRST, which is deliberately not the order of `closedAt`: a
module that needs the closing order must sort by `closedAt` itself. Each row has number, title,
state, labels as [{"name": ...}], createdAt, updatedAt, closedAt, stateReason (null while open,
else the issue's "reason", e.g. "COMPLETED" or "NOT_PLANNED") and body. --json and --jq are
ignored, so the module under test must pick fields and filter in Python. `comments` appear only
in `issue view`. A repository with "fail_closed": true fails every `--state closed|all` list
(an unreadable closed list) and still serves the open ones.
"""

import json
import os
import sys

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]


def values(name: str, short: str | None = None) -> list[str]:
    out = []
    for i, a in enumerate(args):
        if a in (name, short) and i + 1 < len(args):
            out.append(args[i + 1])
        elif a.startswith(name + "="):
            out.append(a.split("=", 1)[1])
    return out


def fail(msg: str, code: int = 1) -> None:
    sys.stderr.write("fake gh: " + msg + "\n")
    sys.exit(code)


with open(STATE, encoding="utf-8") as f:
    s = json.load(f)
s["calls"].append(args)
with open(STATE, "w", encoding="utf-8") as f:
    json.dump(s, f)

if args[:2] not in (["issue", "list"], ["issue", "view"]):
    fail("unsupported or write call refused: " + " ".join(args), 4)

scope = values("--repo", "-R")
if not scope:
    fail("no repository: every call must name one with -R", 3)


def repo_state(name: str) -> dict:
    for known, state in s["repos"].items():
        if known.lower() == name.lower():
            return state
    fail("Could not resolve to a Repository with the name '" + name + "'")
    raise AssertionError


def shaped(n: str, it: dict) -> dict:
    state = it.get("state", "open")
    return {
        "number": int(n),
        "title": it["title"],
        "state": state.upper(),
        "labels": [{"name": x} for x in it["labels"]],
        "createdAt": it["created"],
        "updatedAt": it.get("updated", it["created"]),
        "closedAt": it.get("closed") if state.lower() == "closed" else None,
        "stateReason": it.get("reason") if state.lower() == "closed" else None,
        "body": it.get("body", ""),
        "comments": it.get("comments", []),
    }


repo = repo_state(scope[-1])
issues = repo["issues"]
if args[:2] == ["issue", "list"]:
    state = (values("--state", "-s") or ["open"])[-1].lower()
    if state != "open" and repo.get("fail_closed"):
        fail("HTTP 502: closed issues are not available", 1)
    wanted = values("--label", "-l")
    limit = int((values("--limit", "-L") or ["30"])[-1])
    out = []
    for n in sorted(issues, key=int, reverse=True):
        it = issues[n]
        if state != "all" and it.get("state", "open").lower() != state:
            continue
        if wanted and not all(w in it["labels"] for w in wanted):
            continue
        row = shaped(n, it)
        row.pop("comments")
        out.append(row)
    print(json.dumps(out[:limit]))
else:
    it = issues.get(args[2].lstrip("#"))
    if it is None:
        fail("issue not found")
    print(json.dumps(shaped(args[2].lstrip("#"), it)))
