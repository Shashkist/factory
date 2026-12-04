"""A fake `gh` for the #226 exam: the #169 fake plus the default branch of a repository.

Run as: python fake_gh_retro_collect_followups.py <gh args>, FAKE_GH_STATE pointing at the state
file of `fake_gh_retro_collect.py`, whose repository record may also hold

    "default_branch": "trunk"        (absent: "main")

Every call of the #169 fake works unchanged (it is run as is). Added, read only:

  gh repo view [owner/name] [-R owner/name] --json defaultBranchRef
        {"defaultBranchRef": {"name": "<branch>"}}; with --jq/-q `.defaultBranchRef.name` the
        bare branch name is printed.
  gh api repos/<owner/name> [--jq .default_branch]
        {"name": "<name>", "default_branch": "<branch>"}; with --jq `.default_branch` the bare
        branch name is printed.

Any other --jq expression, an unknown repository or a write flag fails with a non-zero exit.
These two calls are not recorded in `calls`.
"""

import json
import os
import runpy
import sys
from pathlib import Path

BASE = Path(__file__).resolve().with_name("fake_gh_retro_collect.py")
args = sys.argv[1:]


def fail(msg: str, code: int = 1) -> None:
    sys.stderr.write("fake gh: " + msg + "\n")
    sys.exit(code)


def value(*names: str) -> str | None:
    found = None
    for i, a in enumerate(args):
        if a in names and i + 1 < len(args):
            found = args[i + 1]
        for n in names:
            if a.startswith(n + "="):
                found = a.split("=", 1)[1]
    return found


def positional() -> list[str]:
    skip = {"--json", "--jq", "-q", "-R", "--repo", "-t", "--template"}
    out, hold = [], False
    for a in args:
        if hold:
            hold = False
        elif a in skip:
            hold = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def branch_of(name: str) -> str:
    with open(os.environ["FAKE_GH_STATE"], encoding="utf-8") as f:
        state = json.load(f)
    rec = next((v for k, v in state["repos"].items() if k.lower() == name.lower()), None)
    if rec is None:
        fail("Could not resolve to a Repository with the name '" + name + "'")
    assert rec is not None
    return str(rec.get("default_branch") or "main")


def refuse_writes() -> None:
    for a in args:
        if a.split("=")[0] in ("-f", "-F", "--field", "--raw-field", "--input"):
            fail("write call refused: " + " ".join(args), 3)
    m = value("--method", "-X")
    if m and m.upper() != "GET":
        fail("write call refused: " + " ".join(args), 3)


if args[:2] == ["repo", "view"]:
    refuse_writes()
    name = value("-R", "--repo") or next(iter(positional()[2:]), None)
    if not name:
        fail("no repository", 3)
    branch = branch_of(str(name))
    jq = value("--jq", "-q")
    if jq is None:
        print(json.dumps({"defaultBranchRef": {"name": branch}}))
    elif jq.strip() == ".defaultBranchRef.name":
        print(branch)
    else:
        fail("unsupported --jq " + jq, 2)
    sys.exit(0)

if args[:1] == ["api"]:
    paths = [p for p in positional()[1:] if p.strip("/").startswith("repos/")]
    parts = paths[0].strip("/").split("/") if len(paths) == 1 else []
    if len(parts) == 3:
        refuse_writes()
        branch = branch_of(parts[1] + "/" + parts[2])
        jq = value("--jq", "-q")
        if jq is None:
            print(json.dumps({"name": parts[2], "default_branch": branch}))
        elif jq.strip() == ".default_branch":
            print(branch)
        else:
            fail("unsupported --jq " + jq, 2)
        sys.exit(0)

sys.argv = [str(BASE), *args]
runpy.run_path(str(BASE), run_name="__main__")
