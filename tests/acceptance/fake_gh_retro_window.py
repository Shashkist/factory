"""A fake `gh` for the #225 exam: a repository whose lists are bigger than one listing returns.

Run as: python fake_gh_retro_window.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file
(read-only) and FAKE_GH_CALLS at a text file the fake appends one JSON line per call to:

    {"repos": {"owner/name": {"issues": [...], "prs": [...], "runs": [...], "jobs": {...}}}}

Records are the ones of fake_gh_retro_collect.py (issues and prs also carry `updatedAt`, which the
search qualifiers `updated:` use). Read-only; every write flag or other subcommand fails.

Listings answer like GitHub does, so a listing that is too small is caught:

  issue list | pr list   newest created first. --state (issue: open default|closed|all; pr: open
        default|closed|merged|all), --label, --limit (default 30), and --search with the
        qualifiers created: updated: closed: merged: (values `>=D`, `>D`, `<=D`, `<D`, `D`,
        `A..B`, `*`; D a date or a date-time), label:NAME and -label:NAME; other words and
        qualifiers are ignored. A listing with --search holds at most 1000 results, whatever
        --limit says (the GitHub search cap).
  run list               newest created first. --limit (default 20), --branch, --status,
        --event and --created (same value forms as above). A listing with any filter flag holds at
        most 1000 results, whatever --limit says (GitHub: "up to 1,000 results for each search").
  api repos/<r>/actions/runs?created=..&branch=..&per_page=..&page=..
        {"total_count", "workflow_runs": [...]} with the REST field names (id, name, head_sha,
        head_branch, event, status, conclusion, created_at, run_attempt). per_page defaults to 30,
        at most 100. Without --paginate only the requested page is printed; with --paginate all
        pages, one JSON object after the other. A filtered listing holds at most 1000 results.
        --jq `.workflow_runs[]` prints one run per line.
  run view ID --json jobs, issue view N, pr view N, api repos/<r>/issues/<n>/events
        as in fake_gh_retro_collect.py.

The fake prints every field of a record and ignores --json and --jq (except as said above).
"""

import json
import os
import sys

STATE = os.environ["FAKE_GH_STATE"]
CALLS = os.environ["FAKE_GH_CALLS"]
args = sys.argv[1:]
SEARCH_CAP = 1000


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


fd = os.open(CALLS, os.O_CREAT | os.O_APPEND | os.O_WRONLY)
os.write(fd, (json.dumps(args) + "\n").encode("utf-8"))
os.close(fd)

with open(STATE, encoding="utf-8") as f:
    s = json.load(f)

WRITE_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")
if any(a in WRITE_FLAGS or a.split("=")[0] in WRITE_FLAGS for a in args):
    fail("write call refused: " + " ".join(args), 3)
for m in values("--method", "-X"):
    if m.upper() != "GET":
        fail("write call refused: " + " ".join(args), 3)


def find_repo(name: str) -> dict:
    repo = next((v for k, v in s["repos"].items() if k.lower() == name.lower()), None)
    if repo is None:
        fail("Could not resolve to a Repository with the name '" + name + "'")
    assert repo is not None
    return repo


def public(rec: dict) -> dict:
    out = {k: v for k, v in rec.items() if k != "events"}
    if "labels" in out:
        out["labels"] = [{"name": n} for n in out["labels"]]
    if "comments" in out:
        out["comments"] = [
            {"body": c["body"], "createdAt": c["createdAt"], "author": {"login": "someone"}}
            for c in out["comments"]
        ]
    return out


def within(ts: object, expr: str) -> bool:
    """Does the time stamp `ts` satisfy a GitHub date expression?"""
    if not ts:
        return False
    t = str(ts)
    expr = expr.strip().strip('"').strip("'")

    def key(x: str) -> str:
        return x[:10] if len(x) == 10 else x[:19]

    def at(x: str, bound: str) -> str:
        return t[:10] if len(bound) == 10 else t[:19]

    if expr == "*":
        return True
    if ".." in expr:
        lo, _, hi = expr.partition("..")
        return within(t, ">=" + lo if lo != "*" else "*") and within(
            t, "<=" + hi if hi != "*" else "*"
        )
    for op in (">=", "<=", ">", "<"):
        if expr.startswith(op):
            bound = key(expr[len(op):])
            mine = at(t, bound)
            return {
                ">=": mine >= bound, "<=": mine <= bound, ">": mine > bound, "<": mine < bound
            }[op]  # fmt: skip
    bound = key(expr)
    return at(t, bound) == bound


def newest_first(recs: list[dict]) -> list[dict]:
    return sorted(recs, key=lambda r: (r["createdAt"], r.get("number", r.get("databaseId", 0))),
                  reverse=True)  # fmt: skip


def rest_run(r: dict) -> dict:
    return {
        "id": r["databaseId"], "name": r["workflowName"], "head_sha": r["headSha"],
        "head_branch": r["headBranch"], "event": r.get("event"), "status": r.get("status"),
        "conclusion": r.get("conclusion"), "created_at": r["createdAt"],
        "run_attempt": r.get("attempt", 1),
    }  # fmt: skip


