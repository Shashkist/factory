"""Issue #160: runner follow-ups from the review of #157 (D60, D61).

The issue leaves these choices open; the exam takes the simplest option (for the manager to
record in DECISIONS.md, revertible). The #133 and #140 runner exams stay as they are and are
reused (World, fakes, helpers).

Pinned (items 1-6 and, because they are observable, 8 and 9):
  1. A leftover lock file (nobody holds the OS lock) whose pid is alive counts as a holder only
     when that process STARTED BEFORE the file's modification time. A live pid that started
     after the file's mtime is a reused pid: the lock is taken over and the pass runs. An older
     live holder still prints "another pass is running", exit 0, nothing started.
  2. When Windows refuses `AssignProcessToJobObject`, the pass is still resumed (it runs) and
     the time limit still kills it and everything it started, grandchildren too (the
     `taskkill /T` fallback). The exam makes Windows refuse by patching the call in the child;
     on POSIX there is no job object, so the case runs the plain time-limit scenario.
  3. An interrupted pass (SIGTERM on POSIX, Ctrl+Break on Windows) writes its partial output to
     `runner.log` and then one line containing the word "interrupted" (any case); `once` exits
     non-zero, the lock is released. The exit code is not pinned.
  4. `runner.log` (beside the lock):
     a. macOS plist: `StandardOutPath` is set and is not a file named `runner.log`;
        `StandardErrorPath`, when set, is not named `runner.log` either (launchd gets its own
        file, so no line appears twice).
     b. Cap and rotation: the cap is 1 MiB (1048576 bytes). When `runner.log` is above the cap
        at the start of a write, it is renamed to `runner.log.1` (replacing an older `.1`) and
        a fresh `runner.log` is started; exactly one rotated generation is kept (no `.2`). A
        log below the cap is appended to and not rotated.
     c. On POSIX a log the runner creates has mode 0600 (rotated fresh file too). On Windows
        only its existence is checked.
  5. systemd unit (`install --dry-run --os linux`): a `%` in the repository directory is `%%`
     in `WorkingDirectory=`; a `"` or `\\` in the installer's PATH is backslash-escaped in
     `Environment="PATH=..."` (decoded as systemd does, the value is the PATH again, and no
     bare `"` ends the string early).
  6. Claims are read once per tick: with one in-progress issue and nothing ready, the claim
     comments of that issue are fetched (`gh issue view`) exactly once. A claim read that fails
     counts as "gh failed" (exit 0, a line naming gh, no pass), also when an open `f/` pull
     request would otherwise be work; a second read is never made, so a read that would fail
     only the second time cannot hide a stale claim.
  8. macOS re-install (a real install, `launchctl` faked): the first launchctl call is
     `bootout` (or `unload`) of the job and a later call loads it (`load` or `bootstrap`); a
     failing bootout (job not loaded) does not fail the install (exit 0).
  9. With `--max-minutes` below 1 the prompt does not say "0 minutes"; it still names a
     stop time in minutes or seconds.

Not pinned: 7 (pythonw.exe, an /XML task definition: no observable contract that survives a
different scheduler form), 10 (one entry per machine, a documented choice), and the follow-ups
from round 3 of #157 (11: refuse a missing repo directory; 12: state folder in the plist's
EnvironmentVariables).

Platform cases sit under an `if` on the platform inside the test, never skip (the CI junit gate
refuses any skip). CI runs ubuntu, where cases 2 and 4c can only check the plain scenario.
"""

import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from test_issue_12_claims import claim_body
from test_issue_133_runner import (
    FAKE_GH,
    READY,
    REPO,
    SITECUSTOMIZE,
    World,
    alive,
    files,
    issue,
    kill_tree,
    lines,
)

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

CAP = 1024 * 1024
ODD_PATH_PIECE = '/odd"dir\\x'

