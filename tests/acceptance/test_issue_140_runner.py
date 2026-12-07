"""Issue #140, step 2 (D66): `runner install --agent opencode`, one headless OpenCode pass.

The issue and D66 leave these open. The exam takes the simplest option (for the manager to
record):
  1. `--agent claude|opencode` (default `claude`) on `runner once` and `runner install`. Any
     other value is an argparse error (exit 2, the value named). The claude entries and the
     claude pass stay exactly what the #133 exam pins; claude never switches to cron.
  2. The scheduler entry of an OpenCode runner runs the same wrapper as claude does:
     `... runner once --agent opencode --repo-dir DIR --max-minutes N`. So the lock, the work
     check, the time limit and the process-tree kill of #133 are the one pass wrapper. The
     entry carries `--max-minutes` always (default: any number above 0; `install
     --max-minutes N` sets it, a positive float).
  3. The OpenCode pass is `opencode run --agent manager <prompt>` (OpenCode CLI form
     `opencode run [message..]`, the `manager` primary agent that `export --agent opencode`
     writes, D67). The prompt is one positional argument that names the `factory` skill. The
     working directory is --repo-dir. No `-p`, no shell. Exit codes as #133 (0 done, no work,
     lock held, gh failed or silent with a "no output" line; 1 failed; 124 time limit; the
     whole tree killed). OpenCode has no sign-in exit code in this step.
  4. `opencode` missing from PATH: exit 1, one line naming opencode, lock freed.
  5. Linux scheduler for opencode: a systemd user timer when `systemctl --user` answers
     (the entry has the same file names and `# file:` format as claude: `factory-runner.service`
     and `.timer`, Type=oneshot, OnUnitActiveSec=<every>min), else a cron line
     `*/<every> * * * * <command>` (no `# file:` block, printed as the line). A `systemctl`
     that is missing or fails on `--user` counts as not available.
  6. A real (not dry) cron install reads the current crontab (`crontab -l`; "no crontab" is
     fine), keeps every other line, and leaves exactly one factory line however often it
     runs; it never touches the unit files.
  7. Root: when the effective uid is 0 the install exits 1 with a line containing "root",
     also with --dry-run, writing nothing and calling no scheduler tool. (The exam fakes the
     uid by patching `os.getuid` and `os.geteuid` in the child; nothing runs as root.)
  8. Only Linux: `--agent opencode` with `--os windows|macos` exits 1 with a line naming
     "linux", writing nothing.
  9. No secret value in the entry: the child environment holds token variables; none of their
     values appears in the dry-run output, the written files or the `once` output. The pass
     inherits the environment, so the token reaches OpenCode from there.
 Not in this exam: `uninstall` of a cron entry, schedules longer than 59 minutes in cron, the
 OpenCode permission config (export, step 1), claims (step 3), the live lane (step 4).
"""

import json
import os
import re
import shlex
import time
from configparser import ConfigParser
from pathlib import Path
from typing import Any

import pytest
from test_issue_12_claims import claim_body
from test_issue_133_runner import (
    READY,
    REPO,
    SITECUSTOMIZE,
    World,
    alive,
    dead_pid,
    issue,
    kill_tree,
    lines,
)

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

SECRETS = {
    "GH_TOKEN": "fake-secret-value-gh-0001",
    "GITHUB_TOKEN": "fake-secret-value-github-0002",
    "ANTHROPIC_API_KEY": "fake-secret-value-anthropic-0003",
    "OPENAI_API_KEY": "fake-secret-value-openai-0004",
    "OPENROUTER_API_KEY": "fake-secret-value-openrouter-0005",
}

FAKE_OPENCODE = '''\
import json
import os
import subprocess
import sys
import time

d = os.environ["FAKE_DIR"]
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
with open(os.path.join(d, "opencode-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({
        "argv": sys.argv[1:], "cwd": os.getcwd(),
        "has_token": bool(os.environ.get("GH_TOKEN")),
    }) + "\\n")


def say(text):
    print(text, flush=True)


if mode == "ok":
    say("pass done")
elif mode == "silent":
    pass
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

FAKE_SYSTEMCTL = '''\
import json
import os
import sys

