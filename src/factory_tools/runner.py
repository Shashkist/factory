"""The portable runner: one headless manager pass when there is work, and the scheduler entries.

`once` is what the OS scheduler runs every few minutes: it takes a lock, looks for work, runs
`claude -p` for one pass under a time limit (the whole process tree dies with it) and turns
the result into an exit code. `install`, `uninstall` and `status` manage the scheduler entry
on Windows (Task Scheduler), macOS (launchd) and Linux (a systemd user timer).
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from factory_tools import claims, pick, profile

TASK = "FactoryRunner"
LABEL = "dev.factory.runner"
UNIT = "factory-runner"
DEFAULT_MAX_MINUTES = 110.0
BG_WAIT_MS = "3600000"  # headless claude stops background subagents 10 min after the last turn

PROMPT = (
    "You are the manager of this software factory, running one pass. Load the plugin skill "
    "'factory:factory' and follow it from the state file. Decide yourself, commit by explicit "
    "paths, and stop after about {minutes:.0f} minutes of work, leaving the state file current."
)

#: A pass that is signed out. The early warning "sign-in ends ..." is not a failure.
SIGN_IN = re.compile(
    r"authentication_error|OAuth token has expired|Please run /login|Not logged in"
    r"|Invalid API key|status 401"
)


def signed_out(output: str) -> bool:
    return any("sign-in ends" not in ln and SIGN_IN.search(ln) for ln in output.splitlines())


# --- the lock ---


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        k32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def lock_holder(path: Path) -> int | None:
    """The pid on the first line of the lock, or None when it is unreadable."""
    try:
        return int(path.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None


def take_lock(path: Path) -> bool:
    """True when the lock is ours now; False when a live pass holds it. A stale lock is replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = lock_holder(path)
            if holder is not None and pid_alive(holder):
                return False
            path.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()) + "\n")
        return True
    return False


def default_lock() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "factory-tools" / "runner.lock"


# --- is there work? ---


def has_work(repos: list[str], profile_path: Path) -> bool:
    """An unclaimed ready issue or an open `f/` pull request. RuntimeError when gh fails."""
    lines, failed = pick.pick(repos, pick._label_names(str(profile_path)))
    if failed:
        raise RuntimeError("gh could not read " + ", ".join(failed))
    if lines:
        return True
    for repo in repos:
        prs = json.loads(
            claims._run(
                ["pr", "list", "-R", repo, "--state", "open", "--json", "number,headRefName"]
            )
        )
        if any(str(p.get("headRefName", "")).startswith("f/") for p in prs):
            return True
    return False


# --- one pass ---


def kill_tree(proc: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    if proc.poll() is None:
        proc.kill()


def run_pass(repo_dir: Path, minutes: float) -> tuple[int, str, bool]:
    """(exit code, output, timed out). Everything the pass started is gone on return."""
    exe = shutil.which("claude")
    if not exe:
        return 127, "claude is not on PATH", False
    env = dict(os.environ)
    env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] = BG_WAIT_MS
    proc = subprocess.Popen(
        [exe, "-p", PROMPT.format(minutes=minutes), "--permission-mode", "auto"],
        cwd=repo_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=sys.platform != "win32",
    )
    chunks: list[bytes] = []
    stream = proc.stdout
    assert stream is not None
    reader = threading.Thread(target=lambda: chunks.append(stream.read()))
    reader.start()
    timed_out = False
    try:
        proc.wait(timeout=minutes * 60)
    except subprocess.TimeoutExpired:
        timed_out = True
    kill_tree(proc)  # on time out, and to sweep what a finished pass left behind
    proc.wait()
    reader.join(10)
    return proc.returncode, b"".join(chunks).decode("utf-8", errors="replace"), timed_out


def once(a: argparse.Namespace) -> int:
    repo_dir = Path(a.repo_dir).resolve()
    repos = a.repo or claims.read_repos(repo_dir / claims.REPOS_FILE, "")[0]
    lock = Path(a.lock) if a.lock else default_lock()
    if not take_lock(lock):
        print("another pass is running; nothing started")
        return 0
    try:
        try:
            work = has_work(repos, repo_dir / profile.DEFAULT_PATH)
        except (RuntimeError, ValueError) as e:
            print(f"skipped: gh failed ({e}); the next tick tries again")
            return 0
        if not work:
            print("no work: nothing ready and no open f/ pull request")
            return 0
        code, output, timed_out = run_pass(repo_dir, a.max_minutes)
    finally:
        lock.unlink(missing_ok=True)
    if output.strip():
        print(output.rstrip())
    if timed_out:
        print(f"time limit of {a.max_minutes:g} minutes exceeded: the pass was stopped")
        return 124
    if signed_out(output):
        print("sign in again: Claude Code is signed out (run: claude auth login)")
        return 3
    if code != 0:
        print(f"pass failed with exit code {code}")
        return 1
    if not output.strip():
        print("warning: the pass produced no output; is Claude Code signed in?")
    return 0


# --- the scheduler entries ---


