"""The portable runner: one headless manager pass when there is work, and the scheduler entries.

`once` is what the OS scheduler runs every few minutes: it takes an OS lock, looks for work,
runs `claude -p` for one pass under a time limit (the whole process tree dies with it, whatever
ends the runner) and turns the result into an exit code and a line in `runner.log`. `install`,
`uninstall` and `status` manage the scheduler entry on Windows (Task Scheduler), macOS (launchd)
and Linux (a systemd user timer; for the OpenCode agent also a cron line when there is no user
systemd, and never as root).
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
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from factory_tools import claims, pick, profile, progress

TASK = "FactoryRunner"
LABEL = "dev.factory.runner"
UNIT = "factory-runner"
DEFAULT_MAX_MINUTES = 110.0
BG_WAIT_MS = "3600000"  # headless claude stops background subagents 10 min after the last turn
TICK_SECONDS = 0.5  # the longest wait of one tick of the pass loop
STANDBY_GAP_MINUTES = 5.0  # a tick that ran this far over on either clock is a standby
LOG_CAP = 1024 * 1024  # runner.log is rotated above this size
LOCK_BYTE = 4096  # Windows locks this byte, so the pid in the first bytes stays readable
AGENTS = ("claude", "opencode")
OPENCODE_SKILLS_SWITCHES = (
    "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS",
    "OPENCODE_DISABLE_EXTERNAL_SKILLS",
)
REVIEW = "status:in-review"
REQUESTS = ("connect-repo", "disconnect-repo")

PROMPT = (
    "You are the manager of this software factory, running one pass. Load the plugin skill "
    "'factory:factory' and follow it from the state file. Decide yourself, commit by explicit "
    "paths, and stop after about {limit} of work, leaving the state file current."
)

OPENCODE_PROMPT = (
    "You are the manager of this software factory, running one pass. Load the skill 'factory' "
    "and follow it from the state file. Decide yourself, commit by explicit paths, and stop "
    "after about {limit} of work, leaving the state file current."
)

#: A pass that is signed out. The early warning "sign-in ends ..." is not a failure.
SIGN_IN = re.compile(
    r"authentication_error|OAuth token has expired|Please run /login|Not logged in"
    r"|Invalid API key|status 401"
)


def signed_out(output: str) -> bool:
    return any("sign-in ends" not in ln and SIGN_IN.search(ln) for ln in output.splitlines())


def human_limit(minutes: float) -> str:
    """The time limit for the prompt: whole minutes, seconds below a minute (never "0 minutes")."""
    if minutes >= 1:
        n = round(minutes)
        return f"{n} minute" + ("" if n == 1 else "s")
    n = max(1, round(minutes * 60))
    return f"{n} second" + ("" if n == 1 else "s")


def stop_after(max_minutes: float) -> float:
    """When the pass is asked to stop: 20 minutes before the kill (half for small limits)."""
    return max(max_minutes - 20, max_minutes / 2)


# --- the lock ---


def _kernel32() -> Any:
    """kernel32 with the OpenProcess prototype set once: a handle is pointer-sized."""
    import ctypes

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    k32.OpenProcess.restype = ctypes.c_void_p
    return k32


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        k32 = _kernel32()
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        k32.CloseHandle(ctypes.c_void_p(handle))
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def pid_started(pid: int) -> float | None:
    """When the process started (epoch seconds), or None when that cannot be read."""
    if sys.platform == "win32":
        import ctypes

        k32 = _kernel32()
        handle = k32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        times = (ctypes.c_ulonglong * 4)()  # creation, exit, kernel, user (FILETIME)
        ok = k32.GetProcessTimes(
            ctypes.c_void_p(handle), *(ctypes.byref(times, 8 * i) for i in range(4))
        )
        k32.CloseHandle(ctypes.c_void_p(handle))
        return (times[0] - 116444736000000000) / 1e7 if ok else None
    try:  # `etime` is [[dd-]hh:]mm:ss on Linux and macOS
        done = subprocess.run(
            ["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True, check=False
        )
        days, _, clock = done.stdout.strip().rpartition("-")
        secs = 0
        for part in clock.split(":"):
            secs = secs * 60 + int(part)
        return time.time() - secs - (int(days) * 86400 if days else 0)
    except (OSError, ValueError):
        return None


def is_holder(pid: int, since: float) -> bool:
    """A live pid holds the lock only when its process started before the file was last written
    (a later start is a reused pid). When the start time is unknown the pid counts."""
    if not pid_alive(pid):
        return False
    started = pid_started(pid)
    return started is None or started <= since + 2  # etime has a resolution of a second


def parse_pid(text: str) -> int | None:
    """The pid on the first line of a lock file, or None when it is unreadable."""
    try:
        return int(text.split()[0])
    except (ValueError, IndexError):
        return None


def lock_holder(path: Path) -> int | None:
    try:
        return parse_pid(path.read_text(encoding="utf-8"))
    except OSError:
        return None


def _os_lock(fd: int) -> bool:
    """Take the OS lock without waiting. It goes when the handle closes or the process dies."""
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, LOCK_BYTE, 0)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        finally:
            os.lseek(fd, 0, 0)
        return True
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def take_lock(path: Path) -> int | None:
    """The open handle that holds the lock, or None when another pass holds it.

    The OS lock is taken first and only then is the file read or written, so two runners can
    never both pass. A live pid in the file also counts as held (written by a holder that
    could not use the OS lock) if its process started before the file's modification time; the
    pid is information, a dead, unreadable or reused one is ignored.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        if not _os_lock(fd):
            os.close(fd)
            return None
        if sys.platform != "win32":  # the previous holder unlinked it before we locked it
            try:
                same = os.fstat(fd).st_ino == os.stat(path).st_ino
            except OSError:
                same = False
            if not same:
                os.close(fd)
                continue
        holder = parse_pid(os.read(fd, 64).decode("utf-8", errors="replace"))
        mtime = os.fstat(fd).st_mtime
        if holder is not None and holder != os.getpid() and is_holder(holder, mtime):
            os.close(fd)
            return None
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, 0)
        os.write(fd, (str(os.getpid()) + "\n").encode())
        return fd
    return None


