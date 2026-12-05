"""A fake `gh` for the #171 exam: runs, jobs, issues, and issue creation.

Run as: python fake_gh_flaky.py <gh args>, FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "next": 900, "repos": {"owner/name": {
        "issues": [{"number": 1, "title": "t", "state": "open", "labels": ["type:bug"],
                    "createdAt": "...Z", "closedAt": null, "body": ""}],
        "runs": [{"databaseId": 1, "workflowName": "CI", "headSha": "a", "headBranch": "main",
                  "event": "push", "status": "completed", "conclusion": "failure",
                  "createdAt": "...Z", "attempt": 1}],
        "jobs": {"1": [{"name": "test", "conclusion": "failure"}]},
        "attempt_jobs": {"1": {"1": [{"name": "test", "conclusion": "failure"}]}}}}}

`jobs` holds the jobs of the LATEST attempt of a run; `attempt_jobs` (optional) holds the jobs of
every attempt of a re-run run, by attempt number (a string), as GitHub keeps them.

Reads (-R/--repo required): `issue list` (--state open by default, closed, all; --label repeatable,
every label must be on the issue; --limit default 30), `run list` (newest first; --branch; --limit
default 20, a smaller limit than the matches truncates as GitHub does; --created takes `>=D`, `>D`,
`<=D`, `<D`, `A..B` or `D`, D a date or a datetime, applied to createdAt; a run is listed once,
with its latest attempt only), `run view ID [--attempt N] --json jobs` ({"jobs": [...]}; no
--attempt: the latest attempt), `issue view N`. --json and --jq are ignored (every field is
printed; with `"honor_json_fields": true` in the state, `run list` prints only the fields --json
names), --search understands `in:title "text"` terms (a
case-insensitive substring of the title, applied before --limit) and ignores the rest; `repo view`
(`-R owner/name` or `owner/name`) answers `{"defaultBranchRef": {"name": <default_branch>}}`,
default_branch from the repo record, `main` when it has none; `--jq .defaultBranchRef.name` prints
the bare name. Every field is printed
(`labels` as [{"name": ...}]). Writes that succeed: `issue create` (--title, --body or --body-file
(`-` reads stdin), --label repeated; the issue is stored, its URL printed), `label create`,
`issue comment|edit` (recorded only). Anything else fails. Every call is recorded in `calls`;
calls are serialised by a lock file, so concurrent invocations are safe.
"""

import atexit
import json
import os
import re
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


