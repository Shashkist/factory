"""A world for the deploy-status exam (#138): a fake `gh` with workflow runs on one repository.

The command is run for real (`python -m factory_tools ...`, the same entry point as the
`factory-tools` script). The fake `gh` is wired in by a sitecustomize on PYTHONPATH that
redirects subprocess calls whose program is `gh` to fake_gh_deploy_status.py (the device of
the merge gate exam). No network call is made.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from helpers import ROOT, env

FAKE = Path(__file__).resolve().parent / "fake_gh_deploy_status.py"
HERE = "Shashkist/factory"
OTHER = "Shashkist/Learning_factory"
S1 = "1111111111111111111111111111111111111111"
S2 = "2222222222222222222222222222222222222222"
S3 = "3333333333333333333333333333333333333333"
SIDE = "9999999999999999999999999999999999999999"  # a commit that is not on the default branch

SITECUSTOMIZE = '''\
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in ("gh", "gh.exe"):
        args = [sys.executable, _FAKE, *args[1:]]
    _init(self, args, *a, **k)


def _which_gh(cmd, *a, **k):
    found = _which(cmd, *a, **k)
    return found or ("gh" if str(cmd) in ("gh", "gh.exe") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_gh
'''

DEPLOY_PROFILE = 'methodology: "0.1"\nship:\n  ci: CI\n  deploy: Deploy\n'
NO_SHIP_PROFILE = 'methodology: "0.1"\n'


class World:
    """One repository (HERE) with history S1 < S2 < S3 on main, and an empty run list."""

    def __init__(self, base: Path, profile: str | None = DEPLOY_PROFILE) -> None:
        self.base = base
        self.state_path = base / "state.json"
        (base / "site").mkdir()
        (base / "site" / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.profile_path = base / "profile.yaml"
        if profile is not None:
            self.profile_path.write_text(profile, encoding="utf-8")
        self.repo: dict[str, Any] = {
            "default_branch": "main",
            "history": [S1, S2, S3],
            "runs": [],
        }
        self.state: dict[str, Any] = {
            "default": HERE,
            "calls": [],
            "writes": [],
            "repos": {
                HERE: self.repo,
                OTHER: {"default_branch": "main", "history": [], "runs": []},
            },
        }
        self.clock = 0

    def run_on(
        self,
        workflow: str,
        sha: str,
        status: str = "completed",
        conclusion: str | None = "success",
        branch: str = "main",
        repo: str = HERE,
        event: str = "push",
    ) -> None:
        """Add a run; each added run is created one minute after the one before."""
        self.clock += 1
        run = {
            "id": 1000 + self.clock,
            "workflow": workflow,
            "title": "chore: change " + str(self.clock),
            "status": status,
            "conclusion": conclusion if status == "completed" else None,
            "sha": sha,
            "branch": branch,
            "event": event,
            "created": f"2026-11-29T10:{self.clock:02d}:00Z",
        }
        self.state["repos"][repo]["runs"].append(run)

    def green(self, sha: str, *workflows: str, repo: str = HERE) -> None:
        for w in workflows:
            self.run_on(w, sha, repo=repo)

    def running(self, workflow: str, sha: str, status: str = "in_progress") -> None:
        self.run_on(workflow, sha, status=status, conclusion=None)

    def failed(self, workflow: str, sha: str, conclusion: str = "failure") -> None:
        self.run_on(workflow, sha, conclusion=conclusion)

    def _sync(self) -> None:
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def command(
        self, *args: str, cwd: Path | None = None, fail_all: bool = False
    ) -> subprocess.CompletedProcess[str]:
        self.state["fail_all"] = fail_all
        self._sync()
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", *args],
            cwd=cwd or self.base,
            env=env(
                {
                    "PYTHONPATH": str(self.base / "site") + os.pathsep + str(ROOT / "src"),
                    "FAKE_GH_STATE": str(self.state_path),
                }
            ),
            capture_output=True,
            text=True,
            timeout=120,
        )

    def status(self, sha: str = S1, *extra: str, **kw: Any) -> subprocess.CompletedProcess[str]:
        return self.command(
            "deploy-status", sha, "--repo", HERE, "--profile", str(self.profile_path), *extra, **kw
        )

    def writes(self) -> list[list[str]]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))["writes"]
