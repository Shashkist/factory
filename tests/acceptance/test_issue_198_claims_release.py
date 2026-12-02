"""Issue #198, review round 2 on PR #247: a release leaves no claim behind (D90).

A claim now posts a new comment next to the one it replaces. The comment it replaced (a stale
claim of another session, or the session's own quiet one) must not come back when the new claim
is released: after `release` the issue is free for `status`, `stale`, the claim lookup behind
`worktrees prune --issue` (`claims.find_claim`) and `pick`.

Observable behaviour only, through the `factory-tools` command line against the fake `gh` of
tests/acceptance/fake_gh_race.py (and `find_claim` called in a process wired to the same fake).
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import SRC
from test_issue_140_claims import REPO, RIVAL, claim_text, payload_of
from test_issue_198_claims_new_comment import Lab, is_live

READY = ["status:ready", "status:in-progress"]

LOOKUP = """
import json
from factory_tools import claims
claim, cid = claims.find_claim(5, claims.scoped(claims._run, {repo!r}))
print(json.dumps({{"found": claim is not None, "id": cid,
                   "released": claim is not None and "released" in claim}}))
"""


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


def lookup(lab: Lab) -> dict[str, Any]:
    """What `worktrees prune --issue` asks: `find_claim` of issue 5, against the fake gh."""
    e = dict(os.environ)
    e.update(
        {
            "FAKE_GH_STATE": str(lab.state_path),
            "HOME": str(lab.home),
            "USERPROFILE": str(lab.home),
            "PYTHONPATH": str(lab.site) + os.pathsep + str(SRC),
            "PYTHONIOENCODING": "utf-8",
        }
    )
    r = subprocess.run(
        [sys.executable, "-c", LOOKUP.format(repo=REPO)],
        cwd=lab.cwd, env=e, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    out: dict[str, Any] = json.loads(r.stdout.strip().splitlines()[-1])
    return out


def assert_free(lab: Lab, *sessions: str) -> None:
    rows = [x for x in lab.status_rows() if x["number"] == 5]
    assert rows == [], "status still shows a claim: " + json.dumps(rows)
    stale = lab.run("stale", "--older-than", "0", "--repo", REPO)
    assert stale.returncode == 0, stale.stderr
    for name in sessions:
        assert name not in stale.stdout, "stale still lists " + name + ": " + stale.stdout
    found = lookup(lab)
    assert not found["found"], "find_claim still returns a claim: " + json.dumps(found)
    picked = lab.run("pick", "--repo", REPO)
    assert picked.returncode == 0, picked.stderr
    offered = [ln.split("\t")[0] for ln in picked.stdout.splitlines()]
    assert REPO + "#5" in offered, "pick does not treat the issue as free: " + picked.stdout


def release(lab: Lab, session: str) -> None:
    r = lab.run("release", "5", "--session", session, "--repo", REPO)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_steal_of_a_stale_claim_then_release_leaves_no_claim(lab: Lab) -> None:
    stale = claim_text("gone-c", "f/5-x", heartbeat_ago=300, runner=RIVAL)
    lab.seed(5, stale, READY)
    r = lab.claim("sess-s", "--steal", "--reason", "gone-c stopped")
    assert r.returncode == 0, r.stdout + r.stderr
    release(lab, "sess-s")
    assert_free(lab, "gone-c", "sess-s")


def test_a_plain_claim_over_a_stale_claim_then_release_leaves_no_claim(lab: Lab) -> None:
    stale = claim_text("gone-c", "f/5-x", heartbeat_ago=300, runner=RIVAL)
    lab.seed(5, stale, READY)
    r = lab.claim("sess-s")
    assert r.returncode == 0, r.stdout + r.stderr
    release(lab, "sess-s")
    assert_free(lab, "gone-c", "sess-s")


def test_a_reclaim_over_the_sessions_own_quiet_comment_then_release_leaves_no_claim(
    lab: Lab,
) -> None:
    quiet = claim_text("sess-s", "f/5-x", heartbeat_ago=300, claimed_offset=-310, runner=RIVAL)
    lab.seed(5, quiet, READY)
    r = lab.claim("sess-s")
    assert r.returncode == 0, r.stdout + r.stderr
    release(lab, "sess-s")
    assert_free(lab, "sess-s")


def test_a_heartbeat_after_the_release_does_not_revive_the_old_quiet_comment(lab: Lab) -> None:
    quiet = claim_text("sess-s", "f/5-x", heartbeat_ago=300, claimed_offset=-310, runner=RIVAL)
    lab.seed(5, quiet, READY)
    assert lab.claim("sess-s").returncode == 0
    release(lab, "sess-s")
    beat = lab.heartbeat("sess-s")
    assert beat.returncode != 0, "a heartbeat after the release found a claim: " + beat.stdout
    assert [x for x in lab.status_rows() if x["number"] == 5] == []
    assert not lookup(lab)["found"]
    live = [c for c in lab.comments_of("sess-s") if is_live(c["body"])]
    assert live == [], "a comment of the released session is live again"


def test_a_holder_that_steals_again_then_releases_once_leaves_the_issue_free(lab: Lab) -> None:
    assert lab.claim("sess-s").returncode == 0
    again = lab.claim("sess-s", "--steal", "--reason", "taking my own claim again")
    assert again.returncode == 0, again.stdout + again.stderr
    release(lab, "sess-s")
    assert_free(lab, "sess-s")
    beat = lab.heartbeat("sess-s")
    assert beat.returncode != 0, beat.stdout + beat.stderr


def sessionless() -> str:
    payload = payload_of(claim_text("x", "f/5-x", runner=RIVAL))
    del payload["session"]
    return "<!-- pulsesign-issue-claim\n" + json.dumps(payload) + "\n-->\nClaimed"


def test_a_claim_without_a_session_is_not_hidden_by_a_higher_id_claim_without_stolen_from(
    lab: Lab,
) -> None:
    first = lab.seed(5, sessionless(), READY)
    second = lab.seed(5, claim_text("other-sess", "f/5-o", runner=RIVAL))
    assert second > first
    assert "stolen_from" not in payload_of(lab.comment(second)["body"])
    rows = [x for x in lab.status_rows() if x["number"] == 5]
    assert len(rows) == 1, rows
    # Two unrelated live claims: the lowest comment id is shown (D90 amendment 2).
    assert rows[0]["claim"].get("session") is None, "the claim without a session was hidden"


def test_a_late_retraction_finds_the_new_comment_when_the_session_has_a_quiet_own_one(
    lab: Lab,
) -> None:
    quiet = claim_text("sess-s", "f/5-x", heartbeat_ago=300, claimed_offset=-310, runner=RIVAL)
    quiet_id = lab.seed(5, quiet, READY)
    rival_id = lab.seed(5, claim_text("rival-r", "f/5-r", runner=RIVAL))
    new_id = rival_id + 1
    s = lab.state()
    assert s["next_id"] == new_id
    s["lag_once"] = [new_id]
    lab.write_state(s)

    r = lab.claim("sess-s")

    out = r.stdout + r.stderr
    assert r.returncode != 0, out
    assert "Stood down" in out and "rival-r" in out
    assert lab.state().get("lag_once") == [], "the read-back never lagged: scenario not played"
    assert new_id in lab.ids(), "the claim was not posted anew"
    assert not is_live(lab.comment(new_id)["body"]), "the new comment of the loser stays live"
    assert is_live(lab.comment(rival_id)["body"])
    assert lab.comment(quiet_id)["body"] == quiet

    release(lab, "rival-r")
    live = [c["id"] for c in lab.comments() if c["id"] > quiet_id and is_live(c["body"])]
    assert live == [], "a live comment is left after the rival released: " + str(live)
    taken = lab.claim("sess-n")
    assert taken.returncode == 0, "the issue is not free: " + taken.stdout + taken.stderr
