import argparse
import os
import plistlib
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from factory_tools import runner


def test_sign_in_pattern_ignores_the_early_warning() -> None:
    assert runner.signed_out("API Error: 401 OAuth token has expired - Please run /login")
    assert runner.signed_out("fine\nNot logged in")
    assert not runner.signed_out("Your sign-in ends between 02:00 and 04:00 (status 401 soon)")
    assert not runner.signed_out("all good")


def test_stop_time_is_before_the_kill() -> None:
    assert runner.stop_after(110) == 90
    assert runner.stop_after(10) == 5


def test_lock_holder_parsing(tmp_path: Path) -> None:
    f = tmp_path / "l"
    assert runner.lock_holder(f) is None
    f.write_text("123\nextra\n", encoding="utf-8")
    assert runner.lock_holder(f) == 123
    f.write_text("not a pid", encoding="utf-8")
    assert runner.lock_holder(f) is None
    f.write_text("", encoding="utf-8")
    assert runner.lock_holder(f) is None


def test_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    f = tmp_path / "sub" / "l"
    fd = runner.take_lock(f)
    assert fd is not None
    assert runner.lock_holder(f) == os.getpid()
    assert runner.take_lock(f) is None  # the OS lock is held on an open handle
    runner.release_lock(fd, f)
    assert not f.exists()
    again = runner.take_lock(f)
    assert again is not None
    runner.release_lock(again, f)


def test_a_dead_pid_in_the_file_is_stale(tmp_path: Path) -> None:
    f = tmp_path / "l"
    f.write_text("0\n", encoding="utf-8")  # never a live pid
    fd = runner.take_lock(f)
    assert fd is not None
    runner.release_lock(fd, f)


def test_entries_name_the_repo_dir_interval_and_path(tmp_path: Path) -> None:
    cmds, files = runner.entry("windows", 45, tmp_path)
    assert files == {} and cmds[0][:3] == ["schtasks", "/Create", "/TN"]
    assert "45" in cmds[0] and str(tmp_path) in cmds[0][-1]
    _, files = runner.entry("macos", 2, tmp_path)
    plist = plistlib.loads(next(iter(files.values())).encode())
    assert plist["StartInterval"] == 120
    assert plist["ProgramArguments"][-4:-2] == ["runner", "once"]
    assert plist["EnvironmentVariables"]["PATH"] == os.environ.get("PATH", "")
    assert plist["StandardOutPath"] == "/dev/null"
    assert plist["StandardErrorPath"].endswith("launchd.log")
    assert "Umask" not in plist
    _, files = runner.entry("linux", 10, tmp_path)
    timer = next(t for p, t in files.items() if p.name.endswith(".timer"))
    assert "OnUnitActiveSec=10min" in timer
    service = next(t for p, t in files.items() if p.name.endswith(".service"))
    assert "Environment=\"PATH=" in service


def test_systemd_escapes_specifiers_and_variables() -> None:
    assert runner.unit_quote("a%b$c") == "a%%b$$c"


def test_removal_names_the_entry() -> None:
    assert runner.removal("windows")[0][0][:2] == ["schtasks", "/Delete"]
    assert [p.name for p in runner.removal("linux")[1]] == [
        "factory-runner.timer", "factory-runner.service",
    ]


# --- the pass tree ---

_real_popen = subprocess.Popen


def fake_claude(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str) -> Path:
    """Make `claude` a python script running `body`; its pid files go to tmp_path."""
    script = tmp_path / "fake_claude.py"
    script.write_text(body, encoding="utf-8")
    monkeypatch.setattr(runner.shutil, "which", lambda _name: "claude-fake")

    def popen(args: Any, *a: Any, **k: Any) -> Any:
        if isinstance(args, list) and args and args[0] == "claude-fake":
            args = [sys.executable, str(script), str(tmp_path)]
        return _real_popen(args, *a, **k)

    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    return script


def gone(pid: int) -> bool:
    deadline = time.time() + 10
    while runner.pid_alive(pid) and time.time() < deadline:
        time.sleep(0.2)
    return not runner.pid_alive(pid)


