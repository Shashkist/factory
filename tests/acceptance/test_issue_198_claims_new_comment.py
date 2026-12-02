"""Issue #198 (D90): a claim always posts a new comment, the lowest comment id wins, a random host.

Observable behaviour only: the `factory-tools` command line (run as `python -m factory_tools`)
against the fake `gh` of tests/acceptance/fake_gh_race.py, which hands out increasing comment
ids, records every call (so every PATCH is visible) and plays scripted rivals. A rival can be
given a lower id than the claimant's own comment ("id") and can stay invisible until the test
reveals it ("hidden"), which stands for a write the other side's read-back did not see.

Contract (D90 items 1-4):
  1  `claim` never edits a comment of another session and never reuses a released comment,
     even its own: a fresh claim posts a new comment. A session edits only its own live
     comment (a repeated `claim`, `heartbeat`, `release`).
  2  Among live claims the winner is the lowest server-assigned comment id; the client clock
     and the session name do not decide. Every claimant reaches the same verdict. The loser
     retracts its own comment (by id) and exits 1 naming the winner. A `heartbeat` that finds
     a lower-id live claim of another session says the claim is the other's, non-zero.
  3  `--steal` of a stale claim posts a new comment with `stolen_from` and `steal_reason`; the
     stale comment is left as it is and is never a rival.
  4  The default host is `host-` plus 8 random hex characters, generated on first use and kept
     in the file `host-label` of the local factory-tools folder (`%LOCALAPPDATA%\\factory-tools`
     on Windows, `$XDG_CONFIG_HOME/factory-tools`, default `~/.config/factory-tools`, elsewhere).
     Nothing derived from the machine name is written anywhere. `--host` and
     FACTORY_RUNNER_HOST still win. An unusable folder falls back to a fresh random label for
     the run and says so on stderr.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT
from test_issue_140_claims import (
    REPO,
    RIVAL,
    SITECUSTOMIZE,
    World,
    claim_text,
    payload_of,
)

HOST_RE = r"host-[0-9a-f]{8}"
NAME_ONE = "EXAM-MACHINE-ONE-7c41"
NAME_TWO = "EXAM-MACHINE-TWO-9b02"

RENAMEABLE = """
import os
import platform
import socket

_name = os.environ.get("EXAM_MACHINE_NAME")
if _name:
    socket.gethostname = lambda: _name
    socket.getfqdn = lambda *a, **k: _name
    platform.node = lambda: _name
    os.environ["COMPUTERNAME"] = _name
    os.environ["HOSTNAME"] = _name
"""

if sys.platform == "win32":
    CONFIG_VAR = "LOCALAPPDATA"
else:
    CONFIG_VAR = "XDG_CONFIG_HOME"


class Lab(World):
    """The World of the #140 exam, plus a private config folder and a renameable machine."""

    def __init__(self, base: Path) -> None:
        super().__init__(base)
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(self.fake())) + RENAMEABLE, encoding="utf-8"
        )
        self.config = base / "config"
        self.config.mkdir()

    @staticmethod
    def fake() -> Path:
        return Path(__file__).resolve().parent / "fake_gh_race.py"

    @property
    def host_file(self) -> Path:
        return self.config / "factory-tools" / "host-label"

    def run(
        self, *argv: str, extra: dict[str, str] | None = None, scrub: bool = True
    ) -> subprocess.CompletedProcess[str]:
        merged = {CONFIG_VAR: str(self.config)}
        merged.update(extra or {})
        return super().run(*argv, extra=merged, scrub=scrub)

    def ids(self, number: int = 5) -> list[int]:
        return [c["id"] for c in self.comments(number)]

    def comment(self, cid: int, number: int = 5) -> dict[str, Any]:
        (found,) = [c for c in self.comments(number) if c["id"] == cid]
        return found

    def body_of_session(self, session: str, number: int = 5) -> tuple[int, str]:
        (found,) = [
            c
            for c in self.comments(number)
            if payload_of(c["body"]).get("session") == session
            and "released" not in payload_of(c["body"])
        ]
        return found["id"], found["body"]

    def comments_of(self, session: str, number: int = 5) -> list[dict[str, Any]]:
        """The claim comments written by a session, live or retracted."""
        return [
            c
            for c in self.comments(number)
            if session in (payload_of(c["body"]).get("session"), payload_of(c["body"]).get("by"))
        ]

    def patched(self, start: int = 0) -> list[int]:
        """Ids of the comments PATCHed by calls from index `start` on."""
        out = []
        for call in self.state()["calls"][start:]:
            if call[:1] == ["api"] and "PATCH" in call:
                m = re.search(r"issues/comments/(\d+)", " ".join(call))
                assert m, call
                out.append(int(m.group(1)))
        return out

    def calls_so_far(self) -> int:
        n: int = len(self.state()["calls"])
        return n

    def reveal(self) -> None:
        s = self.state()
        for item in s.get("pending", []):
            s["repos"][item["repo"]]["issues"][item["issue"]]["comments"].append(item["comment"])
        s["pending"] = []
        self.write_state(s)

    def set_next_id(self, value: int) -> None:
        s = self.state()
        s["next_id"] = value
        self.write_state(s)

    def heartbeat(self, session: str, number: int = 5) -> subprocess.CompletedProcess[str]:
        return self.run("heartbeat", str(number), "--session", session, "--repo", REPO)


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


