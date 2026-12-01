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
    assert plist["StandardOutPath"].endswith("runner.log")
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
