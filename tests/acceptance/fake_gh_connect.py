"""A fake `gh` for the connect-repository exam (#129). No network.

Run as: python fake_gh_connect.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"issues": {"<n>": {"title", "body", "state", "labels": [..], "author": "<login>"}},
     "repos": {"<owner/name>": "<viewerPermission: ADMIN|WRITE|READ>"},
     "remotes": "<dir holding <owner>__<name>.git bare repositories>",
     "comments": {"<n>": [..]}, "closes": {"<n>": ["<closing comment>", ..]},
     "prs": [{"repo", "head", "base", "title", "body", "url"}], "labels": {"<repo>": [..]},
     "calls": [[args], ..]}

Supported (anything else exits 2 with "unsupported", so the command may use only these forms):

* `issue view <n> [-R r] --json <fields>`: {"number", "title", "body", "state", "labels": [{"name"}],
  "author": {"login"}}, whatever fields were asked for.
* `issue comment <n> [-R r] --body <t> | --body-file <f|->`
* `issue close <n> [-R r] [--comment <t>]`
* `issue edit <n> [-R r] ...`: only recorded.
* `repo view <owner/name> --json <fields>`: {"nameWithOwner", "viewerPermission"}; a repository that is
  not in state fails with exit 1 and "Could not resolve to a Repository".
* `repo clone <owner/name> <path>`: git clone of remotes/<owner>__<name>.git into <path>.
* `pr create -R <repo> --head <b> [--base <b>] --title <t> --body <t> | --body-file <f|->`: recorded,
  prints https://example.invalid/<repo>/pull/<k>.
* `label create <name> -R <repo> [...]`: recorded under the repository.
* `api user` and `auth status`: {"login": "lf-bot"}.
"""
# ruff: noqa: E501

import json
import os
import subprocess
import sys

STATE = os.environ["FAKE_GH_STATE"]
args = sys.argv[1:]
with open(STATE, encoding="utf-8") as f:
    s = json.load(f)
s["calls"].append(list(args))


def save() -> None:
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(s, f)


def opt(name: str) -> str | None:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return None


def text() -> str:
    b = opt("--body")
    if b is None:
        b = opt("-b")
    if b is None and opt("--body-file") is not None:
        p = opt("--body-file")
        b = sys.stdin.read() if p == "-" else open(p, encoding="utf-8").read()
    return b or ""


repo = opt("-R") or opt("--repo") or "unknown"
for flag in ("-R", "--repo"):
    while flag in args:
        i = args.index(flag)
        del args[i : i + 2]
pos = [a for a in args if not a.startswith("-")]

if args[:2] == ["issue", "view"]:
    n = args[2]
    it = s["issues"].get(n)
    if it is None:
        save()
        sys.stderr.write("Could not resolve to an issue\n")
        sys.exit(1)
    out = {"number": int(n), "title": it["title"], "body": it["body"], "state": it["state"].upper(),
           "labels": [{"name": x} for x in it["labels"]], "author": {"login": it["author"]}}
    save()
    print(json.dumps(out))
elif args[:2] == ["issue", "comment"]:
    s["comments"].setdefault(args[2], []).append(text())
    save()
elif args[:2] == ["issue", "close"]:
    c = opt("--comment") or opt("-c") or ""
    s["issues"][args[2]]["state"] = "closed"
    s["closes"].setdefault(args[2], []).append(c)
    save()
elif args[:2] == ["issue", "edit"]:
    save()
elif args[:2] == ["repo", "view"]:
    slug = pos[2]
    perm = s["repos"].get(slug)
    save()
    if perm is None:
        sys.stderr.write("GraphQL: Could not resolve to a Repository with the name '" + slug + "'.\n")
        sys.exit(1)
    print(json.dumps({"nameWithOwner": slug, "viewerPermission": perm}))
elif args[:2] == ["repo", "clone"]:
    slug, dest = pos[2], pos[3]
    src = os.path.join(s["remotes"], slug.replace("/", "__") + ".git")
    save()
    r = subprocess.run(["git", "clone", "--quiet", src, dest], capture_output=True, text=True)
    sys.stderr.write(r.stderr)
    sys.exit(r.returncode)
elif args[:2] == ["pr", "create"]:
    k = len(s["prs"]) + 1
    url = f"https://example.invalid/{repo}/pull/{k}"
    s["prs"].append({"repo": repo, "head": opt("--head"), "base": opt("--base"),
                     "title": opt("--title") or "", "body": text(), "url": url})
    save()
    print(url)
elif args[:2] == ["label", "create"]:
    s["labels"].setdefault(repo, []).append(pos[2])
    save()
elif args[:2] == ["api", "user"] or args[:2] == ["auth", "status"]:
    save()
    print(json.dumps({"login": "lf-bot"}))
else:
    save()
    sys.stderr.write("fake gh: unsupported " + " ".join(args) + "\n")
    sys.exit(2)