def release_lock(fd: int, path: Path) -> None:
    """POSIX removes the file while it still holds the lock (a racer then sees a new inode)."""
    try:
        if sys.platform != "win32":
            path.unlink(missing_ok=True)
        os.close(fd)
        if sys.platform == "win32":
            path.unlink(missing_ok=True)
    except OSError:
        pass  # a racer already holds it; theirs now


def state_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "factory-tools"


def default_lock() -> Path:
    return state_dir() / "runner.lock"


def echo(text: str, end: str = "\n") -> None:
    """Print without ever raising on a character the console cannot encode (it becomes `?`).
    Bytes go to the buffer, so there is no newline translation (LF on Windows). With no stdout
    at all (pythonw) nothing is written."""
    out = sys.stdout
    if out is None:
        return
    data = text + end
    try:
        buf = getattr(out, "buffer", None)
        if buf is not None:
            out.flush()
            buf.write(data.encode(getattr(out, "encoding", None) or "utf-8", "replace"))
            buf.flush()
        else:
            out.write(data)
            out.flush()
    except (UnicodeError, LookupError):
        try:
            out.write(data.encode("ascii", "replace").decode("ascii"))
        except (OSError, ValueError, UnicodeError):
            pass
    except (OSError, ValueError):
        pass  # a write or flush error is ignored (Python's shutdown flush may still report it)


def say(log: Path, text: str, stamp: bool = True) -> None:
    """Append a line to the log first (UTF-8; a scheduler discards what is printed), then print
    it. A log above LOG_CAP becomes `<log>.1` (one older generation); a new log is 0600."""
    # Rotation is not under the runner lock (a line is written after the lock is released), so
    # two writers can rotate at once: at worst one line lands in `.1` or one older generation is
    # replaced early. os.replace is atomic, so no line is torn.
    try:
        if log.exists() and log.stat().st_size > LOG_CAP:
            os.replace(log, log.with_name(log.name + ".1"))
    except OSError:
        pass
    try:
        # The state folder may not exist yet (refusals come before take_lock creates it).
        log.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            if sys.platform != "win32":  # an older, wider log becomes private too
                os.fchmod(fd, 0o600)
            f.write((datetime.now().isoformat(timespec="seconds") + "  " if stamp else "") + text)
            f.write("\n")
    except OSError:
        pass
    echo(text)


