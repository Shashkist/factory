"""Issue #464 (decision D165): claim hooks, a connected repository's own claim commands.

Contract under test, all through `python -m factory_tools` (the `factory-tools` command line):

  key         optional top-level `claim_hooks` in `.factory/factory.yaml` with the optional string
              keys `claim`, `heartbeat`, `release`, `status`; another key, an empty or a
              non-string value, or an unknown placeholder is a `profile check` problem on the
              path `claim_hooks.<key>` (exit 1). The loader never runs a hook.
  command     split with POSIX shlex rules FIRST, then `{issue}`, `{session}`, `{branch}`,
              `{worktree}`, `{step}`, `{reason}` filled into each argument; run without a shell, in
              the repository clone (the profile's root); a value the command does not have is the
              empty string; `{worktree}` defaults to the working directory.
  claim       runs after the Factory's own claim comment is posted; a non-zero exit or a command
              that cannot start: the Factory withdraws its own comment, one line, exit 1.
  heartbeat   run after the Factory's own step; failure: one stderr line
  release     `claim hook <name> failed: exit <n>`; exit code and claim unchanged.
  status      `pick` runs it per candidate issue before listing it: exit 0 keeps the issue, exit 1
              leaves it out, any other exit or a start failure leaves it out with one stderr line.

The hooks are small Python scripts the test writes; they are started with the interpreter's POSIX
path in single quotes, so the same profile text works on Linux and on Windows. The 60 s hook
timeout is not exercised (no case sleeps).
"""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_12_claims import FACTORY, SITECUSTOMIZE, World
from test_issue_141_pick_order import READY, issue
from test_issue_141_pick_order import World as PickBase

pytestmark = pytest.mark.xdist_group("process-trees")

FAKE_HOOKS = Path(__file__).resolve().parent / "fake_gh_claim_hooks.py"
EXE = Path(sys.executable).as_posix()
DOC = ROOT / "docs" / "profile.md"
E_SIGN_LINE = (
    "python scripts/issue_lock.py claim {issue} --session {session} --branch {branch}"
    " --worktree {worktree} --step '{step}'"
)
NAMES = ["claim", "heartbeat", "release", "status"]
PLACEHOLDERS = ["{issue}", "{session}", "{branch}", "{worktree}", "{step}", "{reason}"]
WEIRD_STEP = "it's \"quoted\" ; echo pwned && $HOME `id` (two  spaces)"
WORKTREE = "/tmp/work trees/f-5"

HOOK_SCRIPT = '''\
import json
import os
import re
import sys
from pathlib import Path

cfg = json.loads(Path(__file__).with_name("hook_cfg.json").read_text(encoding="utf-8"))
live = released = -1
try:
    state = json.loads(Path(cfg["state"]).read_text(encoding="utf-8"))
    live = released = 0
    for repo in state["repos"].values():
        for item in repo["issues"].values():
            for c in item.get("comments", []):
                m = re.search(r"<!-- pulsesign-issue-claim\\n(.*?)\\n-->", c["body"], re.S)
                if m:
                    if "released" in json.loads(m.group(1)):
                        released += 1
                    else:
                        live += 1
except Exception:
    pass
with open(cfg["log"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                        "live": live, "released": released}) + "\\n")
codes = cfg["exit"]
name = sys.argv[1]
issue = sys.argv[2] if len(sys.argv) > 2 else ""
sys.exit(codes.get(name + ":" + issue, codes.get(name, 0)))
'''


def quote(text: str) -> str:
    return "'" + text + "'"


class Hooks:
    """A hook script that logs each call (arguments, working directory, claim comments seen)
    and exits with a code chosen per hook name (`claim`) or per name and issue (`status:30`)."""

    def __init__(self, base: Path, state: Path, name: str = "hooks") -> None:
        self.dir = base / name
        self.dir.mkdir()
        self.script = self.dir / "hook.py"
        self.script.write_text(HOOK_SCRIPT, encoding="utf-8")
        self.log = self.dir / "log.jsonl"
        self.state = state
        self.codes({})

    def codes(self, codes: dict[str, int]) -> None:
        (self.dir / "hook_cfg.json").write_text(
            json.dumps({"log": str(self.log), "state": str(self.state), "exit": codes}),
            encoding="utf-8",
        )

    def cmd(self, name: str, *template: str) -> str:
        """A hook command template: `<python> <script> <name> <template arguments>`."""
        return " ".join([quote(EXE), quote(self.script.as_posix()), name, *template])

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines() if x]


def profile_text(hooks: dict[str, Any] | None) -> str:
    text = 'methodology: "0.1"\n'
    if hooks is not None:
        text += "claim_hooks:\n" + "".join(f"  {k}: {json.dumps(v)}\n" for k, v in hooks.items())
    return text


def write_profile(clone: Path, text: str) -> Path:
    path = clone / ".factory" / "factory.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def sole(calls: list[dict[str, Any]]) -> dict[str, Any]:
    assert len(calls) == 1, "expected exactly one hook call, got " + repr(calls)
    return calls[0]


def lines(*streams: str) -> list[str]:
    return [ln for s in streams for ln in s.splitlines() if ln.strip()]


def same_dir(a: str, b: Path) -> bool:
    return os.path.exists(a) and os.path.samefile(a, b)


def claim_payloads(bodies: list[str]) -> list[dict[str, Any]]:
    out = []
    for body in bodies:
        m = re.search(r"<!-- pulsesign-issue-claim\n(.*?)\n-->", body, re.S)
        if m:
            out.append(json.loads(m.group(1)))
    return out


