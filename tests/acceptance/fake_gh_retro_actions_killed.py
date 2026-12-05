"""The #170 fake `gh`, plus a crash: the tool that called `gh` is killed after the Nth create.

Run as: python fake_gh_retro_actions_killed.py <gh args>, with FAKE_GH_STATE as for
`fake_gh_retro_actions.py`, FAKE_GH_KILL_AFTER=<N> and FAKE_GH_KILL_PID_FILE=<file holding the pid
of the tool>. Every call is served by that fake; once N `issue create` calls have succeeded
(counted in the state file), the tool's process (with its children, on Windows) is killed right
after the create answered, the way a run that is killed half way through its create loop dies: the
issue exists, whatever the tool had still to write does not. Without FAKE_GH_KILL_AFTER it behaves
exactly like the plain fake.
"""

import json
import os
import runpy
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
runpy.run_path(str(HERE / "fake_gh_retro_actions.py"), run_name="__main__")

limit = int(os.environ.get("FAKE_GH_KILL_AFTER") or 0)
if limit and args[:2] == ["issue", "create"]:
    with open(os.environ["FAKE_GH_STATE"], encoding="utf-8") as f:
        calls = json.load(f)["calls"]
    if sum(1 for c in calls if c[:2] == ["issue", "create"]) >= limit:
        sys.stdout.flush()
        pid = int(Path(os.environ["FAKE_GH_KILL_PID_FILE"]).read_text(encoding="utf-8"))
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        else:
            os.kill(pid, signal.SIGKILL)