# The fake gh of the #133 exam, plus "issue view" failing from its Nth call on.
FAKE_GH_FAILING_VIEWS = FAKE_GH.replace(
    'if s.get("fail"):',
    '''if args[:2] == ["issue", "view"] and s.get("fail_view_from"):
    views = sum(1 for c in s["calls"] if c[:2] == ["issue", "view"])
    if views >= s["fail_view_from"]:
        sys.stderr.write("fake gh: view failed\\n")
        sys.exit(1)
if s.get("fail"):''',
    1,
)

FAKE_LAUNCHCTL = '''\
import json
import os
import plistlib
import sys

with open(os.path.join(os.environ["FAKE_DIR"], "launchctl-calls.jsonl"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if "bootout" in sys.argv[1:] or "unload" in sys.argv[1:]:
    sys.stderr.write("Boot-out failed: 113: Could not find specified service\\n")
    sys.exit(113)
'''

SITE_EXTRA = '''

if sys.platform == "win32" and os.environ.get("FAKE_JOB_FAIL") == "1":
    import ctypes

    class _Refuse:
        argtypes = None
        restype = None

        def __call__(self, *args):
            return 0

    ctypes.windll.kernel32.AssignProcessToJobObject = _Refuse()
'''


class World160(World):
    """The #133 world, plus a gh that can fail views and a fake launchctl."""

    def __init__(self, base: Path, issues: dict[str, dict[str, Any]] | None = None,
                 prs: list[dict[str, Any]] | None = None) -> None:
        super().__init__(base, issues, prs)
        (self.fake / "gh.py").write_text(FAKE_GH_FAILING_VIEWS, encoding="utf-8")
        (self.fake / "launchctl.py").write_text(FAKE_LAUNCHCTL, encoding="utf-8")
        mapping = {n: str(self.fake / (n + ".py"))
                   for n in ("gh", "claude", "schtasks", "launchctl")}
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(mapping=mapping) + SITE_EXTRA, encoding="utf-8"
        )
        self.state_home = base / "state-home"

    def env(self, mode: str = "ok", **extra: str) -> dict[str, str]:
        e = super().env(mode, **extra)
        e["XDG_STATE_HOME"] = str(self.state_home)
        e["LOCALAPPDATA"] = str(self.state_home)
        return e

    def log(self) -> Path:
        return self.lock.parent / "runner.log"

    def log_text(self) -> str:
        return self.log().read_text(encoding="utf-8", errors="replace")

    def views(self) -> list[list[str]]:
        return [c for c in self.gh_calls() if c[:2] == ["issue", "view"]]


def ready(tmp_path: Path) -> World160:
    return World160(tmp_path, {"5": issue("Ready five", [READY])})


def idle(tmp_path: Path) -> World160:
    return World160(tmp_path)


def argv_once(w: World160, *more: str) -> list[str]:
    return ["runner", "once", "--repo", REPO, "--repo-dir", str(w.repo_dir),
            "--lock", str(w.lock), "--max-minutes", "5", *more]


def sleeper() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])


# --- item 1: a leftover lock file and a reused pid ---


def test_a_live_pid_younger_than_the_lock_file_is_not_a_holder(tmp_path: Path) -> None:
    w = ready(tmp_path)
    p = sleeper()
    try:
        time.sleep(0.3)
        w.lock.write_text(str(p.pid) + "\n", encoding="utf-8")
        old = time.time() - 3600  # the file is older than the process: the pid was reused
        os.utime(w.lock, (old, old))
        rc, text = w.run(*argv_once(w))
        assert rc == 0, text
        assert "another pass is running" not in text.lower(), text
        assert len(w.claude_calls()) == 1
        assert not w.lock.exists()
        assert alive(p.pid), "the unrelated process is left alone"
    finally:
        p.kill()
        p.wait()