class HookWorld(World):
    """The claims world of issue #12, with the clone at `cwd` and a hook script wired in."""

    def __init__(self, base: Path) -> None:
        super().__init__(base)
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE_HOOKS)), encoding="utf-8"
        )
        self.hooks = Hooks(base, self.state_path)

    def profile(self, hooks: dict[str, Any] | None) -> None:
        write_profile(self.cwd, profile_text(hooks))

    def live(self, session: str = "sess-a") -> list[dict[str, Any]]:
        return [
            p
            for p in claim_payloads(self.comments(FACTORY))
            if "released" not in p and p.get("session") == session
        ]

    def released(self) -> list[dict[str, Any]]:
        return [p for p in claim_payloads(self.comments(FACTORY)) if "released" in p]

    def labels(self) -> list[str]:
        labels: list[str] = self.state()["repos"][FACTORY]["issues"]["5"]["labels"]
        return labels

    def add_human_comment(self) -> None:
        s = self.state()
        s["repos"][FACTORY]["issues"]["5"]["comments"].append(
            {"id": 900, "body": "please take this one soon", "url": "https://example.test/c/900"}
        )
        self.state_path.write_text(json.dumps(s), encoding="utf-8")

    def sub(
        self, command: str, *extra: str, repo: str = FACTORY
    ) -> subprocess.CompletedProcess[str]:
        return self.run(command, "5", "--session", "sess-a", "--repo", repo, *extra)

    def claim_a(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return self.sub("claim", "--branch", "f/5-x", *extra)


@pytest.fixture
def world(tmp_path: Path) -> HookWorld:
    return HookWorld(tmp_path)


# --- criterion 1: the key, the placeholders, no shell, the clone ----------------------------


def test_claim_runs_its_hook_with_every_placeholder_filled_per_argument(world: HookWorld) -> None:
    world.profile({
        "claim": world.hooks.cmd(
            "claim", "{issue}", "{session}", "--branch={branch}", "{worktree}", "--step",
            "'{step}'", "{reason}",
        )
    })
    r = world.claim_a("--worktree", WORKTREE, "--step", WEIRD_STEP)
    assert r.returncode == 0, r.stderr
    call = sole(world.hooks.calls())
    # `{reason}` is empty on `claim` (no --reason): one empty argument, not a missing one.
    assert call["argv"] == [
        "claim", "5", "sess-a", "--branch=f/5-x", WORKTREE, "--step", WEIRD_STEP, "",
    ]


def test_a_step_with_quotes_spaces_and_semicolons_is_one_argument_without_a_shell(
    world: HookWorld,
) -> None:
    # The e-sign shape: the placeholder inside single quotes in the template.
    world.profile({"claim": world.hooks.cmd("claim", "--step", "'{step}'", "--again={step}")})
    r = world.claim_a("--step", WEIRD_STEP)
    assert r.returncode == 0, r.stderr
    call = sole(world.hooks.calls())
    assert call["argv"] == ["claim", "--step", WEIRD_STEP, "--again=" + WEIRD_STEP]


def test_the_hook_runs_in_the_repository_clone(world: HookWorld, tmp_path: Path) -> None:
    other = tmp_path / "elsewhere"
    other.mkdir()
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    r = world.run(
        "claim", "5", "--session", "sess-a", "--branch", "f/5-x", "--repo", FACTORY,
        cwd=world.cwd,
    )
    assert r.returncode == 0, r.stderr
    call = sole(world.hooks.calls())
    assert same_dir(call["cwd"], world.cwd)


def test_worktree_defaults_to_the_working_directory(world: HookWorld) -> None:
    world.profile({"claim": world.hooks.cmd("claim", "{worktree}")})
    r = world.claim_a()
    assert r.returncode == 0, r.stderr
    call = sole(world.hooks.calls())
    assert same_dir(call["argv"][1], world.cwd)


def test_claim_hook_sees_the_factorys_own_claim_comment_already_posted(world: HookWorld) -> None:
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    assert world.claim_a().returncode == 0
    call = sole(world.hooks.calls())
    assert call["live"] == 1, "the hook ran before the Factory's own claim comment was posted"


def test_claim_does_not_run_other_hooks_and_a_claim_succeeds_when_its_hook_does(
    world: HookWorld,
) -> None:
    world.profile({
        "claim": world.hooks.cmd("claim", "{issue}"),
        "heartbeat": world.hooks.cmd("heartbeat", "{issue}"),
        "release": world.hooks.cmd("release", "{issue}"),
        "status": world.hooks.cmd("status", "{issue}"),
    })
    r = world.claim_a()
    assert r.returncode == 0, r.stderr
    assert [c["argv"][0] for c in world.hooks.calls()] == ["claim"]
    assert len(world.live()) == 1
    assert "status:in-progress" in world.labels()


def test_heartbeat_hook_gets_issue_session_step_worktree_and_an_empty_reason(
    world: HookWorld,
) -> None:
    assert world.claim_a().returncode == 0
    world.profile({
        "heartbeat": world.hooks.cmd(
            "heartbeat", "{issue}", "{session}", "'{step}'", "{worktree}", "{reason}"
        )
    })
    r = world.sub("heartbeat", "--step", WEIRD_STEP, "--worktree", WORKTREE)
    assert r.returncode == 0, r.stderr
    call = sole(world.hooks.calls())
    assert call["argv"] == ["heartbeat", "5", "sess-a", WEIRD_STEP, WORKTREE, ""]
    assert same_dir(call["cwd"], world.cwd)


def test_heartbeat_takes_a_worktree_argument_like_claim(world: HookWorld) -> None:
    for command in ("claim", "heartbeat"):
        r = world.run(command, "--help")
        assert r.returncode == 0, r.stderr
        assert "--worktree" in r.stdout, command


def test_heartbeat_worktree_defaults_to_the_working_directory(world: HookWorld) -> None:
    assert world.claim_a().returncode == 0
    world.profile({"heartbeat": world.hooks.cmd("heartbeat", "{worktree}")})
    assert world.sub("heartbeat", "--step", "x").returncode == 0
    call = sole(world.hooks.calls())
    assert same_dir(call["argv"][1], world.cwd)


def test_release_hook_gets_issue_session_and_reason_after_the_release_is_written(
    world: HookWorld,
) -> None:
    assert world.claim_a().returncode == 0
    world.profile({
        "release": world.hooks.cmd("release", "{issue}", "{session}", "'{reason}'", "{step}")
    })
    r = world.sub("release", "--reason", "all done; shipped \"it\"")
    assert r.returncode == 0, r.stderr
    call = sole(world.hooks.calls())
    assert call["argv"] == ["release", "5", "sess-a", "all done; shipped \"it\"", ""]
    assert same_dir(call["cwd"], world.cwd)
    assert call["released"] >= 1 and call["live"] == 0, "the hook ran before the Factory's release"


def test_a_hook_other_than_the_one_for_the_command_is_not_run(world: HookWorld) -> None:
    assert world.claim_a().returncode == 0
    world.profile({"release": world.hooks.cmd("release", "{issue}")})
    assert world.sub("heartbeat", "--step", "x").returncode == 0
    assert world.hooks.calls() == []


# --- criterion 2: claim hook failure, heartbeat and release hook failure --------------------


@pytest.mark.parametrize("how", ["exit", "cannot-start"])
def test_a_failing_claim_hook_fails_the_claim_in_one_line_and_withdraws_the_comment(
    world: HookWorld, tmp_path: Path, how: str
) -> None:
    world.add_human_comment()
    if how == "exit":
        world.hooks.codes({"claim": 7})
        world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    else:
        missing = (tmp_path / "no such dir" / "tool").as_posix()
        world.profile({"claim": quote(missing) + " {issue}"})
    r = world.claim_a()
    assert r.returncode == 1, r.stdout + r.stderr
    said = lines(r.stdout, r.stderr)
    assert len(said) == 1, said
    assert "claim" in said[0].lower()
    if how == "exit":
        assert "7" in said[0]
    # The Factory's own claim is gone (deleted, or rewritten as a release): nothing live.
    assert world.live() == []
    assert "status:in-progress" not in world.labels()
    # The repository's own comment is left alone.
    assert "please take this one soon" in world.comments(FACTORY)
    # And the issue is free for the next session.
    world.hooks.codes({})
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    other = world.run("claim", "5", "--session", "sess-b", "--branch", "f/5-y", "--repo", FACTORY)
    assert other.returncode == 0, other.stderr


def test_a_refused_claim_does_not_run_the_hook(world: HookWorld) -> None:
    world.seed_claim(FACTORY, 5, "sess-b", "f/5-b", 1)
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    r = world.claim_a()
    assert r.returncode == 1
    assert world.hooks.calls() == []


def test_a_failed_heartbeat_hook_is_one_stderr_line_and_changes_nothing(
    world: HookWorld,
) -> None:
    assert world.claim_a().returncode == 0
    world.hooks.codes({"heartbeat": 5})
    world.profile({"heartbeat": world.hooks.cmd("heartbeat", "{issue}")})
    r = world.sub("heartbeat", "--step", "building")
    assert r.returncode == 0, r.stderr
    said = lines(r.stderr)
    assert len(said) == 1, said
    assert "claim hook heartbeat failed: exit 5" in said[0]
    assert "heartbeat" in r.stdout  # the Factory's own output is as before
    (own,) = world.live()
    assert own["step"] == "building"


def test_a_heartbeat_hook_that_cannot_start_is_one_stderr_line_and_changes_nothing(
    world: HookWorld, tmp_path: Path
) -> None:
    assert world.claim_a().returncode == 0
    missing = (tmp_path / "no such dir" / "tool").as_posix()
    world.profile({"heartbeat": quote(missing) + " {issue}"})
    r = world.sub("heartbeat", "--step", "building")
    assert r.returncode == 0, r.stderr
    said = lines(r.stderr)
    assert len(said) == 1, said
    assert "heartbeat" in said[0]
    (own,) = world.live()
    assert own["step"] == "building"


def test_a_failed_release_hook_is_one_stderr_line_and_the_release_stands(
    world: HookWorld,
) -> None:
    assert world.claim_a().returncode == 0
    world.hooks.codes({"release": 6})
    world.profile({"release": world.hooks.cmd("release", "{issue}")})
    r = world.sub("release", "--reason", "done")
    assert r.returncode == 0, r.stderr
    said = lines(r.stderr)
    assert len(said) == 1, said
    assert "claim hook release failed: exit 6" in said[0]
    assert "released" in r.stdout
    assert world.live() == []
    assert world.released() != []


def test_a_release_hook_that_cannot_start_is_one_stderr_line_and_the_release_stands(
    world: HookWorld, tmp_path: Path
) -> None:
    assert world.claim_a().returncode == 0
    missing = (tmp_path / "no such dir" / "tool").as_posix()
    world.profile({"release": quote(missing) + " {issue}"})
    r = world.sub("release")
    assert r.returncode == 0, r.stderr
    said = lines(r.stderr)
    assert len(said) == 1, said
    assert "release" in said[0]
    assert world.live() == []


def test_a_heartbeat_the_factory_refuses_does_not_run_the_hook(world: HookWorld) -> None:
    world.profile({"heartbeat": world.hooks.cmd("heartbeat", "{issue}")})
    r = world.sub("heartbeat", "--step", "x")  # no claim to beat
    assert r.returncode == 1
    assert world.hooks.calls() == []


# --- criterion 3: pick and the status hook --------------------------------------------------


class PickWorld(PickBase):
    def __init__(self, base: Path, issues: dict[str, dict[str, Any]]) -> None:
        super().__init__(base, {FACTORY: issues})
        self.hooks = Hooks(base, self.state_path)

    def profile(self, hooks: dict[str, Any] | None) -> Path:
        return write_profile(self.cwd, profile_text(hooks))

    def pick_from(self, cwd: Path, *argv: str) -> subprocess.CompletedProcess[str]:
        e = env({"FAKE_GH_STATE": str(self.state_path), "HOME": str(self.home),
                 "USERPROFILE": str(self.home)})
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e.pop("LF_REPOS_FILE", None)
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "pick", *argv],
            cwd=cwd, env=e, capture_output=True, text=True, timeout=120,
        )

    def numbers(self, r: subprocess.CompletedProcess[str]) -> list[str]:
        return [ln.split("\t")[0].split("#")[1] for ln in r.stdout.splitlines()]


