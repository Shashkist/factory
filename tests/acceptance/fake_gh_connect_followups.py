"""The connect exam's fake `gh` (fake_gh_connect.py) plus the comments of an issue (#152).

`gh issue view <n> -R <r> --json ...,comments` answers, as the real gh does, with a `comments` list of
{"body", "author": {"login"}, "createdAt"} in posting order (oldest first) read from the state's "comments"
for that issue. Every other call, and every other field, is the base fake's. Run as: python <this> <gh args>.
"""
# ruff: noqa: E501
import json
import os
import subprocess
import sys

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_gh_connect.py")
args = sys.argv[1:]
p = subprocess.run([sys.executable, BASE, *args], capture_output=True, text=True, encoding="utf-8")
out = p.stdout
fields = ""
for i, a in enumerate(args):
    if a == "--json" and i + 1 < len(args):
        fields = args[i + 1]
if p.returncode == 0 and args[:2] == ["issue", "view"] and "comments" in fields.split(","):
    n = next(a for a in args[2:] if not a.startswith("-") and a.isdigit())
    with open(os.environ["FAKE_GH_STATE"], encoding="utf-8") as f:
        s = json.load(f)
    row = json.loads(out)
    row["comments"] = [{"body": b, "author": {"login": "lf-bot"}, "createdAt": f"2026-12-01T00:{k:02d}:00Z"}
                       for k, b in enumerate(s["comments"].get(n, []))]
    out = json.dumps(row) + "\n"
sys.stdout.write(out)
sys.stderr.write(p.stderr)
sys.exit(p.returncode)