def rival_hook(
    session: str,
    claimed_offset: float,
    cid: int | None = None,
    *,
    hidden: bool = False,
    stolen_from: str | None = None,
) -> dict[str, Any]:
    body = claim_text(session, "f/5-rival", claimed_offset=claimed_offset, runner=RIVAL)
    if stolen_from:
        payload = payload_of(body)
        payload["stolen_from"] = stolen_from
        payload["steal_reason"] = "rival steals too"
        body = "<!-- pulsesign-issue-claim\n" + json.dumps(payload) + "\n-->\nClaimed by " + session
    hook: dict[str, Any] = {"on": "comment", "repo": REPO, "issue": "5", "add_body": body}
    if cid is not None:
        hook["id"] = cid
    if hidden:
        hook["hidden"] = True
    return hook


def is_live(body: str) -> bool:
    return "released" not in payload_of(body)


def released_by_a_session(lab: Lab, session: str) -> int:
    assert lab.claim(session).returncode == 0
    rel = lab.run("release", "5", "--session", session, "--repo", REPO)
    assert rel.returncode == 0, rel.stderr
    (comment,) = lab.comments()
    assert not is_live(comment["body"])
    cid: int = comment["id"]
    return cid


# --- D90 item 1: a fresh claim never edits another comment, never reuses a released one ------


def test_a_fresh_claim_after_another_sessions_release_posts_a_new_comment(lab: Lab) -> None:
    old = released_by_a_session(lab, "old-sess")
    released_body = lab.comment(old)["body"]
    start = lab.calls_so_far()
    r = lab.claim("sess-a")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(lab.comments()) == 2
    assert old not in lab.patched(start), "a released comment was edited"
    assert lab.comment(old)["body"] == released_body
    new_id, new_body = lab.body_of_session("sess-a")
    assert new_id != old and is_live(new_body)


def test_a_fresh_claim_never_reuses_its_own_released_comment(lab: Lab) -> None:
    old = released_by_a_session(lab, "sess-a")
    released_body = lab.comment(old)["body"]
    start = lab.calls_so_far()
    r = lab.claim("sess-a")
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(lab.comments()) == 2
    assert old not in lab.patched(start)
    assert lab.comment(old)["body"] == released_body
    assert lab.body_of_session("sess-a")[0] != old


