"""A fake `gh` for the #172 exam: a repository with issues, read and written.

Run as: python fake_gh_signals.py <gh args>, FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "next": 900, "repos": {"owner/name": {"issues": [
        {"number": 1, "title": "t", "state": "open", "labels": ["type:error"],
         "createdAt": "...Z", "closedAt": null, "body": "",
         "comments": [{"body": "...", "createdAt": "...Z", "author": "someone"}]}]}},
     "viewer": "factory-bot"}

Every call is recorded in `calls` as {"args": [...], "body": <text or null>}; `body` is the text
of --body, or of --body-file (a path, or `-` for stdin), so the exam sees what would be posted.
`viewer` is the login `gh` is authenticated as (default "factory-bot"). A comment the fake
stores for a write (issue comment, issue reopen --comment) has that login as its author; a
seeded comment without "author" has it too. `issue view`/`issue list` return at most the first 100
comments of an issue, as `gh --json comments` does.

  api user       prints {"login": viewer}; with --jq .login (or -q .login) prints the login alone.
                 The only call allowed without -R.

Supported calls, each with -R/--repo (a call without it fails):

  issue list     JSON array in state order. Honours --state (open default, closed, all), --label
                 (repeatable, every label must be on the issue) and --limit (default 30: a
                 limit below the number of matches truncates, as GitHub does). Ignores --json,
                 --jq and --search and prints every field of the record, with `labels` as
                 [{"name": ...}] and `comments` as [{"body", "createdAt", "author": {"login"}}].
  issue view N   the same record, one object.
  issue create   needs --title; takes --body/--body-file and --label (repeatable). Opens issue
                 number `next`, createdAt now. Prints the issue URL.
  issue comment N, issue reopen N (--comment adds a comment too), issue edit N (--add-label,
                 --remove-label, --body, --title), label create: recorded and applied.

Anything else fails with a non-zero exit.
"""

import json
import os
import sys
import time
from datetime import UTC, datetime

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


def body_text() -> str | None:
    inline = values("--body", "-b")
    if inline:
        return inline[-1]
    files = values("--body-file", "-F")
    if files:
        path = files[-1]
        if path == "-":
            return sys.stdin.read()
        with open(path, encoding="utf-8") as f:
            return f.read()
    return None


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


lock = STATE + ".lock"
deadline = time.monotonic() + 60
while True:
    try:
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        break
    except (FileExistsError, PermissionError):
        if time.monotonic() > deadline:
            fail("could not take the state lock", 70)
        time.sleep(0.005)


def main() -> None:
    with open(STATE, encoding="utf-8") as f:
        s = json.load(f)
    text = body_text()
    s["calls"].append({"args": args, "body": text})

    def save() -> None:
        tmp = STATE + "." + str(os.getpid()) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f)
        os.replace(tmp, STATE)

    viewer = s.get("viewer", "factory-bot")
    if args[:2] == ["api", "user"]:
        save()
        if values("--jq", "-q"):
            print(viewer)
        else:
            print(json.dumps({"login": viewer}))
        return
    scope = values("--repo", "-R")
    if not scope:
        save()
        fail("every call must name a repository with -R", 3)
    repo = next((v for k, v in s["repos"].items() if k.lower() == scope[-1].lower()), None)
    if repo is None:
        save()
        fail("Could not resolve to a Repository with the name '" + scope[-1] + "'")
    assert repo is not None
    cmd = args[:2]
    nums = [a for a in args[2:] if a.isdigit()]

    def find() -> dict:
        rec = next((i for i in repo["issues"] if nums and str(i["number"]) == nums[0]), None)
        if rec is None:
            save()
            fail("Could not resolve to an issue")
        assert rec is not None
        return rec

    def public(rec: dict) -> dict:
        out = dict(rec)
        out["labels"] = [{"name": n} for n in rec.get("labels", [])]
        out["comments"] = [
            {
                "body": c["body"],
                "createdAt": c["createdAt"],
                "author": {"login": c.get("author", viewer)},
            }
            for c in rec.get("comments", [])[:100]
        ]
        return out

    if cmd == ["issue", "list"]:
        want = (values("--state", "-s") or ["open"])[-1].lower()
        labels = values("--label", "-l")
        limit = int((values("--limit", "-L") or [30])[-1])
        recs = [
            i
            for i in repo["issues"]
            if (want == "all" or i["state"].lower() == want)
            and all(lb in i.get("labels", []) for lb in labels)
        ]
        save()
        print(json.dumps([public(i) for i in recs[:limit]]))
    elif cmd == ["issue", "view"]:
        rec = find()
        save()
        print(json.dumps(public(rec)))
    elif cmd == ["issue", "create"]:
        titles = values("--title", "-t")
        if not titles:
            save()
            fail("no --title", 2)
        n = s["next"]
        s["next"] = n + 1
        repo["issues"].append(
            {
                "number": n, "title": titles[-1], "state": "open",
                "labels": values("--label", "-l"), "createdAt": now(), "closedAt": None,
                "body": text or "", "comments": [],
            }
        )  # fmt: skip
        save()
        print("https://github.com/" + scope[-1] + "/issues/" + str(n))
    elif cmd == ["issue", "comment"]:
        rec = find()
        rec["comments"].append({"body": text or "", "createdAt": now(), "author": viewer})
        save()
    elif cmd == ["issue", "reopen"]:
        rec = find()
        rec["state"] = "open"
        rec["closedAt"] = None
        extra = values("--comment", "-c")
        if extra:
            rec["comments"].append({"body": extra[-1], "createdAt": now(), "author": viewer})
        save()
    elif cmd == ["issue", "edit"]:
        rec = find()
        for lb in values("--add-label"):
            for one in lb.split(","):
                if one not in rec["labels"]:
                    rec["labels"].append(one)
        for lb in values("--remove-label"):
            rec["labels"] = [x for x in rec["labels"] if x not in lb.split(",")]
        if text is not None:
            rec["body"] = text
        if values("--title"):
            rec["title"] = values("--title")[-1]
        save()
    elif cmd == ["label", "create"]:
        save()
    else:
        save()
        fail("unsupported " + " ".join(args), 2)


try:
    main()
finally:
    try:
        os.remove(lock)
    except OSError:
        pass
