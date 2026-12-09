"""Exam for #361: debt budget follow-ups (steal-back, released steal, malformed `stolen_from`).

Contract: decision D118 (amendment 3: a live claim counts toward K by when the issue was FIRST
claimed, found along the `stolen_from` chain of the issue's claim comments) and the manager's
calls on the open points of #361:

1. Steal-back. A claims, B steals, A steals back. The retraction `claims.py` leaves on A's older
   comment keeps no `claimed`; the debt age is still A's FIRST claim time (the retraction is the
   comment that was created first, so `createdAt` shows it), not B's. The comments are ordered by
   `createdAt`, not by their place in the list.
2. Released steal. A claims, B steals from A, B releases, C claims plain (`stolen_from: A`). The
   walk stops at the released comment, so the age is C's own claim time, not A's.
5. A non-string `stolen_from` (a number, a list, null, a mapping in a hand-edited comment) ends the
   chain at that comment: no exception, and the budget stays ON for the pick.

Items 3, 4, 6, 7 are wording or optional and have no case here. The #176 exam must still pass.

How a case reads the age: there is one live claim on a non-debt issue and a completed debt closure
at 2026-11-25T12:00Z (K from closures alone = 3). The live claim counts toward K only when its
first-claimed time is after that closure; with it K = 4 and the budget puts the oldest debt issue
first (`debt budget:` line with K = 4). So the pick output tells which time the walk used.

Fixtures: the claim comments are written with the real writer (`claims.render`, and the
retraction through `claims._retract_older`, which is what a steal-back runs).

Mutation check (wrong implementations this exam catches, and the case that fails each):
  M1 steal-back stops at the retraction (no `claimed`)  -> test_a_steal_back_keeps_the_first_*
  M2 walks by list position, not by `createdAt`         -> test_the_comments_are_ordered_by_*
  M3 a released steal still hands on the old time       -> test_a_release_after_a_steal_*
  M4 a plain steal no longer walks (over-correction)    -> test_a_live_steal_*, test_a_steal_back_*
  M5 a non-string `stolen_from` raises or turns it off  -> test_a_non_string_stolen_from_*
"""

import re
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import SRC
from test_issue_176_debt_budget import FRONT as FRONT_ORDER
from test_issue_176_debt_budget import NORMAL as NORMAL_ORDER
from test_issue_176_debt_budget import PROFILE5, F, World, budget_lines, hist, nums, std

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from factory_tools import claims  # noqa: E402

ISSUE = 50
A, B, C = "sess-a", "sess-b", "sess-c"
RUNNER = {"agent": "claude", "host": "host-0123abcd"}

# hist("n n n d") closes the debt issue at 2026-11-25T12:00:00Z, three plain ones after it.
CLOSURES = "n n n d"
BEFORE_DEBT_CLOSE = "2026-11-10T09:00:00Z"
STEAL_1 = "2026-11-12T09:00:00Z"
AFTER_DEBT_CLOSE = "2026-11-26T08:00:00Z"
LATER = "2026-11-27T08:00:00Z"


def claim_comment(
    cid: int, session: str, claimed: str, created: str, *, stolen_from: Any = None,
    live: bool = False,
) -> dict[str, Any]:
    """A claim comment as GitHub lists it, its body written by the real `claims.render`."""
    data: dict[str, Any] = {
        "session": session,
        "branch": f"f/{ISSUE}-x",
        "worktree": "",
        "claimed": claimed,
        "heartbeat": claims.now() if live else "2026-11-01T00:00:00+00:00",
        "step": "working",
        "runner": RUNNER,
    }
    if stolen_from is not None:
        data["stolen_from"] = stolen_from
    return comment(cid, claims.render(data), created)


def comment(cid: int, body: str, created: str) -> dict[str, Any]:
    return {
        "id": cid,
        "body": body,
        "createdAt": created,
        "url": f"https://github.com/{F}/issues/{ISSUE}#issuecomment-{cid}",
    }