def ready_issues(*numbers: int) -> dict[str, dict[str, Any]]:
    return {
        str(n): issue("Issue " + str(n), [READY], created=f"2026-11-{i + 1:02d}T00:00:00Z")
        for i, n in enumerate(numbers)
    }


def test_pick_lists_an_issue_whose_status_hook_exits_0(tmp_path: Path) -> None:
    w = PickWorld(tmp_path, ready_issues(10))
    w.profile({"status": w.hooks.cmd("status", "{issue}")})
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == ["10"]
    assert [c["argv"] for c in w.hooks.calls()] == [["status", "10"]]


def test_pick_leaves_out_an_issue_whose_status_hook_exits_1(tmp_path: Path) -> None:
    w = PickWorld(tmp_path, ready_issues(10, 20, 30))
    w.hooks.codes({"status:20": 1})
    w.profile({"status": w.hooks.cmd("status", "{issue}")})
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == ["10", "30"]


@pytest.mark.parametrize("code", [2, 3, 255])
def test_pick_fails_closed_on_a_status_hook_exiting_other_than_0_or_1(
    tmp_path: Path, code: int
) -> None:
    w = PickWorld(tmp_path, ready_issues(10, 30, 50))
    w.hooks.codes({"status:30": code})
    w.profile({"status": w.hooks.cmd("status", "{issue}")})
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == ["10", "50"]
    said = lines(r.stderr)
    assert len(said) == 1, said
    assert "status" in said[0] and "30" in said[0] and str(code) in said[0]


