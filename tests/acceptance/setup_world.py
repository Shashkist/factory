"""Shared world for the setup exam (#131): a fixture repository, a bare remote, a fake `gh`.

The fake `gh` (and a stand-in `uv`) are wired in without touching PATH: a sitecustomize on
PYTHONPATH redirects subprocess calls whose program is `gh` or `uv`, so the exam behaves the same
on Linux and Windows. FAKE_MISSING (comma list of git, gh, uv) makes those programs not found:
shutil.which gives None and starting them raises FileNotFoundError.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from helpers import ROOT, SRC

FAKE = Path(__file__).resolve().parent / "fake_gh_setup.py"
SENTINEL = "EXAM-SENTINEL-NOT-A-TOKEN-5c1e88"
USER_TEXT = "USER-TEXT-7d2f keep this line exactly."

SITECUSTOMIZE = """\
import os
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which
_missing = {{m for m in os.environ.get("FAKE_MISSING", "").split(",") if m}}


def _name(program):
    n = os.path.basename(str(program)).lower()
    return n[:-4] if n.endswith(".exe") else n


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args:
        n = _name(args[0])
        if n in _missing:
            raise FileNotFoundError(n)
        if n == "gh":
            args = [sys.executable, _FAKE, *args[1:]]
        elif n == "uv":
            args = [sys.executable, "-c", "print('uv 0.0.0')"]
    _init(self, args, *a, **k)


def _which_fake(cmd, *a, **k):
    n = _name(cmd)
    if n in _missing:
        return None
    return _which(cmd, *a, **k) or (n if n in ("gh", "uv") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_fake
"""

PYTHON_FILES = {
    "pyproject.toml": (
        '[project]\nname = "widget"\nversion = "0.1.0"\n\n'
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n\n'
        "[tool.ruff]\nline-length = 100\n"
    ),
    "src/widget/__init__.py": "VALUE = 1\n",
    "tests/unit/test_value.py": "def test_value():\n    assert True\n",
    "CLAUDE.md": f"# Widget\n\n{USER_TEXT}\n",
}

NODE_SCRIPTS = {"test": "vitest run", "lint": "eslint .", "build": "vite build"}


def node_files(scripts: dict[str, str]) -> dict[str, str]:
    return {
        "package.json": json.dumps({"name": "widget", "version": "1.0.0", "scripts": scripts}),
        "src/index.js": "module.exports = 1;\n",
        "tests/unit/a.test.js": "test('a', () => {});\n",
    }


def git(cwd: Path | str, *args: str) -> str:
    r = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60, encoding="utf-8"
    )
    if r.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


READS = (("auth", "status"), ("repo", "view"), ("label", "list"), ("pr", "list"), ("pr", "view"))


class World:
    def __init__(self, base: Path, files: dict[str, str]) -> None:
        self.base = base
        self.repo = base / "work"
        self.remote = base / "remote.git"
        self.home = base / "home"
        self.site = base / "site"
        self.state_path = base / "state.json"
        for d in (self.repo, self.home, self.site):
            d.mkdir()
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.state_path.write_text(
            json.dumps(
                {
                    "auth": True,
                    "permission": "ADMIN",
                    "issues_enabled": True,
                    "labels": [],
                    "prs": [],
                    "calls": [],
                    "unsupported": [],
                }
            ),
            encoding="utf-8",
        )
        git(base, "init", "--bare", "-b", "main", str(self.remote))
        git(self.repo, "init", "-b", "main")
        git(self.repo, "config", "user.name", "Fixture User")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        git(self.repo, "config", "commit.gpgsign", "false")
        for rel, text in files.items():
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(text.encode("utf-8"))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "initial")
        git(self.repo, "remote", "add", "origin", str(self.remote))
        git(self.repo, "push", "-u", "origin", "main")

    # --- the fake gh ---
    def state(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.state_path.read_text(encoding="utf-8"))
        return data

    def set_state(self, **kw: Any) -> None:
        s = self.state()
        s.update(kw)
        self.state_path.write_text(json.dumps(s), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        return [list(c) for c in self.state()["calls"]]

    def write_calls(self) -> list[list[str]]:
        return [c for c in self.calls() if tuple(c[:2]) not in READS]

    def clear_calls(self) -> None:
        self.set_state(calls=[])

    # --- running setup ---
    def run(
        self, *extra: str, missing: str = "", target: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        e = dict(os.environ)
        e.update(
            {
                "PYTHONPATH": os.pathsep.join([str(self.site), str(SRC)]),
                "PYTHONIOENCODING": "utf-8",
                "FAKE_GH_STATE": str(self.state_path),
                "FAKE_MISSING": missing,
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "Setup Exam",
                "GIT_AUTHOR_EMAIL": "setup@example.invalid",
                "GIT_COMMITTER_NAME": "Setup Exam",
                "GIT_COMMITTER_EMAIL": "setup@example.invalid",
                "GH_TOKEN": SENTINEL,
                "GITHUB_TOKEN": SENTINEL,
                "ANTHROPIC_API_KEY": SENTINEL,
            }
        )
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "setup", str(target or self.repo), *extra],
            cwd=ROOT,
            env=e,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )

    # --- observing the repository ---
    def refs(self) -> str:
        """Every ref of the remote and of the local clone, with its commit."""
        return git(self.remote, "for-each-ref") + "--\n" + git(self.repo, "for-each-ref")

    def branch(self) -> str:
        return git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()

    def status(self) -> str:
        return git(self.repo, "status", "--porcelain", "--untracked-files=all")

    def remote_main(self) -> str:
        return git(self.remote, "rev-parse", "main").strip()

    def has_branch(self, name: str) -> bool:
        return bool(git(self.remote, "branch", "--list", name).strip())

    def pr_files(self, head: str) -> list[str]:
        out = git(self.remote, "diff", "--name-only", "main", head)
        return sorted(x for x in out.splitlines() if x)

    def pr_text(self, head: str, path: str) -> str:
        return git(self.remote, "show", f"{head}:{path}")

    def pr_commits(self, head: str) -> int:
        return int(git(self.remote, "rev-list", "--count", f"main..{head}").strip())
