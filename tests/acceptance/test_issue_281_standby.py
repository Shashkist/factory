"""Issue #281: a standby during a pass is visible, and the manager recovers from it at once.

Contract chosen for the tests (the issue leaves the shape open; this is the smallest one that
fits the progress log as it is):

  Clocks     `runner once` already counts the time limit in awake time (`time.monotonic()`, which
             does not run while the laptop sleeps). It also reads the wall clock (`time.time()`).
             A STANDBY is a tick of the pass's wait loop where the wall clock advanced by at least
             STANDBY_GAP_MINUTES (5) more than the awake clock did. The minutes asleep are that
             difference. The exam fakes sleep by moving `time.time()` forward in the runner (and
             nothing else) through a sitecustomize in the child; the monotonic clock is untouched,
             exactly as in real standby. The runner must call `time.time()` and
             `time.monotonic()` through the `time` module for this to bite.
  Events     appended to the progress events file ($LF_PROGRESS_FILE, else the default of
             `factory_tools.progress.events_path()`), one JSON object per line, read here with the
             real `factory_tools.progress.read_events()`:
               {"kind": "standby", "at": <ISO time>, "asleep_minutes": <float>}
                   one per standby seen, written when it is seen (not at pass end);
               {"kind": "pass-end", "at": <ISO time>, "result": <text>,
                "wall_minutes": <float>, "awake_minutes": <float>}
                   exactly one per pass that was started, written after the pass ended and
                   before `once` returns. `result` is "done" for exit code 0 and "timeout" for
                   the time limit (124). wall_minutes is the pass's length on the wall clock,
                   awake_minutes on the monotonic clock; so wall = awake + asleep.
             A run that starts no pass (no work) writes neither event.
  Time limit unchanged in meaning: it counts awake minutes only. A standby neither ends a pass
             early nor extends it.
  Windows    On Windows `time.monotonic()` COUNTS sleep (GetTickCount64 / QueryPerformanceCounter),
             so the wall-minus-awake difference above is 0 there. The exam therefore also runs
             the child with BOTH `time.time` and `time.monotonic` jumping together
             (FAKE_CLOCK=windows). The contract that holds on every platform and for either
             fix (an unbiased awake clock where the OS has one, or gap detection): a tick of
             the wait loop whose gap on the wall clock OR on the monotonic clock exceeds the
             expected tick interval (at most 0.5 s) by at least STANDBY_GAP_MINUTES (5) is a
             standby. `asleep_minutes` is that gap in minutes. The gap does not count toward
             the time limit, and pass-end's awake_minutes leaves it out, so wall - awake is the
             jump whichever clocks moved. The Linux model above (only the wall clock) stays.
  UTC        `at` of `standby`, `pass-end` and `pass-start` events is timezone-aware UTC: ends
             with `+00:00` or `Z`, and is the real current time (the exam runs with TZ=Asia/Tokyo).
  No pass    the runner writes `pass-start` (UTC) first for each pass it runs, so
             `progress.current_pass` and the retro's pass count see the pass. A pass whose agent
             binary is missing (exit 127) writes no `pass-end`.
  Manager    plugin/skills/factory/SKILL.md and its generated copy
             plugin/opencode/.opencode/skills/factory/SKILL.md say: after a standby event check
             every dispatched worker; a worker whose stream ended is re-dispatched at once from its
             worktree state, not waited on; a stall with no standby is still reported as a stall.
             The copy is regenerated with `export --agent opencode --out plugin/opencode`.
"""

import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from helpers import ROOT, env
from test_issue_133_runner import READY, REPO, World, issue

from factory_tools import progress, retro_collect

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

CLOCK_PATCH = '''

import time as _clock

_real_time = _clock.time
_last = [0.0]


def _fake_time():
    d = os.environ.get("FAKE_DIR")
    if d:
        try:
            with open(os.path.join(d, "wall_offset_minutes"), encoding="utf-8") as f:
                _last[0] = float(f.read()) * 60
        except (OSError, ValueError):
            pass  # keep the last good offset while the file is being replaced
    return _real_time() + _last[0]


_clock.time = _fake_time

if os.environ.get("FAKE_CLOCK") == "windows":
    # Windows: time.monotonic() counts sleep, so it jumps with the wall clock.
    _real_mono = _clock.monotonic

    def _fake_mono():
        _fake_time()  # refreshes the offset
        return _real_mono() + _last[0]

    _clock.monotonic = _fake_mono

if os.environ.get("FAKE_NO_AGENT"):
    import shutil as _shutil

    _which2 = _shutil.which

    def _no_agent_which(cmd, *a, **k):
        if os.path.basename(str(cmd)).lower().split(".")[0] in ("claude", "opencode"):
            return None
        return _which2(cmd, *a, **k)

    _shutil.which = _no_agent_which
'''