# --- is there work? ---


def _issues(repo: str, *args: str, fields: str = "number") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(
        claims._run(["issue", "list", "-R", repo, "--limit", "200", *args, "--json", fields])
    )
    return rows


def _has_request(repo: str) -> bool:
    """An open connect or disconnect request: by label, or (members without triage rights lose
    the label from the dashboard's link, D88) by a title that starts with the request prefix."""
    if any(_issues(repo, "--state", "open", "--label", name) for name in REQUESTS):
        return True
    for verb in ("Connect", "Disconnect"):
        search = f"{verb} repository in:title"
        found = _issues(repo, "--state", "open", "--search", search, fields="number,title")
        prefix = verb.lower() + " repository "
        if any(str(r.get("title", "")).lower().startswith(prefix) for r in found):
            return True
    return False


def has_work(repos: list[str], profile_path: Path) -> bool:
    """Ready and unclaimed, in flight (an open `f/` pull request, a claim gone stale, a closed
    issue still in review) or a connect request. RuntimeError when gh fails."""
    failed: list[str] = []
    rows = claims.claimed(repos, failed=failed)  # read once; pick gets them
    lines, failed = pick.pick(repos, pick._label_names(str(profile_path)), claim_rows=rows,
                              failed=failed)
    if failed:
        raise RuntimeError("gh could not read " + ", ".join(failed))
    if lines:
        return True
    stale = claims.DEFAULT_STALE_AFTER.total_seconds() / 60
    if any(r["age"] >= stale and not r["claim"].get("blocked") for r in rows):
        return True
    for repo in repos:
        prs = json.loads(
            claims._run(
                ["pr", "list", "-R", repo, "--state", "open", "--json", "number,headRefName"]
            )
        )
        if any(str(p.get("headRefName", "")).startswith("f/") for p in prs):
            return True
        if _issues(repo, "--state", "closed", "--label", REVIEW):
            return True
        if _has_request(repo):
            return True
    return False


# --- one pass ---


