"""A fake `gh` for the deploy-status exam (#138): workflows, their runs, compare, default branch.

Run as: python fake_gh_deploy_status.py <gh args>, with FAKE_GH_STATE pointing at a JSON file:

    {"default": "owner/name", "calls": [], "writes": [],
     "repos": {"owner/name": {
         "default_branch": "main",
         "history": ["<sha>", ...],     # commits of the default branch, oldest first
         "workflows": {"CI": 101, "Deploy": 102},     # workflow name -> id
         "runs": [{"id": 1, "workflow": "CI", "name": "Deploy abc1234",   # name: optional
                   "title": "chore: x", "status": "completed",
                   "conclusion": "success", "sha": "<sha>", "branch": "main",
                   "event": "push", "created": "2026-11-29T10:00:00Z",
                   "updated": "2026-11-29T10:00:30Z",
                   "head_repo": "someone/fork",    # head_repo: optional, default the repository
                   "started": "2026-11-29T10:40:00Z"}]}}}  # started: optional run_started_at

A run's `workflow` is the WORKFLOW's name. Its `name` is the RUN name, as in the REST API; it
defaults to the workflow name and may differ (`run-name: Deploy <sha>`).

Calls served (anything else exits 2 with "unsupported", which fails the exam on purpose):

* `run list [-R r] [--workflow NAME] [--branch B] [--commit SHA] [--status S] [--limit N]
  --json ...`: a JSON list, newest first, camelCase like gh: databaseId, name (the DISPLAY
  TITLE, as in the real gh), workflowName, status, conclusion, headSha, headBranch, event,
  createdAt. The field list after --json and any --jq are ignored. --limit truncates.
* `api repos/<o>/<r>/actions/workflows[?per_page=..&page=..]`: {"total_count": n, "workflows":
  [{id, name, path, state}]}; `path` is `.github/workflows/<slug>.yml`. Paged like the REST
  API: per_page defaults to 30 and is capped at 100, page starts at 1 (so a workflow beyond the
  first 30 is not seen without per_page); with `--paginate` every page is printed.
* `api repos/<o>/<r>/actions/workflows/<id or file>/runs[?branch=..&head_sha=..&status=..
  &event=..&per_page=..&page=..]` and the generic `api repos/<o>/<r>/actions/runs[?same]`:
  {"total_count": n, "workflow_runs": [...]}, newest first, snake_case like the REST API: id,
  workflow_id, name (the RUN name), display_title, status, conclusion, head_sha, head_branch,
  event, created_at, updated_at, head_repository {full_name} (the repository the run's head
  commit lives in: a fork's run names the fork). Paged: per_page defaults to 30 and is capped
  at 100, page starts at 1, so a long list needs more than one call. With `--paginate` every page is
  printed, one JSON object after the other, as gh does.
* A `repos/{owner}/{repo}` path means the repository of the checkout (the state's `default`),
  never the repository the command was asked about.
* `api repos/<o>/<r>/compare/<base>...<head>`: {"status": "identical|ahead|behind|diverged"},
  decided from `history` (base == head: identical; both in history: ahead when base is
  older than head, else behind; otherwise diverged). A short sha (7 to 39 hex) resolves to the
  history commit it starts with. A commit listed in the repository's optional `unknown` list
  makes the call fail with an HTTP 404, as GitHub does for a commit it does not know.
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


def workflows_of(state: dict) -> dict[str, int]:
    found = dict(state.get("workflows", {}))
    for r in state["runs"]:
        found.setdefault(r["workflow"], 900 + len(found))
    return found


def slug(name: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in name.lower())


CANON = {"name": ""}


def rest_run(state: dict, r: dict) -> dict:
    name = r.get("name") or r["workflow"]
    out = {
        "id": r["id"], "workflow_id": workflows_of(state)[r["workflow"]], "name": name,
        "display_title": r.get("name") or r["title"], "status": r["status"],
        "conclusion": r["conclusion"], "head_sha": r["sha"], "head_branch": r["branch"],
        "event": r["event"], "created_at": r["created"],
        "updated_at": r.get("updated") or r["created"],
        "head_repository": {"full_name": r.get("head_repo") or CANON["name"]},
    }
    if r.get("started"):  # optional: a re-run moves run_started_at, created_at stays
        out["run_started_at"] = r["started"]
    return out


def run_page(state: dict, runs: list[dict], query: str) -> list[dict]:
    q = {k: v[-1] for k, v in parse_qs(query).items()}
    for key, field in (("head_sha", "sha"), ("branch", "branch"), ("status", "status"),
                       ("event", "event")):
        if key in q:
            runs = [r for r in runs if r[field] == q[key]]
    runs = newest_first(runs)
    per_page = min(int(q.get("per_page", 30)), 100)
    pages = [runs[i:i + per_page] for i in range(0, len(runs), per_page)] or [[]]
    out = []
    if "--paginate" in args:
        for number, chunk in enumerate(pages):
            out.append({"total_count": len(runs), "workflow_runs":
                        [rest_run(state, r) for r in chunk], "page": number + 1})
    else:
        number = max(int(q.get("page", 1)), 1)
        chunk = pages[number - 1] if number <= len(pages) else []
        out.append({"total_count": len(runs), "workflow_runs":
                    [rest_run(state, r) for r in chunk]})
    return out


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
        path = "repos/" + s["default"] + path[len("repos/{owner}/{repo}"):]
    parts = path.split("/")
    state = lookup("/".join(parts[1:3]))
    CANON["name"] = next(k for k in s["repos"] if k.lower() == "/".join(parts[1:3]).lower())
    rest = "/".join(parts[3:])
    if rest == "":
        save()
        print(json.dumps({"default_branch": state["default_branch"]}))
    elif rest == "actions/workflows":
        ids = workflows_of(state)
        q = {k: v[-1] for k, v in parse_qs(query).items()}
        listed = [
            {"id": i, "name": n, "path": ".github/workflows/" + slug(n) + ".yml",
             "state": "active"} for n, i in ids.items()
        ]
        per_page = min(int(q.get("per_page", 30)), 100)
        pages = [listed[i:i + per_page] for i in range(0, len(listed), per_page)] or [[]]
        save()
        if "--paginate" in args:
            for chunk in pages:
                print(json.dumps({"total_count": len(listed), "workflows": chunk}))
        else:
            number = max(int(q.get("page", 1)), 1)
            chunk = pages[number - 1] if number <= len(pages) else []
            print(json.dumps({"total_count": len(listed), "workflows": chunk}))
    elif rest == "actions/runs" or (
        rest.startswith("actions/workflows/") and rest.endswith("/runs")
    ):
        runs = state["runs"]
        if rest != "actions/runs":
            key = rest[len("actions/workflows/"):-len("/runs")]
            ids = workflows_of(state)
            chosen = [n for n, i in ids.items() if str(i) == key or slug(n) + ".yml" == key]
            if not chosen:
                fail("HTTP 404: Not Found (" + path + ")")
            runs = [r for r in runs if r["workflow"] == chosen[0]]
        pages = run_page(state, runs, query)
        save()
        for page in pages:
            print(json.dumps(page))
    elif rest.startswith("compare/"):
        base, _, head = rest[len("compare/"):].partition("...")
        hist = state["history"]
        if base in state.get("unknown", []) or head in state.get("unknown", []):
            fail("HTTP 404: Not Found (compare)")
        # a short sha (7 to 39 hex characters) resolves to the history commit it starts with
        base, head = [
            next((c for c in hist if len(x) < 40 and len(x) >= 7 and c.startswith(x)), x)
            for x in (base, head)
        ]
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