def test_a_fresh_claim_never_edits_a_stale_comment_of_another_session(lab: Lab) -> None:
    stale = claim_text("gone-a", "f/5-x", heartbeat_ago=300, runner=RIVAL)
    stale_id = lab.seed(5, stale, ["status:ready", "status:in-progress"])
    start = lab.calls_so_far()
    r = lab.claim("sess-a")
    assert r.returncode == 0, r.stdout + r.stderr
    assert stale_id not in lab.patched(start)
    assert lab.comment(stale_id)["body"] == stale
    assert len(lab.comments()) == 2
    assert lab.body_of_session("sess-a")[0] != stale_id


def test_a_refused_claim_edits_nothing_and_posts_nothing(lab: Lab) -> None:
    body = claim_text("vps-sess", "f/5-vps", runner=RIVAL)
    lab.seed(5, body, ["status:ready", "status:in-progress"])
    start = lab.calls_so_far()
    r = lab.claim("sess-a")
    assert r.returncode == 1
    assert lab.patched(start) == []
    assert lab.bodies() == [body]


def test_a_session_edits_only_its_own_live_comment_on_a_repeated_claim(lab: Lab) -> None:
    assert lab.claim("sess-a").returncode == 0
    mine = lab.ids()
    start = lab.calls_so_far()
    r = lab.claim("sess-a")
    assert r.returncode == 0, r.stdout + r.stderr
    assert lab.ids() == mine, "a repeated claim by the same session must edit its comment"
    assert set(lab.patched(start)) <= set(mine)


def test_heartbeat_and_release_touch_only_the_sessions_own_comment(lab: Lab) -> None:
    old = released_by_a_session(lab, "old-sess")
    assert lab.claim("sess-a").returncode == 0
    mine, _ = lab.body_of_session("sess-a")
    other_body = lab.comment(old)["body"]
    start = lab.calls_so_far()
    assert lab.heartbeat("sess-a").returncode == 0
    rel = lab.run("release", "5", "--session", "sess-a", "--repo", REPO)
    assert rel.returncode == 0, rel.stderr
    touched = lab.patched(start)
    assert touched and set(touched) == {mine}
    assert lab.comment(old)["body"] == other_body
    assert not is_live(lab.comment(mine)["body"])


# --- D90 item 2: the lowest comment id wins, whatever the clocks and the names say -------------

# (rival session, rival `claimed` offset in minutes, rival comment id or None for "after ours",
#  does the claimant, session "sess-m", win)
RACES = {
    "rival-after-us": ("rival-sess", 0, None, True),
    "rival-first": ("rival-sess", 0, 1, False),
    "later-comment-has-earlier-claimed": ("rival-sess", -30, None, True),
    "earlier-comment-has-later-claimed": ("rival-sess", 30, 1, False),
    "same-second-rival-name-sorts-first-but-has-higher-id": ("sess-a", 0, None, True),
    "same-second-rival-name-sorts-last-but-has-lower-id": ("sess-z", 0, 1, False),
}


@pytest.mark.parametrize("case", list(RACES), ids=list(RACES))
def test_the_lowest_comment_id_wins_and_both_sides_agree(lab: Lab, case: str) -> None:
    rival, offset, cid, we_win = RACES[case]
    lab.add_hook(rival_hook(rival, offset, cid))
    labels_before = lab.labels()
    start = lab.calls_so_far()

    r = lab.claim("sess-m")

    assert lab.state()["hooks"][0].get("fired_at") is not None, "the rival never wrote"
    rival_id, rival_body = lab.body_of_session(rival)
    mine = lab.comments_of("sess-m")
    assert len(mine) == 1
    if we_win:
        assert r.returncode == 0, r.stdout + r.stderr
        assert "status:in-progress" in lab.labels()
        assert is_live(mine[0]["body"])
        assert rival_id not in lab.patched(start)
        assert lab.comment(rival_id)["body"] == rival_body
        # The other side, running the same comparison, says the claim is not its own.
        beat = lab.heartbeat(rival)
        assert beat.returncode != 0, beat.stdout + beat.stderr
        assert "sess-m" in beat.stdout + beat.stderr
    else:
        assert r.returncode == 1, r.stdout + r.stderr
        assert rival in r.stdout + r.stderr
        # Our own comment was retracted, by id; the winner's was not touched.
        assert set(lab.patched(start)) == {mine[0]["id"]}
        assert not is_live(lab.comment(mine[0]["id"])["body"])
        assert lab.comment(rival_id)["body"] == rival_body
        assert lab.labels() == labels_before
        beat = lab.heartbeat(rival)
        assert beat.returncode == 0, beat.stdout + beat.stderr


