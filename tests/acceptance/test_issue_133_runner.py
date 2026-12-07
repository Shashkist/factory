"""Issue #133: portable runner, one pass with a lock and a time limit, and the scheduler entries.

Choices for the manager to record (the issue leaves them open; the simplest option is taken):
  1. Commands (run here as `python -m factory_tools runner ...`): `once`, `install`,
     `uninstall`, `status`. Bad arguments exit 2 (argparse).
  2. `runner once [--repo owner/name]... [--repo-dir PATH] [--max-minutes N] [--lock PATH]`.
     --repo-dir (default: the working directory) is where the pass runs. The repositories
     are the --repo ones, else the entries of `docs/factory/repos.yaml` under --repo-dir.
     --max-minutes is a float greater than 0 (tests use 0.05); --lock defaults to a file in
     the member's state folder (tests always pass it).
  3. "Is there work?": any listed repository has an open issue with `status:ready` that has
     no live claim (as `factory-tools pick` decides), or an open pull request whose head
     branch starts with `f/`. Every `gh` call names its repository with -R. No retry loop
     inside a pass: when `gh` fails the pass is skipped (exit 0, one line naming gh) and the
     next scheduler tick tries again.
  4. The pass is `claude -p <prompt> [more flags]`: argv[1] is `-p`, argv[2] the prompt, which
     names the skill `factory:factory`; the working directory is --repo-dir; the environment
     has CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS as a positive integer (an LF lesson). The
     process is started from an argument list (no shell), so `claude` is looked up on PATH.
  5. The lock file holds the holder's pid on its first line. A live pid means "another pass
     is running" (exit 0, one line with those words, nothing started, lock untouched). A dead
     pid or unreadable content is stale and is taken over. The lock is removed when the pass
     ends, however it ends.
  6. Exit codes of `once`: 0 pass done, no work, lock held, gh failed or a silent pass (with a
     warning line containing "no output"); 1 the pass failed (one line with "pass failed" and
     the exit code); 3 sign-in expired (one line containing "sign in again"; detected from
     the pass output with LF's patterns, the early warning "sign-in ends" is not a failure);
     124 time limit exceeded (one line containing "time limit"; the pass and everything it
     started, grandchildren too, is gone when `once` returns).
  7. Scheduler entries (`install --dry-run`, never a real install in this exam): options
     `--os windows|macos|linux` (default: this machine's), `--every MINUTES` (default 30,
     integer >= 1), `--repo-dir PATH` (default: the working directory). The output is the
     entry, with `# file: <path>` on its own line before each file's content. Windows: one
     `schtasks /Create` command, task `FactoryRunner`, `/SC MINUTE /MO <every>`, `/TR` running
     `... runner once ...`. macOS: one plist, label `dev.factory.runner`, `StartInterval`
     of every*60, ProgramArguments ending `runner once`. Linux: `factory-runner.service`
     (Type=oneshot, ExecStart ending `runner once`) and `factory-runner.timer`
     (OnBootSec, OnUnitActiveSec=<every>min, WantedBy=timers.target). All three name the
     --repo-dir. A dry run writes nothing and calls no scheduler tool.
  8. `uninstall --dry-run [--os]` prints what it would remove (`schtasks /Delete` with the
     task name; the plist file name; both unit file names).
  9. `status [--os]`: first line `installed` or `not installed`, exit 0. macOS and Linux only
     look for the file (`~/Library/LaunchAgents/dev.factory.runner.plist`,
     `$XDG_CONFIG_HOME/systemd/user/factory-runner.timer`, else under `~/.config`); Windows
     runs `schtasks /Query` (never /Create or /Delete) and exit 0 means installed.
 10. The skill `plugin/skills/run/SKILL.md`: frontmatter `name: run`, a description; the body
     says it runs one manager pass now and loads the `factory` skill.
 Not in this exam: LF's switch to `factory-tools runner` (acceptance 3 of the issue, a separate
 LF issue), the progress hooks (#117), keep-awake and the PAUSE file.
"""

