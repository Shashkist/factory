"""#191 review round 1: null times, matrix legs, skipped runs, un-park after a take-over."""

import argparse
import json

import pytest

from factory_tools import claims
from factory_tools.pipeline import merge_gate

T1, T2, T3 = "2026-11-27T10:00:00Z", "2026-11-27T10:10:00Z", "2026-11-27T10:20:00Z"
ZERO = "0001-01-01T00:00:00Z"


def run(
    name: str, conclusion: str, start: str | None = None, status: str = "COMPLETED"
) -> dict[str, str]:
    c = {"name": name, "conclusion": conclusion, "status": status}
    if start:
        c["startedAt"] = start
    return c


def test_the_null_time_is_no_time() -> None:
    assert merge_gate._stamp({"startedAt": ZERO}) is None
    assert merge_gate._stamp({"completedAt": ZERO}) is None
    assert merge_gate._stamp({"startedAt": T1}) is not None


def test_a_cancelled_run_with_a_null_time_is_kept_and_held() -> None:
    pair = [run("u", "CANCELLED", ZERO), run("u", "SUCCESS", T2)]
    kept, reasons = merge_gate._newest_runs(pair)
    assert kept == pair and len(reasons) == 1


def test_a_run_that_has_not_completed_is_never_dropped() -> None:
    queued = run("u", "", T1, status="QUEUED")
    ok = run("u", "SUCCESS", T2)
    assert merge_gate._newest_runs([queued, ok])[0] == [queued, ok]


def test_a_name_of_k_legs_keeps_its_k_newest_runs() -> None:
    a, b, c = run("s", "FAILURE", T1), run("s", "SUCCESS", T2), run("s", "SUCCESS", T3)
    assert merge_gate._newest_runs([a, b, c], lambda: {"s": 2}) == ([b, c], [])
    assert merge_gate._newest_runs([a, b, c]) == ([c], [])


def test_fewer_completed_runs_than_legs_keeps_every_run() -> None:
    # A leg still running: one completed and one in-progress run of a two-leg name.
    done, running = run("s a", "SUCCESS", T1), run("s a", "", T2, status="IN_PROGRESS")
    assert merge_gate._newest_runs([done, running], lambda: {"s a": 2}) == ([done, running], [])
    failed, queued = run("s a", "FAILURE", T1), run("s a", "", ZERO, status="QUEUED")
    kept, _ = merge_gate._newest_runs([failed, queued], lambda: {"s a": 2})
    assert kept == [failed, queued]
    a, b = run("s", "SUCCESS", T1), run("s", "FAILURE", T2)
    assert merge_gate._newest_runs([a, b], lambda: {"s": 3}) == ([a, b], [])


def test_a_tie_at_the_edge_of_the_k_newest_is_held() -> None:
    a, b = run("s", "FAILURE", T1), run("s", "SUCCESS", T1)
    kept, reasons = merge_gate._newest_runs([a, b], lambda: {"s": 1})
    assert kept == [a, b] and len(reasons) == 1


@pytest.mark.parametrize("new", ["SKIPPED", "NEUTRAL"])
def test_a_newer_skipped_run_keeps_the_older_failure(new: str) -> None:
    old, skipped = run("u", "FAILURE", T1), run("u", new, T2)
    assert merge_gate._newest_runs([old, skipped]) == ([old, skipped], [])
    assert merge_gate._newest_runs([skipped, old]) == ([skipped, old], [])


def test_leg_counts_come_from_the_expanded_matrix() -> None:
    reads = merge_gate._Reads(lambda argv: "", None, "o/r", "abc")
    reads.file_read = True
    reads.matrix = [("s ${{ matrix.o }}", ["s a", "s a", "s b"])]
    assert reads.leg_counts() == {"s a": 2, "s b": 1}


def test_retraction_keeps_the_branch_only_when_given() -> None:
    body = claims.retraction("s", "parked", branch="f/a")
    assert (claims.parse_claim(body) or {})["branch"] == "f/a"
    assert "branch" not in (claims.parse_claim(claims.retraction("s", "x")) or {})


def test_unpark_names_the_newest_claim_and_reserves_its_branch() -> None:
    old = {
        "session": "lf-a", "branch": "f/old", "heartbeat": "2020-01-01T00:00:00Z",
        "claimed": "2020-01-01T00:00:00Z", "step": "x", "runner": {},
    }
    comments = [
        {"body": claims.render(old), "url": "u#issuecomment-1"},
        {
            "body": claims.retraction("lf-b", "parked", None, "lf-a", branch="f/new"),
            "url": "u#issuecomment-2",
        },
    ]
    writes: list[list[str]] = []

    def gh(argv: list[str]) -> str:
        if argv[:2] == ["issue", "view"] and "labels" in argv:
            return json.dumps({"labels": [{"name": "status:needs-owner"}]})
        if argv[:2] == ["issue", "view"]:
            return json.dumps({"comments": comments})
        writes.append(argv)
        return ""

    args = argparse.Namespace(number=9, session="lf-new", repo=None, profile=None, force=False)
    assert claims.cmd_unpark(args, gh) == 0
    patched = [w for w in writes if w[:2] == ["api", "-X"]]
    by_id = {w[3].rsplit("/", 1)[1]: claims.parse_claim(w[-1]) or {} for w in patched}
    assert set(by_id) == {"1", "2"}
    assert by_id["2"]["reserved_branch"] == "f/new"
    assert "released" in by_id["1"] and "reserved_branch" not in by_id["1"]
    assert "f/old" not in patched[0][-1] + patched[1][-1]
