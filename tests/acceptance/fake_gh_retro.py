"""A fake `gh` for the #168 exam: one repository with closed issues that carry a `closedAt`.

Run as: python fake_gh_retro.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "repos": {"owner/name": {"issues": [
        {"number": 1, "state": "closed", "closedAt": "2026-11-20T10:00:00Z"}]}}}

Only `issue list` is supported, and only with -R/--repo (a call without it fails). It honours
--state (open by default). It ignores --json, --jq, --search and --limit and returns every
matching issue with number, title, state, createdAt and closedAt, so the module under test must
filter by date and count in Python. Repository names match case-insensitively; an unknown one fails
like GitHub does. Every call is recorded in `calls`.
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

scope = values("--repo", "-R")
if not scope:
    fail("no repository: every call must name one with -R", 3)
repo = next((v for k, v in s["repos"].items() if k.lower() == scope[-1].lower()), None)
if repo is None:
    fail("Could not resolve to a Repository with the name '" + scope[-1] + "'")
assert repo is not None
if args[:2] != ["issue", "list"]:
    fail("unsupported " + " ".join(args), 2)
want = (values("--state", "-s") or ["open"])[-1].lower()
out = []
for it in repo["issues"]:
    if want != "all" and it["state"].lower() != want:
        continue
    out.append(
        {
            "number": it["number"],
            "title": it.get("title", "t"),
            "state": it["state"].upper(),
            "createdAt": it.get("createdAt", "2026-01-01T00:00:00Z"),
            "closedAt": it.get("closedAt"),
        }
    )
print(json.dumps(out))
