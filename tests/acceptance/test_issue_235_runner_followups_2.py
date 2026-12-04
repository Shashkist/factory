"""Issue #235: runner follow-ups 2 (D87 amended by the manager's D115).

The issue leaves some choices open; the manager decided them and the exam pins them:
  1. macOS: the plist has no `Umask` key (it applied to the whole job, so git, npm and docker
     builds ran with umask 077). `runner install` (not `--dry-run`) creates `launchd.log` in the
     state folder with mode 0600 BEFORE it loads the job (creates it when missing, tightens an
     existing file to 0600, keeps its content). `--dry-run` creates nothing.
  2. The signal handler acts fully on its first call only; a later call (same or other signal)
     only kills the process tree and returns, so it never raises again and the "interrupted"
     line is written exactly once. The exam fires a first signal in the pass loop and two late
     ones in the window before the signals are ignored (in a child that wraps `signal.signal`).
  3. Docs: `docs/tools.md` says only launchd's stderr goes to `launchd.log`.
  4. Windows: `install --os windows` prints `# file: <path>` and a Task Scheduler XML, and the
     command is `schtasks /Create /XML <path> /TN FactoryRunner /F`. The XML (parsed with
     ElementTree, namespace `http://schemas.microsoft.com/windows/2004/02/mit/task`) runs
     `pythonw.exe` beside the interpreter (the interpreter itself when there is no
     pythonw.exe) with the `once` arguments (a repository folder with a space is quoted),
     `DisallowStartIfOnBatteries` and `StopIfGoingOnBatteries` false, `MultipleInstancesPolicy`
     `IgnoreNew`, and a trigger repeating every `--every` minutes (`PT<n>M`).
  5. `runner once` and `runner install` (also `--dry-run`) refuse a repository folder that does
     not exist: non-zero exit, a line naming the folder, nothing installed or started.
  6. The launchd plist (`EnvironmentVariables`) and the systemd service (`Environment=`) carry
     `XDG_STATE_HOME` set to the installer's state base (the parent of the folder `state_dir()`
     returns), also when XDG_STATE_HOME is unset in the installer's environment.

The older runner exams (#133, #140, #160, #311) are reused (World, helpers). Superseded by
decision 4, for the manager to update (the exam writer does not edit them): the Windows case of
`test_issue_133_runner.py::test_install_dry_run_windows_prints_a_schtasks_create` (it expects
`/SC MINUTE /MO <n> /TR`), and the unit test `test_entries_name_the_repo_dir_interval_and_path`
in `tests/unit/test_runner.py` (Windows `/TN` command form, `Umask == 63`).

Platform parts sit under an `if` on the platform inside the test, never skip (the CI junit gate
refuses any skip).
"""

import json
import os
import plistlib
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT
from test_issue_133_runner import READY, REPO, SITECUSTOMIZE, files, issue, lines
from test_issue_160_runner_followups import World160, argv_once, decode_systemd_quoted

NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
MISSING = "no-such-folder-235"

FAKE_LAUNCHCTL_LOGGING = '''\
import json
import os
import sys

log = os.environ.get("FAKE_LAUNCHD_LOG", "")
exists = os.path.exists(log)
mode = (os.stat(log).st_mode & 0o777) if exists else None
with open(os.path.join(os.environ["FAKE_DIR"], "launchctl-calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "log_exists": exists, "log_mode": mode}) + "\\n")
if "bootout" in sys.argv[1:] or "unload" in sys.argv[1:]:
    sys.stderr.write("Boot-out failed: 113: Could not find specified service\\n")
    sys.exit(113)
'''

FAKE_RECORDER = '''\
import json
import os
import sys

name = os.path.basename(__file__)[:-3]
with open(os.path.join(os.environ["FAKE_DIR"], name + "-calls.jsonl"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
'''