def test_pick_fails_closed_on_a_status_hook_that_cannot_start(tmp_path: Path) -> None:
    w = PickWorld(tmp_path, ready_issues(10, 30))
    missing = (tmp_path / "no such dir" / "tool").as_posix()
    w.profile({"status": quote(missing) + " {issue}"})
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == []
    said = lines(r.stderr)
    assert len(said) == 2, said  # one line per issue left out
    assert all("status" in x for x in said)


def test_pick_asks_the_status_hook_about_ready_candidates_only(tmp_path: Path) -> None:
    issues = ready_issues(10, 50)
    issues["40"] = issue("Blocked one", ["status:blocked"], created="2026-11-05T00:00:00Z")
    w = PickWorld(tmp_path, issues)
    w.profile({"status": w.hooks.cmd("status", "{issue}", "{session}")})
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    asked = sorted(c["argv"] for c in w.hooks.calls())
    assert asked == [["status", "10", ""], ["status", "50", ""]]
    assert w.numbers(r) == ["10", "50"]


def test_pick_runs_the_status_hook_in_the_clone_of_the_named_profile(tmp_path: Path) -> None:
    w = PickWorld(tmp_path, ready_issues(10))
    prof = w.profile({"status": w.hooks.cmd("status", "{issue}")})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    r = w.pick_from(elsewhere, "--repo", FACTORY, "--profile", str(prof))
    assert r.returncode == 0, r.stderr
    call = sole(w.hooks.calls())
    assert same_dir(call["cwd"], w.cwd)
    assert w.numbers(r) == ["10"]


def test_pick_does_not_run_other_hooks(tmp_path: Path) -> None:
    w = PickWorld(tmp_path, ready_issues(10))
    w.profile({
        "claim": w.hooks.cmd("claim", "{issue}"),
        "heartbeat": w.hooks.cmd("heartbeat", "{issue}"),
        "release": w.hooks.cmd("release", "{issue}"),
    })
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == ["10"]
    assert w.hooks.calls() == []


# --- criterion 4: no key means today's behaviour ---------------------------------------------


def test_pick_without_claim_hooks_lists_everything_as_before(tmp_path: Path) -> None:
    w = PickWorld(tmp_path, ready_issues(10, 20))
    w.profile(None)
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == ["10", "20"]
    assert r.stderr == ""


def test_claim_heartbeat_release_without_claim_hooks_work_as_before(world: HookWorld) -> None:
    world.profile(None)
    r = world.claim_a("--step", "one")
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    assert world.sub("heartbeat", "--step", "two").stderr == ""
    done = world.sub("release")
    assert done.returncode == 0 and done.stderr == ""
    assert world.live() == []


def test_claim_without_any_profile_works_as_before(world: HookWorld) -> None:
    r = world.claim_a()
    assert r.returncode == 0, r.stderr
    assert len(world.live()) == 1


# --- criterion 1 and D165: validation through `profile check` -------------------------------


def check(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    path = write_profile(tmp_path, text)
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check", str(path)],
        env=env(), capture_output=True, text=True, timeout=120,
    )


def test_profile_check_accepts_all_four_hooks_and_every_placeholder(tmp_path: Path) -> None:
    hooks = {
        "claim": "python scripts/issue_lock.py claim {issue} --session {session} --branch={branch}",
        "heartbeat": "python hb.py {issue} {session} {worktree} --step '{step}'",
        "release": "python rel.py {issue} {session} {reason}",
        "status": "python st.py {issue} {reason} {branch} {worktree} {step}",
    }
    r = check(tmp_path, profile_text(hooks))
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "ok"


@pytest.mark.parametrize("name", NAMES)
def test_profile_check_accepts_each_hook_key_alone(tmp_path: Path, name: str) -> None:
    r = check(tmp_path, profile_text({name: "python hook.py {issue}"}))
    assert r.returncode == 0, r.stdout + r.stderr


def test_profile_check_accepts_the_e_sign_example_line(tmp_path: Path) -> None:
    r = check(tmp_path, profile_text({"claim": E_SIGN_LINE}))
    assert r.returncode == 0, r.stdout + r.stderr