with open(os.path.join(os.environ["FAKE_DIR"], "systemctl-calls.jsonl"), "a",
          encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
if os.environ.get("FAKE_SYSTEMCTL_USER") == "broken" and "--user" in sys.argv[1:]:
    sys.stderr.write("Failed to connect to bus: No medium found\\n")
    sys.exit(1)
'''

FAKE_CRONTAB = '''\
import json
import os
import sys

d = os.environ["FAKE_DIR"]
store = os.path.join(d, "crontab.txt")
args = sys.argv[1:]
with open(os.path.join(d, "crontab-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\\n")
if args == ["-l"]:
    if not os.path.exists(store):
        sys.stderr.write("no crontab for tester\\n")
        sys.exit(1)
    sys.stdout.write(open(store, encoding="utf-8").read())
elif args == ["-"]:
    open(store, "w", encoding="utf-8").write(sys.stdin.read())
elif len(args) == 1 and os.path.isfile(args[0]):
    open(store, "w", encoding="utf-8").write(open(args[0], encoding="utf-8").read())
else:
    sys.stderr.write("fake crontab: unsupported " + " ".join(args) + "\\n")
    sys.exit(2)
'''

UID_PATCH = '''

_uid = os.environ.get("FAKE_UID")
if _uid is not None:
    os.getuid = lambda: int(_uid)
    os.geteuid = lambda: int(os.environ.get("FAKE_EUID", _uid))
'''

MUTATING = ("enable", "start", "stop", "restart", "reload", "daemon-reload", "disable", "link")


class OWorld(World):
    """The #133 world plus a fake opencode, systemctl and crontab, and a fake uid (1000)."""

    def __init__(self, base: Path, issues: dict[str, dict[str, Any]] | None = None,
                 prs: list[dict[str, Any]] | None = None, *, opencode: bool = True,
                 systemctl: str = "ok") -> None:
        super().__init__(base, issues, prs)
        self.systemctl = systemctl
        mapping = {n: str(self.fake / (n + ".py")) for n in ("gh", "claude", "schtasks")}
        scripts = {"opencode": FAKE_OPENCODE, "systemctl": FAKE_SYSTEMCTL,
                   "crontab": FAKE_CRONTAB}
        for name, text in scripts.items():
            (self.fake / (name + ".py")).write_text(text, encoding="utf-8")
        if opencode:
            mapping["opencode"] = str(self.fake / "opencode.py")
        if systemctl != "absent":
            mapping["systemctl"] = str(self.fake / "systemctl.py")
        mapping["crontab"] = str(self.fake / "crontab.py")
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(mapping=mapping) + UID_PATCH, encoding="utf-8"
        )
        self.bare = base / "bare-path"
        self.bare.mkdir()

    def env(self, mode: str = "ok", **extra: str) -> dict[str, str]:
        extra.setdefault("FAKE_UID", "1000")
        if self.systemctl == "broken":
            extra.setdefault("FAKE_SYSTEMCTL_USER", "broken")
        for k, v in SECRETS.items():
            extra.setdefault(k, v)
        return super().env(mode, **extra)

    def calls(self, name: str) -> list[Any]:
        f = self.fake / (name + "-calls.jsonl")
        if not f.exists():
            return []
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x]

    def opencode_calls(self) -> list[dict[str, Any]]:
        return list(self.calls("opencode"))

    def install(self, *extra: str, agent: str | None = "opencode", dry: bool = True,
                os_name: str | None = "linux", env_extra: dict[str, str] | None = None
                ) -> tuple[int, str]:
        argv = ["runner", "install", "--repo-dir", str(self.repo_dir)]
        if dry:
            argv.append("--dry-run")
        if os_name:
            argv += ["--os", os_name]
        if agent:
            argv += ["--agent", agent]
        extra_env = {"PATH": str(self.bare), **(env_extra or {})}
        return self.run(*argv, *extra, extra=extra_env)

    def oncex(self, *more: str, mode: str = "ok", log: str = "out.txt") -> tuple[int, str]:
        return self.once("--agent", "opencode", *more, mode=mode, log=log)


def oready(tmp_path: Path, **kw: Any) -> OWorld:
    return OWorld(tmp_path, {"5": issue("Ready five", [READY])}, **kw)


def untouched(w: OWorld) -> None:
    assert list(w.home.iterdir()) == [], "nothing is written"
    for argv in w.calls("systemctl"):
        assert not [a for a in argv if a in MUTATING], f"a scheduler call changed state: {argv}"
    assert all(argv == ["-l"] for argv in w.calls("crontab")), "the crontab was changed"
    assert not (w.fake / "crontab.txt").exists()


def parse_unit(content: str) -> ConfigParser:
    cp = ConfigParser(strict=False, interpolation=None, delimiters=("=",))
    cp.optionxform = str  # type: ignore[assignment,method-assign]
    cp.read_string(content)
    return cp


def unit_files(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    current: str | None = None
    for ln in text.splitlines():
        m = re.match(r"#\s*file:\s*(.+?)\s*$", ln)
        if m:
            current = Path(m.group(1).replace("\\", "/")).name
            found[current] = ""
        elif current is not None:
            found[current] += ln + "\n"
    return found


def option_pairs(tokens: list[str]) -> dict[str, str]:
    """`runner once` and the options after it, as a flag to value map."""
    i = tokens.index("runner")
    assert tokens[i + 1] == "once", tokens
    rest = tokens[i + 2:]
    opts: dict[str, str] = {}
    j = 0
    while j < len(rest):
        tok = rest[j]
        if tok.startswith("--") and "=" in tok:
            k, v = tok.split("=", 1)
            opts[k] = v
            j += 1
        elif tok.startswith("--") and j + 1 < len(rest) and not rest[j + 1].startswith("--"):
            opts[tok] = rest[j + 1]
            j += 2
        else:
            j += 1
    return opts


def check_command(tokens: list[str], w: OWorld, minutes: float | None = None) -> None:
    opts = option_pairs(tokens)
    assert opts.get("--agent") == "opencode", tokens
    assert os.path.samefile(opts["--repo-dir"], w.repo_dir), tokens
    limit = float(opts["--max-minutes"])
    assert limit > 0
    if minutes is not None:
        assert limit == minutes
    assert any("factory" in t for t in tokens[: tokens.index("runner")]), "runs factory_tools"


def systemd_exec(text: str) -> tuple[ConfigParser, ConfigParser, list[str]]:
    by_name = unit_files(text)
    assert set(by_name) == {"factory-runner.service", "factory-runner.timer"}, text
    svc = parse_unit(by_name["factory-runner.service"])
    timer = parse_unit(by_name["factory-runner.timer"])
    return svc, timer, shlex.split(svc["Service"]["ExecStart"])


def cron_line(text: str) -> str:
    found = [
        ln for ln in text.splitlines()
        if ln.strip() and not ln.lstrip().startswith("#") and "runner" in ln
        and re.match(r"^\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S", ln)
    ]
    assert len(found) == 1, f"expected one cron line in:\n{text}"
    return found[0]


def cron_command(line: str) -> tuple[str, list[str]]:
    fields = line.split(None, 5)
    return " ".join(fields[:5]), shlex.split(fields[5])


# --- the option exists, unknown agents are refused ---


@pytest.mark.parametrize("sub", ["once", "install"])
def test_agent_option_is_listed_with_opencode(tmp_path: Path, sub: str) -> None:
    w = OWorld(tmp_path)
    rc, text = w.run("runner", sub, "--help")
    assert rc == 0, text
    assert "--agent" in text and "opencode" in text and "claude" in text


@pytest.mark.parametrize("sub", ["once", "install"])
def test_an_unknown_agent_is_refused_and_nothing_starts(tmp_path: Path, sub: str) -> None:
    w = oready(tmp_path)
    argv = ["runner", sub, "--agent", "gemini", "--repo-dir", str(w.repo_dir)]
    if sub == "once":
        argv += ["--repo", REPO, "--lock", str(w.lock)]
    else:
        argv += ["--dry-run", "--os", "linux"]
    rc, text = w.run(*argv)
    assert rc == 2 and "gemini" in text and "invalid choice" in text, text
    assert w.opencode_calls() == [] and w.claude_calls() == []
    untouched(w)


@pytest.mark.parametrize("bad", ["0", "-5", "abc"])
def test_install_refuses_a_bad_time_limit(tmp_path: Path, bad: str) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install("--max-minutes", "45")
    assert rc == 0, text
    rc, text = w.install("--max-minutes", bad)
    assert rc == 2 and "--max-minutes" in text, text
    untouched(w)


# --- one headless OpenCode pass ---


def test_a_ready_issue_starts_one_headless_opencode_pass(tmp_path: Path) -> None:
    w = oready(tmp_path)
    rc, text = w.oncex()
    assert rc == 0, text
    assert w.claude_calls() == [], "the opencode runner never starts claude"
    calls = w.opencode_calls()
    assert len(calls) == 1
    argv = calls[0]["argv"]
    assert argv[0] == "run", argv
    assert "-p" not in argv
    assert "--agent" in argv and argv[argv.index("--agent") + 1] == "manager", argv
    prompts = [a for a in argv[1:] if not a.startswith("-") and a != "manager"]
    assert len(prompts) == 1 and len(prompts[0]) > 40 and "factory" in prompts[0], argv
    assert os.path.samefile(calls[0]["cwd"], w.repo_dir)
    assert calls[0]["has_token"] is True, "the token reaches the pass through the environment"
    assert w.gh_calls() and all("-R" in c or "--repo" in c for c in w.gh_calls())
    assert not w.lock.exists(), "the lock is released when the pass ends"
    for value in SECRETS.values():
        assert value not in text
    log = w.lock.parent / "runner.log"
    if log.exists():
        for value in SECRETS.values():
            assert value not in log.read_text(encoding="utf-8")


def test_an_open_f_branch_pull_request_alone_is_work_for_opencode(tmp_path: Path) -> None:
    w = OWorld(tmp_path, prs=[{"number": 9, "head": "f/9-x"}])
    rc, text = w.oncex()
    assert rc == 0, text
    assert len(w.opencode_calls()) == 1


@pytest.mark.parametrize("case", ["empty", "claimed"])
def test_without_work_no_opencode_pass_starts(tmp_path: Path, case: str) -> None:
    worlds: dict[str, dict[str, Any]] = {
        "empty": {},
        "claimed": {"issues": {"5": issue("Ready", [READY, "status:in-progress"], [{
            "id": 11, "body": claim_body("lf-x1", "f/5-x"),
            "url": "https://github.com/" + REPO + "/issues/5#issuecomment-11",
        }])}},
    }
    w = OWorld(tmp_path, **worlds[case])
    rc, text = w.oncex()
    assert rc == 0, text
    assert w.opencode_calls() == [] and w.claude_calls() == []
    out = lines(text)
    assert len(out) == 1 and "no work" in out[0].lower(), text


def test_gh_failure_skips_the_opencode_pass(tmp_path: Path) -> None:
    w = oready(tmp_path)
    w.set_gh(fail=True)
    rc, text = w.oncex()
    assert rc == 0, text
    assert w.opencode_calls() == []
    assert "gh" in text.lower()


def test_a_lock_held_by_a_live_pass_stops_the_opencode_pass(tmp_path: Path) -> None:
    w = oready(tmp_path)
    w.lock.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    rc, text = w.oncex()
    assert rc == 0, text
    assert w.opencode_calls() == []
    assert "another pass is running" in text.lower()


def test_two_concurrent_opencode_runs_start_exactly_one_pass(tmp_path: Path) -> None:
    w = oready(tmp_path)
    first = w.start("runner", "once", "--agent", "opencode", "--repo", REPO,
                    "--repo-dir", str(w.repo_dir), "--lock", str(w.lock),
                    "--max-minutes", "5", mode="hold", log="first.txt")
    try:
        deadline = time.time() + 60
        while not (w.fake / "started").exists() and time.time() < deadline:
            time.sleep(0.1)
        assert (w.fake / "started").exists(), "the first pass never started"
        rc, text = w.oncex(log="second.txt")
        assert rc == 0, text
        assert "another pass is running" in text.lower()
        assert len(w.opencode_calls()) == 1
    finally:
        (w.fake / "release").write_text("go", encoding="utf-8")
    assert first.wait(timeout=60) == 0
    assert len(w.opencode_calls()) == 1
    assert not w.lock.exists()


def test_a_stale_lock_is_taken_over_by_the_opencode_runner(tmp_path: Path) -> None:
    w = oready(tmp_path)
    w.lock.write_text(str(dead_pid()) + "\n", encoding="utf-8")
    rc, text = w.oncex()
    assert rc == 0, text
    assert len(w.opencode_calls()) == 1
    assert not w.lock.exists()


def test_the_time_limit_kills_the_opencode_pass_and_everything_it_started(
    tmp_path: Path,
) -> None:
    w = oready(tmp_path)
    pids: list[int] = []
    start = time.time()
    try:
        rc, text = w.oncex("--max-minutes", "0.05", mode="tree")
        elapsed = time.time() - start
        pf = w.fake / "pids.txt"
        assert pf.exists(), "the fake pass never started its child"
        pids = [int(x) for x in pf.read_text(encoding="utf-8").split()]
        assert len(pids) == 2
        assert rc == 124, text
        assert len(w.opencode_calls()) == 1 and w.claude_calls() == []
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


def test_a_failed_opencode_pass_reports_its_exit_code(tmp_path: Path) -> None:
    w = oready(tmp_path)
    rc, text = w.oncex(mode="fail")
    assert rc == 1, text
    assert len(w.opencode_calls()) == 1 and w.claude_calls() == []
    assert re.search(r"pass failed.*\b7\b", text, re.I), text
    assert not w.lock.exists()


def test_a_silent_opencode_pass_gets_a_no_output_line(tmp_path: Path) -> None:
    w = oready(tmp_path)
    rc, text = w.oncex(mode="silent")
    assert rc == 0, text
    assert len(w.opencode_calls()) == 1 and w.claude_calls() == []
    assert "no output" in text.lower()


def test_a_missing_opencode_binary_is_one_clear_failure(tmp_path: Path) -> None:
    w = oready(tmp_path, opencode=False)
    rc, text = w.run("runner", "once", "--agent", "opencode", "--repo", REPO,
                     "--repo-dir", str(w.repo_dir), "--lock", str(w.lock),
                     "--max-minutes", "5", extra={"PATH": str(w.bare)})
    assert rc == 1, text
    assert "opencode" in text.lower()
    assert w.claude_calls() == []
    assert not w.lock.exists()


# --- the claude default does not change ---


def test_once_defaults_to_claude(tmp_path: Path) -> None:
    w = oready(tmp_path)
    rc, text = w.once()
    assert rc == 0, text
    assert len(w.claude_calls()) == 1 and w.opencode_calls() == []


def test_once_with_agent_claude_runs_claude(tmp_path: Path) -> None:
    w = oready(tmp_path)
    rc, text = w.once("--agent", "claude")
    assert rc == 0, text
    assert len(w.claude_calls()) == 1 and w.opencode_calls() == []
    argv = w.claude_calls()[0]["argv"]
    assert argv[0] == "-p" and "factory:factory" in argv[1]


@pytest.mark.parametrize("os_name", ["linux", "macos", "windows"])
def test_install_without_agent_is_the_claude_entry(tmp_path: Path, os_name: str) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install(agent=None, os_name=os_name)
    assert rc == 0, text
    assert "opencode" not in text.lower() and "crontab" not in text.lower()
    rc2, same = w.install(agent="claude", os_name=os_name)
    assert rc2 == 0 and same == text, "--agent claude is the default, byte for byte"
    untouched(w)


def test_the_claude_linux_entry_stays_a_systemd_timer_without_systemctl(
    tmp_path: Path,
) -> None:
    w = OWorld(tmp_path, systemctl="absent")
    rc, text = w.install(agent=None)
    assert rc == 0, text
    assert set(unit_files(text)) == {"factory-runner.service", "factory-runner.timer"}
    assert not [ln for ln in text.splitlines() if re.match(r"^[*/\d]+\s+[*/\d]+\s+\*", ln)]


# --- the OpenCode scheduler entry on Linux ---


def test_dry_run_prints_a_systemd_user_timer_for_opencode(tmp_path: Path) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install("--every", "15")
    assert rc == 0, text
    svc, timer, exec_tokens = systemd_exec(text)
    assert svc["Service"]["Type"] == "oneshot"
    check_command(exec_tokens, w)
    assert os.path.samefile(svc["Service"]["WorkingDirectory"], w.repo_dir)
    assert timer["Timer"]["OnUnitActiveSec"] == "15min"
    assert timer["Timer"]["OnBootSec"].strip()
    assert timer["Install"]["WantedBy"] == "timers.target"
    assert "claude" not in text.lower()
    untouched(w)


def test_the_time_limit_and_interval_have_defaults_and_options(tmp_path: Path) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install()
    assert rc == 0, text
    _, timer, exec_tokens = systemd_exec(text)
    assert timer["Timer"]["OnUnitActiveSec"] == "30min"
    check_command(exec_tokens, w)
    rc, text = w.install("--max-minutes", "45")
    assert rc == 0, text
    check_command(systemd_exec(text)[2], w, 45.0)
    untouched(w)


@pytest.mark.parametrize("systemctl", ["absent", "broken"])
def test_without_a_usable_systemd_user_manager_the_entry_is_a_cron_line(
    tmp_path: Path, systemctl: str
) -> None:
    w = OWorld(tmp_path, systemctl=systemctl)
    rc, text = w.install("--every", "15", "--max-minutes", "50")
    assert rc == 0, text
    assert unit_files(text) == {}, "no unit file when cron is the scheduler"
    when, tokens = cron_command(cron_line(text))
    assert when == "*/15 * * * *"
    check_command(tokens, w, 50.0)
    untouched(w)


def test_the_cron_line_defaults_to_thirty_minutes(tmp_path: Path) -> None:
    w = OWorld(tmp_path, systemctl="absent")
    rc, text = w.install()
    assert rc == 0, text
    when, tokens = cron_command(cron_line(text))
    assert when == "*/30 * * * *"
    check_command(tokens, w)
    untouched(w)


def test_a_usable_systemctl_means_no_cron_line(tmp_path: Path) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install()
    assert rc == 0, text
    assert set(unit_files(text)) == {"factory-runner.service", "factory-runner.timer"}
    assert "--agent opencode" in text or "--agent=opencode" in text
    assert not [ln for ln in text.splitlines() if re.match(r"^\*/\d+\s", ln)]
    assert w.calls("crontab") == []


def test_a_real_install_writes_the_units_and_enables_the_timer(tmp_path: Path) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install("--every", "20", dry=False)
    assert rc == 0, text
    unit_dir = w.home / ".config" / "systemd" / "user"
    svc = parse_unit((unit_dir / "factory-runner.service").read_text(encoding="utf-8"))
    timer = parse_unit((unit_dir / "factory-runner.timer").read_text(encoding="utf-8"))
    check_command(shlex.split(svc["Service"]["ExecStart"]), w)
    assert timer["Timer"]["OnUnitActiveSec"] == "20min"
    enabled = [c for c in w.calls("systemctl") if "enable" in c]
    assert len(enabled) == 1
    assert "--user" in enabled[0] and "factory-runner.timer" in enabled[0]
    assert "--now" in enabled[0]
    assert w.calls("crontab") == []


@pytest.mark.parametrize("seeded", [True, False])
def test_a_real_cron_install_keeps_other_lines_and_adds_one(tmp_path: Path, seeded: bool) -> None:
    w = OWorld(tmp_path, systemctl="absent")
    other = "0 3 * * * /usr/local/bin/nightly-backup"
    if seeded:
        (w.fake / "crontab.txt").write_text("# mine\n" + other + "\n", encoding="utf-8")
    for _ in range(2):
        rc, text = w.install("--every", "10", dry=False)
        assert rc == 0, text
    stored = (w.fake / "crontab.txt").read_text(encoding="utf-8")
    if seeded:
        assert "# mine" in stored and other in stored
    when, tokens = cron_command(cron_line(stored))
    assert when == "*/10 * * * *"
    check_command(tokens, w)
    assert not (w.home / ".config" / "systemd").exists()
    assert not [c for c in w.calls("systemctl") if [a for a in c if a in MUTATING]]


@pytest.mark.parametrize("seeded", [True, False])
def test_a_real_cron_install_with_another_interval_leaves_one_factory_line(
    tmp_path: Path, seeded: bool
) -> None:
    w = OWorld(tmp_path, systemctl="absent")
    other = "0 3 * * * /usr/local/bin/nightly-backup"
    if seeded:
        (w.fake / "crontab.txt").write_text("# mine\n" + other + "\n", encoding="utf-8")
    for every in ("10", "20", "5"):
        rc, text = w.install("--every", every, dry=False)
        assert rc == 0, text
        stored = (w.fake / "crontab.txt").read_text(encoding="utf-8")
        when, tokens = cron_command(cron_line(stored))  # exactly one factory line
        assert when == f"*/{every} * * * *"
        check_command(tokens, w)
        assert len(re.findall(r"runner\s+once", stored)) == 1, stored
        if seeded:
            assert "# mine" in stored and other in stored


# --- least privilege: root, Linux only, no secret ---


@pytest.mark.parametrize("ids", [("0", "0"), ("1000", "0")])
@pytest.mark.parametrize("dry", [True, False])
@pytest.mark.parametrize("systemctl", ["ok", "absent"])
def test_installing_as_root_is_refused_and_writes_nothing(
    tmp_path: Path, ids: tuple[str, str], dry: bool, systemctl: str
) -> None:
    w = OWorld(tmp_path, systemctl=systemctl)
    rc, text = w.install(dry=dry, env_extra={"FAKE_UID": ids[0], "FAKE_EUID": ids[1]})
    assert rc == 1, text
    assert re.search(r"\broot\b", text, re.I), text
    assert "factory-runner" not in text.replace("root", ""), "no entry is printed"
    assert not re.search(r"runner\s+once", text), "no entry is printed"
    untouched(w)


def test_a_normal_user_is_not_refused(tmp_path: Path) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install(env_extra={"FAKE_UID": "1001"})
    assert rc == 0, text
    assert "opencode" in text
    assert not re.search(r"\broot\b", text, re.I)


@pytest.mark.parametrize("os_name", ["macos", "windows"])
def test_opencode_is_linux_only(tmp_path: Path, os_name: str) -> None:
    w = OWorld(tmp_path)
    rc, text = w.install(os_name=os_name)
    assert rc == 1, text
    assert "linux" in text.lower()
    assert not re.search(r"runner\s+once", text)
    untouched(w)


@pytest.mark.parametrize("systemctl", ["ok", "absent"])
@pytest.mark.parametrize("dry", [True, False])
def test_no_secret_value_reaches_the_entry(tmp_path: Path, systemctl: str, dry: bool) -> None:
    w = OWorld(tmp_path, systemctl=systemctl)
    rc, text = w.install(dry=dry)
    assert rc == 0, text
    written = [text]
    for root in (w.home, w.fake / "crontab.txt"):
        paths = [root] if root.is_file() else sorted(root.rglob("*")) if root.exists() else []
        written += [p.read_text(encoding="utf-8", errors="replace") for p in paths if p.is_file()]
    blob = "\n".join(written)
    assert "opencode" in blob, "the entry for opencode was produced"
    for name, value in SECRETS.items():
        assert value not in blob, f"the value of {name} leaked into the entry"
    assert not re.search(r"ghp_|github_pat_|sk-[A-Za-z0-9]{8}", blob)