def test_comment_order_in_the_list_does_not_decide(lab: Lab) -> None:
    """The rival has the lower id but is listed behind the claimant's own comment."""
    lab.add_hook(rival_hook("rival-sess", 0, 1))
    r = lab.claim("sess-m")
    ids = lab.ids()
    assert ids.index(1) > 0, "the scenario must list the lower id behind ours"
    assert r.returncode == 1, r.stdout + r.stderr
    assert "rival-sess" in r.stdout + r.stderr


@pytest.mark.parametrize(
    "rival_id", [1, None], ids=["lower-id-appears-late", "higher-id-appears-late"]
)
def test_a_late_write_after_the_read_back_is_settled_by_the_next_heartbeat(
    lab: Lab, rival_id: int | None
) -> None:
    if rival_id is None:
        lab.set_next_id(2000)
    lab.add_hook(rival_hook("rival-sess", 0, 5000 if rival_id is None else rival_id, hidden=True))
    r = lab.claim("sess-m")
    # The rival's comment was not visible to the read-back: this side goes ahead.
    assert r.returncode == 0, r.stdout + r.stderr
    assert lab.state()["hooks"][0].get("fired_at") is not None
    lab.reveal()
    mine, my_body = lab.body_of_session("sess-m")
    rival_comment_id, rival_body = lab.body_of_session("rival-sess")

    mine_beat = lab.heartbeat("sess-m")
    rival_beat = lab.heartbeat("rival-sess")

    if rival_id is not None:  # the rival's comment has the lower id: it is the winner
        assert mine_beat.returncode != 0, mine_beat.stdout + mine_beat.stderr
        assert "rival-sess" in mine_beat.stdout + mine_beat.stderr
        assert rival_beat.returncode == 0, rival_beat.stdout + rival_beat.stderr
        assert lab.comment(rival_comment_id)["body"] != ""
    else:
        assert mine_beat.returncode == 0, mine_beat.stdout + mine_beat.stderr
        assert rival_beat.returncode != 0, rival_beat.stdout + rival_beat.stderr
        assert "sess-m" in rival_beat.stdout + rival_beat.stderr
    assert mine in lab.ids() and rival_comment_id in lab.ids()
    assert rival_body and my_body


def test_a_losing_heartbeat_does_not_overwrite_the_winners_comment(lab: Lab) -> None:
    lab.add_hook(rival_hook("rival-sess", 0, 1, hidden=True))
    assert lab.claim("sess-m").returncode == 0
    lab.reveal()
    winner_body = lab.comment(1)["body"]
    start = lab.calls_so_far()
    beat = lab.heartbeat("sess-m")
    assert beat.returncode != 0
    assert 1 not in lab.patched(start)
    assert lab.comment(1)["body"] == winner_body


# --- D90 item 3: steal posts a new comment and leaves the stale one alone -----------------------


def test_steal_posts_a_new_comment_naming_the_stolen_claim_and_leaves_the_stale_one(
    lab: Lab,
) -> None:
    stale = claim_text("vps-sess", "f/5-vps", heartbeat_ago=300, runner=RIVAL)
    stale_id = lab.seed(5, stale, ["status:ready", "status:in-progress"])
    start = lab.calls_so_far()
    r = lab.claim("laptop-sess", "--steal", "--reason", "vps runner stopped")
    assert r.returncode == 0, r.stdout + r.stderr
    # The stale comment has the lowest id of all, and still is no rival.
    assert lab.comment(stale_id)["body"] == stale
    assert stale_id not in lab.patched(start)
    assert len(lab.comments()) == 2
    new_id, new_body = lab.body_of_session("laptop-sess")
    assert new_id > stale_id
    claim = payload_of(new_body)
    assert claim["stolen_from"] == "vps-sess"
    assert claim["steal_reason"] == "vps runner stopped"