def test_profile_check_never_runs_a_hook(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    script = tmp_path / "touch.py"
    script.write_text(
        "from pathlib import Path\nPath(" + repr(str(marker)) + ").write_text('x')\n",
        encoding="utf-8",
    )
    hooks = {n: quote(EXE) + " " + quote(script.as_posix()) for n in NAMES}
    r = check(tmp_path, profile_text(hooks))
    assert r.returncode == 0, r.stdout + r.stderr
    assert not marker.exists()


def test_profile_check_without_claim_hooks_is_ok_as_before(tmp_path: Path) -> None:
    r = check(tmp_path, profile_text(None))
    assert r.returncode == 0, r.stdout + r.stderr


def test_profile_check_rejects_an_unknown_key_under_claim_hooks(tmp_path: Path) -> None:
    r = check(tmp_path, profile_text({"claim": "python a.py", "bogus": "python b.py"}))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "claim_hooks.bogus" in r.stdout
    assert "claim_hooks.claim" not in r.stdout


@pytest.mark.parametrize("name", NAMES)
def test_profile_check_rejects_an_empty_string(tmp_path: Path, name: str) -> None:
    r = check(tmp_path, profile_text({name: ""}))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "claim_hooks." + name in r.stdout


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("template", ["python a.py {nope}", "python a.py --x={Issue}"])
def test_profile_check_rejects_an_unknown_placeholder(
    tmp_path: Path, name: str, template: str
) -> None:
    r = check(tmp_path, profile_text({name: template}))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "claim_hooks." + name in r.stdout
    assert "nope" in r.stdout or "Issue" in r.stdout, "the problem should name the placeholder"


@pytest.mark.parametrize("value", [["python", "a.py"], 7])
def test_profile_check_rejects_a_value_that_is_not_a_string(tmp_path: Path, value: Any) -> None:
    r = check(tmp_path, profile_text({"claim": value}))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "claim_hooks.claim" in r.stdout


def test_profile_check_rejects_claim_hooks_that_is_not_a_mapping(tmp_path: Path) -> None:
    r = check(tmp_path, 'methodology: "0.1"\nclaim_hooks: "python a.py"\n')
    assert r.returncode == 1, r.stdout + r.stderr
    assert "claim_hooks" in r.stdout


# --- criterion 5: docs/profile.md -------------------------------------------------------------


def doc_section() -> str:
    text = DOC.read_text(encoding="utf-8")
    m = re.search(r"^(#+) .*claim_hooks.*$", text, re.M)
    assert m, "docs/profile.md has no section for claim_hooks"
    rest = text[m.end():]
    nxt = re.search(r"^#{1," + str(len(m.group(1))) + r"} ", rest, re.M)
    return rest[: nxt.start()] if nxt else rest


def test_docs_profile_documents_claim_hooks_with_the_e_sign_example() -> None:
    section = doc_section()
    assert E_SIGN_LINE in section
    for name in NAMES:
        assert re.search(r"`" + name + r"`", section), name
    for placeholder in PLACEHOLDERS:
        assert placeholder in section, placeholder


def test_docs_profile_states_the_hook_rules() -> None:
    section = doc_section().lower()
    assert "shell" in section  # run without a shell
    assert re.search(r"\b60\s*(s\b|sec)", section), "the 60 s timeout"
    assert "clone" in section or "root" in section  # where hooks run
    assert "--worktree" in section or "worktree" in section


# --- D166: hooks come from the target repository's own profile, found in the list -----------------
#
# The shared setting: the manager's working directory is the clone of repository A (LF, here) and
# it works on repository B (FACTORY). The repositories list is `docs/factory/repos.yaml` of the
# working directory, in the flat format `- repo: owner/name` then `  clone: <path>`.

A_REPO = "Shashkist/Learning_factory"
B_REPO = "Shashkist/factory"
ALL_BUT_STATUS = ["claim", "heartbeat", "release"]
CLAIM_A = ("claim", "5", "--session", "sess-a", "--repo", FACTORY, "--branch", "f/5-x")
#: The hook timeout in seconds, pinned by this exam: the environment variable the Factory reads
#: instead of the 60 s default (D165). Like LF_HOOK_STDIN_TIMEOUT it holds a number (float).
TIMEOUT_ENV = "LF_CLAIM_HOOK_TIMEOUT"


def write_list(base: Path, *entries: tuple[str, Path | None]) -> None:
    """The working directory's repositories list; an entry with no path has no `clone` key."""
    path = base / "docs" / "factory" / "repos.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = ""
    for repo, clone in entries:
        text += "- repo: " + repo + "\n"
        if clone is not None:
            text += "  clone: " + clone.as_posix() + "\n"
    path.write_text(text, encoding="utf-8")


def every_hook(hooks: Hooks, names: list[str]) -> dict[str, str]:
    return {n: hooks.cmd(n, "{issue}") for n in names}


@pytest.mark.parametrize("command", ALL_BUT_STATUS)
def test_a_command_for_repository_b_runs_only_bs_own_hook_in_bs_clone(
    world: HookWorld, tmp_path: Path, command: str
) -> None:
    # Kills: hooks read from the working directory's profile (A's) whatever the target is.
    clone_b = tmp_path / "clone-b"
    clone_b.mkdir()
    hooks_a, hooks_b = world.hooks, Hooks(tmp_path, world.state_path, "hooks-b")
    write_list(world.cwd, (A_REPO, world.cwd), (B_REPO, clone_b))
    if command != "claim":
        assert world.claim_a().returncode == 0  # no profile exists yet: no hook runs
    write_profile(world.cwd, profile_text(every_hook(hooks_a, ALL_BUT_STATUS)))
    write_profile(clone_b, profile_text(every_hook(hooks_b, ALL_BUT_STATUS)))
    if command == "claim":
        r = world.claim_a()
    elif command == "heartbeat":
        r = world.sub("heartbeat", "--step", "x")
    else:
        r = world.sub("release")
    assert r.returncode == 0, r.stderr
    assert hooks_a.calls() == [], "A's hook ran for a command on B"
    call = sole(hooks_b.calls())
    assert call["argv"] == [command, "5"]
    assert same_dir(call["cwd"], clone_b)


@pytest.mark.parametrize(
    "variant", ["no-clone-key", "folder-missing", "no-profile", "profile-without-hooks"]
)
def test_a_listed_repository_without_usable_hooks_runs_none_and_borrows_none(
    world: HookWorld, tmp_path: Path, variant: str
) -> None:
    # Kills: falling back to the working directory's profile when B has no hooks of its own.
    world.hooks.codes({"claim": 7})  # the working directory's hook would fail the claim
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    clone_b = tmp_path / "clone-gone"
    if variant != "folder-missing":
        clone_b.mkdir()
    if variant == "profile-without-hooks":
        write_profile(clone_b, profile_text(None))
    listed_b = None if variant == "no-clone-key" else clone_b
    # Repository A is listed with a working clone of its own: the positive control.
    clone_a = tmp_path / "clone-a"
    clone_a.mkdir()
    hooks_a = Hooks(tmp_path, world.state_path, "hooks-a")
    write_profile(clone_a, profile_text({"claim": hooks_a.cmd("claim", "{issue}")}))
    write_list(world.cwd, (A_REPO, clone_a), (B_REPO, listed_b))
    r = world.claim_a()
    assert r.returncode == 0, r.stderr
    assert world.hooks.calls() == [], "the working directory's hook ran for another repository"
    assert hooks_a.calls() == []
    assert len(world.live()) == 1
    assert world.sub("claim", "--branch", "f/5-x", repo=A_REPO).returncode == 0
    assert same_dir(sole(hooks_a.calls())["cwd"], clone_a), "A's own hook did not run in A's clone"
    said = lines(r.stderr)
    if variant == "folder-missing":
        assert len(said) == 1 and "clone-gone" in said[0], said
    if variant == "profile-without-hooks":
        assert said == []


def test_the_working_directorys_own_profile_is_used_when_the_list_has_no_entry_for_it(
    world: HookWorld,
) -> None:
    # D166 keeps D165's single-repository setup working: no list, own profile.
    world.hooks.codes({"claim": 7})
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    r = world.claim_a()
    assert r.returncode == 1, r.stdout + r.stderr
    assert sole(world.hooks.calls())["argv"] == ["claim", "5"]


def two_repo_pick(tmp_path: Path) -> tuple[PickBase, Hooks, Hooks, Hooks, Path, Path]:
    w = PickBase(
        tmp_path,
        {
            A_REPO: ready_issues(10),
            B_REPO: ready_issues(20, 30),
        },
    )
    clone_a, clone_b = tmp_path / "clone-a", tmp_path / "clone-b"
    clone_a.mkdir()
    clone_b.mkdir()
    write_list(w.cwd, (A_REPO, clone_a), (B_REPO, clone_b))
    hooks_a = Hooks(tmp_path, w.state_path, "hooks-a")
    hooks_b = Hooks(tmp_path, w.state_path, "hooks-b")
    hooks_w = Hooks(tmp_path, w.state_path, "hooks-w")
    write_profile(clone_a, profile_text({"status": hooks_a.cmd("status", "{issue}")}))
    write_profile(clone_b, profile_text({"status": hooks_b.cmd("status", "{issue}")}))
    # The working directory has a profile of its own whose hook says "taken" for everything.
    hooks_w.codes({"status": 1})
    write_profile(w.cwd, profile_text({"status": hooks_w.cmd("status", "{issue}")}))
    return w, hooks_a, hooks_b, hooks_w, clone_a, clone_b


def test_pick_asks_each_repositorys_own_status_hook_about_its_own_issues_only(
    tmp_path: Path,
) -> None:
    # Kills: one status hook (the working directory's) asked about every repository's issues.
    w, hooks_a, hooks_b, hooks_w, clone_a, clone_b = two_repo_pick(tmp_path)
    hooks_a.codes({"status": 1})  # A's system says its issue 10 is taken
    hooks_b.codes({"status": 0})  # B's system says its issues are free
    r = w.pick()
    assert r.returncode == 0, r.stderr
    assert [ln.split("\t")[0] for ln in r.stdout.splitlines()] == [
        B_REPO + "#20",
        B_REPO + "#30",
    ]
    assert [c["argv"] for c in hooks_a.calls()] == [["status", "10"]]
    assert sorted(c["argv"] for c in hooks_b.calls()) == [["status", "20"], ["status", "30"]]
    assert same_dir(sole(hooks_a.calls())["cwd"], clone_a)
    assert all(same_dir(c["cwd"], clone_b) for c in hooks_b.calls())
    assert hooks_w.calls() == [], "the working directory's status hook was asked"


def test_pick_lists_an_issue_of_a_repository_with_no_clone_or_a_missing_clone_as_before(
    tmp_path: Path,
) -> None:
    # Kills: falling back to the working directory's status hook (here: "taken") for a
    # repository whose entry has no clone, or whose clone folder is gone.
    w, _, _, hooks_w, _, _ = two_repo_pick(tmp_path)
    write_list(w.cwd, (A_REPO, None), (B_REPO, tmp_path / "clone-gone"))
    r = w.pick()
    assert r.returncode == 0, r.stderr
    assert [ln.split("\t")[0] for ln in r.stdout.splitlines()] == [
        A_REPO + "#10",
        B_REPO + "#20",
        B_REPO + "#30",
    ]
    assert hooks_w.calls() == [], "the working directory's status hook was asked"
    said = lines(r.stderr)
    assert len(said) == 1 and "clone-gone" in said[0], said  # the missing folder, once


def test_pick_prints_nothing_for_a_repository_whose_profile_has_no_claim_hooks(
    tmp_path: Path,
) -> None:
    w, hooks_a, _, hooks_w, _, clone_b = two_repo_pick(tmp_path)
    write_profile(clone_b, profile_text(None))
    r = w.pick()
    assert r.returncode == 0, r.stderr
    assert [c["argv"] for c in hooks_a.calls()] == [["status", "10"]]  # A's hook does run
    assert B_REPO + "#20" in r.stdout and B_REPO + "#30" in r.stdout
    assert lines(r.stderr) == []
    assert hooks_w.calls() == []


# --- D166: the timeout is a ceiling ----------------------------------------------------------


def hook_script(base: Path, body: str, *args: str) -> str:
    path = base / "own_hook.py"
    path.write_text(body, encoding="utf-8")
    return " ".join(quote(x) for x in (EXE, path.as_posix(), *args))


HANGING_HOOK = '''\
import subprocess
import sys
import tempfile
import time

# A child that inherits this hook's stdout and stderr and outlives the timeout, and the hook
# itself sleeping past the timeout too.
subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(25)"], cwd=tempfile.gettempdir()
)
time.sleep(30)
'''


def test_a_claim_hook_that_outlives_the_timeout_with_a_child_holding_its_output_returns_in_time(
    world: HookWorld,
) -> None:
    # Kills: a hook run with captured pipes (the kill leaves the Factory reading a pipe that the
    # child still holds open, until the child exits: 25 s here).
    world.profile({"claim": hook_script(world.cwd.parent, HANGING_HOOK)})
    started = time.monotonic()
    r = world.run(*CLAIM_A, extra={TIMEOUT_ENV: "2"})
    took = time.monotonic() - started
    assert took < 2 + 12, f"claim took {took:.1f} s with a 2 s hook timeout"
    # A timeout means the repository says the issue is taken: the claim fails and is withdrawn.
    assert r.returncode == 1, r.stdout + r.stderr
    assert world.live() == []


STDIO_HOOK = '''\
import sys

from pathlib import Path

Path(sys.argv[1]).write_text("ran", encoding="utf-8")
sys.stdout.write("HOOK-STDOUT-MARK\\n")
sys.stderr.write("HOOK-STDERR-MARK\\n")
sys.stdin.read()
'''


def test_a_claim_hook_gets_no_stdin_and_its_output_is_not_passed_on(
    world: HookWorld,
) -> None:
    # Kills: a hook that inherits the Factory's stdin (it would wait on an open stdin until the
    # timeout and fail the claim) or its stdout and stderr (the marks would show up).
    marker = world.base / "stdio-hook-ran"
    world.profile({"claim": hook_script(world.cwd.parent, STDIO_HOOK, marker.as_posix())})
    e = env({
        "FAKE_GH_STATE": str(world.state_path),
        "HOME": str(world.home),
        "USERPROFILE": str(world.home),
        "LOCALAPPDATA": str(world.base / "local-config"),
        "XDG_CONFIG_HOME": str(world.base / "local-config"),
        TIMEOUT_ENV: "4",
    })
    e["PYTHONPATH"] = str(world.site) + os.pathsep + e["PYTHONPATH"]
    e.pop("LF_REPOS_FILE", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "factory_tools", "claim", "5", "--session", "sess-a",
         "--repo", FACTORY, "--branch", "f/5-x"],
        cwd=world.cwd, env=e, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True,
    )  # stdin stays open: only a hook with no stdin of its own can finish before the timeout
    try:
        out, err = proc.communicate(timeout=60)
    finally:
        proc.kill()
    assert proc.returncode == 0, out + err
    assert marker.exists(), "the claim hook did not run"
    assert "HOOK-STDOUT-MARK" not in out + err
    assert "HOOK-STDERR-MARK" not in out + err
    assert len(world.live()) == 1