def make_job() -> Any:
    """A Windows job object that kills everything in it when its handle closes (or the runner
    dies). None elsewhere, or when Windows refuses."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = ctypes.create_string_buffer(144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112)
    struct.pack_into("<I", info, 16, 0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, 9, info, len(info)):
        k32.CloseHandle(ctypes.c_void_p(job))
        return None
    return job


def kill_tree(proc: subprocess.Popen[bytes], job: Any) -> None:
    """Kill the pass and everything it started (also what a finished pass left behind)."""
    if sys.platform == "win32":
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        if job:
            k32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            k32.TerminateJobObject(job, 1)
        else:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False,
                creationflags=claims.no_window(),
            )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    if proc.poll() is None:
        proc.kill()


def pass_argv(agent: str, exe: str, minutes: float) -> list[str]:
    stop = stop_after(minutes)
    if agent == "opencode":
        return [exe, "run", "--agent", "manager", OPENCODE_PROMPT.format(limit=human_limit(stop))]
    return [exe, "-p", PROMPT.format(limit=human_limit(stop)), "--permission-mode", "auto"]


class PassInterrupted(SystemExit):
    """The runner was told to stop during a pass; the pass tree is gone. Carries the output."""

    def __init__(self, code: Any, output: str) -> None:
        super().__init__(code)
        self.output = output


def gap_seconds(gap: float) -> float:
    """Seconds a tick ran over its expected length; 0.0 below the standby threshold."""
    over = gap - TICK_SECONDS
    return over if over >= STANDBY_GAP_MINUTES * 60 else 0.0


def record(event: dict[str, Any]) -> None:
    """Append a progress event; the log is information, so a failure never stops a pass."""
    try:
        progress.append(event)
    except Exception:  # noqa: BLE001
        pass


def run_pass(
    repo_dir: Path, minutes: float, agent: str = "claude", stats: dict[str, float] | None = None
) -> tuple[int, str, bool]:
    """(exit code, output, timed out). Everything the pass started is gone on return, also when
    the runner is interrupted or told to stop. `stats` gets wall_minutes and awake_minutes (the
    standby gaps left out) once the pass ran."""
    exe = shutil.which(agent)
    if not exe:
        return 127, f"{agent} is not on PATH", False
    env = dict(os.environ)
    if agent == "claude":
        env["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] = BG_WAIT_MS
    if agent == "opencode":
        # The method comes from the export; personal and external skill folders are noise.
        for switch in OPENCODE_SKILLS_SWITCHES:
            env[switch] = "1"
    try:
        proc = subprocess.Popen(
            pass_argv(agent, exe, minutes),
            cwd=repo_dir, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            start_new_session=sys.platform != "win32",
            # Windows: start suspended, join the job, then resume, so no child escapes the job.
            # CREATE_SUSPENDED, and no console window of its own when the runner has none.
            creationflags=(0x4 | claims.no_window()) if sys.platform == "win32" else 0,
        )
    except OSError as e:
        return 127, f"{agent} could not start: {e}", False
    job = make_job()
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.c_void_p(int(proc._handle))  # type: ignore[attr-defined]
        if job:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
            k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            if not k32.AssignProcessToJobObject(job, handle):
                k32.CloseHandle(ctypes.c_void_p(job))
                job = None  # kill_tree then falls back to taskkill /T
    chunks: list[bytes] = []
    stream = proc.stdout
    assert stream is not None

    def read() -> None:
        for line in iter(stream.readline, b""):
            chunks.append(line)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    stopping = False

    def stop(signum: int, _frame: Any) -> None:
        nonlocal stopping
        kill_tree(proc, job)
        if stopping:  # a later signal: the cleanup is under way, only the tree is killed
            return
        stopping = True
        raise SystemExit(128 + signum)

    previous: dict[int, Any] = {}
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                previous[sig] = signal.signal(sig, stop)
            except ValueError:  # not the main thread
                pass
    timed_out = False
    record({"kind": "pass-start", "at": progress.now()})
    start_wall, start_mono = time.time(), time.monotonic()
    deadline = start_mono + minutes * 60
    last_wall, last_mono = start_wall, start_mono
    slept_mono = 0.0  # standby seconds the monotonic clock counted (Windows): not awake time

    def tick() -> None:
        nonlocal last_wall, last_mono, deadline, slept_mono
        wall, mono = time.time(), time.monotonic()
        wall_gap, mono_gap = gap_seconds(wall - last_wall), gap_seconds(mono - last_mono)
        last_wall, last_mono = wall, mono
        if mono_gap:
            deadline += mono_gap
            slept_mono += mono_gap
        if wall_gap or mono_gap:
            record({"kind": "standby", "at": progress.now(),
                    "asleep_minutes": round(max(wall_gap, mono_gap) / 60, 2)})

    interrupted: SystemExit | None = None
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.ntdll.NtResumeProcess(  # type: ignore[attr-defined,unused-ignore]
                ctypes.c_void_p(int(proc._handle))  # type: ignore[attr-defined]
            )
        while True:  # short waits: a wait with one long timeout is not interrupted on Windows
            try:
                proc.wait(timeout=max(0.0, min(0.5, deadline - time.monotonic())))
                tick()
                break
            except subprocess.TimeoutExpired:
                tick()
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
    except SystemExit as e:  # a signal: the output so far is not dropped
        interrupted = e
    finally:
        for sig in previous:  # first: a second signal must not cut the cleanup short
            signal.signal(sig, signal.SIG_IGN)
        try:
            kill_tree(proc, job)
            proc.wait()
            reader.join(10)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
            if job and sys.platform == "win32":
                import ctypes

                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(job))  # type: ignore[attr-defined,unused-ignore]
    output = b"".join(chunks).decode("utf-8", errors="replace")
    if stats is not None:
        stats["wall_minutes"] = round((time.time() - start_wall) / 60, 3)
        stats["awake_minutes"] = round((time.monotonic() - start_mono - slept_mono) / 60, 3)
    if interrupted is not None:
        raise PassInterrupted(interrupted.code, output)
    return proc.returncode, output, timed_out


def once(a: argparse.Namespace) -> int:
    agent = getattr(a, "agent", "claude")
    repo_dir = Path(a.repo_dir).resolve()
    lock = Path(a.lock) if a.lock else default_lock()
    log = lock.parent / "runner.log"
    if not repo_dir.is_dir():
        # A scheduler discards what is printed: the refusal must reach runner.log.
        say(log, f"repository folder not found: {repo_dir}")
        return 1
    repos = a.repo or claims.read_repos(repo_dir / claims.REPOS_FILE, "")[0]
    if not repos:
        say(log, "no repository: pass --repo owner/name")
        return 1
    fd = take_lock(lock)
    if fd is None:
        say(log, "another pass is running; nothing started")
        return 0
    try:
        try:
            work = has_work(repos, repo_dir / profile.DEFAULT_PATH)
        except (RuntimeError, ValueError, OSError) as e:
            say(log, f"skipped: gh failed ({e}); the next tick tries again")
            return 0
        if not work:
            say(log, "no work: nothing ready, in flight or requested")
            return 0
        stats: dict[str, float] = {}
        code, output, timed_out = run_pass(repo_dir, a.max_minutes, agent, stats)
        if code != 127:  # 127: the agent never started, so there was no pass
            record({"kind": "pass-end", "at": progress.now(),
                    "result": "timeout" if timed_out else "done" if code == 0 else "failed",
                    **stats})
    except PassInterrupted as e:
        release_lock(fd, lock)
        fd = -1
        if e.output.strip():
            say(log, e.output.rstrip(), stamp=False)
        say(log, "interrupted: the pass was stopped")
        raise
    finally:
        if fd >= 0:
            release_lock(fd, lock)
    if output.strip():
        say(log, output.rstrip(), stamp=False)
    if timed_out:
        say(log, f"time limit of {a.max_minutes:g} minutes exceeded: the pass was stopped")
        return 124
    if agent == "claude" and code != 0 and signed_out(output):
        say(log, "sign in again: Claude Code is signed out (run: claude auth login)")
        return 3
    if code != 0:
        say(log, f"pass failed with exit code {code}")
        return 1
    if not output.strip():
        who = "Claude Code" if agent == "claude" else "OpenCode"
        say(log, f"warning: the pass produced no output; is {who} signed in?")
    else:
        say(log, "pass done")
    return 0


# --- the scheduler entries ---


def this_os() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def command(repo_dir: Path, agent: str = "claude", max_minutes: float | None = None) -> list[str]:
    cmd = [sys.executable, "-m", "factory_tools", "runner", "once"]
    if agent != "claude":
        cmd += ["--agent", agent]
    cmd += ["--repo-dir", str(repo_dir)]
    if max_minutes is not None:
        cmd += ["--max-minutes", f"{max_minutes:g}"]
    elif agent != "claude":
        cmd += ["--max-minutes", f"{DEFAULT_MAX_MINUTES:g}"]
    return cmd


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def unit_directory() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "systemd" / "user"


def unit_quote(text: str) -> str:
    """systemd expands `%` specifiers and `$` variables in a command line."""
    return text.replace("%", "%%").replace("$", "$$")


def unit_env_quote(text: str) -> str:
    """The inside of a quoted `Environment=` value: `\\` and `"` escaped, `%` doubled."""
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def line_break_in(cmd: list[str]) -> str | None:
    """A message when an argument holds a line break (it would end a cron or unit line)."""
    if any("\n" in c or "\r" in c for c in cmd):
        return "refusing: a path or argument contains a line break"
    return None


def entry(
    os_name: str, every: int, repo_dir: Path, agent: str = "claude",
    max_minutes: float | None = None,
) -> tuple[list[list[str]], dict[Path, str]]:
    """(commands to run after writing the files, files by path). The task of Windows inherits
    the user's environment; launchd and systemd get the installer's PATH (`claude`, `gh`)."""
    cmd = command(repo_dir, agent, max_minutes)
    bad = line_break_in(cmd)
    if bad:
        raise ValueError(bad)
    path_env = os.environ.get("PATH", "")
    state_base = str(state_dir().parent)  # the installer's state base, kept by the entry
    if os_name == "windows":
        # pythonw.exe has no console, so no window opens every tick (python.exe if it is absent).
        exe = Path(cmd[0])
        gui = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
        if gui.exists():
            exe = gui
        tr = f'"{exe}" ' + subprocess.list2cmdline(cmd[1:])
        create = [
            "schtasks", "/Create", "/TN", TASK, "/SC", "MINUTE", "/MO", str(every), "/F",
            "/TR", tr,
        ]
        return [create], {}
    if os_name == "macos":
        log = str(state_dir() / "launchd.log")  # not runner.log: the runner writes that itself
        plist = {
            "Label": LABEL, "ProgramArguments": cmd, "StartInterval": every * 60,
            "WorkingDirectory": str(repo_dir), "RunAtLoad": True,
            "EnvironmentVariables": {"PATH": path_env, "XDG_STATE_HOME": state_base},
            "StandardOutPath": "/dev/null",  # the runner writes runner.log itself
            "StandardErrorPath": log,  # stderr only (tracebacks); install creates it 0600
        }
        path = agent_path()
        uid = getattr(os, "getuid", lambda: 501)()
        loading = [
            ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],  # a re-install: unload it first
            ["launchctl", "load", "-w", str(path)],
        ]
        return loading, {path: plistlib.dumps(plist).decode()}
    unit_dir = unit_directory()
    service = (
        "[Unit]\nDescription=Factory runner, one manager pass\n\n[Service]\nType=oneshot\n"
        f"WorkingDirectory={str(repo_dir).replace('%', '%%')}\n"
        f'Environment="PATH={unit_env_quote(path_env)}"\n'
        f'Environment="XDG_STATE_HOME={unit_env_quote(state_base)}"\n'
        f"ExecStart={unit_quote(shlex.join(cmd))}\n"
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
        echo("# run: " + subprocess.list2cmdline(c))


def is_root() -> bool:
    geteuid = getattr(os, "geteuid", None)  # not there on Windows
    return geteuid is not None and geteuid() == 0


def systemd_user_works() -> bool:
    if not shutil.which("systemctl"):
        return False
    try:
        done = subprocess.run(
            ["systemctl", "--user", "show-environment"], capture_output=True, check=False
        )
    except OSError:
        return False
    return done.returncode == 0


def cron_line(every: int, cmd: list[str]) -> str:
    """crontab(5) turns an unescaped `%` into a newline, so it is written as `\\%`."""
    return f"*/{every} * * * * " + shlex.join(cmd).replace("%", "\\%")


def merge_crontab(current: str, line: str) -> str:
    """The crontab with every factory runner line replaced by `line` (appended once)."""
    kept = [ln for ln in current.splitlines() if "factory_tools runner once" not in ln]
    return "\n".join([*kept, line]) + "\n"


def install_cron(a: argparse.Namespace, max_minutes: float | None) -> int:
    if a.every >= 60:
        echo("refusing: cron can run every 1 to 59 minutes only (use systemd for longer)")
        return 1
    cmd = command(Path(a.repo_dir).resolve(), "opencode", max_minutes)
    bad = line_break_in(cmd)
    if bad:
        echo(bad)
        return 1
    line = cron_line(a.every, cmd)
    if a.dry_run:
        echo("# cron line (crontab)")
        echo(line)
        return 0
    try:
        listed = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
        current = listed.stdout
        if listed.returncode != 0:
            if "no crontab" not in (listed.stderr or "").lower():
                echo("failed: crontab -l (the crontab was not changed)")
                return 1
            current = ""  # no crontab yet is fine
        written = subprocess.run(
            ["crontab", "-"], input=merge_crontab(current, line), text=True, check=False
        )
    except OSError:
        echo("failed: cron is not available (no crontab command)")
        return 1
    if written.returncode != 0:
        echo("failed: crontab -")
        return 1
    echo("installed")
    return 0


def linger_note() -> None:
    """Say so when the user timer stops at logout; never fails the install."""
    try:
        who = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        if not who or not shutil.which("loginctl"):
            return
        done = subprocess.run(
            ["loginctl", "show-user", who, "--property=Linger"],
            capture_output=True, text=True, check=False,
        )
        if done.returncode == 0 and "Linger=no" in done.stdout:
            echo(
                "note: the timer only runs while you are logged in; "
                f"run `loginctl enable-linger {who}` to keep it running"
            )
    except OSError:
        return


def private_log(path: Path) -> None:
    """Create `path` (or keep its content) with mode 0600: launchd appends to an existing file
    without changing its mode."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if sys.platform != "win32":
            os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def install(a: argparse.Namespace) -> int:
    agent = getattr(a, "agent", "claude")
    repo_dir = Path(a.repo_dir).resolve()
    if not repo_dir.is_dir():
        echo(f"repository folder not found: {repo_dir}")
        return 1
    max_minutes = getattr(a, "max_minutes", None)
    if agent == "opencode":
        if a.os != "linux":
            echo("the OpenCode runner is installed on linux only (use --os linux)")
            return 1
        if is_root():
            echo("refusing to install as root: run this as a normal user")
            return 1
        if not systemd_user_works():
            return install_cron(a, max_minutes)
    try:
        cmds, files = entry(a.os, a.every, Path(a.repo_dir).resolve(), agent, max_minutes)
    except ValueError as err:
        echo(str(err))
        return 1
    if a.dry_run:
        say_commands(cmds)
        for path, text in files.items():
            echo(f"# file: {path}")
            echo(text, end="" if text.endswith("\n") else "\n")
        return 0
    # launchd neither creates the folder of StandardOutPath nor starts a job without it.
    state_dir().mkdir(parents=True, exist_ok=True)
    if a.os == "macos":
        private_log(state_dir() / "launchd.log")  # before the job is loaded
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for c in cmds:
        unload = c[1:2] == ["bootout"]  # fails when it is not loaded: quiet, and no error
        if subprocess.run(c, check=False, capture_output=unload).returncode != 0 and not unload:
            echo("failed: " + subprocess.list2cmdline(c))
            return 1
    echo("installed")
    if agent == "opencode":
        linger_note()
    return 0