@pytest.mark.parametrize("rival_id", [1, None], ids=["rival-has-lower-id", "rival-has-higher-id"])
def test_two_stealers_of_one_stale_claim_leave_one_winner(lab: Lab, rival_id: int | None) -> None:
    stale = claim_text("vps-sess", "f/5-vps", heartbeat_ago=300, runner=RIVAL)
    stale_id = lab.seed(5, stale, ["status:ready", "status:in-progress"])
    lab.add_hook(rival_hook("rival-sess", 0, rival_id, stolen_from="vps-sess"))
    start = lab.calls_so_far()

    r = lab.claim("sess-m", "--steal", "--reason", "vps runner stopped")

    assert lab.state()["hooks"][0].get("fired_at") is not None
    assert lab.comment(stale_id)["body"] == stale
    assert stale_id not in lab.patched(start)
    rival_id_real, _ = lab.body_of_session("rival-sess")
    beat = lab.heartbeat("rival-sess")
    if rival_id is None:
        assert r.returncode == 0, r.stdout + r.stderr
        assert beat.returncode != 0, beat.stdout + beat.stderr
    else:
        assert r.returncode == 1, r.stdout + r.stderr
        assert "rival-sess" in r.stdout + r.stderr
        mine = lab.comments_of("sess-m")
        assert len(mine) == 1 and not is_live(mine[0]["body"])
        assert beat.returncode == 0, beat.stdout + beat.stderr
    assert rival_id_real in lab.ids()


@pytest.mark.parametrize("rival_id", [1, None], ids=["rival-has-lower-id", "rival-has-higher-id"])
def test_a_plain_claim_racing_over_a_stale_claim_has_one_winner(
    lab: Lab, rival_id: int | None
) -> None:
    stale = claim_text("vps-sess", "f/5-vps", heartbeat_ago=300, runner=RIVAL)
    lab.seed(5, stale, ["status:ready", "status:in-progress"])
    lab.add_hook(rival_hook("rival-sess", 0, rival_id))
    r = lab.claim("sess-m")
    assert r.returncode == (0 if rival_id is None else 1), r.stdout + r.stderr
    beat = lab.heartbeat("rival-sess")
    assert (beat.returncode == 0) == (rival_id is not None), beat.stdout + beat.stderr


# --- D90 item 4: a random host label, kept in the local config folder ---------------------------


def machine_hashes(*names: str) -> set[str]:
    return {
        "host-" + hashlib.sha256(variant.encode()).hexdigest()[:8]
        for n in names
        for variant in (n, n.lower(), n.upper())
    }


def host_of(lab: Lab, number: int) -> str:
    (body,) = lab.bodies(number)
    host: str = payload_of(body)["runner"]["host"]
    return host


def test_the_default_host_is_a_random_label_that_is_no_hash_of_the_machine_name(lab: Lab) -> None:
    r = lab.claim("sess-a", extra={"EXAM_MACHINE_NAME": NAME_ONE})
    assert r.returncode == 0, r.stderr
    host = host_of(lab, 5)
    assert re.fullmatch(HOST_RE, host), host
    assert host not in machine_hashes(NAME_ONE)
    assert payload_of(lab.bodies()[0])["runner"]["agent"] == "claude"


def test_the_label_is_stable_across_claims_and_kept_in_the_local_factory_tools_folder(
    lab: Lab,
) -> None:
    assert not lab.host_file.exists()
    assert lab.claim("sess-a", number=5).returncode == 0
    assert lab.claim("sess-a", number=6).returncode == 0
    host = host_of(lab, 5)
    assert host_of(lab, 6) == host
    assert lab.host_file.is_file(), "the label is not kept in " + str(lab.host_file)
    assert lab.host_file.read_text(encoding="utf-8").strip() == host