FAKE_PASS = '''\
import json
import os
import sys
import time

d = os.environ["FAKE_DIR"]
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
with open(os.path.join(d, "claude-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:]}) + "\\n")


def asleep(total_minutes):
    """The laptop goes to sleep: the wall clock of the runner is `total_minutes` ahead."""
    tmp = os.path.join(d, "offset.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(total_minutes))
    for _ in range(50):
        try:
            os.replace(tmp, os.path.join(d, "wall_offset_minutes"))
            return
        except OSError:
            time.sleep(0.05)


print("working", flush=True)
total = 0.0
for part in [p for p in os.environ.get("FAKE_JUMPS", "").split(",") if p]:
    time.sleep(1.5)
    total += float(part)
    asleep(total)
if mode == "quiet":
    time.sleep(3)
elif mode == "stall":
    time.sleep(600)
else:
    time.sleep(2)
print("pass done", flush=True)
'''


class StandbyWorld(World):
    """The #133 world with a fake pass that can sleep, and a runner whose wall clock can jump."""

    def __init__(self, base: Path) -> None:
        super().__init__(base, {"5": issue("Ready five", [READY])})
        (self.fake / "claude.py").write_text(FAKE_PASS, encoding="utf-8")
        site = self.site / "sitecustomize.py"
        site.write_text(site.read_text(encoding="utf-8") + CLOCK_PATCH, encoding="utf-8")
        self.events = base / "progress.jsonl"

    def go(self, mode: str, jumps: str = "", minutes: str = "5",
           extra: dict[str, str] | None = None) -> tuple[int, str]:
        argv = ["runner", "once", "--repo", REPO, "--repo-dir", str(self.repo_dir),
                "--lock", str(self.lock), "--max-minutes", minutes]
        return self.run(*argv, mode=mode, extra={
            "LF_PROGRESS_FILE": str(self.events), "FAKE_JUMPS": jumps, **(extra or {})})

    def log(self, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
        monkeypatch.setenv("LF_PROGRESS_FILE", str(self.events))
        return progress.read_events()


def kinds(evs: list[dict[str, object]], kind: str) -> list[dict[str, object]]:
    return [e for e in evs if e.get("kind") == kind]


def num(e: dict[str, object], key: str) -> float:
    v = e.get(key)
    assert isinstance(v, int | float) and not isinstance(v, bool), f"{key} is a number: {e}"
    return float(v)


# --- criterion 1: the runner records standby, and a pass-end with wall and awake minutes ---


def test_a_wall_clock_gap_during_a_pass_is_recorded_as_standby_with_the_minutes_asleep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="45")
    assert rc == 0, text
    standby = kinds(w.log(monkeypatch), "standby")
    assert len(standby) == 1, standby
    assert 44 <= num(standby[0], "asleep_minutes") <= 46, standby
    assert isinstance(standby[0].get("at"), str) and standby[0]["at"]


def test_the_pass_end_event_carries_wall_and_awake_minutes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="45")
    assert rc == 0, text  # a wall-clock limit of 5 minutes would have killed this pass
    evs = w.log(monkeypatch)
    ends = kinds(evs, "pass-end")
    assert len(ends) == 1, evs
    end = ends[0]
    assert end.get("result") == "done"
    wall, awake = num(end, "wall_minutes"), num(end, "awake_minutes")
    assert 0.02 < awake < 1.5, end  # the fake pass works for a few seconds
    assert 44 <= wall - awake <= 46, end  # the minutes asleep are in wall, not in awake
    order = [e.get("kind") for e in evs if e.get("kind") in ("standby", "pass-end")]
    assert order == ["standby", "pass-end"], order


def test_every_standby_in_a_pass_is_its_own_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="30,40")
    assert rc == 0, text
    evs = w.log(monkeypatch)
    minutes = sorted(num(e, "asleep_minutes") for e in kinds(evs, "standby"))
    assert len(minutes) == 2, evs
    assert 29 <= minutes[0] <= 31 and 39 <= minutes[1] <= 41, minutes
    end = kinds(evs, "pass-end")[0]
    assert 69 <= num(end, "wall_minutes") - num(end, "awake_minutes") <= 71, end


def test_a_gap_under_the_threshold_is_not_a_standby(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="3")
    assert rc == 0, text
    evs = w.log(monkeypatch)
    assert kinds(evs, "standby") == [], evs
    assert len(kinds(evs, "pass-end")) == 1, "the pass-end event is there for every pass"


def test_a_pass_without_any_gap_ends_with_wall_equal_to_awake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("quiet")
    assert rc == 0, text
    evs = w.log(monkeypatch)
    assert kinds(evs, "standby") == [], evs
    end = kinds(evs, "pass-end")[0]
    wall, awake = num(end, "wall_minutes"), num(end, "awake_minutes")
    assert wall > 0.04 and awake > 0.04, end  # the quiet pass took about three seconds
    assert abs(wall - awake) < 0.5, end