import json
import os
import plistlib
import re
import subprocess
import sys
import time
from configparser import ConfigParser
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_12_claims import claim_body

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

REPO = "o/n"
READY = "status:ready"
REPO_DIR_NAME = "repo-for-133"

SITECUSTOMIZE = '''\
import os
import shutil
import subprocess
import sys

_MAP = {mapping!r}
_init = subprocess.Popen.__init__
_which = shutil.which


def _name(a):
    base = os.path.basename(str(a)).lower()
    for ext in (".exe", ".cmd", ".ps1", ".bat"):
        if base.endswith(ext):
            base = base[: -len(ext)]
    return base


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and _name(args[0]) in _MAP:
        args = [sys.executable, _MAP[_name(args[0])], *args[1:]]
    _init(self, args, *a, **k)


def _fake_which(cmd, *a, **k):
    return _which(cmd, *a, **k) or (str(cmd) if _name(cmd) in _MAP else None)


subprocess.Popen.__init__ = _patched
shutil.which = _fake_which
'''

FAKE_GH = '''\
import json
import os
import sys

args = sys.argv[1:]
path = os.environ["FAKE_GH_STATE"]
s = json.load(open(path, encoding="utf-8"))
s["calls"].append(args)
json.dump(s, open(path, "w", encoding="utf-8"))


def values(name, short=None):
    return [args[i + 1] for i, a in enumerate(args) if a in (name, short) and i + 1 < len(args)]


if s.get("fail"):
    sys.stderr.write("fake gh: network is down\\n")
    sys.exit(1)
scope = values("--repo", "-R")
if not scope:
    sys.stderr.write("fake gh: every call must name a repository with -R\\n")
    sys.exit(3)
repo = next((v for k, v in s["repos"].items() if k.lower() == scope[-1].lower()), None)
if repo is None:
    sys.stderr.write("fake gh: unknown repository\\n")
    sys.exit(1)
state = (values("--state", "-s") or ["open"])[-1].lower()


def shaped(n, it):
    return {
        "number": int(n), "title": it["title"], "state": it.get("state", "open").upper(),
        "labels": [{"name": x} for x in it["labels"]], "createdAt": it["created"],
        "updatedAt": it["created"], "body": it.get("body", ""),
        "comments": it.get("comments", []),
    }


if args[:2] == ["issue", "list"]:
    want = values("--label", "-l")
    rows = []
    for n, it in repo["issues"].items():
        if state != "all" and it.get("state", "open").lower() != state:
            continue
        if want and not all(w in it["labels"] for w in want):
            continue
        row = shaped(n, it)
        row.pop("comments")
        rows.append(row)
    print(json.dumps(rows))
elif args[:2] == ["issue", "view"]:
    n = args[2].lstrip("#")
    if n not in repo["issues"]:
        sys.stderr.write("fake gh: issue not found\\n")
        sys.exit(1)
    print(json.dumps(shaped(n, repo["issues"][n])))
elif args[:2] == ["pr", "list"]:
    rows = [
        {"number": p["number"], "title": "pr", "headRefName": p["head"],
         "state": p.get("state", "open").upper(), "isCrossRepository": False}
        for p in repo.get("prs", []) if state == "all" or p.get("state", "open").lower() == state
    ]
    print(json.dumps(rows))
else:
    sys.stderr.write("fake gh: unsupported " + " ".join(args) + "\\n")
    sys.exit(2)
'''