# Runs `factory-tools` in this process after wrapping `signal.signal` and `Popen.wait`: the
# first wait of the pass loop delivers SIGTERM to the handler; the first time the runner starts
# ignoring signals (the cleanup), two more signals reach the handler first (the window).
SIGNAL_SCRIPT = '''\
import json
import os
import runpy
import signal
import subprocess
import sys

import factory_tools.runner as r

state = {"first": False, "late_done": False, "late": []}
handlers = {}
kills = []
_signal = signal.signal
_wait = subprocess.Popen.wait
_kill = r.kill_tree


def fake_kill(proc, job):
    kills.append(1)
    return _kill(proc, job)


def fake_signal(sig, handler):
    if callable(handler):
        handlers.setdefault(sig, handler)
    elif handler == signal.SIG_IGN and handlers and not state["late_done"]:
        state["late_done"] = True
        for late in (signal.SIGINT, signal.SIGTERM):
            before = len(kills)
            raised = False
            try:
                handlers[late](late, None)
            except BaseException:
                raised = True
            state["late"].append({"sig": int(late), "raised": raised,
                                  "kills": len(kills) - before})
        with open(os.environ["FAKE_SIGNAL_OUT"], "w") as f:
            json.dump(state, f)
    return _signal(sig, handler)


def fake_wait(self, timeout=None):
    if handlers and not state["first"] and timeout is not None:
        state["first"] = True
        handlers[signal.SIGTERM](signal.SIGTERM, None)
    return _wait(self, timeout)


r.kill_tree = fake_kill
signal.signal = fake_signal
subprocess.Popen.wait = fake_wait
sys.argv = ["factory_tools"] + sys.argv[1:]
runpy.run_module("factory_tools", run_name="__main__", alter_sys=True)
'''

# Runs `factory-tools` with `sys.executable` replaced, to see which interpreter an entry names.
EXE_SCRIPT = '''\
import runpy
import sys

sys.executable = sys.argv[1]
sys.argv = ["factory_tools"] + sys.argv[2:]
runpy.run_module("factory_tools", run_name="__main__", alter_sys=True)
'''