# --- D166: a failed claim hook never leaves a live claim ---------------------------------------


def test_a_failed_claim_hook_retracts_the_claim_even_when_both_read_backs_miss_it(
    world: HookWorld,
) -> None:
    # Kills: giving up on a claim comment that the two read-backs did not show (a lagging read)
    # and saying "is not claimed" while the comment, and so the claim, stays live.
    world.hooks.codes({"claim": 7})
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    r = world.run(*CLAIM_A, extra={"FAKE_GH_HIDE_NEW_CLAIM": "2"})
    assert r.returncode == 1, r.stdout + r.stderr
    assert sole(world.hooks.calls())["argv"] == ["claim", "5"]
    hide = world.state()["hide"]
    assert hide["left"] == 0, "the exam's lagging read was not used up: " + repr(hide)
    if world.live() == []:
        return  # retracted: deleted or rewritten as a release
    said = r.stderr.lower()
    assert "withdrawal not confirmed" in said, r.stderr
    assert "is not claimed" not in said, r.stderr


# --- D167: `pick --repo B` uses B's list entry ----------


def one_repo_pick(tmp_path: Path) -> tuple[PickBase, Hooks, Hooks, Path]:
    """Repository B (issues 20 and 30), listed with its own clone; the working directory has a
    profile and a status hook of its own (`hooks_w`, exit 0: keeps everything)."""
    w = PickBase(tmp_path, {B_REPO: ready_issues(20, 30)})
    clone_b = tmp_path / "clone-b"
    clone_b.mkdir()
    hooks_b = Hooks(tmp_path, w.state_path, "hooks-b")
    hooks_w = Hooks(tmp_path, w.state_path, "hooks-w")
    write_list(w.cwd, (B_REPO, clone_b))
    write_profile(clone_b, profile_text({"status": hooks_b.cmd("status", "{issue}")}))
    write_profile(w.cwd, profile_text({"status": hooks_w.cmd("status", "{issue}")}))
    return w, hooks_b, hooks_w, clone_b


