"""The claims fake `gh`, plus deletion of an issue comment, for the claim hooks exam (#464).

`gh api -X DELETE repos/<owner>/<repo>/issues/comments/<id>` removes that comment from the state
file; every other call is handled by fake_gh_claims.py unchanged (same state file, same
`calls` record). A claim that is withdrawn by deleting its comment or by rewriting it as a
release both leave no live claim, so the exam accepts either; this wrapper only makes the
first way possible.
"""

import json
import os
import re
import runpy
import sys
from pathlib import Path

args = sys.argv[1:]
HERE = Path(__file__).resolve().parent

if args[:1] == ["api"] and "DELETE" in args:
    path = next((a for a in args[1:] if a.startswith("repos/")), "")
    m = re.fullmatch(r"repos/([^/]+/[^/]+|\{owner\}/\{repo\})/issues/comments/(\d+)", path)
    if not m:
        sys.stderr.write("fake gh: unsupported api call: " + " ".join(args) + "\n")
        sys.exit(2)
    state_file = os.environ["FAKE_GH_STATE"]
    with open(state_file, encoding="utf-8") as f:
        s = json.load(f)
    s["calls"].append(args)
    found = False
    for repo in s["repos"].values():
        for issue in repo["issues"].values():
            kept = [c for c in issue["comments"] if c["id"] != int(m.group(2))]
            if len(kept) != len(issue["comments"]):
                issue["comments"] = kept
                found = True
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(s, f)
    if not found:
        sys.stderr.write("fake gh: comment not found\n")
        sys.exit(1)
    sys.exit(0)

runpy.run_path(str(HERE / "fake_gh_claims.py"), run_name="__main__")
