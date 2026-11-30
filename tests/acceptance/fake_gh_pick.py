"""A fake `gh` for the pick exam: several repositories, issues with state, body, dates and comments.

Run as: python fake_gh_pick.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "repos": {"owner/name": {"issues": {"5": {
        "title": "...", "labels": [], "state": "open", "created": "2026-11-01T00:00:00Z",
        "body": "", "comments": []}}}}}

Repository names match case-insensitively. `issue list` honours --state (open by default) and
--label; `issue view` returns every field. Both ignore --json field lists and --jq, so the
module under test must pick fields and filter in Python. A repository the fake does not know
fails like GitHub does. Every call is recorded in `calls`; `gh auth ...` is recorded and refused.
"""

import json
import os
import sys

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]


def load() -> dict:
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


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


s = load()
s["calls"].append(args)
with open(STATE, "w", encoding="utf-8") as f:
    json.dump(s, f)

if args[:1] == ["auth"]:
    fail("gh auth is not available here", 4)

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
    return {
        "number": int(n),
        "title": it["title"],
        "state": it.get("state", "open").upper(),
        "labels": [{"name": x} for x in it["labels"]],
        "createdAt": it["created"],
        "updatedAt": it.get("updated", it["created"]),
        "body": it.get("body", ""),
        "comments": it.get("comments", []),
    }


issues = repo_state(scope[-1])["issues"]
if args[:2] == ["issue", "list"]:
    state = (values("--state", "-s") or ["open"])[-1].lower()
    wanted = values("--label", "-l")
    out = []
    for n, it in issues.items():
        if state != "all" and it.get("state", "open").lower() != state:
            continue
        if wanted and not all(w in it["labels"] for w in wanted):
            continue
        row = shaped(n, it)
        row.pop("comments")
        out.append(row)
    print(json.dumps(out))
elif args[:2] == ["issue", "view"]:
    it = issues.get(args[2].lstrip("#"))
    if it is None:
        fail("issue not found")
    print(json.dumps(shaped(args[2].lstrip("#"), it)))
else:
    fail("unsupported " + " ".join(args), 2)