def test_the_label_does_not_change_when_the_machine_is_renamed(lab: Lab) -> None:
    assert lab.claim("sess-a", number=5, extra={"EXAM_MACHINE_NAME": NAME_ONE}).returncode == 0
    assert lab.claim("sess-a", number=6, extra={"EXAM_MACHINE_NAME": NAME_TWO}).returncode == 0
    first, second = host_of(lab, 5), host_of(lab, 6)
    assert re.fullmatch(HOST_RE, first), first
    assert first == second
    assert first not in machine_hashes(NAME_ONE, NAME_TWO)


def test_a_label_already_in_the_config_folder_is_the_one_used(lab: Lab) -> None:
    lab.host_file.parent.mkdir(parents=True)
    lab.host_file.write_text("host-0a1b2c3d\n", encoding="utf-8")
    assert lab.claim("sess-a").returncode == 0
    assert host_of(lab, 5) == "host-0a1b2c3d"


def test_two_fresh_config_folders_get_different_labels_on_the_same_machine(
    lab: Lab, tmp_path: Path
) -> None:
    other = tmp_path / "other-config"
    other.mkdir()
    name = {"EXAM_MACHINE_NAME": NAME_ONE}
    assert lab.claim("sess-a", number=5, extra=name).returncode == 0
    assert lab.claim("sess-a", number=6, extra={**name, CONFIG_VAR: str(other)}).returncode == 0
    first, second = host_of(lab, 5), host_of(lab, 6)
    assert re.fullmatch(HOST_RE, second), second
    assert first != second, "the label is derived from something the two runs share"


def test_the_config_folder_default_when_the_variable_is_not_set(lab: Lab) -> None:
    if sys.platform == "win32":
        r = lab.claim("sess-a")
        assert r.returncode == 0, r.stderr
        assert (lab.config / "factory-tools" / "host-label").is_file()
    else:
        r = lab.claim("sess-a", extra={"XDG_CONFIG_HOME": ""})
        assert r.returncode == 0, r.stderr
        assert (lab.home / ".config" / "factory-tools" / "host-label").is_file()


def test_the_label_is_not_written_inside_the_repository_or_the_work_folder(lab: Lab) -> None:
    assert lab.claim("sess-a").returncode == 0
    host = host_of(lab, 5)
    for tree in (lab.cwd, ROOT / "docs", ROOT / ".factory"):
        for path in tree.rglob("*"):
            if path.is_file() and path.stat().st_size < 1_000_000 and ".git" not in path.parts:
                assert path.name != "host-label", str(path)
                try:
                    text = path.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                assert host not in text, "the label was written into " + str(path)


def test_flag_and_environment_still_win_over_the_stored_label(lab: Lab) -> None:
    lab.host_file.parent.mkdir(parents=True)
    lab.host_file.write_text("host-0a1b2c3d\n", encoding="utf-8")
    assert lab.claim("sess-a", "--host", "vps-flag", number=5).returncode == 0
    assert lab.claim("sess-a", number=6, extra={"FACTORY_RUNNER_HOST": "vps-env"}).returncode == 0
    assert host_of(lab, 5) == "vps-flag"
    assert host_of(lab, 6) == "vps-env"
    assert lab.host_file.read_text(encoding="utf-8").strip() == "host-0a1b2c3d"


def test_an_unusable_config_folder_gives_a_fresh_random_label_and_a_note_on_stderr(
    lab: Lab, tmp_path: Path
) -> None:
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the folder should be", encoding="utf-8")
    name = {"EXAM_MACHINE_NAME": NAME_ONE, CONFIG_VAR: str(blocker)}
    r = lab.claim("sess-a", extra=name)
    assert r.returncode == 0, r.stdout + r.stderr
    host = host_of(lab, 5)
    assert re.fullmatch(HOST_RE, host), host
    assert host not in machine_hashes(NAME_ONE)
    assert r.stderr.strip(), "the fallback must be said on stderr"
    assert NAME_ONE.lower() not in (r.stdout + r.stderr).lower()