def test_a_live_pid_older_than_the_lock_file_is_still_a_holder(tmp_path: Path) -> None:
    w = ready(tmp_path)
    p = sleeper()
    try:
        time.sleep(1.5)
        w.lock.write_text(str(p.pid) + "\n", encoding="utf-8")
        now = time.time()
        os.utime(w.lock, (now, now))
        rc, text = w.run(*argv_once(w))
        assert rc == 0, text
        assert "another pass is running" in text.lower(), text
        assert w.claude_calls() == []
        assert w.lock.read_text(encoding="utf-8").split()[0] == str(p.pid)
    finally:
        p.kill()
        p.wait()


# --- item 2: a refused job assignment ---


def test_a_refused_job_assignment_still_runs_and_kills_the_pass_tree(tmp_path: Path) -> None:
    w = ready(tmp_path)
    pids: list[int] = []
    try:
        rc, text = w.run(*argv_once(w, "--max-minutes", "0.05"), mode="tree",
                         extra={"FAKE_JOB_FAIL": "1"})
        pf = w.fake / "pids.txt"
        assert pf.exists(), "the pass was never resumed: " + text
        pids = [int(x) for x in pf.read_text(encoding="utf-8").split()]
        assert len(pids) == 2
        assert rc == 124, text
        assert "time limit" in text.lower()
        deadline = time.time() + 10
        while any(alive(p) for p in pids) and time.time() < deadline:
            time.sleep(0.2)
        assert [p for p in pids if alive(p)] == [], "orphans survived the time limit"
        assert not w.lock.exists()
    finally:
        for p in pids:
            if alive(p):
                kill_tree(p)


# --- item 3: an interrupted pass ---


def test_an_interrupted_pass_logs_its_partial_output_and_an_interrupted_line(
    tmp_path: Path,
) -> None:
    w = ready(tmp_path)
    out = open(tmp_path / "interrupted.txt", "wb")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0  # type: ignore[attr-defined,unused-ignore]
    p = subprocess.Popen(
        [sys.executable, "-m", "factory_tools", *argv_once(w)], cwd=tmp_path,
        env=w.env("hold"), stdout=out, stderr=subprocess.STDOUT, creationflags=flags,
    )
    try:
        deadline = time.time() + 60
        while not (w.fake / "started").exists() and time.time() < deadline:
            time.sleep(0.1)
        assert (w.fake / "started").exists(), "the pass never started"
        time.sleep(1.0)  # the pass printed "holding" and the runner has read it
        if sys.platform == "win32":
            p.send_signal(signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined,unused-ignore]
        else:
            p.send_signal(signal.SIGTERM)
        rc = p.wait(timeout=30)
    finally:
        (w.fake / "release").write_text("go", encoding="utf-8")
        if p.poll() is None:
            p.kill()
        out.close()
    assert rc != 0
    assert w.log().exists(), "an interrupted pass writes to runner.log"
    log = lines(w.log_text())
    out_at = [i for i, ln in enumerate(log) if "holding" in ln]
    int_at = [i for i, ln in enumerate(log) if "interrupted" in ln.lower()]
    assert out_at, "the partial output is dropped: " + repr(log)
    assert int_at, "no interrupted line: " + repr(log)
    assert out_at[0] < int_at[0], "the output comes before the interrupted line"
    assert not w.lock.exists()


# --- item 4: runner.log ---


def test_launchd_output_goes_to_a_file_other_than_runner_log(tmp_path: Path) -> None:
    w = idle(tmp_path)
    rc, text = w.run("runner", "install", "--dry-run", "--os", "macos",
                     "--repo-dir", str(w.repo_dir))
    assert rc == 0, text
    found = files(text)
    assert len(found) == 1
    plist = plistlib.loads(next(iter(found.values())).strip().encode("utf-8"))
    assert plist.get("StandardOutPath"), "launchd needs a file for its own output"
    for key in ("StandardOutPath", "StandardErrorPath"):
        if key in plist:
            assert Path(plist[key].replace("\\", "/")).name != "runner.log", (key, plist[key])


