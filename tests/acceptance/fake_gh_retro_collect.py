"""A fake `gh` for the #169 exam: a repository with issues, pull requests, CI runs and jobs.

Run as: python fake_gh_retro_collect.py <gh args>, FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "repos": {"owner/name": {
        "issues": [{"number": 1, "title": "t", "state": "closed", "labels": ["type:incident"],
                    "createdAt": "...Z", "closedAt": "...Z", "body": "",
                    "comments": [{"body": "...", "createdAt": "...Z"}],
                    "events": [{"event": "labeled", "label": {"name": "x"},
                                "created_at": "...Z"}]}],
        "prs": [{"number": 100, "title": "t", "state": "MERGED", "headRefName": "f/1-a",
                 "body": "", "createdAt": "...Z", "mergedAt": "...Z", "closedAt": "...Z",
                 "comments": [{"body": "...", "createdAt": "...Z"}]}],
        "runs": [{"databaseId": 1, "workflowName": "CI", "headSha": "a", "headBranch": "main",
                  "event": "push", "status": "completed", "conclusion": "failure",
                  "createdAt": "...Z", "attempt": 1}],
        "jobs": {"1": [{"name": "test", "conclusion": "failure",
                        "startedAt": "...Z", "completedAt": "...Z"}]}}}}

Read-only. Supported calls, each with -R/--repo (a call without it fails, except `api`, whose
path names the repository):

  issue list | pr list | run list   JSON array, newest first for runs. They honour --state
        (issue: open default, closed, all; pr: open default, closed = closed unmerged, merged, all),
        --label (repeatable, every label must be on the issue), --branch (run list) and --limit
        (default 30 for issue and pr, 20 for run: a limit below the number of matches truncates,
        as GitHub does). They ignore --json, --jq, --search and every other flag and print every
        field of the record, with `labels` as [{"name": ...}], `comments` as
        [{"body", "createdAt", "author": {"login": ...}}] and `events` left out. The module under
        test must filter by date and count in Python.
  issue view N | pr view N          the same record, one object.
  run view ID --json jobs           {"jobs": [...]} of that run; without --json it fails.
  api repos/<owner/name>/issues/<N>/events    the issue's `events` array (--paginate is fine).
        `--jq` is ignored: the whole JSON is printed.

Any write (api with -X/--method other than GET, -f/-F/--field/--raw-field/--input), any other
subcommand (`auth token`, `secret list`, ...) fails with a non-zero exit. Every call is recorded in
`calls`. The fake is safe under concurrent invocations (an exclusive lock file around the
read-modify-write of the state file): every call is recorded exactly once.
Repository names match case-insensitively; an unknown one fails like GitHub does.
"""

import json
import os
import sys
import time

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




def record_call() -> dict:
    """Append this call to STATE and return the state, safe under concurrent invocations.

    The read-modify-write is serialised by an exclusive lock file next to STATE, created with
    O_CREAT|O_EXCL (atomic on Windows and Linux), retried with a short sleep, removed in finally.
    The state is written to a temporary file and renamed over STATE, so a reader never sees a
    half-written file. A lock older than 30 seconds is a leftover of a killed call and is
    taken over.
    """
    lock = STATE + ".lock"
    deadline = time.monotonic() + 60
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > 30:
                    os.remove(lock)
                    continue
            except OSError:
                pass
            if time.monotonic() > deadline:
                fail("could not take the state lock", 70)
            time.sleep(0.005)
        except PermissionError:  # Windows: the lock file is being deleted by its owner
            time.sleep(0.005)
    try:
        with open(STATE, encoding="utf-8") as f:
            state = json.load(f)
        state["calls"].append(args)
        tmp = STATE + "." + str(os.getpid()) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, STATE)
        return state
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


s = record_call()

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


if args[:1] == ["api"]:
    paths = [a for a in args[1:] if not a.startswith("-")]
    # the values of --jq style flags are not paths
    paths = [p for p in paths if p.strip("/").startswith("repos/")]
    if len(paths) != 1:
        fail("unsupported " + " ".join(args), 2)
    parts = paths[0].strip("/").split("/")
    if len(parts) != 6 or parts[3] != "issues" or parts[5] != "events":
        fail("unsupported api path " + paths[0], 2)
    repo = find_repo(parts[1] + "/" + parts[2])
    issue = next((i for i in repo["issues"] if str(i["number"]) == parts[4]), None)
    if issue is None:
        fail("Not Found", 1)
    assert issue is not None
    print(json.dumps(issue.get("events", [])))
    sys.exit(0)

scope = values("--repo", "-R")
if not scope:
    fail("no repository: every call must name one with -R", 3)
repo = find_repo(scope[-1])
cmd = args[:2]
limit_default = 20 if args[:1] == ["run"] else 30
limit = int((values("--limit", "-L") or [limit_default])[-1])

if cmd == ["issue", "list"]:
    want = (values("--state", "-s") or ["open"])[-1].lower()
    labels = values("--label", "-l")
    recs = [
        i
        for i in repo["issues"]
        if (want == "all" or i["state"].lower() == want)
        and all(lb in i.get("labels", []) for lb in labels)
    ]
    print(json.dumps([public(i) for i in recs[:limit]]))
elif cmd == ["pr", "list"]:
    want = (values("--state", "-s") or ["open"])[-1].lower()
    recs = [
        p
        for p in repo.get("prs", [])
        if want == "all" or p["state"].lower() == want
    ]
    print(json.dumps([public(p) for p in recs[:limit]]))
elif cmd in (["issue", "view"], ["pr", "view"]):
    key = "issues" if cmd[0] == "issue" else "prs"
    nums = [a for a in args[2:] if a.isdigit()]
    rec = next((r for r in repo.get(key, []) if nums and str(r["number"]) == nums[0]), None)
    if rec is None:
        fail("Could not resolve to an issue or pull request", 1)
    print(json.dumps(public(rec)))
elif cmd == ["run", "list"]:
    branch = values("--branch", "-b")
    recs = [r for r in repo.get("runs", []) if not branch or r["headBranch"] == branch[-1]]
    recs.sort(key=lambda r: r["createdAt"], reverse=True)
    print(json.dumps(recs[:limit]))
elif cmd == ["run", "view"]:
    nums = [a for a in args[2:] if a.isdigit()]
    if not values("--json") or not nums:
        fail("run view needs an id and --json jobs", 2)
    print(json.dumps({"jobs": repo.get("jobs", {}).get(nums[0], [])}))
else:
    fail("unsupported " + " ".join(args), 2)