def test_the_raw_machine_name_and_its_hash_never_reach_a_comment_or_the_output(lab: Lab) -> None:
    name = {"EXAM_MACHINE_NAME": NAME_ONE}
    runs = [
        lab.claim("sess-a", extra=name),
        lab.heartbeat("sess-a"),
        lab.run("status", "--repo", REPO, extra=name),
        lab.run("stale", "--older-than", "0", "--repo", REPO, extra=name),
        lab.run("release", "5", "--session", "sess-a", "--repo", REPO, extra=name),
    ]
    seen = json.dumps(lab.state()) + "".join(x.stdout + x.stderr for x in runs)
    assert NAME_ONE.lower() not in seen.lower()
    for label in machine_hashes(NAME_ONE):
        assert label not in seen
    assert lab.host_file.is_file()
    assert NAME_ONE.lower() not in lab.host_file.read_text(encoding="utf-8").lower()


# --- D90 amendment 1 items 3-5 -------------------------------------------------------------------


def test_stealing_a_live_claim_posts_a_new_comment_and_the_stolen_session_is_told(
    lab: Lab,
) -> None:
    live = claim_text("vps-sess", "f/5-vps", heartbeat_ago=1, runner=RIVAL)
    live_id = lab.seed(5, live, ["status:ready", "status:in-progress"])
    start = lab.calls_so_far()
    r = lab.claim("laptop-sess", "--steal", "--reason", "vps runner is wedged")
    assert r.returncode == 0, r.stdout + r.stderr
    assert live_id not in lab.patched(start)
    assert lab.comment(live_id)["body"] == live
    assert len(lab.comments()) == 2
    claim = payload_of(lab.body_of_session("laptop-sess")[1])
    assert claim["stolen_from"] == "vps-sess"
    assert claim["steal_reason"] == "vps runner is wedged"
    beat = lab.heartbeat("vps-sess")
    assert beat.returncode != 0, beat.stdout + beat.stderr
    assert "laptop-sess" in beat.stdout + beat.stderr


def test_a_loser_says_stood_down_and_names_the_winner(lab: Lab) -> None:
    lab.add_hook(rival_hook("rival-sess", 0, 1))
    r = lab.claim("sess-m")
    assert r.returncode == 1, r.stdout + r.stderr
    out = r.stdout + r.stderr
    assert "Stood down" in out
    assert "rival-sess" in out


@pytest.mark.parametrize("heartbeat_ago", [1, 300], ids=["stolen-live", "stolen-stale"])
def test_status_json_hides_a_claim_named_in_a_live_claims_stolen_from(
    lab: Lab, heartbeat_ago: float
) -> None:
    old = claim_text("vps-sess", "f/5-vps", heartbeat_ago=heartbeat_ago, runner=RIVAL)
    lab.seed(5, old, ["status:ready", "status:in-progress"])
    r = lab.claim("laptop-sess", "--steal", "--reason", "taking over")
    assert r.returncode == 0, r.stdout + r.stderr
    rows = lab.status_rows()
    assert [x["claim"]["session"] for x in rows if x["number"] == 5] == ["laptop-sess"]


def test_status_json_shows_the_newest_live_claim_not_the_stale_one_left_behind(lab: Lab) -> None:
    stale = claim_text("gone-a", "f/5-x", heartbeat_ago=300, runner=RIVAL)
    lab.seed(5, stale, ["status:ready", "status:in-progress"])
    assert lab.claim("sess-a").returncode == 0
    rows = [x for x in lab.status_rows() if x["number"] == 5]
    assert [x["claim"]["session"] for x in rows] == ["sess-a"]


