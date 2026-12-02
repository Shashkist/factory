"""A fake `gh` for the connect-repository exam (#129). No network.

Run as: python fake_gh_connect.py <gh args>, with FAKE_GH_STATE pointing at a JSON state file:

    {"issues": {"<n>": {"title", "body", "state", "labels": [..], "author": "<login>"}},
     "repos": {"<owner/name>": "<viewerPermission: ADMIN|WRITE|READ>"},
     "visibility": {"<owner/name>": "PUBLIC|PRIVATE"}, "defaults": {"<owner/name>": "<default branch>"},
     "here": "<owner/name of the checkout the command runs in>",
     "bares": {"<owner/name>": "<bare repository that pull requests and branches live in>"},
     "remotes": "<dir holding <owner>__<name>.git bare repositories>",
     "comments": {"<n>": [..]}, "closes": {"<n>": ["<closing comment>", ..]},
     "prs": [{"repo", "head", "base", "title", "body", "url", "number", "state", "author"?}],
     "api_user": "<login `gh api user` answers with, default lf-bot>", "api_user_fails": <bool, default false>,
     "labels": {"<repo>": [..]}, "calls": [[args], ..]}

Supported (anything else exits 2 with "unsupported", so the command may use only these forms):

* `issue view <n> [-R r] --json <fields>`: {"number", "title", "body", "state", "labels": [{"name"}],
  "author": {"login"}}, whatever fields were asked for.
* `issue comment <n> [-R r] --body <t> | --body-file <f|->`
* `issue close <n> [-R r] [--comment <t>]`
* `issue edit <n> [-R r] ...`: only recorded.
* `repo view [<owner/name>] --json <fields>`: nameWithOwner, viewerPermission, visibility ("PUBLIC" or
  "PRIVATE"), isPrivate, defaultBranchRef {"name"}. Without a repository it answers for "here" (the checkout
  the command runs in). A repository that is not in state fails with exit 1 and "Could not resolve to a
  Repository".
* `repo clone <owner/name> <path>`: git clone of remotes/<owner>__<name>.git into <path>; the clone's origin
  is then https://github.com/<owner/name>.git (rewritten to the bare repository by a git `insteadOf` rule, so
  a clone's origin names its repository the way a real one does).
* `pr create -R <repo> --head <b> [--base <b>] --title <t> --body <t> | --body-file <f|->`: the head branch
  must exist in the bare repository of <repo> (else exit 1, as GitHub refuses); recorded as an open pull
  request whose author is the api-user login (see below), prints https://example.invalid/<repo>/pull/<k>.
* `pr list [-R r] [--state open|closed|all] [--head <b>] [--search ..] --json <fields>`: a JSON list of the
  recorded pull requests of that repository (number, title, body, headRefName, baseRefName, url, state,
  author {"login"}, isCrossRepository false). A row seeded without "author" is authored by the api-user login;
  a row may carry "author": "<login>" or {"login": "<login>"} (seeding with another account), and
  "isCrossRepository": true.
* `label create <name> -R <repo> [--force] [...]`: recorded under the repository; a label that already exists
  exits 1 with "already exists" unless --force is given (every --force is recorded under "forced").
* `api user` and `auth status`: {"login": <state "api_user", default "lf-bot">}; `api user --jq .login` prints the
  bare login. With "api_user_fails": true, `api user` exits 1 with "HTTP 401" (and prints nothing).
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


def me() -> str:
    return s.get("api_user", "lf-bot")


def author_of(p: dict) -> dict:
    a = p.get("author")
    if a is None:
        return {"login": me()}
    return a if isinstance(a, dict) else {"login": a}


def text() -> str:
    b = opt("--body")
    if b is None:
        b = opt("-b")
    if b is None and opt("--body-file") is not None:
        p = opt("--body-file")
        b = sys.stdin.read() if p == "-" else open(p, encoding="utf-8").read()
    return b or ""


repo = opt("-R") or opt("--repo") or "unknown"
VALUED = ("-R", "--repo", "--json", "--head", "-H", "--base", "-B", "--title", "-t", "--body", "-b", "--body-file",
          "-F", "--comment", "--state", "-s", "--search", "-S", "--limit", "-L", "--color", "-c",
          "--description", "-d", "--jq", "-q", "--label", "-l")
pos: list[str] = []
skip = False
for a in args:
    if skip:
        skip = False
    elif a in VALUED:
        skip = True
    elif not a.startswith("-"):
        pos.append(a)

if args[:2] == ["issue", "view"]:
    n = pos[2]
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
    s["comments"].setdefault(pos[2], []).append(text())
    save()
elif args[:2] == ["issue", "close"]:
    c = opt("--comment") or ""
    s["issues"][pos[2]]["state"] = "closed"
    s["closes"].setdefault(pos[2], []).append(c)
    save()
elif args[:2] == ["issue", "edit"]:
    save()
elif args[:2] == ["repo", "view"]:
    slug = pos[2] if len(pos) > 2 else s["here"]
    perm = s["repos"].get(slug)
    save()
    if perm is None:
        sys.stderr.write("GraphQL: Could not resolve to a Repository with the name '" + slug + "'.\n")
        sys.exit(1)
    vis = s.get("visibility", {}).get(slug, "PUBLIC")
    print(json.dumps({"nameWithOwner": slug, "viewerPermission": perm, "visibility": vis,
                      "isPrivate": vis == "PRIVATE",
                      "defaultBranchRef": {"name": s.get("defaults", {}).get(slug, "main")}}))
elif args[:2] == ["repo", "clone"]:
    slug, dest = pos[2], pos[3]
    src = os.path.join(s["remotes"], slug.replace("/", "__") + ".git")
    save()
    r = subprocess.run(["git", "clone", "--quiet", src, dest], capture_output=True, text=True)
    sys.stderr.write(r.stderr)
    if r.returncode == 0:
        url = "https://github.com/" + slug + ".git"
        subprocess.run(["git", "-C", dest, "remote", "set-url", "origin", url], check=True)
        subprocess.run(["git", "-C", dest, "config", "url." + src.replace("\\", "/") + ".insteadOf", url], check=True)
    sys.exit(r.returncode)
elif args[:2] == ["pr", "create"]:
    head = opt("--head") or ""
    bare = s.get("bares", {}).get(repo)
    if bare is None:
        save()
        sys.stderr.write("fake gh: no repository " + repo + " here\n")
        sys.exit(1)
    have = subprocess.run(["git", "--git-dir", bare, "rev-parse", "--verify", "--quiet", "refs/heads/" + head.split(":")[-1]],
                          capture_output=True, text=True)
    if have.returncode != 0:
        save()
        sys.stderr.write("pull request create failed: head branch " + head + " is not on " + repo + "\n")
        sys.exit(1)
    k = len(s["prs"]) + 1
    url = f"https://example.invalid/{repo}/pull/{k}"
    s["prs"].append({"repo": repo, "head": head, "base": opt("--base"), "title": opt("--title") or "",
                     "body": text(), "url": url, "number": k, "state": "open",
                     "author": {"login": me()}})
    save()
    print(url)
elif args[:2] == ["pr", "list"]:
    want = (opt("--state") or opt("-s") or "open").lower()
    head = opt("--head") or opt("-H")
    fields = (opt("--json") or "number").split(",")
    found = []
    for p in s["prs"]:
        if p["repo"] != repo or (want != "all" and p.get("state", "open") != want) or (head and p["head"] != head):
            continue
        row = {"number": p.get("number"), "title": p["title"], "body": p["body"], "headRefName": p["head"],
               "baseRefName": p["base"], "url": p["url"], "state": p.get("state", "open").upper(),
               "author": author_of(p), "isCrossRepository": bool(p.get("isCrossRepository", False))}
        found.append({k: row[k] for k in fields if k in row})
    save()
    print(json.dumps(found))
elif args[:2] == ["label", "create"]:
    have = s["labels"].setdefault(repo, [])
    force = "--force" in args or "-f" in args
    if force:
        s.setdefault("forced", []).append(pos[2])
    if pos[2] in have and not force:
        save()
        sys.stderr.write(f'label with name "{pos[2]}" already exists; use `--force` to update its color or description\n')
        sys.exit(1)
    if pos[2] not in have:
        have.append(pos[2])
    save()
elif args[:2] == ["api", "user"] or args[:2] == ["auth", "status"]:
    save()
    if args[0] == "api" and s.get("api_user_fails"):
        sys.stderr.write("gh: Bad credentials (HTTP 401)\n")
        sys.exit(1)
    if args[0] == "api" and (opt("--jq") or opt("-q")) == ".login":
        print(me())
    else:
        print(json.dumps({"login": me()}))
else:
    save()
    sys.stderr.write("fake gh: unsupported " + " ".join(args) + "\n")
    sys.exit(2)