def uninstall(a: argparse.Namespace) -> int:
    cmds, files = removal(a.os)
    after = [["systemctl", "--user", "daemon-reload"]] if a.os == "linux" else []
    if a.dry_run:
        say_commands(cmds)
        for path in files:
            echo(f"# remove: {path}")
        say_commands(after)
        return 0
    for c in cmds:
        subprocess.run(c, capture_output=True, check=False)
    for path in files:
        path.unlink(missing_ok=True)
    for c in after:
        subprocess.run(c, capture_output=True, check=False)
    echo("removed")
    return 0


def status(a: argparse.Namespace) -> int:
    if a.os == "windows":
        cmd = ["schtasks", "/Query", "/TN", TASK]
        found = subprocess.run(cmd, capture_output=True, check=False).returncode == 0
    elif a.os == "macos":
        found = agent_path().exists()
    else:
        found = (unit_directory() / f"{UNIT}.timer").exists()
    echo("installed" if found else "not installed")
    holder = lock_holder(default_lock())
    if holder is not None and pid_alive(holder):
        echo(f"pass running (pid {holder})")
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
    o.add_argument("--agent", choices=AGENTS, default="claude", help="which agent runs the pass")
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
            p.add_argument("--agent", choices=AGENTS, default="claude", help="the agent to run")
            p.add_argument("--max-minutes", type=_positive_float, help="time limit of one pass")
            p.add_argument("--every", type=_positive_int, default=30, help="minutes (default 30)")
            p.add_argument("--repo-dir", default=".", help="where the pass runs (default: here)")
        p.set_defaults(func=fn)
