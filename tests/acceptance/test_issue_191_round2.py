"""Issue #191, review round 1 of PR #333: cases the first exam missed.

Observable behaviour only: the real `factory-tools merge-gate`, `unpark` and `claim` against
the fakes the first exam already uses.

  1  gh's null time `0001-01-01T00:00:00Z` counts as missing, and missing holds; a run that is
     not COMPLETED is never dropped as older.
  2  Matrix legs with real, distinct timestamps are all kept (k legs for a name the head's
     workflow expands to k), and a re-run of one leg is judged by its newest run.
  3  A newer SKIPPED or NEUTRAL run does not hide an older FAILURE of the same check.
  4  `unpark` after a take-over names the claim not hidden by a later claim, and its
     reservation survives the ordinary release of the older claim.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from merge_gate_world import Gate
from test_issue_12_claims import FACTORY, World, claim_body
from test_issue_80_gate_pinned_workflows import good_rollup
from test_issue_80_gate_pinned_workflows import world as gate_world
from test_issue_139_gate_matrix_names import (
    DUP_MATRIX,
    assert_merge,
    holds,
    job,
    never_merges,
)
from test_issue_191_claims_gate_parity import (
    T1,
    T2,
    T3,
    ZERO,
    claim,
    held_naming,
    issue,
    judged,
    labels_of,
    live_claims,
    merged,
    put,
    run_of,
    unpark,
)

# ---------------------------------------------------------------------------------------------
# 1: gh's null time is a missing time
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def make(tmp_path: Path) -> Any:
    """A gate factory: every call gets its own fresh folder, so a test may judge twice."""
    count = [0]

    def build(**over: Any) -> Gate:
        count[0] += 1
        base = tmp_path / f"gate{count[0]}"
        base.mkdir()
        return Gate(base, **over)

    return build


@pytest.fixture
def claims_world(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.mark.parametrize("zero", ["start", "end", "both"])
@pytest.mark.parametrize("reverse", [False, True])
def test_a_cancelled_run_with_a_null_time_next_to_a_success_holds(
    make: Any, zero: str, reverse: bool
) -> None:
    # Kills: reading year 1 as the oldest real time, so the cancelled run is "older" and dropped.
    start = ZERO if zero in ("start", "both") else None
    end = ZERO if zero in ("end", "both") else T1
    pair = [run_of("unit", "CANCELLED", start, end), run_of("unit", "SUCCESS", T2, T2)]
    held_naming(judged(make, *(pair[::-1] if reverse else pair)), "unit")


@pytest.mark.parametrize("state", ["QUEUED", "IN_PROGRESS"])
@pytest.mark.parametrize("zero", ["start", "end", "both"])
@pytest.mark.parametrize("reverse", [False, True])
def test_a_success_next_to_a_run_that_has_not_finished_and_has_null_times_holds(
    make: Any, state: str, zero: str, reverse: bool
) -> None:
    # Kills: the same null time making the unfinished run look older than the success.
    start = ZERO if zero in ("start", "both") else None
    end = ZERO if zero in ("end", "both") else None
    pair = [
        run_of("unit", "SUCCESS", T1, T1),
        run_of("unit", "", start, end, status=state),
    ]
    held_naming(judged(make, *(pair[::-1] if reverse else pair)), "unit")


@pytest.mark.parametrize("state", ["QUEUED", "IN_PROGRESS"])
def test_a_run_that_is_not_completed_is_never_dropped_as_older(make: Any, state: str) -> None:
    # Kills: dropping an unfinished run because a newer success exists (a re-queued run).
    pair = [
        run_of("unit", "", T1, ZERO, status=state),
        run_of("unit", "SUCCESS", T2, T2),
    ]
    held_naming(judged(make, *pair), "unit")
    held_naming(judged(make, *pair[::-1]), "unit")


def test_two_completed_runs_with_real_times_failure_then_success_still_merge(make: Any) -> None:
    # Control: the newest-run rule of D109 is not weakened.
    merged(judged(make, run_of("unit", "FAILURE", T1, T1), run_of("unit", "SUCCESS", T2, T2)))


# ---------------------------------------------------------------------------------------------
# 2: matrix legs with real timestamps
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path


def dup_world(tmp: Path, rollup: list[dict[str, str]]) -> Any:
    jobs = [job("dup", "s ${{ matrix.o }}", DUP_MATRIX)]
    return gate_world(tmp, rollup=good_rollup() + rollup, extra_jobs=jobs)


def leg(name: str, conclusion: str, start: str) -> dict[str, str]:
    return run_of(name, conclusion, start, start)


def test_four_green_legs_with_distinct_real_start_times_merge(tmp: Path) -> None:
    # Kills: collapsing legs of one display name to the newest one ("s a: 1 of 2 legs ran").
    legs = [
        leg("s a", "SUCCESS", T1),
        leg("s a", "SUCCESS", T2),
        leg("s b", "SUCCESS", T1),
        leg("s b", "SUCCESS", T3),
    ]
    assert_merge(dup_world(tmp, legs).run())


def test_a_rerun_in_the_k_newest_runs_with_an_older_failed_run_merges(tmp: Path) -> None:
    # Kills: judging the older failed run of a leg that was re-run green: `s b` failed at T1,
    # its other leg is green at T2 and the failed leg was re-run green at T3.
    legs = [
        leg("s a", "SUCCESS", T1),
        leg("s a", "SUCCESS", T2),
        leg("s b", "FAILURE", T1),
        leg("s b", "SUCCESS", T2),
        leg("s b", "SUCCESS", T3),
    ]
    assert_merge(dup_world(tmp, legs).run())


def test_k_legs_where_the_newest_run_of_one_leg_failed_hold(tmp: Path) -> None:
    # Kills: a fix that keeps k runs but ignores the newest failure.
    legs = [
        leg("s a", "SUCCESS", T1),
        leg("s a", "SUCCESS", T2),
        leg("s b", "SUCCESS", T1),
        leg("s b", "FAILURE", T3),
    ]
    never_merges(dup_world(tmp, legs).run())


def test_k_legs_where_the_newest_run_of_one_leg_failed_after_a_green_one_hold(tmp: Path) -> None:
    legs = [
        leg("s a", "SUCCESS", T1),
        leg("s a", "SUCCESS", T2),
        leg("s b", "SUCCESS", T1),
        leg("s b", "SUCCESS", T2),
        leg("s b", "FAILURE", T3),
    ]
    code, lines = dup_world(tmp, legs).run()
    assert code == 1 and "MERGE" not in lines and holds(lines), (code, lines)


# ---------------------------------------------------------------------------------------------
# 3: a newer SKIPPED or NEUTRAL run does not hide an older failure
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("new", ["SKIPPED", "NEUTRAL"])
def test_a_newer_skipped_or_neutral_run_does_not_hide_an_older_failure(make: Any, new: str) -> None:
    # Kills: judging only the newest run when it is not a pass or a fail (held before #191).
    held_naming(
        judged(make, run_of("unit", "FAILURE", T1, T1), run_of("unit", new, T2, T2)), "unit"
    )


@pytest.mark.parametrize("new", ["SKIPPED", "NEUTRAL"])
def test_a_newer_skipped_or_neutral_run_does_not_hide_an_older_failure_in_either_order(
    make: Any, new: str
) -> None:
    held_naming(
        judged(make, run_of("unit", new, T2, T2), run_of("unit", "FAILURE", T1, T1)), "unit"
    )


# ---------------------------------------------------------------------------------------------
# 4: unpark after a take-over
# ---------------------------------------------------------------------------------------------

OLD_BRANCH = "f/9-old"
NEW_BRANCH = "f/9-new"


def takeover_then_park(world: World) -> None:
    """lf-a holds f/9-old, quiet; lf-b takes over on f/9-new, then releases it when parking."""
    put(world, ["status:in-progress"], [claim_body("lf-a", OLD_BRANCH, heartbeat_min=300)])
    r = world.run(
        "claim", "9", "--session", "lf-b", "--branch", NEW_BRANCH, "--repo", FACTORY,
        "--steal", "--reason", "lf-a is gone",
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    done = world.run("release", "9", "--session", "lf-b", "--repo", FACTORY, "--reason", "parked")
    assert done.returncode == 0, done.stdout + done.stderr
    s = world.state()
    s["repos"][FACTORY]["issues"]["9"]["labels"] = ["status:needs-owner"]
    world.state_path.write_text(json.dumps(s), encoding="utf-8")


def test_unpark_after_a_takeover_names_the_branch_of_the_newest_claim(
    claims_world: World,
) -> None:
    # Kills: naming (and releasing) the superseded claim of the earlier holder.
    takeover_then_park(claims_world)
    r = unpark(claims_world)
    assert r.returncode == 0, r.stdout + r.stderr
    out = r.stdout + r.stderr
    assert NEW_BRANCH in out, out
    assert OLD_BRANCH not in out, out
    assert "status:ready" in labels_of(claims_world) or "ready" in " ".join(
        labels_of(claims_world)
    ), labels_of(claims_world)


def test_a_claim_of_another_branch_after_an_unpark_of_a_takeover_is_refused(
    claims_world: World,
) -> None:
    # Kills: a reservation lost because the older, ordinarily released claim shadows it.
    takeover_then_park(claims_world)
    assert unpark(claims_world).returncode == 0
    before = issue(claims_world)
    r = claim(claims_world, "f/9-other")
    assert r.returncode != 0, r.stdout + r.stderr
    assert NEW_BRANCH in r.stdout + r.stderr
    assert issue(claims_world) == before


def test_a_claim_of_another_branch_after_a_takeover_unpark_is_taken_with_steal_and_reason(
    claims_world: World,
) -> None:
    takeover_then_park(claims_world)
    assert unpark(claims_world).returncode == 0
    r = claim(claims_world, "f/9-other", "--steal", "--reason", "the branch is unusable")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["branch"] for c in live_claims(claims_world)] == ["f/9-other"]


def test_a_claim_of_the_branch_named_after_a_takeover_unpark_is_accepted(
    claims_world: World,
) -> None:
    # Control: the reserved branch itself is claimable.
    takeover_then_park(claims_world)
    assert unpark(claims_world).returncode == 0
    r = claim(claims_world, NEW_BRANCH)
    assert r.returncode == 0, r.stdout + r.stderr
    assert [(c["session"], c["branch"]) for c in live_claims(claims_world)] == [
        ("lf-next", NEW_BRANCH)
    ]