def test_pick_with_repo_uses_the_list_entry_of_that_repository(tmp_path: Path) -> None:
    # Kills: `pick --repo B` that skips the list (reads the working directory's profile) and so
    # keeps issue 20 and asks the working directory's hook.
    w, hooks_b, hooks_w, clone_b = one_repo_pick(tmp_path)
    hooks_b.codes({"status:20": 1})  # B's system says issue 20 is taken
    r = w.pick("--repo", B_REPO)
    assert r.returncode == 0, r.stderr
    assert [ln.split("\t")[0] for ln in r.stdout.splitlines()] == [B_REPO + "#30"]
    assert sorted(c["argv"] for c in hooks_b.calls()) == [["status", "20"], ["status", "30"]]
    assert all(same_dir(c["cwd"], clone_b) for c in hooks_b.calls())
    assert hooks_w.calls() == [], "the working directory's status hook was asked about B's issues"


@pytest.mark.parametrize("variant", ["entry-without-clone", "no-entry"])
def test_pick_with_repo_falls_back_to_the_working_directorys_profile_without_a_clone(
    tmp_path: Path, variant: str
) -> None:
    # Control. Kills: a fix that drops the working directory's profile for `--repo` altogether.
    w, hooks_b, hooks_w, _ = one_repo_pick(tmp_path)
    if variant == "entry-without-clone":
        write_list(w.cwd, (B_REPO, None))
    else:
        write_list(w.cwd, (A_REPO, w.cwd))
    hooks_w.codes({"status:20": 1})
    r = w.pick("--repo", B_REPO)
    assert r.returncode == 0, r.stderr
    assert [ln.split("\t")[0] for ln in r.stdout.splitlines()] == [B_REPO + "#30"]
    assert sorted(c["argv"] for c in hooks_w.calls()) == [["status", "20"], ["status", "30"]]
    assert hooks_b.calls() == []