LEAVES_A_CHILD = """\
import subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
open(sys.argv[1] + "/child.pid", "w").write(str(child.pid))
print("parent done", flush=True)
"""


def test_a_child_left_by_a_finished_pass_is_gone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_claude(monkeypatch, tmp_path, LEAVES_A_CHILD)
    code, output, timed_out = runner.run_pass(tmp_path, 5)
    pid = int((tmp_path / "child.pid").read_text(encoding="utf-8"))
    try:
        assert code == 0 and not timed_out and "parent done" in output
        assert gone(pid), "the child outlived the pass"
    finally:
        if runner.pid_alive(pid):
            os.kill(pid, signal.SIGTERM)


HANGS = """\
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
open(sys.argv[1] + "/child.pid", "w").write(str(child.pid))
print("working", flush=True)
time.sleep(600)
"""


def test_an_interrupted_runner_kills_the_pass_tree(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_claude(monkeypatch, tmp_path, HANGS)
    timer = threading.Timer(3, lambda: signal.raise_signal(signal.SIGINT))
    timer.start()
    pid = 0
    try:
        with pytest.raises(SystemExit):
            runner.run_pass(tmp_path, 5)
        pid = int((tmp_path / "child.pid").read_text(encoding="utf-8"))
        assert gone(pid), "the child outlived the interrupted runner"
    finally:
        timer.cancel()
        if pid and runner.pid_alive(pid):
            os.kill(pid, signal.SIGTERM)


def test_partial_output_is_kept_when_the_pass_is_killed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_claude(monkeypatch, tmp_path, HANGS)
    code, output, timed_out = runner.run_pass(tmp_path, 0.05)
    pid = int((tmp_path / "child.pid").read_text(encoding="utf-8"))
    try:
        assert timed_out and "working" in output
    finally:
        if runner.pid_alive(pid):
            os.kill(pid, signal.SIGTERM)


def test_install_creates_the_state_folder_before_the_entry(tmp_path, monkeypatch):
    import argparse

    from factory_tools import runner

    state = tmp_path / "state" / "factory-tools"
    monkeypatch.setattr(runner, "state_dir", lambda: state)
    monkeypatch.setattr(runner, "entry", lambda *a: ([], {tmp_path / "e" / "x.plist": "x"}))
    args = argparse.Namespace(os="macos", every=30, repo_dir=str(tmp_path), dry_run=False)
    assert runner.install(args) == 0
    assert state.is_dir()


# --- the OpenCode runner (#140) ---


def test_opencode_command_always_carries_agent_and_time_limit(tmp_path: Path) -> None:
    cmd = runner.command(tmp_path, "opencode")
    assert cmd[cmd.index("--agent") + 1] == "opencode"
    assert float(cmd[cmd.index("--max-minutes") + 1]) == runner.DEFAULT_MAX_MINUTES
    assert runner.command(tmp_path, "opencode", 45.0)[-1] == "45"
    assert "--agent" not in runner.command(tmp_path)
    assert "--max-minutes" not in runner.command(tmp_path)


def test_opencode_pass_is_run_agent_manager_with_one_prompt() -> None:
    argv = runner.pass_argv("opencode", "oc", 60)
    assert argv[:4] == ["oc", "run", "--agent", "manager"] and len(argv) == 5
    assert "factory" in argv[4]
    assert runner.pass_argv("claude", "c", 60)[1] == "-p"


def test_merge_crontab_keeps_other_lines_and_leaves_one_runner_line() -> None:
    line = runner.cron_line(10, ["py", "-m", "factory_tools", "runner", "once", "--agent", "x"])
    assert line.startswith("*/10 * * * * py -m factory_tools runner once")
    once = runner.merge_crontab("# mine\n0 3 * * * backup\n", line)
    assert once == "# mine\n0 3 * * * backup\n" + line + "\n"
    newer = runner.cron_line(5, ["py", "-m", "factory_tools", "runner", "once"])
    twice = runner.merge_crontab(once, newer)
    assert twice.count("factory_tools runner once") == 1 and "0 3 * * * backup" in twice
    assert runner.merge_crontab("", line) == line + "\n"


def test_root_is_the_effective_uid_and_absent_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    assert runner.is_root()
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    assert not runner.is_root()
    monkeypatch.delattr(os, "geteuid", raising=False)
    assert not runner.is_root()


def _opencode_args(tmp_path: Path, **kw: Any) -> argparse.Namespace:
    base: dict[str, Any] = dict(
        os="linux", every=15, repo_dir=str(tmp_path), dry_run=True, agent="opencode",
        max_minutes=None,
    )
    return argparse.Namespace(**{**base, **kw})


def test_opencode_install_chooses_cron_without_user_systemd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "is_root", lambda: False)
    monkeypatch.setattr(runner, "systemd_user_works", lambda: False)
    assert runner.install(_opencode_args(tmp_path)) == 0
    assert "*/15 * * * * " in capsys.readouterr().out
    monkeypatch.setattr(runner, "systemd_user_works", lambda: True)
    assert runner.install(_opencode_args(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "factory-runner.timer" in out and "*/15 * * * *" not in out


def test_opencode_install_refuses_root_and_other_systems(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "is_root", lambda: True)
    assert runner.install(_opencode_args(tmp_path)) == 1
    assert "root" in capsys.readouterr().out
    monkeypatch.setattr(runner, "is_root", lambda: False)
    assert runner.install(_opencode_args(tmp_path, os="macos")) == 1
    assert "linux" in capsys.readouterr().out


def test_cron_line_escapes_percent() -> None:
    line = runner.cron_line(5, ["py", "--repo-dir", "/home/f/work%2Frepo"])
    assert "work\\%2Frepo" in line and "work%2Frepo" not in line


@pytest.mark.parametrize("bad", ["a\nb", "a\rb"])
def test_a_line_break_in_an_argument_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], bad: str
) -> None:
    monkeypatch.setattr(runner, "is_root", lambda: False)
    monkeypatch.setattr(runner, "systemd_user_works", lambda: False)
    monkeypatch.setattr(Path, "is_dir", lambda self: True)  # the folder name has a line break
    assert runner.install(_opencode_args(tmp_path, repo_dir=str(tmp_path / bad))) == 1
    assert "line break" in capsys.readouterr().out
    for os_name in ("windows", "macos", "linux"):
        with pytest.raises(ValueError):
            runner.entry(os_name, 5, tmp_path / bad)