def seed_log(w: World160, marker: str) -> None:
    w.log().write_text(
        (marker + " " + "x" * 90 + "\n") * 15000, encoding="utf-8"
    )
    assert w.log().stat().st_size > CAP


def test_a_log_above_the_cap_is_rotated_to_one_older_generation(tmp_path: Path) -> None:
    w = idle(tmp_path)
    seed_log(w, "seed-A")
    rc, text = w.run(*argv_once(w))
    assert rc == 0, text
    older = tmp_path / "runner.log.1"
    assert older.exists(), "the full log was not rotated to runner.log.1"
    assert "seed-A" in older.read_text(encoding="utf-8")
    now = w.log_text()
    assert "no work" in now and "seed-A" not in now
    assert w.log().stat().st_size < CAP
    seed_log(w, "seed-B")
    rc, text = w.run(*argv_once(w))
    assert rc == 0, text
    text_older = older.read_text(encoding="utf-8")
    assert "seed-B" in text_older and "seed-A" not in text_older, "one generation, replaced"
    assert not (tmp_path / "runner.log.2").exists()
    assert w.log().stat().st_size < CAP


def test_a_small_log_is_appended_not_rotated(tmp_path: Path) -> None:
    w = idle(tmp_path)
    w.log().write_text("earlier line\n", encoding="utf-8")
    for _ in range(2):
        rc, text = w.run(*argv_once(w))
        assert rc == 0, text
    body = w.log_text()
    assert body.startswith("earlier line\n") and body.count("no work") == 2
    assert not (tmp_path / "runner.log.1").exists()


def test_a_new_runner_log_is_private_on_posix(tmp_path: Path) -> None:
    w = idle(tmp_path)
    rc, text = w.run(*argv_once(w))
    assert rc == 0, text
    assert w.log().exists()
    if sys.platform != "win32":
        assert w.log().stat().st_mode & 0o777 == 0o600
        seed_log(w, "seed-C")
        rc, text = w.run(*argv_once(w))
        assert rc == 0, text
        assert w.log().stat().st_mode & 0o777 == 0o600, "the fresh file after a rotation"


# --- item 5: systemd escaping ---


def systemd_service(w: World160, repo_dir: Path, extra: dict[str, str] | None = None) -> str:
    rc, text = w.run("runner", "install", "--dry-run", "--os", "linux",
                     "--repo-dir", str(repo_dir), extra=extra)
    assert rc == 0, text
    by_name = {Path(p.replace("\\", "/")).name: c for p, c in files(text).items()}
    return by_name["factory-runner.service"]


def test_a_percent_in_the_repository_directory_is_escaped_in_working_directory(
    tmp_path: Path,
) -> None:
    w = idle(tmp_path)
    repo = tmp_path / "50%-done"
    repo.mkdir()
    service = systemd_service(w, repo)
    values = [ln.split("=", 1)[1] for ln in service.splitlines()
              if ln.startswith("WorkingDirectory=")]
    assert len(values) == 1
    assert "50%%-done" in values[0], values[0]
    assert "%" not in values[0].replace("%%", ""), "a lone % starts a specifier"


def decode_systemd_quoted(raw: str) -> str:
    assert raw.startswith('"') and raw.endswith('"') and len(raw) >= 2, raw
    body, out, i = raw[1:-1], "", 0
    while i < len(body):
        c = body[i]
        if c == "\\":
            assert i + 1 < len(body), "a trailing backslash escapes the closing quote"
            out += body[i + 1]
            i += 2
            continue
        assert c != '"', "a bare quote ends the string early: " + raw
        out += c
        i += 1
    return out


def test_quote_and_backslash_in_path_are_escaped_in_the_environment_line(
    tmp_path: Path,
) -> None:
    w = idle(tmp_path)
    w.repo_dir.mkdir(exist_ok=True)
    path = ODD_PATH_PIECE + os.pathsep + os.environ.get("PATH", "")
    service = systemd_service(w, w.repo_dir, extra={"PATH": path})
    env_lines = [ln for ln in service.splitlines() if ln.startswith("Environment=")]
    path_lines = [ln for ln in env_lines if "PATH=" in ln]
    assert len(path_lines) == 1, env_lines
    decoded = decode_systemd_quoted(path_lines[0].split("=", 1)[1])
    assert decoded.startswith("PATH=")
    assert ODD_PATH_PIECE in decoded, decoded