def retract_like_a_steal_back(older: dict[str, Any], newer: dict[str, Any]) -> dict[str, Any]:
    """The older comment of the session after the real `_retract_older` ran on it (edited in
    place: it keeps its id, position and `createdAt`)."""
    session = claims.parse_claim(older["body"])
    assert session is not None
    written: list[list[str]] = []

    def run(args: list[str]) -> str:
        written.append(args)
        return ""

    read = [
        (claims.parse_claim(older["body"]) or {}, older["id"]),
        (claims.parse_claim(newer["body"]) or {}, newer["id"]),
    ]
    claims._retract_older(ISSUE, read, session["session"], newer["id"], "taken back", run)
    assert len(written) == 1, written
    body = written[0][-1]
    assert body.startswith("body=")
    assert "released" in (claims.parse_claim(body[5:]) or {})
    return {**older, "body": body[5:]}


def pick(tmp_path: Path, comments: list[dict[str, Any]]) -> tuple[list[str], list[str], str]:
    """(issue numbers in pick order, `debt budget:` lines, stderr) with one live claim on a
    plain issue whose comments are given, a debt closure and three plain closures."""
    open_ = std()
    open_[str(ISSUE)] = {
        "title": "In flight",
        "labels": ["priority:p1", "status:in-progress"],
        "created": "2026-11-15T00:00:00Z",
        "body": "",
        "state": "open",
        "comments": comments,
    }
    w = World(tmp_path, {F: {**open_, **hist(CLOSURES)}})
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    return nums(r.stdout.splitlines()), budget_lines(r.stderr), r.stderr


def assert_not_counted(tmp_path: Path, comments: list[dict[str, Any]]) -> None:
    got, lines, err = pick(tmp_path, comments)
    assert got == NORMAL_ORDER, err
    assert lines == [], err


def assert_counted(tmp_path: Path, comments: list[dict[str, Any]]) -> None:
    got, lines, err = pick(tmp_path, comments)
    assert got == FRONT_ORDER, err
    assert len(lines) == 1, err
    assert f"{F}#21" in lines[0]
    assert re.search(r"(?<![\d#])4(?!\d)", lines[0]), lines[0]


# --- item 1: steal-back ---


def steal_back(a_first: str, b_time: str, a_again: str) -> list[dict[str, Any]]:
    first = claim_comment(101, A, a_first, a_first)
    stolen = claim_comment(102, B, b_time, b_time, stolen_from=A)
    back = claim_comment(103, A, a_again, a_again, stolen_from=B, live=True)
    return [retract_like_a_steal_back(first, back), stolen, back]


def test_a_steal_back_keeps_the_first_claim_time_of_the_stealer_back(tmp_path: Path) -> None:
    # A claimed before the debt close, B stole after it, A took it back: first claim is A's
    assert_not_counted(tmp_path, steal_back(BEFORE_DEBT_CLOSE, AFTER_DEBT_CLOSE, LATER))


def test_a_steal_back_is_a_new_claim_when_the_first_claim_is_after_the_debt_close(
    tmp_path: Path,
) -> None:
    # control: the first claim itself is after the debt close, so the claim counts
    assert_counted(tmp_path, steal_back(AFTER_DEBT_CLOSE, "2026-11-26T20:00:00Z", LATER))


def test_the_comments_are_ordered_by_created_at_not_by_their_place_in_the_list(
    tmp_path: Path,
) -> None:
    ordered = steal_back(BEFORE_DEBT_CLOSE, AFTER_DEBT_CLOSE, LATER)
    shuffled = [ordered[2], ordered[1], ordered[0]]  # the retraction is listed last
    assert_not_counted(tmp_path, shuffled)


def test_the_steal_back_age_does_not_depend_on_the_ids_when_only_created_at_orders(
    tmp_path: Path,
) -> None:
    # same story, the retraction listed after the stolen comment but created first
    ordered = steal_back(BEFORE_DEBT_CLOSE, AFTER_DEBT_CLOSE, LATER)
    assert_not_counted(tmp_path, [ordered[1], ordered[0], ordered[2]])


def test_a_live_steal_keeps_the_time_of_the_session_it_stole_from(tmp_path: Path) -> None:
    # unchanged behaviour: A claimed before the debt close, B stole and is live
    a = claim_comment(101, A, BEFORE_DEBT_CLOSE, BEFORE_DEBT_CLOSE)
    b = claim_comment(102, B, AFTER_DEBT_CLOSE, AFTER_DEBT_CLOSE, stolen_from=A, live=True)
    assert_not_counted(tmp_path, [a, b])


