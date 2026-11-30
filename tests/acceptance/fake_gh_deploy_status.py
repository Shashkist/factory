"""A fake `gh` for the deploy-status exam (#138): workflow runs, compare and the default branch.

Run as: python fake_gh_deploy_status.py <gh args>, with FAKE_GH_STATE pointing at a JSON file:

    {"default": "owner/name", "calls": [], "writes": [],
     "repos": {"owner/name": {
         "default_branch": "main",
         "history": ["<sha>", ...],     # commits of the default branch, oldest first
         "runs": [{"id": 1, "workflow": "CI", "title": "chore: x", "status": "completed",
                   "conclusion": "success", "sha": "<sha>", "branch": "main",
                   "event": "push", "created": "2026-11-29T10:00:00Z"}]}}}

Calls served (anything else exits 2 with "unsupported", which fails the exam on purpose):

* `run list [-R r] [--workflow NAME] [--branch B] [--commit SHA] [--status S] [--limit N]
  --json ...`: a JSON list, newest first, camelCase like gh: databaseId, name (the DISPLAY
  TITLE, as in the real gh), workflowName, status, conclusion, headSha, headBranch, event,
  createdAt. The field list after --json and any --jq are ignored. --limit truncates.
* `api repos/<o>/<r>/actions/runs[?head_sha=..&branch=..&status=..&per_page=..]`
  (`--paginate` accepted): {"total_count": n, "workflow_runs": [...]}, newest first,
  snake_case like the REST API: id, name (the WORKFLOW name, as in the real API),
  display_title, status, conclusion, head_sha, head_branch, event, created_at.
* `api repos/<o>/<r>/compare/<base>...<head>`: {"status": "identical|ahead|behind|diverged"},
  decided from `history` (base == head: identical; both in history: ahead when base is
  older than head, else behind; otherwise diverged).
* `repo view [<o>/<r>] --json defaultBranchRef` and `api repos/<o>/<r>`: the default branch.
* A repository that is not in the state fails like gh ("Could not resolve ...").
* Everything that writes (-X, -f, -F, edit, create, run rerun, ...) is recorded in `writes`
  and refused: deploy-status is read-only.
Every call is recorded in `calls`. A state key `"fail_all": true` makes every call fail.
"""

import json
import os
import sys
from urllib.parse import parse_qs

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]
WRITES = {"merge", "comment", "review", "edit", "close", "reopen", "create", "rerun", "cancel"}

with open(STATE, encoding="utf-8") as f:
    s = json.load(f)
s["calls"].append(args)


def save() -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


def fail(msg: str, code: int = 1) -> None:
    save()
    sys.stderr.write("fake gh: " + msg + "\n")
    sys.exit(code)


def opt(name: str) -> str | None:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


if s.get("fail_all"):
    fail("HTTP 500: server error")
group = args[0] if args else ""
second = args[1] if len(args) > 1 else ""
if (
    group in WRITES
    or second in WRITES
    or any(a in ("-X", "--method", "-f", "-F", "--field", "--raw-field") for a in args)
    or group == "auth"
):
    s["writes"].append(args)
    fail("deploy-status is read-only: refused " + " ".join(args), 3)

scope = opt("-R") or opt("--repo")
repo = scope or s["default"]
known = {k.lower(): v for k, v in s["repos"].items()}


def lookup(name: str) -> dict:
    found = known.get(name.lower())
    if found is None:
        fail("Could not resolve to a Repository with the name '" + name + "'")
    return found


def newest_first(runs: list[dict]) -> list[dict]:
    return sorted(runs, key=lambda r: (r["created"], r["id"]), reverse=True)


if args[:2] == ["run", "list"]:
    state = lookup(repo)
    runs = state["runs"]
    for flag, key in (("--workflow", "workflow"), ("--branch", "branch"), ("--commit", "sha"),
                      ("--status", "status")):
        want = opt(flag)
        if want is not None:
            runs = [r for r in runs if r[key] == want]
    runs = newest_first(runs)
    limit = opt("--limit") or opt("-L")
    if limit:
        runs = runs[: int(limit)]
    save()
    print(json.dumps([
        {"databaseId": r["id"], "name": r["title"], "workflowName": r["workflow"],
         "status": r["status"], "conclusion": r["conclusion"], "headSha": r["sha"],
         "headBranch": r["branch"], "event": r["event"], "createdAt": r["created"]}
        for r in runs
    ]))
elif args[:2] == ["repo", "view"]:
    positional = [a for a in args[2:] if not a.startswith("-")]
    target = positional[0] if positional and "/" in positional[0] else repo
    state = lookup(target)
    save()
    print(json.dumps({"defaultBranchRef": {"name": state["default_branch"]}}))
elif group == "api":
    raw = next((a for a in args[1:] if a.startswith("repos/")), None)
    if raw is None:
        fail("unsupported api call: " + " ".join(args))
    path, _, query = raw.partition("?")
    if path.startswith("repos/{owner}/{repo}"):
        path = "repos/" + repo + path[len("repos/{owner}/{repo}"):]
    parts = path.split("/")
    state = lookup("/".join(parts[1:3]))
    rest = "/".join(parts[3:])
    if rest == "":
        save()
        print(json.dumps({"default_branch": state["default_branch"]}))
    elif rest == "actions/runs":
        q = {k: v[-1] for k, v in parse_qs(query).items()}
        runs = state["runs"]
        for key, field in (("head_sha", "sha"), ("branch", "branch"), ("status", "status")):
            if key in q:
                runs = [r for r in runs if r[field] == q[key]]
        runs = newest_first(runs)
        if "per_page" in q and "--paginate" not in args:
            runs = runs[: int(q["per_page"])]
        save()
        print(json.dumps({"total_count": len(runs), "workflow_runs": [
            {"id": r["id"], "name": r["workflow"], "display_title": r["title"],
             "status": r["status"], "conclusion": r["conclusion"], "head_sha": r["sha"],
             "head_branch": r["branch"], "event": r["event"], "created_at": r["created"]}
            for r in runs
        ]}))
    elif rest.startswith("compare/"):
        base, _, head = rest[len("compare/"):].partition("...")
        hist = state["history"]
        if base == head:
            status = "identical"
        elif base in hist and head in hist:
            status = "ahead" if hist.index(base) < hist.index(head) else "behind"
        else:
            status = "diverged"
        save()
        print(json.dumps({"status": status}))
    else:
        fail("unsupported api call: " + " ".join(args))
else:
    fail("unsupported " + " ".join(args), 2)