class World235(World160):
    """The #160 world with a launchctl that records the launchd.log it sees at each call, and
    recording systemctl and crontab. `set_state=False` leaves XDG_STATE_HOME (and, on Windows,
    LOCALAPPDATA) unset in the child."""

    def __init__(self, base: Path, set_state: bool = True) -> None:
        super().__init__(base)
        self.set_state = set_state
        (self.fake / "launchctl.py").write_text(FAKE_LAUNCHCTL_LOGGING, encoding="utf-8")
        (self.fake / "systemctl.py").write_text(FAKE_RECORDER, encoding="utf-8")
        mapping = {n: str(self.fake / (n + ".py"))
                   for n in ("gh", "claude", "schtasks", "launchctl", "systemctl")}
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(mapping=mapping), encoding="utf-8"
        )

    def env(self, mode: str = "ok", **extra: str) -> dict[str, str]:
        extra.setdefault("FAKE_LAUNCHD_LOG", str(self.launchd_log()))
        e = super().env(mode, **extra)
        if not self.set_state:
            e.pop("XDG_STATE_HOME", None)
            e.pop("LOCALAPPDATA", None)
        return e

    def state_base(self) -> Path:
        """The folder the installer's state_dir() sits in."""
        if self.set_state:
            return self.state_home
        if sys.platform == "win32":
            return self.home / "AppData" / "Local"
        return self.home / ".local" / "state"

    def launchd_log(self) -> Path:
        return self.state_home / "factory-tools" / "launchd.log"

    def calls(self, name: str) -> list[Any]:
        f = self.fake / (name + "-calls.jsonl")
        if not f.exists():
            return []
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x]

    def install(self, os_name: str, *more: str, repo: Path | None = None,
                dry: bool = False) -> tuple[int, str]:
        argv = ["runner", "install", "--os", os_name, "--repo-dir", str(repo or self.repo_dir)]
        if dry:
            argv.append("--dry-run")
        return self.run(*argv, *more)

    def run_script(self, script: str, *argv: str, mode: str = "ok",
                   extra: dict[str, str] | None = None) -> tuple[int, str]:
        out = open(self.base / "script-out.txt", "wb")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0  # type: ignore[attr-defined,unused-ignore]
        p = subprocess.Popen(
            [sys.executable, "-c", script, *argv], cwd=self.base,
            env=self.env(mode, **(extra or {})), stdout=out, stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        try:
            rc = p.wait(timeout=90)
        finally:
            if p.poll() is None:
                p.kill()
            out.close()
        return rc, (self.base / "script-out.txt").read_text(encoding="utf-8", errors="replace")


def same_path(a: str | Path, b: str | Path) -> bool:
    def norm(p: str | Path) -> str:
        return os.path.normcase(os.path.normpath(str(p).strip().strip('"')))

    return norm(a) == norm(b)


def plist_of(text: str) -> dict[str, Any]:
    found = files(text)
    assert len(found) == 1, text
    loaded: dict[str, Any] = plistlib.loads(next(iter(found.values())).strip().encode("utf-8"))
    return loaded


# --- criterion 1: Umask scope, launchd.log created 0600 before loading ---


def test_the_macos_plist_has_no_umask(tmp_path: Path) -> None:
    w = World235(tmp_path)
    rc, text = w.install("macos", dry=True)
    assert rc == 0, text
    plist = plist_of(text)
    assert "Umask" not in plist, plist
    assert plist["StandardOutPath"] == "/dev/null"
    assert Path(plist["StandardErrorPath"].replace("\\", "/")).name == "launchd.log"


def test_a_macos_dry_run_creates_no_launchd_log_and_nothing_else(tmp_path: Path) -> None:
    w = World235(tmp_path)
    rc, text = w.install("macos", dry=True)
    assert rc == 0, text
    assert not w.launchd_log().exists()
    assert not w.state_home.exists(), "a dry run creates no state folder"
    assert list(w.home.iterdir()) == [], "a dry run writes nothing"
    assert w.calls("launchctl") == []


def test_a_macos_install_has_no_umask_on_disk(tmp_path: Path) -> None:
    w = World235(tmp_path)
    rc, text = w.install("macos")
    assert rc == 0, text
    plist_file = w.home / "Library" / "LaunchAgents" / "dev.factory.runner.plist"
    plist = plistlib.loads(plist_file.read_bytes())
    assert "Umask" not in plist, plist


def test_a_macos_install_creates_launchd_log_private_before_loading(tmp_path: Path) -> None:
    w = World235(tmp_path)
    assert not w.launchd_log().exists()
    rc, text = w.install("macos")
    assert rc == 0, text
    assert w.launchd_log().exists()
    loads = [c for c in w.calls("launchctl") if {"load", "bootstrap"} & set(c["argv"])]
    assert len(loads) == 1, w.calls("launchctl")
    assert loads[0]["log_exists"], "launchd.log must exist when the job is loaded"
    if sys.platform != "win32":
        assert loads[0]["log_mode"] == 0o600, oct(loads[0]["log_mode"])
        assert w.launchd_log().stat().st_mode & 0o777 == 0o600


def test_a_macos_install_tightens_an_existing_launchd_log_and_keeps_it(tmp_path: Path) -> None:
    w = World235(tmp_path)
    w.launchd_log().parent.mkdir(parents=True)
    w.launchd_log().write_text("older traceback\n", encoding="utf-8")
    if sys.platform != "win32":
        w.launchd_log().chmod(0o644)
    rc, text = w.install("macos")
    assert rc == 0, text
    loads = [c for c in w.calls("launchctl") if {"load", "bootstrap"} & set(c["argv"])]
    assert len(loads) == 1 and loads[0]["log_exists"]
    if sys.platform != "win32":
        assert loads[0]["log_mode"] == 0o600, oct(loads[0]["log_mode"])
        assert w.launchd_log().stat().st_mode & 0o777 == 0o600
    assert w.launchd_log().read_text(encoding="utf-8") == "older traceback\n"


# --- criterion 2: the second signal ---


def test_a_late_signal_never_raises_again_and_interrupted_is_written_once(
    tmp_path: Path,
) -> None:
    w = World235(tmp_path)
    out = w.fake / "signal-out.json"
    s = json.loads(w.state.read_text(encoding="utf-8"))
    s["repos"][REPO]["issues"] = {"5": issue("Ready five", [READY])}  # so the pass starts
    w.state.write_text(json.dumps(s), encoding="utf-8")
    rc, text = w.run_script(SIGNAL_SCRIPT, *argv_once(w), mode="hold",
                            extra={"FAKE_SIGNAL_OUT": str(out)})
    assert out.exists(), "the cleanup never started ignoring signals: " + text
    seen = json.loads(out.read_text(encoding="utf-8"))
    assert seen["first"], "the first signal was not delivered: " + text
    assert len(seen["late"]) == 2, seen
    for later in seen["late"]:
        assert later["raised"] is False, ("a later call raised again", later)
        assert later["kills"] >= 1, ("a later call still kills the tree", later)
    assert rc != 0, text
    assert "Traceback" not in text, text
    log = w.log_text()
    assert len([ln for ln in lines(log) if "interrupted" in ln.lower()]) == 1, log
    assert not w.lock.exists()


# --- criterion 3: the stale text ---


def test_the_docs_say_only_launchd_stderr_goes_to_launchd_log() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if "launchd.log" in s]
    assert sentences, "docs/tools.md no longer mentions launchd.log"
    assert any(re.search(r"\bstderr\b", s) for s in sentences), sentences
    for s in sentences:
        assert "own output" not in s and not re.search(r"\bstdout\b[^.]*launchd\.log", s), s


