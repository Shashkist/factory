"""A fake `gh` for two runners sharing one repository: comments, labels, and scripted rivals.

Run as: python fake_gh_race.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"next_id": 1000, "calls": [], "hooks": [],
     "repos": {"owner/name": {"issues": {"5": {
         "title": "...", "labels": [], "state": "open", "created": "2026-11-01T00:00:00Z",
         "body": "", "comments": [{"id": 1, "body": "...", "url": "..."}]}}}}}

It serves what `claim`, `heartbeat`, `release`, `status`, `stale` and `pick` need: `issue view`,
`issue list` (--state, --label), `issue comment`, `issue edit`, `repo view`, and
`api -X PATCH repos/<repo>/issues/comments/<id>`. --jq and --json field lists are ignored, so
the module under test filters in Python. `gh auth ...` is recorded and refused.

Scripted rivals (`hooks`) stand for a second runner acting at the same moment. Each hook fires
once, right after the call it names has been applied, and records `fired_at`, the number of
calls made so far (so every later call has an index >= fired_at):

    {"on": "patch", "repo": "o/n", "comment_id": 7, "set_body": "<text>"}
        after a PATCH of that comment, the rival's PATCH lands on the same comment (the later
        write wins, as on GitHub), so the first writer's text is gone.
    {"on": "comment", "repo": "o/n", "issue": "5", "add_body": "<text>"}
        after a new comment is posted on that issue, the rival's comment appears behind it.
        Optional "id": the rival's comment gets that id instead of the next one (a lower id
        stands for a write the server ordered first); it still shows up behind ours in the list.
        Optional "hidden": true keeps it out of every read until the test moves it from
        `pending` into the issue's comments (a write the other side's read-back did not see).

A state key `"lag_once": [<comment id>, ...]` makes the first `issue view` that would show one of
those comments leave it out (a read that lags behind the write); the key is then cleared, so
every later read shows it.
"""

import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]


def load() -> dict:
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save(s: dict) -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def values(name: str, short: str | None = None) -> list[str]:
    out = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in (name, short) and i + 1 < len(args):
            out.append(args[i + 1])
            i += 2
            continue
        if a.startswith(name + "="):
            out.append(a.split("=", 1)[1])
        i += 1
    return out


def fail(msg: str, code: int = 1) -> None:
    sys.stderr.write("fake gh: " + msg + "\n")
    sys.exit(code)


s = load()
s["calls"].append(args)
save(s)

if args[:1] == ["auth"]:
    fail("gh auth is not available here", 4)


def checkout_repo() -> str | None:
    try:
        out = subprocess.run(
            ["git", "remote", "get-url", "origin"], capture_output=True, text=True, timeout=30
        )
    except OSError:
        return None
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", out.stdout.strip())
    return m.group(1) if out.returncode == 0 and m else None


scope = values("--repo", "-R")
here = checkout_repo()
repo = scope[-1] if scope else (here or s["default"])


def repo_name(name: str) -> str:
    for known in s["repos"]:
        if known.lower() == name.lower():
            return known
    fail("Could not resolve to a Repository with the name '" + name + "'")
    raise AssertionError


def issues_of(name: str) -> dict:
    issues: dict = s["repos"][repo_name(name)]["issues"]
    return issues


def fire(kind: str, repo_key: str, **match: object) -> None:
    for hook in s.get("hooks", []):
        if hook.get("fired_at") is not None or hook["on"] != kind:
            continue
        if hook["repo"].lower() != repo_key.lower():
            continue
        if any(hook.get(k) != v for k, v in match.items()):
            continue
        if kind == "patch":
            for issue in issues_of(repo_key).values():
                for c in issue["comments"]:
                    if c["id"] == hook["comment_id"]:
                        c["body"] = hook["set_body"]
        else:
            issue = issues_of(repo_key)[hook["issue"]]
            if "id" in hook:
                cid = hook["id"]
            else:
                cid = s["next_id"]
                s["next_id"] += 1
            url = "https://github.com/" + repo_key + "/issues/" + hook["issue"]
            comment = {
                "id": cid,
                "body": hook["add_body"],
                "url": url + "#issuecomment-" + str(cid),
            }
            if hook.get("hidden"):
                s.setdefault("pending", []).append(
                    {"repo": repo_key, "issue": hook["issue"], "comment": comment}
                )
            else:
                issue["comments"].append(comment)
        hook["fired_at"] = len(s["calls"])