def test_a_run_that_starts_no_pass_writes_no_standby_and_no_pass_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="45")  # a real pass first: its events are the baseline
    assert rc == 0, text
    before = w.log(monkeypatch)
    assert kinds(before, "pass-end"), "the pass wrote its pass-end event"
    w.set_gh(repos={REPO: {"issues": {}, "prs": []}})  # now there is no work
    rc, text = w.go("ok", jumps="45")
    assert rc == 0 and "no work" in text.lower(), text
    assert w.log(monkeypatch) == before


# --- criterion 3: the time limit is awake time; a quiet worker is still a stall ---


def test_a_standby_does_not_count_toward_the_time_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    # limit 0.1 minute = 6 s awake; the pass sleeps for two hours of wall time after about 1.5 s
    rc, text = w.go("stall", jumps="120", minutes="0.1")
    assert rc == 124 and "time limit" in text.lower(), text
    evs = w.log(monkeypatch)
    standby = kinds(evs, "standby")
    assert len(standby) == 1 and 119 <= num(standby[0], "asleep_minutes") <= 121, evs
    end = kinds(evs, "pass-end")[0]
    assert end.get("result") == "timeout", end
    # the pass ran its whole awake limit (not cut short by the two hours), and not much more
    assert 0.09 <= num(end, "awake_minutes") <= 0.6, end
    assert num(end, "wall_minutes") >= 119, end


def test_a_quiet_worker_with_no_gap_is_a_stall_not_a_standby(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("stall", minutes="0.05")
    assert rc == 124 and "time limit" in text.lower(), text
    evs = w.log(monkeypatch)
    assert kinds(evs, "standby") == [], evs
    end = kinds(evs, "pass-end")[0]
    assert end.get("result") == "timeout", end
    assert 0.04 <= num(end, "awake_minutes") <= 0.5, end
    assert abs(num(end, "wall_minutes") - num(end, "awake_minutes")) < 0.2, end


# --- Windows clocks: monotonic counts sleep there (blocking finding 1 of review round 1) ---

WIN = {"FAKE_CLOCK": "windows"}


def test_windows_clocks_a_standby_where_both_clocks_jump_is_one_standby_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="45", extra=WIN)  # a 5 minute limit would kill this pass
    assert rc == 0, text
    evs = w.log(monkeypatch)
    standby = kinds(evs, "standby")
    assert len(standby) == 1, evs
    assert 44 <= num(standby[0], "asleep_minutes") <= 46, standby
    end = kinds(evs, "pass-end")
    assert len(end) == 1 and end[0].get("result") == "done", evs
    wall, awake = num(end[0], "wall_minutes"), num(end[0], "awake_minutes")
    assert 0.02 < awake < 1.5, end
    assert 44 <= wall - awake <= 46, end


def test_windows_clocks_a_standby_does_not_count_toward_the_time_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("stall", jumps="120", minutes="0.1", extra=WIN)
    assert rc == 124 and "time limit" in text.lower(), text
    evs = w.log(monkeypatch)
    standby = kinds(evs, "standby")
    assert len(standby) == 1 and 119 <= num(standby[0], "asleep_minutes") <= 121, evs
    end = kinds(evs, "pass-end")[0]
    assert end.get("result") == "timeout", end
    # killed after 0.1 awake minutes, not at the jump (about 0.025 min in) and not much later
    assert 0.09 <= num(end, "awake_minutes") <= 0.6, end
    assert 119 <= num(end, "wall_minutes") - num(end, "awake_minutes") <= 121, end


def test_windows_clocks_two_standbys_are_two_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="30,40", extra=WIN)
    assert rc == 0, text
    evs = w.log(monkeypatch)
    minutes = sorted(num(e, "asleep_minutes") for e in kinds(evs, "standby"))
    assert len(minutes) == 2, evs
    assert 29 <= minutes[0] <= 31 and 39 <= minutes[1] <= 41, minutes


def test_windows_clocks_a_small_gap_is_not_a_standby(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="3", extra=WIN)
    assert rc == 0, text
    evs = w.log(monkeypatch)
    assert kinds(evs, "standby") == [], evs
    end = kinds(evs, "pass-end")[0]
    assert num(end, "wall_minutes") - num(end, "awake_minutes") < 0.5, end


# --- UTC event times (blocking finding 2) ---

TOKYO = {"TZ": "Asia/Tokyo"}