# --- criterion 4: the Windows task definition ---


def windows_dry_run(w: World235, *more: str, repo: Path | None = None) -> tuple[str, str, str]:
    """(output, the path after `# file:`, the XML text)."""
    rc, text = w.install("windows", *more, repo=repo, dry=True)
    assert rc == 0, text
    found = files(text)
    assert len(found) == 1, ("one XML file is printed", text)
    path, xml = next(iter(found.items()))
    return text, path, xml


def task_of(xml: str | bytes) -> ET.Element:
    root = ET.fromstring(xml)  # raises on a malformed document
    assert root.tag == NS + "Task", root.tag
    return root


def split_arguments(raw: str) -> list[str]:
    return [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', raw)]


def exec_of(root: ET.Element) -> tuple[str, str]:
    execs = root.findall(f".//{NS}Actions/{NS}Exec")
    assert len(execs) == 1, "one action"
    cmd, args = execs[0].find(NS + "Command"), execs[0].find(NS + "Arguments")
    assert cmd is not None and cmd.text, "the action has a Command"
    assert args is not None and args.text, "the action has Arguments"
    return cmd.text.strip().strip('"'), args.text


def test_a_windows_dry_run_prints_a_file_and_the_xml_create_command(tmp_path: Path) -> None:
    w = World235(tmp_path)
    text, path, _ = windows_dry_run(w)
    runs = [ln for ln in text.splitlines() if ln.startswith("# run:")]
    assert len(runs) == 1, runs
    m = re.match(r'# run: schtasks /Create /XML (.+) /TN FactoryRunner /F$', runs[0])
    assert m, runs[0]
    assert same_path(m.group(1), path), (m.group(1), path)
    assert "/TR" not in runs[0] and "/SC" not in runs[0]


def test_a_windows_dry_run_writes_nothing_and_calls_nothing(tmp_path: Path) -> None:
    w = World235(tmp_path)
    _, path, _ = windows_dry_run(w)
    assert not Path(path).exists()
    assert list(w.home.iterdir()) == []
    assert w.calls("schtasks") == []


def test_the_windows_xml_is_well_formed_task_scheduler_xml(tmp_path: Path) -> None:
    w = World235(tmp_path)
    _, _, xml = windows_dry_run(w)
    root = task_of(xml)
    assert root.find(f".//{NS}Triggers") is not None
    assert root.find(f".//{NS}Settings") is not None


def test_the_windows_settings_run_on_battery_and_never_start_a_second_pass(
    tmp_path: Path,
) -> None:
    w = World235(tmp_path)
    _, _, xml = windows_dry_run(w)
    settings = task_of(xml).find(f".//{NS}Settings")
    assert settings is not None

    def value(tag: str) -> str:
        el = settings.find(NS + tag)
        assert el is not None and el.text, tag
        return el.text.strip()

    assert value("DisallowStartIfOnBatteries").lower() == "false"
    assert value("StopIfGoingOnBatteries").lower() == "false"
    assert value("MultipleInstancesPolicy") == "IgnoreNew"


@pytest.mark.parametrize("every", ["5", "45"])
def test_the_windows_trigger_repeats_every_n_minutes(tmp_path: Path, every: str) -> None:
    w = World235(tmp_path)
    _, _, xml = windows_dry_run(w, "--every", every)
    intervals = [el.text for el in task_of(xml).findall(
        f".//{NS}Triggers//{NS}Repetition/{NS}Interval")]
    assert intervals == [f"PT{every}M"], intervals


def test_the_windows_action_runs_the_once_arguments(tmp_path: Path) -> None:
    w = World235(tmp_path)
    _, _, xml = windows_dry_run(w, "--max-minutes", "7")
    _, raw = exec_of(task_of(xml))
    args = split_arguments(raw)
    assert args[:4] == ["-m", "factory_tools", "runner", "once"], args
    assert "--repo-dir" in args and same_path(args[args.index("--repo-dir") + 1], w.repo_dir)
    assert "--max-minutes" in args and args[args.index("--max-minutes") + 1] == "7"


def test_a_repository_folder_with_a_space_is_quoted_in_the_windows_arguments(
    tmp_path: Path,
) -> None:
    w = World235(tmp_path)
    repo = tmp_path / "my repo"
    repo.mkdir()
    _, _, xml = windows_dry_run(w, repo=repo)
    _, raw = exec_of(task_of(xml))
    assert f'"{repo}"' in raw, raw
    args = split_arguments(raw)
    assert same_path(args[args.index("--repo-dir") + 1], repo), args


def windows_command_for(w: World235, exe: Path) -> str:
    rc, text = w.run_script(
        EXE_SCRIPT, str(exe), "runner", "install", "--os", "windows", "--dry-run",
        "--repo-dir", str(w.repo_dir),
    )
    assert rc == 0, text
    _, xml = next(iter(files(text).items()))
    cmd, _ = exec_of(task_of(xml))
    return cmd


def test_the_windows_action_runs_pythonw_beside_the_interpreter(tmp_path: Path) -> None:
    w = World235(tmp_path)
    bindir = tmp_path / "pybin"
    bindir.mkdir()
    (bindir / "python.exe").write_bytes(b"")
    (bindir / "pythonw.exe").write_bytes(b"")
    cmd = windows_command_for(w, bindir / "python.exe")
    assert same_path(cmd, bindir / "pythonw.exe"), cmd


def test_the_windows_action_falls_back_to_python_without_pythonw(tmp_path: Path) -> None:
    w = World235(tmp_path)
    bindir = tmp_path / "pybin"
    bindir.mkdir()
    (bindir / "python.exe").write_bytes(b"")
    cmd = windows_command_for(w, bindir / "python.exe")
    assert same_path(cmd, bindir / "python.exe"), cmd


def test_a_windows_install_writes_the_xml_it_hands_to_schtasks(tmp_path: Path) -> None:
    w = World235(tmp_path)
    _, path, _ = windows_dry_run(w)
    rc, text = w.install("windows")
    assert rc == 0, text
    calls = w.calls("schtasks")
    assert len(calls) == 1, calls
    row = calls[0]
    low = [c.lower() for c in row]
    assert low[0] == "/create" and "/xml" in low and "/tr" not in low, row
    assert same_path(row[low.index("/xml") + 1], path), (row, path)
    assert row[low.index("/tn") + 1] == "FactoryRunner" and "/f" in low
    written = Path(path)
    assert written.exists(), "the XML file is written before schtasks reads it"
    task_of(written.read_bytes())  # well-formed in the form it is stored


# --- criterion 5: a repository folder that does not exist ---


def test_once_refuses_a_missing_repository_folder(tmp_path: Path) -> None:
    w = World235(tmp_path)
    missing = tmp_path / MISSING
    rc, text = w.run("runner", "once", "--repo", REPO, "--repo-dir", str(missing),
                     "--lock", str(w.lock), "--max-minutes", "5")
    assert rc != 0 and rc != 2, text
    assert MISSING in text, text
    assert w.claude_calls() == [] and w.gh_calls() == []
    assert not w.lock.exists()
    assert not missing.exists(), "the folder is not created"


@pytest.mark.parametrize("os_name", ["windows", "macos", "linux"])
@pytest.mark.parametrize("dry", [True, False])
def test_install_refuses_a_missing_repository_folder(
    tmp_path: Path, os_name: str, dry: bool
) -> None:
    w = World235(tmp_path)
    missing = tmp_path / MISSING
    rc, text = w.install(os_name, repo=missing, dry=dry)
    assert rc != 0 and rc != 2, text
    assert MISSING in text, text
    assert "# file:" not in text and "# run:" not in text, "nothing is offered either"
    assert list(w.home.iterdir()) == [], "nothing is installed"
    assert not w.state_home.exists()
    for tool in ("launchctl", "schtasks", "systemctl"):
        assert w.calls(tool) == [], tool
    assert not missing.exists()


# --- criterion 6: the state folder in the entry ---


@pytest.mark.parametrize("set_state", [True, False])
def test_the_plist_carries_the_state_base(tmp_path: Path, set_state: bool) -> None:
    w = World235(tmp_path, set_state)
    rc, text = w.install("macos", dry=True)
    assert rc == 0, text
    plist = plist_of(text)
    env_vars = plist["EnvironmentVariables"]
    assert "PATH" in env_vars, env_vars
    assert same_path(env_vars["XDG_STATE_HOME"], w.state_base()), env_vars
    log = Path(plist["StandardErrorPath"].replace("\\", "/"))
    assert same_path(log.parent.parent, env_vars["XDG_STATE_HOME"]), (
        "the state base is the parent of the state folder", log)


@pytest.mark.parametrize("set_state", [True, False])
def test_the_systemd_service_carries_the_state_base(tmp_path: Path, set_state: bool) -> None:
    w = World235(tmp_path, set_state)
    rc, text = w.install("linux", dry=True)
    assert rc == 0, text
    by_name = {Path(p.replace("\\", "/")).name: c for p, c in files(text).items()}
    service = by_name["factory-runner.service"]
    decoded = []
    for ln in service.splitlines():
        if ln.startswith("Environment="):
            raw = ln.split("=", 1)[1]
            decoded.append(decode_systemd_quoted(raw) if raw.startswith('"') else raw)
    states = [d.split("=", 1)[1] for d in decoded if d.startswith("XDG_STATE_HOME=")]
    assert len(states) == 1, decoded
    assert same_path(states[0], w.state_base()), states
    assert any(d.startswith("PATH=") for d in decoded), "the PATH stays"