FAKE_CLAUDE = '''\
import json
import os
import subprocess
import sys
import time

d = os.environ["FAKE_DIR"]
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
with open(os.path.join(d, "claude-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({
        "argv": sys.argv[1:], "cwd": os.getcwd(),
        "bg": os.environ.get("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"),
    }) + "\\n")


def say(text):
    print(text, flush=True)


if mode == "ok":
    say("pass done")
elif mode == "silent":
    pass
elif mode == "auth":
    say("API Error: 401 OAuth token has expired - Please run /login")
    sys.exit(1)
elif mode == "authwarn":
    say("Your sign-in ends between 02:00 and 04:00 tonight")
elif mode == "fail":
    say("something broke")
    sys.exit(7)
elif mode == "tree":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with open(os.path.join(d, "pids.txt"), "w", encoding="utf-8") as f:
        f.write(str(os.getpid()) + "\\n" + str(child.pid) + "\\n")
    say("working")
    time.sleep(600)
elif mode == "hold":
    open(os.path.join(d, "started"), "w").close()
    say("holding")
    for _ in range(600):
        if os.path.exists(os.path.join(d, "release")):
            break
        time.sleep(0.1)
'''

FAKE_SCHTASKS = '''\
import json
import os
import sys

with open(os.path.join(os.environ["FAKE_DIR"], "schtasks-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if os.environ.get("FAKE_SCHTASKS_INSTALLED") == "1":
    print("TaskName: FactoryRunner")
    sys.exit(0)
sys.stderr.write("ERROR: The system cannot find the file specified.\\n")
sys.exit(1)
'''


def issue(
    title: str, labels: list[str], comments: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    return {
        "title": title, "labels": labels, "created": "2026-11-10T00:00:00Z",
        "state": "open", "body": "", "comments": comments or [],
    }


class World:
    def __init__(self, base: Path, issues: dict[str, dict[str, Any]] | None = None,
                 prs: list[dict[str, Any]] | None = None) -> None:
        self.base = base
        self.fake = base / "fake"
        self.fake.mkdir()
        self.home = base / "home"
        self.home.mkdir()
        self.repo_dir = base / REPO_DIR_NAME
        (self.repo_dir / "docs" / "factory").mkdir(parents=True)
        self.lock = base / "runner.lock"
        self.state = self.fake / "gh.json"
        scripts = {"gh": FAKE_GH, "claude": FAKE_CLAUDE, "schtasks": FAKE_SCHTASKS}
        mapping = {}
        for name, text in scripts.items():
            (self.fake / (name + ".py")).write_text(text, encoding="utf-8")
            mapping[name] = str(self.fake / (name + ".py"))
        self.site = base / "site"
        self.site.mkdir()
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(mapping=mapping), encoding="utf-8"
        )
        self.state.write_text(
            json.dumps({"calls": [], "fail": False,
                        "repos": {REPO: {"issues": issues or {}, "prs": prs or []}}}),
            encoding="utf-8",
        )

    def env(self, mode: str = "ok", **extra: str) -> dict[str, str]:
        e = env({
            "FAKE_DIR": str(self.fake), "FAKE_GH_STATE": str(self.state),
            "FAKE_CLAUDE_MODE": mode, "HOME": str(self.home), "USERPROFILE": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"), **extra,
        })
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e.pop("LF_REPOS_FILE", None)
        e.pop("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS", None)
        return e

    def start(self, *argv: str, mode: str = "ok", log: str = "out.txt",
              extra: dict[str, str] | None = None) -> subprocess.Popen[bytes]:
        out = open(self.base / log, "wb")  # files, not pipes: a survivor must not hang us
        return subprocess.Popen(
            [sys.executable, "-m", "factory_tools", *argv], cwd=self.base,
            env=self.env(mode, **(extra or {})), stdout=out, stderr=subprocess.STDOUT,
        )

    def run(self, *argv: str, mode: str = "ok", log: str = "out.txt", timeout: float = 90,
            extra: dict[str, str] | None = None) -> tuple[int, str]:
        p = self.start(*argv, mode=mode, log=log, extra=extra)
        try:
            rc = p.wait(timeout=timeout)
        finally:
            if p.poll() is None:
                p.kill()
        return rc, (self.base / log).read_text(encoding="utf-8", errors="replace")

    def once(self, *more: str, mode: str = "ok", log: str = "out.txt") -> tuple[int, str]:
        argv = ["runner", "once", "--repo", REPO, "--repo-dir", str(self.repo_dir),
                "--lock", str(self.lock), "--max-minutes", "5", *more]
        return self.run(*argv, mode=mode, log=log)

    def claude_calls(self) -> list[dict[str, Any]]:
        f = self.fake / "claude-calls.jsonl"
        if not f.exists():
            return []
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x]

    def gh_calls(self) -> list[list[str]]:
        calls: list[list[str]] = json.loads(self.state.read_text(encoding="utf-8"))["calls"]
        return calls

    def set_gh(self, **kv: Any) -> None:
        s = json.loads(self.state.read_text(encoding="utf-8"))
        s.update(kv)
        self.state.write_text(json.dumps(s), encoding="utf-8")


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
            capture_output=True, text=True,
        ).stdout
        return f'"{pid}"' in out
    stat = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return bool(stat) and not stat.startswith("Z")


def kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def ready_world(tmp_path: Path) -> World:
    return World(tmp_path, {"5": issue("Ready five", [READY])})


def lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip()]


# --- the command exists ---


def test_runner_commands_and_options_are_listed(tmp_path: Path) -> None:
    w = World(tmp_path)
    rc, top = w.run("--help")
    assert rc == 0 and "runner" in top
    rc, text = w.run("runner", "--help")
    assert rc == 0
    for sub in ("once", "install", "uninstall", "status"):
        assert sub in text
    rc, text = w.run("runner", "once", "--help")
    assert rc == 0
    for opt in ("--repo-dir", "--max-minutes", "--lock", "--repo"):
        assert opt in text


def test_max_minutes_must_be_positive(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    rc, text = w.once("--max-minutes", "0")
    assert rc == 2 and "--max-minutes" in text, text
    assert w.claude_calls() == []


# --- criterion 1: "is there work?" ---


def test_a_ready_unclaimed_issue_starts_one_headless_pass(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    rc, text = w.once()
    assert rc == 0, text
    calls = w.claude_calls()
    assert len(calls) == 1
    argv = calls[0]["argv"]
    assert argv[0] == "-p" and len(argv) >= 2 and "factory:factory" in argv[1]
    assert os.path.samefile(calls[0]["cwd"], w.repo_dir)
    assert calls[0]["bg"] is not None and int(calls[0]["bg"]) > 0
    assert w.gh_calls() and all("-R" in c or "--repo" in c for c in w.gh_calls())
    assert not w.lock.exists(), "the lock is released when the pass ends"


def test_an_open_f_branch_pull_request_alone_is_work(tmp_path: Path) -> None:
    w = World(tmp_path, prs=[{"number": 9, "head": "f/9-thing"}])
    rc, text = w.once()
    assert rc == 0, text
    assert len(w.claude_calls()) == 1


@pytest.mark.parametrize("case", ["empty", "claimed", "other-branch", "closed-f-pr"])
def test_without_work_nothing_is_started_and_one_line_says_so(tmp_path: Path, case: str) -> None:
    worlds: dict[str, dict[str, Any]] = {
        "empty": {},
        "claimed": {"issues": {"5": issue("Ready", [READY, "status:in-progress"], [{
            "id": 11, "body": claim_body("lf-x1", "f/5-x"),
            "url": "https://github.com/" + REPO + "/issues/5#issuecomment-11",
        }])}},
        "other-branch": {"prs": [{"number": 9, "head": "dependabot/pip/x"}]},
        "closed-f-pr": {"prs": [{"number": 9, "head": "f/9-x", "state": "closed"}]},
    }
    w = World(tmp_path, **worlds[case])
    rc, text = w.once()
    assert rc == 0, text
    assert w.claude_calls() == []
    out = lines(text)
    assert len(out) == 1 and "no work" in out[0].lower(), text


def test_gh_failure_skips_the_pass_and_names_gh(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    w.set_gh(fail=True)
    start = time.time()
    rc, text = w.once()
    assert rc == 0, text
    assert w.claude_calls() == []
    assert "gh" in text.lower()
    assert time.time() - start < 60, "no retry loop inside a pass"


def test_repositories_default_to_the_repos_file_under_repo_dir(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    (w.repo_dir / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: " + REPO + "\n", encoding="utf-8"
    )
    argv = ["runner", "once", "--repo-dir", str(w.repo_dir), "--lock", str(w.lock),
            "--max-minutes", "5"]
    rc, text = w.run(*argv)
    assert rc == 0, text
    assert len(w.claude_calls()) == 1
    assert any(REPO in " ".join(c) for c in w.gh_calls())


# --- criterion 1: the lock ---


def test_a_lock_held_by_a_live_pass_exits_at_once(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    w.lock.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    rc, text = w.once()
    assert rc == 0, text
    assert w.claude_calls() == []
    assert "another pass is running" in text.lower()
    assert w.lock.read_text(encoding="utf-8").split()[0] == str(os.getpid())


def test_two_concurrent_runs_start_exactly_one_pass(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    first = w.start("runner", "once", "--repo", REPO, "--repo-dir", str(w.repo_dir),
                    "--lock", str(w.lock), "--max-minutes", "5", mode="hold", log="first.txt")
    try:
        deadline = time.time() + 60
        while not (w.fake / "started").exists() and time.time() < deadline:
            time.sleep(0.1)
        assert (w.fake / "started").exists(), "the first pass never started"
        rc, text = w.once(log="second.txt")
        assert rc == 0, text
        assert "another pass is running" in text.lower()
        assert len(w.claude_calls()) == 1
    finally:
        (w.fake / "release").write_text("go", encoding="utf-8")
    assert first.wait(timeout=60) == 0
    assert len(w.claude_calls()) == 1
    assert not w.lock.exists()


@pytest.mark.parametrize("content", ["dead-pid", "garbage"])
def test_a_stale_lock_is_taken_over(tmp_path: Path, content: str) -> None:
    w = ready_world(tmp_path)
    w.lock.write_text((str(dead_pid()) if content == "dead-pid" else "not a pid") + "\n",
                      encoding="utf-8")
    rc, text = w.once()
    assert rc == 0, text
    assert len(w.claude_calls()) == 1
    assert not w.lock.exists()


# --- criterion 1: the pass result, the time limit, sign-in, no output ---


def test_a_failed_pass_reports_its_exit_code_and_frees_the_lock(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    rc, text = w.once(mode="fail")
    assert rc == 1, text
    assert re.search(r"pass failed.*\b7\b", text, re.I), text
    assert not w.lock.exists()


def test_the_time_limit_kills_the_pass_and_everything_it_started(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    pids: list[int] = []
    start = time.time()
    try:
        rc, text = w.once("--max-minutes", "0.05", mode="tree")
        elapsed = time.time() - start
        pf = w.fake / "pids.txt"
        assert pf.exists(), "the fake pass never started its child"
        pids = [int(x) for x in pf.read_text(encoding="utf-8").split()]
        assert len(pids) == 2
        assert rc == 124, text
        assert "time limit" in text.lower()
        assert elapsed < 60
        deadline = time.time() + 10
        while any(alive(p) for p in pids) and time.time() < deadline:
            time.sleep(0.2)
        assert [p for p in pids if alive(p)] == [], "orphans survived the time limit"
        assert not w.lock.exists()
    finally:
        for p in pids:
            if alive(p):
                kill_tree(p)


def test_an_expired_sign_in_has_its_own_exit_code_and_one_line(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    rc, text = w.once(mode="auth")
    assert rc == 3, text
    assert len([ln for ln in text.splitlines() if "sign in again" in ln.lower()]) == 1
    assert not w.lock.exists()


def test_the_early_sign_in_warning_is_not_a_failure(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    rc, text = w.once(mode="authwarn")
    assert rc == 0, text
    assert "sign in again" not in text.lower()


def test_a_pass_with_no_output_gets_a_warning_line(tmp_path: Path) -> None:
    w = ready_world(tmp_path)
    rc, text = w.once(mode="silent")
    assert rc == 0, text
    assert "no output" in text.lower()
    rc2, text2 = w.once(mode="ok")
    assert rc2 == 0 and "no output" not in text2.lower()


# --- criterion 2: scheduler entries through dry runs ---


def files(out: str) -> dict[str, str]:
    """`# file: <path>` blocks of a dry-run output, by path."""
    found: dict[str, str] = {}
    current: str | None = None
    for ln in out.splitlines():
        m = re.match(r"#\s*file:\s*(.+?)\s*$", ln)
        if m:
            current = m.group(1)
            found[current] = ""
        elif current is not None:
            found[current] += ln + "\n"
    return found


def install(w: World, os_name: str | None, *extra: str) -> tuple[int, str]:
    argv = ["runner", "install", "--dry-run", "--repo-dir", str(w.repo_dir)]
    if os_name:
        argv += ["--os", os_name]
    return w.run(*argv, *extra)


def untouched(w: World) -> None:
    assert list(w.home.iterdir()) == [], "a dry run writes nothing"
    assert not (w.fake / "schtasks-calls.jsonl").exists(), "a dry run calls no scheduler tool"


def test_install_dry_run_windows_prints_a_schtasks_create(tmp_path: Path) -> None:
    w = World(tmp_path)
    rc, text = install(w, "windows", "--every", "45")
    assert rc == 0, text
    assert re.search(r"schtasks", text, re.I) and re.search(r"/create", text, re.I)
    assert re.search(r"/tn\s+\"?FactoryRunner\b", text, re.I)
    assert re.search(r"/sc\s+minute", text, re.I) and re.search(r"/mo\s+45\b", text, re.I)
    assert re.search(r"/tr\b", text, re.I) and re.search(r"runner\s+once", text)
    assert REPO_DIR_NAME in text
    untouched(w)


def test_install_dry_run_macos_prints_a_launchd_plist(tmp_path: Path) -> None:
    w = World(tmp_path)
    rc, text = install(w, "macos", "--every", "20")
    assert rc == 0, text
    found = files(text)
    assert len(found) == 1
    path, content = next(iter(found.items()))
    assert path.endswith("dev.factory.runner.plist")
    plist = plistlib.loads(content.strip().encode("utf-8"))
    assert plist["Label"] == "dev.factory.runner"
    assert plist["StartInterval"] == 20 * 60
    args = plist["ProgramArguments"]
    assert "runner" in args and args.index("once") == args.index("runner") + 1
    assert any("factory" in a for a in args)
    assert REPO_DIR_NAME in " ".join(args)
    untouched(w)


def test_install_dry_run_linux_prints_a_systemd_service_and_timer(tmp_path: Path) -> None:
    w = World(tmp_path)
    rc, text = install(w, "linux", "--every", "15")
    assert rc == 0, text
    found = files(text)
    by_name = {Path(p.replace("\\", "/")).name: c for p, c in found.items()}
    assert set(by_name) == {"factory-runner.service", "factory-runner.timer"}

    def parse(content: str) -> ConfigParser:
        cp = ConfigParser(strict=False, interpolation=None, delimiters=("=",))
        cp.optionxform = str  # type: ignore[assignment,method-assign]
        cp.read_string(content)
        return cp

    svc = parse(by_name["factory-runner.service"])
    assert svc["Service"]["Type"] == "oneshot"
    exec_start = svc["Service"]["ExecStart"]
    assert "factory" in exec_start and re.search(r"runner\s+once", exec_start)
    assert REPO_DIR_NAME in by_name["factory-runner.service"]
    timer = parse(by_name["factory-runner.timer"])
    assert timer["Timer"]["OnUnitActiveSec"] == "15min"
    assert timer["Timer"]["OnBootSec"].strip()
    assert timer["Install"]["WantedBy"] == "timers.target"
    untouched(w)


def test_install_defaults_to_thirty_minutes_and_this_machine(tmp_path: Path) -> None:
    w = World(tmp_path)
    rc, text = install(w, None)
    assert rc == 0, text
    if sys.platform == "win32":
        assert re.search(r"/mo\s+30\b", text, re.I)
    elif sys.platform == "darwin":
        assert "<integer>1800</integer>" in text
    else:
        assert "OnUnitActiveSec=30min" in text
    untouched(w)


@pytest.mark.parametrize("bad", [["--every", "0"], ["--every", "-5"], ["--os", "beos"]])
def test_install_refuses_bad_arguments(tmp_path: Path, bad: list[str]) -> None:
    w = World(tmp_path)
    argv = ["runner", "install", "--dry-run", "--repo-dir", str(w.repo_dir), *bad]
    rc, text = w.run(*argv)
    assert rc == 2 and bad[0] in text, text
    untouched(w)


@pytest.mark.parametrize(
    ("os_name", "needles"),
    [
        ("windows", [r"schtasks", r"/delete", r"FactoryRunner"]),
        ("macos", [r"dev\.factory\.runner\.plist"]),
        ("linux", [r"factory-runner\.timer", r"factory-runner\.service"]),
    ],
)
def test_uninstall_dry_run_says_what_it_would_remove(
    tmp_path: Path, os_name: str, needles: list[str]
) -> None:
    w = World(tmp_path)
    rc, text = w.run("runner", "uninstall", "--dry-run", "--os", os_name)
    assert rc == 0, text
    for n in needles:
        assert re.search(n, text, re.I), (n, text)
    untouched(w)


@pytest.mark.parametrize("os_name", ["windows", "macos", "linux"])
def test_status_not_installed_on_a_clean_machine(tmp_path: Path, os_name: str) -> None:
    w = World(tmp_path)
    rc, text = w.run("runner", "status", "--os", os_name)
    assert rc == 0, text
    assert lines(text)[0].strip().lower() == "not installed"
    calls = w.fake / "schtasks-calls.jsonl"
    if calls.exists():
        for row in calls.read_text(encoding="utf-8").splitlines():
            low = row.lower()
            assert "/query" in low and "/create" not in low and "/delete" not in low


@pytest.mark.parametrize("os_name", ["windows", "macos", "linux"])
def test_status_installed_when_the_entry_is_there(tmp_path: Path, os_name: str) -> None:
    w = World(tmp_path)
    extra: dict[str, str] = {}
    if os_name == "macos":
        d = w.home / "Library" / "LaunchAgents"
        d.mkdir(parents=True)
        (d / "dev.factory.runner.plist").write_text("<plist/>", encoding="utf-8")
    elif os_name == "linux":
        d = w.home / ".config" / "systemd" / "user"
        d.mkdir(parents=True)
        (d / "factory-runner.timer").write_text("[Timer]\n", encoding="utf-8")
    else:
        extra["FAKE_SCHTASKS_INSTALLED"] = "1"
    rc, text = w.run("runner", "status", "--os", os_name, extra=extra)
    assert rc == 0, text
    assert lines(text)[0].strip().lower() == "installed"


# --- the skill ---


def test_the_run_skill_runs_one_pass_by_loading_the_factory_skill() -> None:
    f = ROOT / "plugin" / "skills" / "run" / "SKILL.md"
    assert f.exists()
    text = f.read_text(encoding="utf-8")
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n(.*)", text, re.S)
    assert m, "frontmatter"
    front, body = m.group(1), m.group(2)
    assert re.search(r"^name:\s*run\s*$", front, re.M)
    assert re.search(r"^description:\s*\S", front, re.M)
    low = body.lower()
    assert "one" in low and "pass" in low and "now" in low
    assert re.search(r"factory:factory|`factory`", body)