def utc_near(value: object, *, shifts: tuple[float, ...] = (0.0,)) -> None:
    """`value` is an ISO time with a UTC zone and within 5 minutes of real UTC now (plus one of
    `shifts` minutes: the fake wall clock of the runner is ahead after a jump)."""
    assert isinstance(value, str) and value, value
    assert value.endswith("+00:00") or value.endswith("Z"), f"not UTC: {value!r}"
    at = datetime.fromisoformat(value)
    assert at.tzinfo is not None and at.utcoffset() == timedelta(0), value
    now = datetime.now(UTC)
    assert any(abs((at - now).total_seconds() - m * 60) < 300 for m in shifts), (
        f"{value} is not the current UTC time"
    )


def test_standby_and_pass_end_times_are_utc_with_a_zone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="45", extra=TOKYO)
    assert rc == 0, text
    evs = w.log(monkeypatch)
    for kind in ("standby", "pass-end"):
        (e,) = kinds(evs, kind)
        utc_near(e.get("at"), shifts=(0.0, 45.0))  # time.time()-based stamps are 45 min ahead


def test_a_pass_without_standby_writes_utc_times_close_to_now(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", extra=TOKYO)
    assert rc == 0, text
    evs = w.log(monkeypatch)
    for kind in ("pass-start", "pass-end"):
        (e,) = kinds(evs, kind)
        utc_near(e.get("at"))


# --- a pass that never started, and the pass-start event ---


def test_a_missing_agent_binary_writes_no_pass_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", extra={"FAKE_NO_AGENT": "1"})
    assert rc != 0, text
    assert "not on path" in text.lower(), text
    assert kinds(w.log(monkeypatch), "pass-end") == []


def test_the_runner_writes_a_pass_start_so_the_pass_is_one_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("ok", jumps="45")
    assert rc == 0, text
    evs = w.log(monkeypatch)
    order = [e.get("kind") for e in evs]
    assert order == ["pass-start", "standby", "pass-end"], order
    assert [e.get("kind") for e in progress.current_pass(evs)] == order
    today = datetime.now(UTC).date()
    stats = retro_collect._passes(retro_collect.Window(today - timedelta(days=1), today))
    assert stats["count"] == 1, stats
    assert stats["timeouts"] == 0, stats


def test_a_timed_out_pass_is_counted_as_a_timeout_by_the_retro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StandbyWorld(tmp_path)
    rc, text = w.go("stall", minutes="0.05")
    assert rc == 124, text
    w.log(monkeypatch)
    today = datetime.now(UTC).date()
    stats = retro_collect._passes(retro_collect.Window(today - timedelta(days=1), today))
    assert stats["count"] == 1 and stats["timeouts"] == 1, stats


# --- criterion 2: the manager skill ---

SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"
COPY = ROOT / "plugin" / "opencode" / ".opencode" / "skills" / "factory" / "SKILL.md"


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


def blocks(text: str) -> list[str]:
    """Paragraphs and list items, each on one line, lower case."""
    out: list[str] = []
    for chunk in re.split(r"\n\s*\n", text):
        out += [flat(p) for p in re.split(r"\n(?=\s*(?:[-*]|\d+\.)\s)", chunk)]
    return out


@pytest.mark.parametrize("path", [SKILL, COPY], ids=["plugin skill", "opencode copy"])
def test_the_skill_tells_the_manager_to_redispatch_workers_after_a_standby(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    mine = [b for b in blocks(text) if "standby" in b]
    assert mine, "the skill never mentions standby"
    block = next((b for b in mine if re.search(r"re-?dispatch", b)), "")
    assert block, "no paragraph or list item ties standby to re-dispatching a worker"
    every = r"(every|each|all)\b[^.]{0,40}\b(workers?|agents?)"
    assert re.search(every, block), "after a standby, every dispatched worker is checked"
    assert "stream" in block, "the sign of a broken worker is that its stream ended"
    assert "worktree" in block, "the worker is re-dispatched from its worktree state"
    assert re.search(r"at once|immediately|right away|without waiting|not wait", block), (
        "the worker is re-dispatched at once, not waited on"
    )


@pytest.mark.parametrize("path", [SKILL, COPY], ids=["plugin skill", "opencode copy"])
def test_the_skill_still_reports_a_stall_that_has_no_standby(path: Path) -> None:
    text = flat(path.read_text(encoding="utf-8"))
    assert re.search(r"stall[^.]{0,120}(no|without)\s+(a\s+)?standby"
                     r"|(no|without)\s+(a\s+)?standby[^.]{0,120}stall", text), (
        "a stall with no standby is still a stall, and reported as one"
    )


def test_the_opencode_copy_is_the_regenerated_skill() -> None:
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode", "--check",
         "--out", "plugin/opencode"],
        cwd=ROOT, env=env(), capture_output=True, text=True, timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "standby" in COPY.read_text(encoding="utf-8").lower(), (
        "the copy was regenerated after the skill got its standby text"
    )
    assert os.path.exists(COPY)