# --- item 6: claims are read once per tick ---


def claimed_in_progress(heartbeat_min: float = 1) -> dict[str, dict[str, Any]]:
    return {"5": issue("Busy", ["status:in-progress"], [{
        "id": 11, "body": claim_body("lf-x1", "f/5-x", heartbeat_min),
        "url": "https://github.com/" + REPO + "/issues/5#issuecomment-11",
    }])}


def test_the_claims_are_read_once_per_tick(tmp_path: Path) -> None:
    w = World160(tmp_path, claimed_in_progress())
    rc, text = w.run(*argv_once(w))
    assert rc == 0, text
    assert w.claude_calls() == []
    assert "no work" in text.lower(), text
    assert len(w.views()) == 1, w.views()


def test_a_second_read_that_would_fail_cannot_hide_a_stale_claim(tmp_path: Path) -> None:
    w = World160(tmp_path, claimed_in_progress(heartbeat_min=300))
    w.set_gh(fail_view_from=2)  # the first claim read works, any later one fails
    rc, text = w.run(*argv_once(w))
    assert rc == 0, text
    assert len(w.claude_calls()) == 1, "a stale claim is work: " + text
    assert len(w.views()) == 1, w.views()


def test_a_failed_claim_read_counts_as_gh_failed(tmp_path: Path) -> None:
    issues = {**claimed_in_progress(), "7": issue("Ready seven", [READY])}
    w = World160(tmp_path, issues, prs=[{"number": 9, "head": "f/9-thing"}])
    w.set_gh(fail_view_from=1)
    rc, text = w.run(*argv_once(w))
    assert rc == 0, text
    assert w.claude_calls() == [], "unknown claims are not 'none claimed'"
    assert "gh failed" in text.lower(), text
    assert not w.lock.exists()


# --- item 8: macOS re-install unloads first ---


def test_a_macos_reinstall_boots_the_job_out_before_loading_it(tmp_path: Path) -> None:
    w = idle(tmp_path)
    for _ in range(2):
        rc, text = w.run("runner", "install", "--os", "macos", "--repo-dir", str(w.repo_dir))
        assert rc == 0, "a failing bootout (not loaded yet) must not fail the install: " + text
    calls = [json.loads(x) for x in
             (w.fake / "launchctl-calls.jsonl").read_text(encoding="utf-8").splitlines() if x]
    kinds = ["out" if {"bootout", "unload"} & set(c) else
             "in" if {"load", "bootstrap"} & set(c) else "other" for c in calls]
    assert kinds == ["out", "in", "out", "in"], calls


# --- item 9: the prompt wording ---


def test_a_limit_below_one_minute_does_not_say_zero_minutes(tmp_path: Path) -> None:
    w = ready(tmp_path)
    rc, text = w.run(*argv_once(w, "--max-minutes", "0.5"))
    assert rc == 0, text
    calls = w.claude_calls()
    assert len(calls) == 1
    prompt = calls[0]["argv"][1]
    assert not re.search(r"\b0 minutes", prompt), prompt
    assert re.search(r"minute|second", prompt, re.I), prompt


@pytest.mark.parametrize("minutes", ["0.05", "0.99"])
def test_no_small_limit_rounds_to_zero_minutes(tmp_path: Path, minutes: str) -> None:
    w = ready(tmp_path)
    rc, text = w.run(*argv_once(w, "--max-minutes", minutes))
    assert rc == 0, text
    prompt = w.claude_calls()[0]["argv"][1]
    assert not re.search(r"\b0 minutes", prompt), prompt
