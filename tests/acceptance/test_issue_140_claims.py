"""Issue #140, step 3 (D72): claims carry the runner identity; two runners racing leave one claim.

Observable behaviour only: the `factory-tools` command line (run as `python -m factory_tools`)
against a fake `gh` shared by two runners (tests/acceptance/fake_gh_race.py), reached through a
sitecustomize that redirects `gh` subprocess calls, as in the issue #12 exam.

Contract (D72 items 1-5):
  1  `claim` writes `runner: {"agent": ..., "host": ...}` into the claim JSON. agent: `--agent`,
     else FACTORY_RUNNER_AGENT, else `claude`. host: `--host`, else FACTORY_RUNNER_HOST, else
     `host-` plus the first 8 hex characters of the SHA-256 of the machine name; the raw
     machine name is never written. `heartbeat` keeps the field.
  2  The comment's human line, and the `status` and `stale` rows, say `<agent>@<host>`; a claim
     without `runner` reads as `unknown` and every rule treats it as before.
  3  After its write the claimant reads the claims back. If its own live claim is gone (another
     racer overwrote the reused released comment), it exits 1 with a message containing
     "Stood down" and writes nothing more. The ordinary race still has exactly one winner.
  4  A live claim of another runner is refused; a stale one is taken with `--steal --reason`.
  5  After losing, `pick` does not offer the claimed issue.
"""

import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from helpers import env

FAKE = Path(__file__).resolve().parent / "fake_gh_race.py"
REPO = "Shashkist/factory"
SENTINEL_NAME = "EXAM-RAW-MACHINE-NAME-5d2e"

SITECUSTOMIZE = '''\
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in ("gh", "gh.exe"):
        args = [sys.executable, _FAKE, *args[1:]]
    _init(self, args, *a, **k)


def _which_gh(cmd, *a, **k):
    found = _which(cmd, *a, **k)
    return found or ("gh" if str(cmd) in ("gh", "gh.exe") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_gh
'''

RUNNER_VARS = ("FACTORY_RUNNER_AGENT", "FACTORY_RUNNER_HOST")


def iso(minutes_from_now: float) -> str:
    when = datetime.now(UTC) + timedelta(minutes=minutes_from_now)
    return when.replace(microsecond=0).isoformat()


def claim_text(
    session: str,
    branch: str,
    *,
    heartbeat_ago: float = 1,
    claimed_offset: float = -6,
    runner: dict[str, str] | None = None,
) -> str:
    """A claim comment in the format `factory-tools claim` writes, made by hand."""
    payload: dict[str, Any] = {
        "session": session,
        "branch": branch,
        "worktree": "",
        "claimed": iso(claimed_offset),
        "heartbeat": iso(-heartbeat_ago),
        "step": "working",
    }
    if runner is not None:
        payload["runner"] = runner
    return "<!-- pulsesign-issue-claim\n" + json.dumps(payload) + "\n-->\nClaimed by " + session


def payload_of(body: str) -> dict[str, Any]:
    m = re.search(r"<!--[^\n]*\n(\{.*\})\s*\n-->", body, re.DOTALL)
    assert m, "no claim JSON in the comment: " + body
    data: dict[str, Any] = json.loads(m.group(1))
    return data


def human_line(body: str) -> str:
    """The text of the comment after the machine-readable block."""
    return body.split("-->", 1)[1]


def issue_entry(title: str, labels: list[str], comments: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "title": title,
        "labels": labels,
        "state": "open",
        "created": "2026-11-10T00:00:00Z",
        "body": "",
        "comments": comments,
    }


