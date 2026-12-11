"""A `gh` for the #446 exam: another fake underneath, plus timing, spills and the attempts API.

Run as: python fake_gh_446.py <gh args>. Environment:

    FAKE_GH_BASE      the fake that answers everything this one does not (fake_gh_flaky.py for the
                      scan, fake_gh_retro_window.py for `retro collect`); it keeps its own state
    FAKE_GH_LOG       a text file; the fake appends one JSON line per call:
                      {"args": [...], "start": <epoch seconds>, "end": <epoch seconds>}
    FAKE_GH_DELAY     seconds every `run list --created ...` call waits before it answers (the
                      time the calls overlap in shows how many run side by side)
    FAKE_GH_SPILL     a JSON file {"YYYY-MM-DD": [run records]}: the listing of that day also
                      holds those records, though they are created on another day (the same run in
                      two day listings, as a time zone edge makes GitHub do)
    FAKE_GH_ATTEMPTS  a JSON file {"<run id>": {"<attempt>": "<conclusion>"}}: the answers of
                      `gh api repos/<r>/actions/runs/<id>/attempts/<n>`

The attempts answer is the run object of that attempt, as GitHub returns it:
{"id": <id>, "run_attempt": <n>, "status": "completed", "conclusion": "<conclusion>"} (--jq is
ignored, like in the other fakes). An attempt that is not in the file answers HTTP 404 (exit 1).
"""

import contextlib
import io
import json
import os
import re
import runpy
import sys
import time

BASE = os.environ["FAKE_GH_BASE"]
LOG = os.environ["FAKE_GH_LOG"]
args = sys.argv[1:]
ATTEMPT = re.compile(r"^/?repos/([^/]+/[^/]+)/actions/runs/(\d+)/attempts/(\d+)$")


def log(start: float, end: float) -> None:
    line = json.dumps({"args": args, "start": start, "end": end}) + "\n"
    fd = os.open(LOG, os.O_CREAT | os.O_APPEND | os.O_WRONLY)
    os.write(fd, line.encode("utf-8"))
    os.close(fd)


def option(name: str) -> str | None:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
    return None


def load(var: str) -> dict:
    path = os.environ.get(var)
    if not path:
        return {}
    with open(path, encoding="utf-8") as f:
        data: dict = json.load(f)
    return data


now = time.time()
found = [m for a in args if (m := ATTEMPT.match(a))] if args[:1] == ["api"] else []
if found:
    log(now, now)
    _, run_id, attempt = found[0].groups()
    conclusion = load("FAKE_GH_ATTEMPTS").get(run_id, {}).get(attempt)
    if conclusion is None:
        sys.stderr.write("fake gh: HTTP 404: Not Found (attempt not readable)\n")
        sys.exit(1)
    print(json.dumps({"id": int(run_id), "run_attempt": int(attempt), "status": "completed",
                      "conclusion": conclusion}))  # fmt: skip
    sys.exit(0)

day = option("--created")
if args[:2] == ["run", "list"] and day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
    time.sleep(float(os.environ.get("FAKE_GH_DELAY", "0")))
    out = io.StringIO()
    code: object = 0
    with contextlib.redirect_stdout(out):
        try:
            runpy.run_path(BASE, run_name="__main__")
        except SystemExit as exc:
            code = exc.code
    listed = json.loads(out.getvalue()) if out.getvalue().strip() else []
    if code in (0, None):
        listed = listed + load("FAKE_GH_SPILL").get(day, [])
        print(json.dumps(listed))
    log(now, time.time())
    sys.exit(code)  # type: ignore[arg-type]

log(now, now)
runpy.run_path(BASE, run_name="__main__")