# --- item 2: a steal that was released, then a plain claim ---


def released_steal(c_time: str) -> list[dict[str, Any]]:
    a = claim_comment(101, A, BEFORE_DEBT_CLOSE, BEFORE_DEBT_CLOSE)
    released = comment(
        102, claims.retraction(B, "done with it", RUNNER, A), STEAL_1
    )  # B's comment, edited in place at its release; keeps `stolen_from`
    c = claim_comment(103, C, c_time, c_time, stolen_from=A, live=True)
    return [a, released, c]


def test_a_release_after_a_steal_ends_the_walk_so_the_plain_claim_counts_from_its_own_time(
    tmp_path: Path,
) -> None:
    assert_counted(tmp_path, released_steal(AFTER_DEBT_CLOSE))


def test_a_release_after_a_steal_does_not_count_a_claim_made_before_the_debt_close(
    tmp_path: Path,
) -> None:
    # control: C's own time is before the debt close, so it is not counted either way
    comments = released_steal(BEFORE_DEBT_CLOSE)
    comments[0] = claim_comment(101, A, "2026-11-01T09:00:00Z", "2026-11-01T09:00:00Z")
    assert_not_counted(tmp_path, comments)


# --- item 5: a non-string `stolen_from` ends the chain ---

MALFORMED = [5, 1.5, True, ["sess-a"], {"session": "sess-a"}, None]


@pytest.mark.parametrize("bad", MALFORMED, ids=lambda v: type(v).__name__)
def test_a_non_string_stolen_from_ends_the_chain_and_the_budget_stays_on(
    tmp_path: Path, bad: Any
) -> None:
    older = claim_comment(101, A, BEFORE_DEBT_CLOSE, BEFORE_DEBT_CLOSE)
    live = claim_comment(102, B, AFTER_DEBT_CLOSE, AFTER_DEBT_CLOSE, stolen_from=A, live=True)
    parsed = claims.parse_claim(live["body"])
    assert parsed is not None
    parsed["stolen_from"] = bad
    live = {**live, "body": claims.render(parsed)}
    got, lines, err = pick(tmp_path, [older, live])
    # the chain ends at the claim itself: its own time (after the debt close) counts, K = 4
    assert got == FRONT_ORDER, err
    assert len(lines) == 1 and f"{F}#21" in lines[0], err
    assert "Traceback" not in err and "TypeError" not in err, err
    assert "the debt budget is off" not in err, err


MIDDLE = [5, ["sess-a"], {"session": "sess-a"}, None]


@pytest.mark.parametrize("bad", MIDDLE, ids=lambda v: type(v).__name__)
def test_a_non_string_stolen_from_in_the_middle_of_a_chain_ends_it_there(
    tmp_path: Path, bad: Any
) -> None:
    a = claim_comment(101, A, BEFORE_DEBT_CLOSE, BEFORE_DEBT_CLOSE)
    mid = claim_comment(102, B, AFTER_DEBT_CLOSE, AFTER_DEBT_CLOSE, stolen_from=A)
    parsed = claims.parse_claim(mid["body"])
    assert parsed is not None
    parsed["stolen_from"] = bad
    mid = {**mid, "body": claims.render(parsed)}
    live = claim_comment(103, C, LATER, LATER, stolen_from=B, live=True)
    got, lines, err = pick(tmp_path, [a, mid, live])
    # the walk ends at B's comment: B's time (after the debt close) is the first-claimed time
    assert got == FRONT_ORDER, err
    assert len(lines) == 1, err
    assert "the debt budget is off" not in err, err


def test_a_string_stolen_from_still_walks_to_the_first_claim(tmp_path: Path) -> None:
    # control for the two cases above: the same shapes with a proper string walk back to A
    a = claim_comment(101, A, BEFORE_DEBT_CLOSE, BEFORE_DEBT_CLOSE)
    mid = claim_comment(102, B, AFTER_DEBT_CLOSE, AFTER_DEBT_CLOSE, stolen_from=A)
    live = claim_comment(103, C, LATER, LATER, stolen_from=B, live=True)
    assert_not_counted(tmp_path, [a, mid, live])