def test_cron_refuses_sixty_minutes_or_more(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert runner.install_cron(_opencode_args(tmp_path, every=90), None) == 1
    assert "59" in capsys.readouterr().out


def _cron_run(monkeypatch: pytest.MonkeyPatch, listing: Any) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake(argv: list[str], **kw: Any) -> Any:
        calls.append(argv)
        if argv == ["crontab", "-l"]:
            if isinstance(listing, Exception):
                raise listing
            return listing
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    return calls


def test_missing_crontab_binary_exits_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _cron_run(monkeypatch, FileNotFoundError("crontab"))
    assert runner.install_cron(_opencode_args(tmp_path, dry_run=False), None) == 1
    assert "cron" in capsys.readouterr().out


def test_failing_crontab_list_is_not_an_empty_crontab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = subprocess.CompletedProcess(["crontab", "-l"], 1, "", "permission denied")
    calls = _cron_run(monkeypatch, broken)
    assert runner.install_cron(_opencode_args(tmp_path, dry_run=False), None) == 1
    assert ["crontab", "-"] not in calls
    empty = subprocess.CompletedProcess(["crontab", "-l"], 1, "", "no crontab for me")
    calls = _cron_run(monkeypatch, empty)
    assert runner.install_cron(_opencode_args(tmp_path, dry_run=False), None) == 0
    assert ["crontab", "-"] in calls


def test_linger_note_only_when_linger_is_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("USER", "tester")
    monkeypatch.setattr(runner.shutil, "which", lambda n: "/bin/loginctl")
    for out, rc, shown in (("Linger=no\n", 0, True), ("Linger=yes\n", 0, False), ("", 1, False)):
        done = subprocess.CompletedProcess([], rc, out, "")
        monkeypatch.setattr(subprocess, "run", lambda argv, _d=done, **kw: _d)
        runner.linger_note()
        assert ("enable-linger tester" in capsys.readouterr().out) is shown


# --- runner follow-ups (#160) ---


def test_a_live_pid_started_after_the_lock_file_is_not_a_holder(monkeypatch) -> None:
    monkeypatch.setattr(runner, "pid_alive", lambda pid: True)
    monkeypatch.setattr(runner, "pid_started", lambda pid: 1000.0)
    assert runner.is_holder(7, since=2000.0)  # started before the file was written
    assert not runner.is_holder(7, since=100.0)  # reused pid
    monkeypatch.setattr(runner, "pid_started", lambda pid: None)
    assert runner.is_holder(7, since=100.0)  # unknown start: counts
    monkeypatch.setattr(runner, "pid_alive", lambda pid: False)
    assert not runner.is_holder(7, since=100.0)


def test_this_process_has_a_start_time_in_the_past() -> None:
    started = runner.pid_started(os.getpid())
    assert started is not None and started <= time.time() + 2


def test_a_refused_job_assignment_falls_back_to_taskkill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if sys.platform != "win32":
        return
    import ctypes

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    monkeypatch.setattr(k32, "AssignProcessToJobObject", lambda *a: 0, raising=False)
    fake_claude(monkeypatch, tmp_path, HANGS)
    code, output, timed_out = runner.run_pass(tmp_path, 0.05)
    pid = int((tmp_path / "child.pid").read_text(encoding="utf-8"))
    try:
        assert timed_out and "working" in output
        assert gone(pid)
    finally:
        if runner.pid_alive(pid):
            os.kill(pid, signal.SIGTERM)


def test_interrupted_run_pass_raises_with_the_partial_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_claude(monkeypatch, tmp_path, HANGS)
    timer = threading.Timer(3, lambda: signal.raise_signal(signal.SIGINT))
    timer.start()
    try:
        with pytest.raises(runner.PassInterrupted) as caught:
            runner.run_pass(tmp_path, 5)
    finally:
        timer.cancel()
    assert "working" in caught.value.output


def test_the_log_is_rotated_above_the_cap_and_kept_private(tmp_path: Path) -> None:
    log = tmp_path / "runner.log"
    log.write_text("x" * (runner.LOG_CAP + 1), encoding="utf-8")
    runner.say(log, "fresh")
    assert (tmp_path / "runner.log.1").stat().st_size == runner.LOG_CAP + 1
    assert "fresh" in log.read_text(encoding="utf-8") and log.stat().st_size < 100
    if sys.platform != "win32":
        assert log.stat().st_mode & 0o777 == 0o600


def test_an_older_wide_log_becomes_private(tmp_path: Path) -> None:
    if sys.platform == "win32":
        return
    log = tmp_path / "runner.log"
    log.write_text("old", encoding="utf-8")
    log.chmod(0o644)
    runner.say(log, "next")
    assert log.stat().st_mode & 0o777 == 0o600


def test_systemd_escapes_percent_quote_and_backslash(monkeypatch, tmp_path: Path) -> None:
    bs = chr(92)
    assert runner.unit_env_quote('a"b' + bs + 'c%d') == "a" + bs + '"b' + bs * 2 + "c%%d"
    monkeypatch.setenv("PATH", '/o"d')
    repo = tmp_path / "5%"
    _, files = runner.entry("linux", 10, repo)
    service = next(t for p, t in files.items() if p.name.endswith(".service"))
    assert "5%%" in service and 'PATH=/o\\"d"' in service


def test_claims_are_read_once_and_a_failed_read_is_gh_failed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    reads: list[list[str]] = []

    def claimed(repos: list[str], run: Any = None, failed: list[str] | None = None) -> list[Any]:
        reads.append(repos)
        return []

    monkeypatch.setattr(runner.claims, "claimed", claimed)
    monkeypatch.setattr(runner.claims, "_run", lambda args: "[]")
    monkeypatch.setattr(
        runner.pick, "pick",
        lambda repos, names, run=None, claim_rows=None, failed=None: ([], failed or []),
    )
    assert runner.has_work(["o/r"], tmp_path / "p.yaml") is False
    assert len(reads) == 1

    def failing(repos: list[str], run: Any = None, failed: list[str] | None = None) -> list[Any]:
        assert failed is not None
        failed.append(repos[0])
        return []

    monkeypatch.setattr(runner.claims, "claimed", failing)
    with pytest.raises(RuntimeError):
        runner.has_work(["o/r"], tmp_path / "p.yaml")


def test_the_prompt_never_says_zero_minutes() -> None:
    assert runner.human_limit(0.25) == "15 seconds"
    assert runner.human_limit(1) == "1 minute"
    assert runner.human_limit(88.0) == "88 minutes"
    assert "0 minutes" not in runner.pass_argv("claude", "c", 0.5)[2]


def test_macos_entry_boots_the_job_out_first() -> None:
    cmds, _ = runner.entry("macos", 5, Path("."))
    assert cmds[0][1] == "bootout" and cmds[1][1] == "load"


# --- follow-ups 2 (#235) ---


def test_no_window_flag_only_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from factory_tools import claims

    monkeypatch.setattr(sys, "platform", "linux")
    assert claims.no_window() == 0
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    assert claims.no_window() == 0x08000000


def test_gh_children_start_without_a_console_window(monkeypatch: pytest.MonkeyPatch) -> None:
    from factory_tools import claims

    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen.update(kw)
        return subprocess.CompletedProcess(argv, 0, "[]", "")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(subprocess, "run", fake_run)
    claims._run(["issue", "list"])
    assert seen["creationflags"] == 0x08000000


def test_echo_and_say_survive_no_stdout_and_no_stderr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    runner.say(tmp_path / "runner.log", "hello")
    assert "hello" in (tmp_path / "runner.log").read_text(encoding="utf-8")


def test_windows_task_runs_a_quoted_pythonw_beside_the_interpreter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "python.exe").write_bytes(b"")
    (tmp_path / "pythonw.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    cmds, _ = runner.entry("windows", 30, tmp_path)
    assert cmds[0][-1].startswith(f'"{tmp_path / "pythonw.exe"}" -m factory_tools runner once')


def test_private_log_is_created_and_keeps_content(tmp_path: Path) -> None:
    log = tmp_path / "launchd.log"
    log.write_text("old\n", encoding="utf-8")
    runner.private_log(log)
    assert log.read_text(encoding="utf-8") == "old\n"
    if sys.platform != "win32":
        assert log.stat().st_mode & 0o777 == 0o600


def test_once_and_install_refuse_a_missing_folder(tmp_path: Path) -> None:
    missing = str(tmp_path / "nope")
    # No state folder yet: the refusal comes before take_lock would create it.
    lock = tmp_path / "state" / "runner.lock"
    once = argparse.Namespace(repo_dir=missing, repo=["o/r"], lock=str(lock), max_minutes=1)
    assert runner.once(once) == 1
    # A scheduler discards stdout (pythonw, launchd): the refusal must be in runner.log.
    log = (lock.parent / "runner.log").read_text(encoding="utf-8")
    assert "repository folder not found: " in log and "nope" in log
    assert not lock.exists()
    inst = argparse.Namespace(os="linux", every=30, repo_dir=missing, dry_run=True)
    assert runner.install(inst) == 1


def test_once_without_a_repository_logs_before_the_state_folder_exists(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    lock = tmp_path / "state2" / "runner.lock"
    once = argparse.Namespace(repo_dir=str(repo_dir), repo=[], lock=str(lock), max_minutes=1)
    assert runner.once(once) == 1
    log = (lock.parent / "runner.log").read_text(encoding="utf-8")
    assert "no repository: pass --repo owner/name" in log
    assert not lock.exists()


def test_a_request_is_found_by_label_or_by_the_title_prefix(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from factory_tools import runner

    titles: list[str] = []

    def issues(repo: str, *args: str, fields: str = "number") -> list[dict[str, object]]:
        if "--label" in args:
            return []
        assert "title" in fields.split(",")
        return [{"number": 1, "title": t} for t in titles]

    monkeypatch.setattr(runner, "_issues", issues)
    for t, want in (("Connect repository a/b", True), ("DISCONNECT REPOSITORY a/b", True),
                    ("Connect repository", False), ("Please connect repository a/b", False)):
        titles[:] = [t]
        assert runner._has_request("o/f") is want, t