def filter_runs(repo: dict, created: str | None, branch: str | None, status: str | None,
                event: str | None) -> list[dict]:  # fmt: skip
    recs = [
        r
        for r in repo.get("runs", [])
        if (not branch or r["headBranch"] == branch)
        and (not created or within(r["createdAt"], created))
        and (not status or status in (r.get("status"), r.get("conclusion")))
        and (not event or r.get("event") == event)
    ]
    recs.sort(key=lambda r: (r["createdAt"], r["databaseId"]), reverse=True)
    return recs


if args[:1] == ["api"]:
    paths = [a for a in args[1:] if not a.startswith("-")]
    paths = [p for p in paths if p.strip("/").startswith("repos/")]
    if len(paths) != 1:
        fail("unsupported " + " ".join(args), 2)
    path, _, query = paths[0].strip("/").partition("?")
    q: dict[str, str] = {}
    for pair in query.split("&") if query else []:
        k, _, v = pair.partition("=")
        q[k] = v.replace("%3E", ">").replace("%3C", "<").replace("%3D", "=").replace("%2E", ".")
    parts = path.split("/")
    repo = find_repo(parts[1] + "/" + parts[2])
    if len(parts) == 6 and parts[3] == "issues" and parts[5] == "events":
        issue = next((i for i in repo["issues"] if str(i["number"]) == parts[4]), None)
        if issue is None:
            fail("Not Found", 1)
        assert issue is not None
        print(json.dumps(issue.get("events", [])))
        sys.exit(0)
    if len(parts) == 5 and parts[3:] == ["actions", "runs"]:
        filtered = any(k in q for k in ("created", "branch", "status", "event", "head_sha"))
        recs = filter_runs(repo, q.get("created"), q.get("branch"), q.get("status"),
                           q.get("event"))  # fmt: skip
        if "head_sha" in q:
            recs = [r for r in recs if r["headSha"] == q["head_sha"]]
        if filtered:
            recs = recs[:SEARCH_CAP]
        per = min(int(q.get("per_page", "30")), 100)
        pages = [recs[i : i + per] for i in range(0, len(recs), per)] or [[]]
        if "--paginate" not in args:
            n = int(q.get("page", "1"))
            pages = [pages[n - 1] if 0 < n <= len(pages) else []]
        jq = (values("--jq", "-q") or [""])[-1]
        for page in pages:
            runs = [rest_run(r) for r in page]
            if jq.strip() == ".workflow_runs[]":
                for r in runs:
                    print(json.dumps(r))
            else:
                print(json.dumps({"total_count": len(recs), "workflow_runs": runs}))
        sys.exit(0)
    fail("unsupported api path " + paths[0], 2)

scope = values("--repo", "-R")
if not scope:
    fail("no repository: every call must name one with -R", 3)
repo = find_repo(scope[-1])
cmd = args[:2]
limit_default = 20 if args[:1] == ["run"] else 30
limit = int((values("--limit", "-L") or [limit_default])[-1])
FIELDS = {"created": "createdAt", "updated": "updatedAt", "closed": "closedAt",
          "merged": "mergedAt"}  # fmt: skip


def searched(recs: list[dict]) -> list[dict]:
    for text in values("--search", "-S"):
        for word in text.split():
            name, _, val = word.partition(":")
            if name in FIELDS and val:
                recs = [r for r in recs if within(r.get(FIELDS[name]), val)]
            elif name in ("label", "-label") and val:
                has = [val.strip('"') in r.get("labels", [])]
                recs = [r for r in recs if has[0] == (name == "label")]
    return recs


if cmd in (["issue", "list"], ["pr", "list"]):
    want = (values("--state", "-s") or ["open"])[-1].lower()
    labels = values("--label", "-l")
    key = "issues" if cmd[0] == "issue" else "prs"
    recs = [
        r
        for r in repo.get(key, [])
        if (want == "all" or r["state"].lower() == want)
        and all(lb in r.get("labels", []) for lb in labels)
    ]
    recs = newest_first(recs)
    cap = limit
    if values("--search", "-S"):
        recs = searched(recs)
        cap = min(cap, SEARCH_CAP)
    print(json.dumps([public(r) for r in recs[:cap]]))
elif cmd in (["issue", "view"], ["pr", "view"]):
    key = "issues" if cmd[0] == "issue" else "prs"
    nums = [a for a in args[2:] if a.isdigit()]
    rec = next((r for r in repo.get(key, []) if nums and str(r["number"]) == nums[0]), None)
    if rec is None:
        fail("Could not resolve to an issue or pull request", 1)
    print(json.dumps(public(rec)))
elif cmd == ["run", "list"]:
    created = (values("--created") or [None])[-1]
    branch = (values("--branch", "-b") or [None])[-1]
    status = (values("--status", "-s") or [None])[-1]
    event = (values("--event", "-e") or [None])[-1]
    recs = filter_runs(repo, created, branch, status, event)
    cap = min(limit, SEARCH_CAP) if (created or branch or status or event) else limit
    print(json.dumps(recs[:cap]))
elif cmd == ["run", "view"]:
    nums = [a for a in args[2:] if a.isdigit()]
    if not values("--json") or not nums:
        fail("run view needs an id and --json jobs", 2)
    print(json.dumps({"jobs": repo.get("jobs", {}).get(nums[0], [])}))
else:
    fail("unsupported " + " ".join(args), 2)
