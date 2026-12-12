"""The claims fake `gh`, plus deletion of an issue comment and a lagging read, for the claim hooks
exam (#464).

`gh api -X DELETE repos/<owner>/<repo>/issues/comments/<id>` removes that comment from the state
file; every other call is handled by fake_gh_claims.py unchanged (same state file, same
`calls` record). A claim that is withdrawn by deleting its comment or by rewriting it as a
release both leave no live claim, so the exam accepts either; this wrapper only makes the
first way possible.

Lagging read: with FAKE_GH_HIDE_NEW_CLAIM=<n> in the environment, the comment written by each
`gh issue comment` call is left out of the next <n> `gh issue view <issue> --json comments` calls
(reads that do not ask for comments are not counted); every later read shows it. That is a read
that lags a write, the way the label index does on GitHub. The state file records it
under `hide` as {"id": <comment id>, "left": <reads still hiding it>}. With
FAKE_GH_FAIL_VIEW_AFTER_HIDE=1 as well, a comments read that comes after the hidden ones are
used up exits 1 with nothing on stdout.
"""

import contextlib
import io
import json
import os
import re
import runpy
import sys
from pathlib import Path

args = sys.argv[1:]
HERE = Path(__file__).resolve().parent
UNDERLYING = str(HERE / "fake_gh_claims.py")


def load_state() -> dict:
    with open(os.environ["FAKE_GH_STATE"], encoding="utf-8") as f:
        return json.load(f)


def save_state(s: dict) -> None:
    with open(os.environ["FAKE_GH_STATE"], "w", encoding="utf-8") as f:
        json.dump(s, f)


def run_underlying() -> int:
    try:
        runpy.run_path(UNDERLYING, run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else (0 if code is None else 1)
    return 0


if args[:1] == ["api"] and "DELETE" in args:
    path = next((a for a in args[1:] if a.startswith("repos/")), "")
    m = re.fullmatch(r"repos/([^/]+/[^/]+|\{owner\}/\{repo\})/issues/comments/(\d+)", path)
    if not m:
        sys.stderr.write("fake gh: unsupported api call: " + " ".join(args) + "\n")
        sys.exit(2)
    s = load_state()
    s["calls"].append(args)
    found = False
    for repo in s["repos"].values():
        for issue in repo["issues"].values():
            kept = [c for c in issue["comments"] if c["id"] != int(m.group(2))]
            if len(kept) != len(issue["comments"]):
                issue["comments"] = kept
                found = True
    save_state(s)
    if not found:
        sys.stderr.write("fake gh: comment not found\n")
        sys.exit(1)
    sys.exit(0)

lag = int(os.environ.get("FAKE_GH_HIDE_NEW_CLAIM") or "0")

if lag and args[:2] == ["issue", "comment"]:
    code = run_underlying()
    s = load_state()
    s["hide"] = {"id": s["next_id"] - 1, "left": lag}
    save_state(s)
    sys.exit(code)

if lag and args[:2] == ["issue", "view"] and "comments" in " ".join(args):
    before = load_state().get("hide")
    if os.environ.get("FAKE_GH_FAIL_VIEW_AFTER_HIDE") and before and before["left"] == 0:
        # The read after the hidden ones fails (a `gh` that cannot reach the server).
        sys.stderr.write("fake gh: HTTP 502 (the read after the lagging ones)\n")
        sys.exit(1)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = run_underlying()
    text = out.getvalue()
    if before and before["left"] > 0 and code == 0:
        data = json.loads(text)
        data["comments"] = [c for c in data.get("comments", []) if c["id"] != before["id"]]
        text = json.dumps(data) + "\n"
        s = load_state()
        s["hide"] = {"id": before["id"], "left": before["left"] - 1}
        save_state(s)
    sys.stdout.write(text)
    sys.exit(code)

runpy.run_path(UNDERLYING, run_name="__main__")