class World:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.state_path = base / "state.json"
        self.home = base / "home"
        self.home.mkdir()
        self.cwd = base / "work"
        (self.cwd / "docs" / "factory").mkdir(parents=True)
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        self.state_path.write_text(
            json.dumps(
                {
                    "default": REPO,
                    "next_id": 1000,
                    "calls": [],
                    "hooks": [],
                    "repos": {
                        REPO: {
                            "issues": {
                                "5": issue_entry("Five", ["status:ready"], []),
                                "6": issue_entry("Six", ["status:ready"], []),
                            }
                        }
                    },
                }
            ),
            encoding="utf-8",
        )

    def state(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.state_path.read_text(encoding="utf-8"))
        return data

    def write_state(self, s: dict[str, Any]) -> None:
        self.state_path.write_text(json.dumps(s), encoding="utf-8")

    def comments(self, number: int = 5) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = self.state()["repos"][REPO]["issues"][str(number)]["comments"]
        return out

    def bodies(self, number: int = 5) -> list[str]:
        return [c["body"] for c in self.comments(number)]

    def labels(self, number: int = 5) -> list[str]:
        out: list[str] = self.state()["repos"][REPO]["issues"][str(number)]["labels"]
        return out

    def seed(self, number: int, body: str, labels: list[str] | None = None) -> int:
        s = self.state()
        issue = s["repos"][REPO]["issues"][str(number)]
        cid = s["next_id"]
        s["next_id"] += 1
        url = "https://github.com/" + REPO + "/issues/" + str(number)
        link = url + "#issuecomment-" + str(cid)
        issue["comments"].append({"id": cid, "body": body, "url": link})
        if labels is not None:
            issue["labels"] = labels
        self.write_state(s)
        return cid

    def add_hook(self, hook: dict[str, Any]) -> None:
        s = self.state()
        s["hooks"].append(hook)
        self.write_state(s)

    def run(
        self, *argv: str, extra: dict[str, str] | None = None, scrub: bool = True
    ) -> subprocess.CompletedProcess[str]:
        e = env(
            {
                "FAKE_GH_STATE": str(self.state_path),
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e.pop("LF_REPOS_FILE", None)
        if scrub:
            for name in RUNNER_VARS:
                e.pop(name, None)
        e.update(extra or {})
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def claim(
        self, session: str, *flags: str, number: int = 5, extra: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return self.run(
            "claim", str(number), "--session", session, "--branch", "f/" + str(number) + "-x",
            "--repo", REPO, *flags, extra=extra,
        )  # fmt: skip

    def claim_as(
        self, session: str, agent: str, host: str, *flags: str, number: int = 5
    ) -> subprocess.CompletedProcess[str]:
        """A claim made by a runner that names itself through the environment."""
        return self.claim(
            session, *flags, number=number,
            extra={"FACTORY_RUNNER_AGENT": agent, "FACTORY_RUNNER_HOST": host},
        )  # fmt: skip

    def status_rows(self) -> list[dict[str, Any]]:
        r = self.run("status", "--json", "--repo", REPO)
        assert r.returncode == 0, r.stderr
        rows: list[dict[str, Any]] = json.loads(r.stdout)
        return rows

    def live_sessions(self) -> list[str]:
        return [x["claim"]["session"] for x in self.status_rows()]

    def mutating_calls_after(self, index: int) -> list[list[str]]:
        calls: list[list[str]] = self.state()["calls"][index:]
        return [
            c
            for c in calls
            if c[:2] in (["issue", "comment"], ["issue", "edit"]) or c[:1] == ["api"]
        ]


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def the_claim(world: World) -> dict[str, Any]:
    (body,) = world.bodies()
    return payload_of(body)


# --- D72 item 1: the runner field ---------------------------------------------------------


def test_claim_writes_the_runner_agent_and_host_given_as_flags(world: World) -> None:
    r = world.claim("sess-a", "--agent", "opencode", "--host", "vps-1")
    assert r.returncode == 0, r.stderr
    assert the_claim(world)["runner"] == {"agent": "opencode", "host": "vps-1"}


def test_claim_takes_the_runner_from_the_environment(world: World) -> None:
    r = world.claim(
        "sess-a",
        extra={"FACTORY_RUNNER_AGENT": "opencode", "FACTORY_RUNNER_HOST": "vps-env"},
    )
    assert r.returncode == 0, r.stderr
    assert the_claim(world)["runner"] == {"agent": "opencode", "host": "vps-env"}


def test_flags_win_over_the_environment(world: World) -> None:
    r = world.claim(
        "sess-a",
        "--agent", "opencode", "--host", "vps-flag",
        extra={"FACTORY_RUNNER_AGENT": "other", "FACTORY_RUNNER_HOST": "elsewhere"},
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    assert the_claim(world)["runner"] == {"agent": "opencode", "host": "vps-flag"}


def machine_names() -> set[str]:
    names = {socket.gethostname(), platform.node(), socket.getfqdn()}
    for var in ("COMPUTERNAME", "HOSTNAME"):
        if os.environ.get(var):
            names.add(os.environ[var])
    return {n for n in names if n}


def test_default_agent_is_claude_and_default_host_is_a_hash_of_the_machine_name(
    world: World,
) -> None:
    r = world.claim("sess-a")
    assert r.returncode == 0, r.stderr
    runner = the_claim(world)["runner"]
    assert runner["agent"] == "claude"
    assert re.fullmatch(r"host-[0-9a-f]{8}", runner["host"]), runner["host"]
    wanted = {
        "host-" + hashlib.sha256(variant.encode()).hexdigest()[:8]
        for n in machine_names()
        for variant in (n, n.lower(), n.upper())
    }
    assert runner["host"] in wanted


def test_default_host_is_stable_between_claims(world: World) -> None:
    world.claim("sess-a", number=5)
    world.claim("sess-a", number=6)
    first = payload_of(world.bodies(5)[0])["runner"]["host"]
    second = payload_of(world.bodies(6)[0])["runner"]["host"]
    assert first == second


def test_the_raw_machine_name_is_never_written_or_printed(world: World) -> None:
    runs = [world.claim("sess-a"), world.run("status", "--repo", REPO)]
    runs.append(world.run("stale", "--older-than", "0", "--repo", REPO))
    seen = json.dumps(world.state()) + "".join(r.stdout + r.stderr for r in runs)
    for name in machine_names():
        if len(name) >= 4 and name.lower() not in ("host", "localhost", "claude"):
            assert name.lower() not in seen.lower(), "the machine name reached " + name


def test_heartbeat_keeps_the_runner(world: World) -> None:
    assert world.claim_as("sess-a", "opencode", "vps-1").returncode == 0
    beat = world.run(
        "heartbeat", "5", "--session", "sess-a", "--repo", REPO, "--step", "testing",
        extra={"FACTORY_RUNNER_AGENT": "other", "FACTORY_RUNNER_HOST": "elsewhere"},
    )  # fmt: skip
    assert beat.returncode == 0, beat.stderr
    claim = the_claim(world)
    assert claim["step"] == "testing"
    assert claim["runner"] == {"agent": "opencode", "host": "vps-1"}


# --- D72 item 2: <agent>@<host> where a person reads it, `unknown` for older claims ---------


def test_the_comment_names_the_runner_for_a_person(world: World) -> None:
    assert world.claim_as("sess-a", "opencode", "vps-1").returncode == 0
    (body,) = world.bodies()
    assert "opencode@vps-1" in human_line(body)


def test_status_rows_name_the_runner(world: World) -> None:
    world.claim_as("sess-a", "opencode", "vps-1")
    r = world.run("status", "--repo", REPO)
    assert r.returncode == 0, r.stderr
    line = next(ln for ln in r.stdout.splitlines() if "sess-a" in ln)
    assert "opencode@vps-1" in line


def test_stale_rows_name_the_runner(world: World) -> None:
    world.seed(
        5,
        claim_text(
            "gone-a", "f/5-x", heartbeat_ago=300, runner={"agent": "opencode", "host": "vps-1"}
        ),
        ["status:in-progress"],
    )
    r = world.run("stale", "--older-than", "90", "--repo", REPO)
    assert r.returncode == 0, r.stderr
    block = next(b for b in r.stdout.split("\n#") if "gone-a" in b)
    assert "opencode@vps-1" in block


def test_a_claim_without_runner_reads_as_unknown_in_status_and_stale(world: World) -> None:
    world.seed(5, claim_text("old-live", "f/5-x"), ["status:in-progress"])
    world.seed(6, claim_text("old-gone", "f/6-x", heartbeat_ago=300), ["status:in-progress"])
    status = world.run("status", "--repo", REPO)
    assert status.returncode == 0, status.stderr
    assert "unknown" in next(ln for ln in status.stdout.splitlines() if "old-live" in ln)
    stale = world.run("stale", "--older-than", "90", "--repo", REPO)
    assert stale.returncode == 0, stale.stderr
    assert "unknown" in next(b for b in stale.stdout.split("\n#") if "old-gone" in b)


def test_an_older_live_claim_still_refuses_another_session(world: World) -> None:
    world.seed(5, claim_text("old-live", "f/5-x"), ["status:in-progress"])
    before = world.bodies()
    r = world.claim_as("sess-new", "opencode", "vps-1")
    assert r.returncode == 1
    assert world.bodies() == before


def test_an_older_stale_claim_is_still_taken_over(world: World) -> None:
    world.seed(5, claim_text("old-gone", "f/5-x", heartbeat_ago=300), ["status:in-progress"])
    r = world.claim_as("sess-new", "opencode", "vps-1")
    assert r.returncode == 0, r.stderr
    assert world.live_sessions() == ["sess-new"]


# --- D72 item 3: the overwritten racer stands down; the ordinary race has one winner ----------


def released_comment(world: World) -> int:
    """A released claim comment, made the ordinary way (claim, then release)."""
    assert world.claim("old-sess").returncode == 0
    rel = world.run("release", "5", "--session", "old-sess", "--repo", REPO)
    assert rel.returncode == 0, rel.stderr
    (comment,) = world.comments()
    assert world.live_sessions() == []
    cid: int = comment["id"]
    return cid


RIVAL = {"agent": "opencode", "host": "vps-1"}


@pytest.mark.parametrize("rival_claimed_offset", [-10, 5], ids=["rival-earlier", "rival-later"])
def test_a_racer_whose_write_was_overwritten_stands_down_and_writes_nothing_more(
    world: World, rival_claimed_offset: int
) -> None:
    cid = released_comment(world)
    rival_body = claim_text(
        "rival-sess", "f/5-rival", claimed_offset=rival_claimed_offset, runner=RIVAL
    )
    # The rival's write lands on the same reused comment right after ours: ours is gone.
    world.add_hook({"on": "patch", "repo": REPO, "comment_id": cid, "set_body": rival_body})
    labels_before = world.labels()

    r = world.claim_as("sess-a", "claude", "laptop")

    hook = world.state()["hooks"][0]
    assert hook["fired_at"] is not None, "the scenario never overwrote the racer's write"
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Stood down" in r.stdout + r.stderr
    # Exactly one live claim remains: the rival's, untouched.
    assert world.bodies() == [rival_body]
    assert world.live_sessions() == ["rival-sess"]
    # The loser wrote nothing after it saw it had lost: no comment, no edit, no label change.
    assert world.mutating_calls_after(hook["fired_at"]) == []
    assert world.labels() == labels_before


def test_a_new_comment_race_lost_to_an_earlier_rival_leaves_one_claim(world: World) -> None:
    rival_body = claim_text("rival-sess", "f/5-rival", claimed_offset=-10, runner=RIVAL)
    world.add_hook({"on": "comment", "repo": REPO, "issue": "5", "add_body": rival_body})
    r = world.claim_as("sess-a", "claude", "laptop")
    assert world.state()["hooks"][0]["fired_at"] is not None
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Stood down" in r.stdout + r.stderr
    assert world.live_sessions() == ["rival-sess"]


def test_a_new_comment_race_won_against_a_later_rival_proceeds(world: World) -> None:
    rival_body = claim_text("rival-sess", "f/5-rival", claimed_offset=5, runner=RIVAL)
    world.add_hook({"on": "comment", "repo": REPO, "issue": "5", "add_body": rival_body})
    r = world.claim_as("sess-a", "claude", "laptop")
    assert world.state()["hooks"][0]["fired_at"] is not None
    assert r.returncode == 0, r.stdout + r.stderr
    assert "status:in-progress" in world.labels()
    mine = [b for b in world.bodies() if '"sess-a"' in b]
    assert len(mine) == 1
    assert payload_of(mine[0])["runner"] == {"agent": "claude", "host": "laptop"}


def test_two_runners_one_after_the_other_leave_exactly_one_claim(world: World) -> None:
    first = world.claim_as("laptop-sess", "claude", "laptop")
    second = world.claim_as("vps-sess", "opencode", "vps-1")
    assert first.returncode == 0, first.stderr
    assert second.returncode == 1
    assert world.live_sessions() == ["laptop-sess"]
    assert the_claim_of(world, "laptop-sess")["runner"] == {"agent": "claude", "host": "laptop"}


def the_claim_of(world: World, session: str) -> dict[str, Any]:
    (body,) = [b for b in world.bodies() if '"' + session + '"' in b]
    return payload_of(body)


# --- D72 item 4: another runner's live claim is respected, a stale one is taken over ----------


def test_a_live_claim_from_another_runner_is_refused_and_left_alone(world: World) -> None:
    body = claim_text("vps-sess", "f/5-vps", runner={"agent": "opencode", "host": "vps-1"})
    world.seed(5, body, ["status:ready", "status:in-progress"])
    r = world.claim_as("laptop-sess", "claude", "laptop")
    assert r.returncode == 1
    assert world.bodies() == [body]
    assert world.live_sessions() == ["vps-sess"]


def test_a_stale_claim_from_another_runner_is_taken_with_steal_and_reason(world: World) -> None:
    body = claim_text(
        "vps-sess", "f/5-vps", heartbeat_ago=300, runner={"agent": "opencode", "host": "vps-1"}
    )
    world.seed(5, body, ["status:ready", "status:in-progress"])
    r = world.claim_as(
        "laptop-sess", "claude", "laptop", "--steal", "--reason", "vps runner stopped"
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert world.live_sessions() == ["laptop-sess"]
    claim = the_claim_of(world, "laptop-sess")
    assert claim["runner"] == {"agent": "claude", "host": "laptop"}
    assert claim["stolen_from"] == "vps-sess"
    assert claim["steal_reason"] == "vps runner stopped"


# --- D72 item 5: after losing, pick offers another issue ----------------------------------------


def test_after_losing_pick_does_not_offer_the_claimed_issue(world: World) -> None:
    cid = released_comment(world)
    rival_body = claim_text("rival-sess", "f/5-rival", claimed_offset=-10, runner=RIVAL)
    world.add_hook({"on": "patch", "repo": REPO, "comment_id": cid, "set_body": rival_body})
    lost = world.claim_as("sess-a", "claude", "laptop")
    assert lost.returncode == 1, lost.stdout + lost.stderr
    # The rival's claim is what the issue carries now, as a real rival would have left it.
    s = world.state()
    s["repos"][REPO]["issues"]["5"]["labels"] = ["status:ready", "status:in-progress"]
    world.write_state(s)

    picked = world.run("pick", "--repo", REPO)
    assert picked.returncode == 0, picked.stderr
    offered = [ln.split("\t")[0] for ln in picked.stdout.splitlines()]
    assert offered == [REPO + "#6"]