# --- D167: no batch-file hooks ----------

BATCH_FIRST_ARGUMENTS = [
    "lock.cmd",
    "LOCK.BAT",
    "Lock.Cmd",
    "scripts/lock.bat",
    "'C:/Program Files/tools/lock.CMD'",
    "C:\\\\tools\\\\lock.bat",
]
INJECTION = 'x" & echo PWNED>pwned.txt & rem "'


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("first", BATCH_FIRST_ARGUMENTS)
def test_profile_check_refuses_a_hook_started_from_a_batch_file(
    tmp_path: Path, name: str, first: str
) -> None:
    # Kills: no check; a check that is case-sensitive, looks only at bare names, or only at
    # some of the four keys. Pinned on every platform (D167).
    r = check(tmp_path, profile_text({name: first + " {issue} '{step}'"}))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "claim_hooks." + name in r.stdout


@pytest.mark.parametrize(
    "template",
    [
        "python scripts/lock.py {issue}",
        "python 'C:/tools/lock.py' {issue}",
        "powershell -File lock.ps1 {issue}",
        "python lock.cmd.py {issue}",
    ],
)
def test_profile_check_accepts_a_script_started_through_its_interpreter(
    tmp_path: Path, template: str
) -> None:
    # Control. Kills: a check that looks for `.bat` or `.cmd` anywhere in the line, or at any
    # argument and not the first.
    r = check(tmp_path, profile_text({"claim": template}))
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_claim_with_a_batch_file_hook_fails_withdraws_and_writes_no_file(
    world: HookWorld,
) -> None:
    # Kills: a check in `profile check` only, with the run path still starting the batch file
    # (cmd.exe parses the command line again: the quote in the step ends the argument); and a
    # refusal that leaves the claim live.
    lock = world.cwd / "lock.cmd"
    lock.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
    world.profile({"claim": quote(lock.as_posix()) + " {issue} --step '{step}'"})
    r = world.claim_a("--step", INJECTION)
    assert r.returncode == 1, r.stdout + r.stderr
    assert world.live() == []
    assert "status:in-progress" not in world.labels()
    assert not (world.cwd / "pwned.txt").exists(), "the injected text ran a command"
    assert not Path("pwned.txt").exists()


def test_pick_leaves_out_an_issue_whose_status_hook_is_a_batch_file(tmp_path: Path) -> None:
    # Kills: a run path that starts the batch file for `pick` (one stderr line per issue left out).
    w = PickWorld(tmp_path, ready_issues(10, 30))
    lock = w.cwd / "status.bat"
    lock.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
    w.profile({"status": quote(lock.as_posix()) + " {issue}"})
    r = w.pick("--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert w.numbers(r) == []
    said = lines(r.stderr)
    assert len(said) == 2 and all("status" in x for x in said), said


# --- D167: the third read of the retraction is guarded ----------


def test_a_failed_third_read_after_a_failed_claim_hook_says_withdrawal_not_confirmed(
    world: HookWorld,
) -> None:
    # Kills: an unguarded third `gh issue view` (a Traceback, exit 1 by accident), and a guard
    # that says "is not claimed" about a comment it never saw or removed.
    world.hooks.codes({"claim": 7})
    world.profile({"claim": world.hooks.cmd("claim", "{issue}")})
    r = world.run(
        *CLAIM_A, extra={"FAKE_GH_HIDE_NEW_CLAIM": "2", "FAKE_GH_FAIL_VIEW_AFTER_HIDE": "1"}
    )
    assert world.state()["hide"]["left"] == 0, "the exam's two lagging reads were not used up"
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stdout + r.stderr, r.stderr
    assert "withdrawal not confirmed" in r.stderr.lower(), r.stderr
    assert "is not claimed" not in r.stderr.lower(), r.stderr


# --- D167: docs/tools.md does not offer --profile for the claim commands ----------


def test_docs_tools_does_not_offer_profile_for_claim_heartbeat_or_release() -> None:
    # Kills: leaving the D166 sentence that names `--profile` for the commands that now read the
    # list entry (only `pick` keeps `--profile`).
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    paragraph = next(p for p in text.split("\n") if p.startswith("Claim hooks (D165"))
    for sentence in re.split(r"(?<=[.;]) ", paragraph):
        if "--profile" in sentence:
            assert "pick" in sentence, "claim hooks text offers --profile: " + sentence
