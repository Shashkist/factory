"""A fake `gh` for the setup exam (#131). Run as: python fake_gh_setup.py <gh args>.

FAKE_GH_STATE points at a JSON file with: auth (bool), permission (str), issues_enabled (bool),
labels (list of names), prs (list), calls (list of argv lists), unsupported (list).

Supported commands: `auth status`, `repo view`, `label list`, `label create`, `pr list`,
`pr view`, `pr create`. `--json` and `--jq` are ignored: the full JSON comes back and the
caller must filter in Python. Anything else is recorded in `unsupported` and exits 2.
"""

import json
import os
import sys

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]
URL = "https://github.com/acme/widget"


def load() -> dict:
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save(s: dict) -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


def opt(name: str):
    vals = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == name and i + 1 < len(args):
            vals.append(args[i + 1])
            i += 2
            continue
        if a.startswith(name + "="):
            vals.append(a.split("=", 1)[1])
        i += 1
    return vals[-1] if vals else None


def body() -> str:
    b = opt("--body")
    f = opt("--body-file")
    if b is None and f:
        b = sys.stdin.read() if f == "-" else open(f, encoding="utf-8").read()
    return b or ""


for flag in ("-R", "--repo"):
    while flag in args:
        i = args.index(flag)
        del args[i : i + 2]

s = load()
s["calls"].append(args)


def pr_json(p: dict) -> dict:
    keys = ("number", "url", "headRefName", "baseRefName", "state", "title", "body")
    return {k: p[k] for k in keys}


if args[:2] == ["auth", "status"]:
    save(s)
    if not s["auth"]:
        sys.stderr.write("You are not logged into any GitHub hosts. Run: gh auth login\n")
        sys.exit(1)
    print("Logged in to github.com")
elif not s["auth"]:
    save(s)
    sys.stderr.write("gh: not logged in. Run: gh auth login\n")
    sys.exit(1)
elif args[:2] == ["repo", "view"]:
    save(s)
    print(
        json.dumps(
            {
                "nameWithOwner": "acme/widget",
                "url": URL,
                "isPrivate": False,
                "viewerPermission": s["permission"],
                "hasIssuesEnabled": s["issues_enabled"],
                "defaultBranchRef": {"name": "main"},
            }
        )
    )
elif args[:2] == ["label", "list"]:
    save(s)
    print(json.dumps([{"name": n, "color": "ededed", "description": ""} for n in s["labels"]]))
elif args[:2] == ["label", "create"]:
    name = args[2]
    if name in s["labels"]:
        save(s)
        sys.stderr.write(f'label "{name}" already exists\n')
        sys.exit(1)
    s["labels"].append(name)
    save(s)
elif args[:2] == ["pr", "list"]:
    want = (opt("--state") or "open").lower()
    head = opt("--head")
    out = [
        pr_json(p)
        for p in s["prs"]
        if (want == "all" or p["state"].lower() == want)
        and (head is None or p["headRefName"] == head)
    ]
    save(s)
    print(json.dumps(out))
elif args[:2] == ["pr", "view"]:
    ref = args[2] if len(args) > 2 else ""
    found = [p for p in s["prs"] if ref in (p["headRefName"], str(p["number"]), p["url"])]
    save(s)
    if not found:
        sys.stderr.write("no pull requests found\n")
        sys.exit(1)
    print(json.dumps(pr_json(found[-1])))
elif args[:2] == ["pr", "create"]:
    n = len(s["prs"]) + 1
    s["prs"].append(
        {
            "number": n,
            "url": f"{URL}/pull/{n}",
            "headRefName": opt("--head") or "",
            "baseRefName": opt("--base") or "",
            "state": "OPEN",
            "title": opt("--title") or "",
            "body": body(),
        }
    )
    save(s)
    print(f"{URL}/pull/{n}")
else:
    s["unsupported"].append(args)
    save(s)
    sys.stderr.write("fake gh: unsupported " + " ".join(args) + "\n")
    sys.exit(2)
