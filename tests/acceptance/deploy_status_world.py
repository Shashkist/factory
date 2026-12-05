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
from datetime import UTC, datetime, timedelta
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

T0 = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


def stamp(minutes: float) -> str:
    """The time `minutes` after 10:00 on the exam's day, as GitHub writes it."""
    return (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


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
            "workflows": {"CI": 101, "Deploy": 102},
            "runs": [],
        }
        self.state: dict[str, Any] = {
            "default": HERE,
            "calls": [],
            "writes": [],
            "repos": {
                HERE: self.repo,
                OTHER: {
                    "default_branch": "main",
                    "history": [],
                    "workflows": {"CI": 201, "Deploy": 202},
                    "runs": [],
                },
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
        run_name: str | None = None,
        created: float | None = None,
        completed: float | None = None,
        head_repo: str | None = None,
        started: float | None = None,
    ) -> None:
        """Add a run; each added run is created one minute after the one before.

        `run_name` is the run's own name (`run-name: Deploy <sha>`), apart from the workflow's.
        `created` and `completed` are minutes after 10:00 and override the clock; a run
        otherwise completes half a minute after it was created. `head_repo` is the repository
        the run's head commit lives in (default: the repository the run is on); a fork's run
        names the fork, as `head_repository.full_name` does in the REST API. `started` (minutes
        after 10:00) sets `run_started_at`, which a re-run moves while `created_at` stays; with
        no `started` the REST reply carries no `run_started_at` at all (older exams).
        """
        self.clock += 1
        made = self.clock if created is None else created
        ended = made + 0.5 if completed is None else completed
        run = {
            "id": 1000 + self.clock,
            "workflow": workflow,
            "title": "chore: change " + str(self.clock),
            "status": status,
            "conclusion": conclusion if status == "completed" else None,
            "sha": sha,
            "branch": branch,
            "event": event,
            "created": stamp(made),
            "updated": stamp(ended),
        }
        if run_name is not None:
            run["name"] = run_name
        if head_repo is not None:
            run["head_repo"] = head_repo
        if started is not None:
            run["started"] = stamp(started)
        self.state["repos"][repo]["runs"].append(run)

    def workflows_listed(self, *names: str) -> None:
        """Make the repository list these workflows (with no runs), before CI and Deploy."""
        found = {n: 500 + i for i, n in enumerate(names)}
        found.update(self.repo["workflows"])
        self.repo["workflows"] = found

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
        self,
        *args: str,
        cwd: Path | None = None,
        fail_all: bool = False,
        no_gh: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """Run factory-tools with the fake `gh`; `no_gh` runs it with no `gh` on PATH at all."""
        self.state["fail_all"] = fail_all
        self._sync()
        extra = {"FAKE_GH_STATE": str(self.state_path)}
        if no_gh:
            (self.base / "empty-path").mkdir(exist_ok=True)
            extra["PYTHONPATH"] = str(ROOT / "src")  # no sitecustomize: `gh` is not redirected
            extra["PATH"] = str(self.base / "empty-path")
        else:
            extra["PYTHONPATH"] = str(self.base / "site") + os.pathsep + str(ROOT / "src")
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", *args],
            cwd=cwd or self.base,
            env=env(extra),
            capture_output=True,
            text=True,
            timeout=120,
        )

    def status(
        self, sha: str = S1, *extra: str, repo: str = HERE, **kw: Any
    ) -> subprocess.CompletedProcess[str]:
        return self.command(
            "deploy-status", sha, "--repo", repo, "--profile", str(self.profile_path), *extra, **kw
        )

    def writes(self) -> list[list[str]]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))["writes"]