def test_stale_does_not_list_a_claim_that_a_live_claim_names_in_stolen_from(lab: Lab) -> None:
    old = claim_text("vps-sess", "f/5-vps", heartbeat_ago=300, runner=RIVAL)
    lab.seed(5, old, ["status:ready", "status:in-progress"])
    r = lab.claim("laptop-sess", "--steal", "--reason", "taking over")
    assert r.returncode == 0, r.stdout + r.stderr
    out = lab.run("stale", "--older-than", "90", "--repo", REPO)
    assert out.returncode == 0, out.stderr
    assert "vps-sess" not in out.stdout


# --- review round 1: steal-back, a quiet own claim, the host label's folder ----------------------


def test_a_steal_back_leaves_exactly_one_holder_and_every_command_agrees(lab: Lab) -> None:
    assert lab.claim("sess-a").returncode == 0
    first = lab.run("claim", "5", "--session", "sess-b", "--branch", "f/5-x", "--repo", REPO,
                    "--steal", "--reason", "a is wedged")  # fmt: skip
    assert first.returncode == 0, first.stdout + first.stderr
    back = lab.claim("sess-a", "--steal", "--reason", "b took it by mistake")
    assert back.returncode == 0, back.stdout + back.stderr

    # An older steal never hides a newer claim: A's newest comment is the one that stands.
    rows = [x for x in lab.status_rows() if x["number"] == 5]
    assert [x["claim"]["session"] for x in rows] == ["sess-a"]
    stale = lab.run("stale", "--older-than", "0", "--repo", REPO)
    assert stale.returncode == 0, stale.stderr
    assert "sess-b" not in stale.stdout
    picked = lab.run("pick", "--repo", REPO)
    assert picked.returncode == 0, picked.stderr
    assert [ln.split("\t")[0] for ln in picked.stdout.splitlines()] == [REPO + "#6"]

    # A third session cannot take it, and leaves no live claim behind.
    third = lab.claim("sess-c")
    assert third.returncode != 0, third.stdout + third.stderr
    assert [c for c in lab.comments_of("sess-c") if is_live(c["body"])] == []
    assert lab.heartbeat("sess-a").returncode == 0
    assert lab.heartbeat("sess-b").returncode != 0
    assert [x["claim"]["session"] for x in lab.status_rows() if x["number"] == 5] == ["sess-a"]


def test_a_quiet_own_claim_is_not_edited_to_win_a_new_comment_is_posted(lab: Lab) -> None:
    quiet = claim_text("sess-m", "f/5-x", heartbeat_ago=300, claimed_offset=-310, runner=RIVAL)
    quiet_id = lab.seed(5, quiet, ["status:ready", "status:in-progress"])
    rival = claim_text("rival-sess", "f/5-rival", runner=RIVAL)
    rival_id = lab.seed(5, rival)
    assert rival_id > quiet_id
    start = lab.calls_so_far()

    r = lab.claim("sess-m")

    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    assert "Stood down" in out
    assert "rival-sess" in out
    assert quiet_id not in lab.patched(start), "a quiet own claim was edited to win"
    assert lab.comment(quiet_id)["body"] == quiet
    assert lab.comment(rival_id)["body"] == rival
    assert rival_id not in lab.patched(start)
    posted = [c for c in lab.comments() if c["id"] > rival_id]
    assert len(posted) == 1, "the claim must be posted anew, with an id above the rival's"
    assert payload_of(posted[0]["body"])["session"] == "sess-m"
    assert not is_live(posted[0]["body"]), "the loser retracts its new comment"
    # The rival is the only live holder.
    assert lab.heartbeat("rival-sess").returncode == 0
    rows = [x for x in lab.status_rows() if x["number"] == 5]
    assert [x["claim"]["session"] for x in rows][-1:] == ["rival-sess"]
    assert "status:in-progress" in lab.labels()


def test_the_shared_world_keeps_the_host_label_in_its_own_temporary_config_folder(
    tmp_path: Path,
) -> None:
    """A plain #140 World (no Lab override) must never write the label into the user's folder."""
    base = tmp_path / "plain"
    base.mkdir()
    plain = World(base)
    r = plain.claim("sess-a")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (base / "local-config" / "factory-tools" / "host-label").is_file()