LOCK = STATE + ".lock"
_deadline = time.monotonic() + 60
while True:  # one call at a time: the tool may run gh calls concurrently
    try:
        os.close(os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        break
    except (FileExistsError, PermissionError):
        try:
            if time.time() - os.path.getmtime(LOCK) > 30:
                os.remove(LOCK)
                continue
        except OSError:
            pass
        if time.monotonic() > _deadline:
            fail("could not take the state lock", 70)
        time.sleep(0.005)


def _unlock() -> None:
    try:
        os.remove(LOCK)
    except OSError:
        pass


atexit.register(_unlock)
with open(STATE, encoding="utf-8") as f:
    s = json.load(f)
s["calls"].append(args)


def save() -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


save()
scope = values("--repo", "-R")
if not scope and args[:2] == ["repo", "view"]:
    scope = [a for a in args[2:] if "/" in a and not a.startswith("-")][:1]
if not scope:
    fail("no repository: every call must name one with -R", 3)
name = next((k for k in s["repos"] if k.lower() == scope[-1].lower()), None)
if name is None:
    fail("Could not resolve to a Repository with the name '" + scope[-1] + "'")
assert name is not None
repo = s["repos"][name]
cmd = args[:2]
FLAGS_WITH_VALUE = ("-R", "--repo", "--attempt", "-a", "--json", "--jq", "-q")


def positional(rest: list[str]) -> list[str]:
    out, skip = [], False
    for a in rest:
        if skip:
            skip = False
        elif a in FLAGS_WITH_VALUE:
            skip = True
        elif a.isdigit():
            out.append(a)
    return out


def in_created(created: str, spec: str) -> bool:
    def cut(v: str) -> str:
        return created[: len(v)] if len(v) <= 10 else created

    if ".." in spec:
        lo, hi = spec.split("..", 1)
        return cut(lo) >= lo and cut(hi) <= hi
    for op in (">=", "<=", ">", "<"):
        if spec.startswith(op):
            v = spec[len(op) :]
            c = cut(v)
            return {">=": c >= v, "<=": c <= v, ">": c > v, "<": c < v}[op]
    return cut(spec) == spec


def public(rec: dict) -> dict:
    out = dict(rec)
    out["labels"] = [{"name": n} for n in rec.get("labels", [])]
    return out


if cmd == ["issue", "list"]:
    want = (values("--state", "-s") or ["open"])[-1].lower()
    labels = values("--label", "-l")
    limit = int((values("--limit", "-L") or ["30"])[-1])
    recs = [
        i
        for i in repo["issues"]
        if (want == "all" or i["state"].lower() == want)
        and all(lb in i.get("labels", []) for lb in labels)
    ]
    for spec in values("--search", "-S"):  # only `in:title "text"` terms are understood
        for term in re.findall(r'in:title\s+"([^"]*)"', spec):
            recs = [i for i in recs if term.lower() in i["title"].lower()]
    print(json.dumps([public(i) for i in recs[:limit]]))
elif cmd == ["repo", "view"]:
    ref = {"name": repo.get("default_branch", "main")}
    if "--jq" in args and args[args.index("--jq") + 1] == ".defaultBranchRef.name":
        print(ref["name"])
    else:
        print(json.dumps({"defaultBranchRef": ref}))
elif cmd == ["issue", "view"]:
    nums = [a for a in args[2:] if a.isdigit()]
    rec = next((r for r in repo["issues"] if nums and str(r["number"]) == nums[0]), None)
    if rec is None:
        fail("Could not resolve to an issue", 1)
    print(json.dumps(public(rec)))
elif cmd == ["run", "list"]:
    branch = values("--branch", "-b")
    limit = int((values("--limit", "-L") or ["20"])[-1])
    recs = [r for r in repo["runs"] if not branch or r["headBranch"] == branch[-1]]
    for spec in values("--created"):
        recs = [r for r in recs if in_created(r["createdAt"], spec)]
    recs.sort(key=lambda r: (r["createdAt"], r["databaseId"]), reverse=True)
    if s.get("honor_json_fields") and values("--json"):  # as gh does: only the fields asked for
        keep = values("--json")[-1].split(",")
        recs = [{k: v for k, v in r.items() if k in keep} for r in recs[:limit]]
    print(json.dumps(recs[:limit]))
elif cmd == ["run", "view"]:
    nums = positional(args[2:])
    if not values("--json") or not nums:
        fail("run view needs an id and --json jobs", 2)
    rid = nums[0]
    jobs = repo.get("jobs", {}).get(rid, [])
    att = values("--attempt", "-a")
    if att:
        table = repo.get("attempt_jobs", {}).get(rid, {})
        latest = next((r.get("attempt", 1) for r in repo["runs"] if str(r["databaseId"]) == rid), 1)
        if att[-1] in table:
            jobs = table[att[-1]]
        elif att[-1] != str(latest):
            fail("HTTP 404: no attempt " + att[-1] + " of run " + rid, 1)
    print(json.dumps({"jobs": jobs}))
elif cmd == ["issue", "create"]:
    body = (values("--body", "-b") or [""])[-1]
    files = values("--body-file", "-F")
    if files:
        body = sys.stdin.read() if files[-1] == "-" else open(files[-1], encoding="utf-8").read()
    n = s["next"]
    s["next"] = n + 1
    repo["issues"].append(
        {
            "number": n,
            "title": (values("--title", "-t") or [""])[-1],
            "state": "open",
            "labels": values("--label", "-l"),
            "createdAt": "2026-12-01T12:00:00Z",
            "closedAt": None,
            "body": body,
        }
    )
    save()
    print(f"https://github.com/{name}/issues/{n}")
elif cmd in (["label", "create"], ["issue", "comment"], ["issue", "edit"]):
    pass
else:
    fail("unsupported " + " ".join(args), 2)