def this_os() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def command(repo_dir: Path) -> list[str]:
    return [sys.executable, "-m", "factory_tools", "runner", "once", "--repo-dir", str(repo_dir)]


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def unit_directory() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "systemd" / "user"


def entry(os_name: str, every: int, repo_dir: Path) -> tuple[list[list[str]], dict[Path, str]]:
    """(commands to run after writing the files, files by path)."""
    cmd = command(repo_dir)
    if os_name == "windows":
        create = [
            "schtasks", "/Create", "/TN", TASK, "/SC", "MINUTE", "/MO", str(every), "/F",
            "/TR", subprocess.list2cmdline(cmd),
        ]
        return [create], {}
    if os_name == "macos":
        plist = {
            "Label": LABEL, "ProgramArguments": cmd, "StartInterval": every * 60,
            "WorkingDirectory": str(repo_dir), "RunAtLoad": True,
        }
        path = agent_path()
        return [["launchctl", "load", "-w", str(path)]], {path: plistlib.dumps(plist).decode()}
    unit_dir = unit_directory()
    service = (
        "[Unit]\nDescription=Factory runner, one manager pass\n\n[Service]\nType=oneshot\n"
        f"WorkingDirectory={repo_dir}\nExecStart={shlex.join(cmd)}\n"
    )
    timer = (
        "[Unit]\nDescription=Factory runner timer\n\n[Timer]\nOnBootSec=5min\n"
        f"OnUnitActiveSec={every}min\n\n[Install]\nWantedBy=timers.target\n"
    )
    return (
        [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "--now", f"{UNIT}.timer"],
        ],
        {unit_dir / f"{UNIT}.service": service, unit_dir / f"{UNIT}.timer": timer},
    )


def removal(os_name: str) -> tuple[list[list[str]], list[Path]]:
    if os_name == "windows":
        return [["schtasks", "/Delete", "/TN", TASK, "/F"]], []
    if os_name == "macos":
        return [["launchctl", "unload", str(agent_path())]], [agent_path()]
    d = unit_directory()
    return (
        [["systemctl", "--user", "disable", "--now", f"{UNIT}.timer"]],
        [d / f"{UNIT}.timer", d / f"{UNIT}.service"],
    )


def say_commands(cmds: list[list[str]]) -> None:
    for c in cmds:
        print("# run: " + subprocess.list2cmdline(c))


def install(a: argparse.Namespace) -> int:
    cmds, files = entry(a.os, a.every, Path(a.repo_dir).resolve())
    if a.dry_run:
        say_commands(cmds)
        for path, text in files.items():
            print(f"# file: {path}")
            print(text, end="" if text.endswith("\n") else "\n")
        return 0
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for c in cmds:
        if subprocess.run(c, check=False).returncode != 0:
            print("failed: " + subprocess.list2cmdline(c))
            return 1
    print("installed")
    return 0


def uninstall(a: argparse.Namespace) -> int:
    cmds, files = removal(a.os)
    if a.dry_run:
        say_commands(cmds)
        for path in files:
            print(f"# remove: {path}")
        return 0
    for c in cmds:
        subprocess.run(c, capture_output=True, check=False)
    for path in files:
        path.unlink(missing_ok=True)
    print("removed")
    return 0


def status(a: argparse.Namespace) -> int:
    if a.os == "windows":
        cmd = ["schtasks", "/Query", "/TN", TASK]
        query = subprocess.run(cmd, capture_output=True, check=False)
        found = query.returncode == 0
    elif a.os == "macos":
        found = agent_path().exists()
    else:
        found = (unit_directory() / f"{UNIT}.timer").exists()
    print("installed" if found else "not installed")
    return 0


# --- the command line ---


def _positive_float(text: str) -> float:
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return value


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be an integer of 1 or more")
    return value


def add_commands(groups: Any) -> None:
    grp = groups.add_parser("runner", help="one headless manager pass, and its scheduler entry")
    cmds = grp.add_subparsers(dest="command", required=True)

    o = cmds.add_parser("once", help="run one pass now when there is work")
    o.add_argument("--repo", action="append", help="owner/name; repeatable (default: repos.yaml)")
    o.add_argument("--repo-dir", default=".", help="where the pass runs (default: here)")
    o.add_argument("--max-minutes", type=_positive_float, default=DEFAULT_MAX_MINUTES)
    o.add_argument("--lock", help="lock file (default: the member's state folder)")
    o.set_defaults(func=once)

    for name, fn, text in (
        ("install", install, "add the scheduler entry"),
        ("uninstall", uninstall, "remove the scheduler entry"),
        ("status", status, "is the scheduler entry there"),
    ):
        p = cmds.add_parser(name, help=text)
        p.add_argument("--os", choices=("windows", "macos", "linux"), default=this_os())
        if name != "status":
            p.add_argument("--dry-run", action="store_true", help="print, change nothing")
        if name == "install":
            p.add_argument("--every", type=_positive_int, default=30, help="minutes (default 30)")
            p.add_argument("--repo-dir", default=".", help="where the pass runs (default: here)")
        p.set_defaults(func=fn)
