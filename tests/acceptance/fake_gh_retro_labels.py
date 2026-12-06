"""A fake `gh` for the #282 exam: like `fake_gh_retro_actions.py`, and labels that must exist.

Run as: python fake_gh_retro_labels.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"calls": [], "repos": {"owner/name": {"next": 100, "labels": ["status:ready"], "issues": [
        {"number": 7, "title": "t", "state": "open", "labels": ["from:retro"], "body": ""}]}}}

`labels` is the set of labels the repository has. When the key is there, `issue create` fails like
GitHub does if a `--label` is not in it (stderr `could not add label: '<name>' not found`, exit 1,
no issue made); `label create` adds a label (an existing one fails with `already exists`). With no
`labels` key every label is accepted.

Supported: `issue list` (-R required; --state open by default, `all` allowed; --label filters on
every given label; number, title, state, labels (a list of {"name": ...}), body, createdAt,
updatedAt and comments are returned whatever --json asks), `issue view N` (the same fields),
`issue create` (-R, --title, --body or --body-file (`-` reads stdin), --label repeated; prints the
issue URL), `label list` (the names as a JSON list of {"name": ...}), `label create`, and the
writes `issue edit|close|reopen|comment`, which are only recorded and succeed. Everything else
fails. Every call is recorded in `calls`. Repository names match case-insensitively.
"""

import json
import os
import sys

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]
NOW = "2026-12-01T00:00:00Z"


def values(name: str, short: str | None = None) -> list[str]:
    out = []
    for i, a in enumerate(args):
        if a in (name, short) and i + 1 < len(args):
            out.append(args[i + 1])
        elif a.startswith(name + "="):
            out.append(a.split("=", 1)[1])
    return out


def fail(msg: str, code: int = 1) -> None:
    sys.stderr.write(msg + "\n")
    sys.exit(code)


with open(STATE, encoding="utf-8") as f:
    s = json.load(f)
s["calls"].append(args)


def save() -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


save()
scope = values("--repo", "-R")
if not scope:
    fail("fake gh: no repository: every call must name one with -R", 3)
name = next((k for k in s["repos"] if k.lower() == scope[-1].lower()), None)
if name is None:
    fail("Could not resolve to a Repository with the name '" + scope[-1] + "'")
assert name is not None
repo = s["repos"][name]
cmd = args[:2]


def view(it: dict) -> dict:
    return {
        "number": it["number"],
        "title": it.get("title", ""),
        "state": it["state"].upper(),
        "labels": [{"name": lb} for lb in it.get("labels", [])],
        "body": it.get("body", ""),
        "createdAt": it.get("createdAt", NOW),
        "updatedAt": it.get("createdAt", NOW),
        "comments": [],
    }


if cmd == ["issue", "list"]:
    want = (values("--state", "-s") or ["open"])[-1].lower()
    labels = values("--label", "-l")
    out = []
    for it in repo["issues"]:
        if want != "all" and it["state"].lower() != want:
            continue
        if any(lb not in it.get("labels", []) for lb in labels):
            continue
        out.append(view(it))
    print(json.dumps(out))
elif cmd == ["issue", "view"]:
    number = next((a for a in args[2:] if a.isdigit()), "")
    found = [it for it in repo["issues"] if str(it["number"]) == number]
    if not found:
        fail("Could not resolve to an issue or pull request with the number " + number)
    print(json.dumps(view(found[0])))
elif cmd == ["issue", "create"]:
    body = (values("--body", "-b") or [""])[-1]
    files = values("--body-file", "-F")
    if files:
        body = sys.stdin.read() if files[-1] == "-" else open(files[-1], encoding="utf-8").read()
    wanted = values("--label", "-l")
    if "labels" in repo:
        for lb in wanted:
            if lb not in repo["labels"]:
                fail(f"could not add label: '{lb}' not found")
    n = repo["next"]
    repo["next"] = n + 1
    repo["issues"].append(
        {
            "number": n,
            "title": (values("--title", "-t") or [""])[-1],
            "state": "open",
            "labels": wanted,
            "body": body,
            "createdAt": NOW,
        }
    )
    save()
    print(f"https://github.com/{name}/issues/{n}")
elif cmd == ["label", "list"]:
    print(json.dumps([{"name": lb} for lb in repo.get("labels", [])]))
elif cmd == ["label", "create"]:
    label = args[2] if len(args) > 2 else ""
    if "labels" in repo:
        if label in repo["labels"]:
            fail(f'label "{label}" already exists in {name}; use `--force` to update its color')
        repo["labels"].append(label)
        save()
elif cmd in (["issue", "edit"], ["issue", "close"], ["issue", "reopen"], ["issue", "comment"]):
    pass
else:
    fail("fake gh: unsupported " + " ".join(args), 2)