def shaped(n: str, it: dict) -> dict:
    return {
        "number": int(n),
        "title": it["title"],
        "state": it.get("state", "open").upper(),
        "labels": [{"name": x} for x in it["labels"]],
        "createdAt": it.get("created", "2026-11-01T00:00:00Z"),
        "updatedAt": it.get("updatedAt", it.get("created", now())),
        "body": it.get("body", ""),
        "comments": it["comments"],
    }


if args[:2] == ["repo", "view"]:
    if not scope and here is None:
        fail("not a git repository (or no origin): no repository to view")
    print(json.dumps({"nameWithOwner": repo}))
elif args[:2] == ["issue", "view"]:
    it = issues_of(repo).get(args[2].lstrip("#"))
    if it is None:
        fail("issue not found")
    view = shaped(args[2].lstrip("#"), it)
    lag = s.get("lag_once") or []
    if any(c["id"] in lag for c in view["comments"]):
        view["comments"] = [c for c in view["comments"] if c["id"] not in lag]
        s["lag_once"] = []
        save(s)
    print(json.dumps(view))
elif args[:2] == ["issue", "list"]:
    state = (values("--state", "-s") or ["open"])[-1].lower()
    wanted = values("--label", "-l")
    out = []
    for n, it in issues_of(repo).items():
        if state != "all" and it.get("state", "open").lower() != state:
            continue
        if wanted and not all(w in it["labels"] for w in wanted):
            continue
        row = shaped(n, it)
        row.pop("comments")
        out.append(row)
    print(json.dumps(out))
elif args[:2] == ["issue", "comment"]:
    num = args[2].lstrip("#")
    issue = issues_of(repo)[num]
    body = (values("--body") or [""])[-1]
    if values("--body-file"):
        f = values("--body-file")[-1]
        body = sys.stdin.read() if f == "-" else open(f, encoding="utf-8").read()
    cid = s["next_id"]
    s["next_id"] += 1
    url = "https://github.com/" + repo_name(repo) + "/issues/" + num
    issue["comments"].append({"id": cid, "body": body, "url": url + "#issuecomment-" + str(cid)})
    issue["updatedAt"] = now()
    fire("comment", repo_name(repo), issue=num)
    save(s)
elif args[:2] == ["issue", "edit"]:
    issue = issues_of(repo)[args[2].lstrip("#")]
    for v in values("--add-label"):
        for name in v.split(","):
            if name and name not in issue["labels"]:
                issue["labels"].append(name)
    for v in values("--remove-label"):
        issue["labels"] = [x for x in issue["labels"] if x not in v.split(",")]
    issue["updatedAt"] = now()
    save(s)
elif args[:1] == ["api"]:
    path = next((a for a in args[1:] if a.startswith("repos/")), "")
    m = re.fullmatch(r"repos/([^/]+/[^/]+|\{owner\}/\{repo\})/issues/comments/(\d+)", path)
    if not m or "PATCH" not in args:
        fail("unsupported api call: " + " ".join(args), 2)
    target = repo_name(scope[-1] if scope else (here or s["default"]))
    if m.group(1) != "{owner}/{repo}":
        target = repo_name(m.group(1))
    fields = [a.split("=", 1)[1] for a in args if a.startswith("body=")]
    for flag in ("-f", "-F", "--raw-field", "--field"):
        fields += [v.split("=", 1)[1] for v in values(flag) if v.startswith("body=")]
    if not fields:
        fail("PATCH without a body", 2)
    done = False
    for issue in issues_of(target).values():
        for c in issue["comments"]:
            if c["id"] == int(m.group(2)):
                c["body"] = fields[-1]
                issue["updatedAt"] = now()
                done = True
    if not done:
        fail("comment not found")
    fire("patch", target, comment_id=int(m.group(2)))
    save(s)
    print("{}")
else:
    fail("unsupported " + " ".join(args), 2)
