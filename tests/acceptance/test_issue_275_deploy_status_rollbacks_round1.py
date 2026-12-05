"""Issue #275, review round 1 of PR #411: one rule for rollback rivals (D94 amendment 3).

A green Deploy D of the asked commit S decides only when no rival exists. A rival is a Deploy
run R, other than D, that
  (a) may have deployed a commit that is neither S nor a descendant of S (a dispatch titled
      `Deploy <sha>`: the commit its title names; any other run: its head_sha), and
  (b) is unfinished, or last started after D started, or ended after D ended.
A rival gives pending whatever its conclusion. Runs that started and ended before D are below
it; a re-run of D, or a run of S or a descendant, is not a rival. Dispatches are read from every
branch; other events on other branches stay ignored.

Timeline (minutes after 10:00): CI of S3 runs 1 to 2, the automatic Deploy of S3 is created and
starts at 21 and completes at 22. The mutation named in each red case's comment is the minimal
wrong fix the case still catches.
"""

from pathlib import Path
from typing import Any

import pytest
from deploy_status_world import S1, S2, S3, SIDE, World
from test_issue_138_wait_budget import expect

DEPLOY_S3 = 21
DONE_S3 = 22


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def shipped(w: World, sha: str = S3, **kw: Any) -> None:
    """CI of `sha` green at 2, then its automatic Deploy (title names it) at 21 to 22."""
    w.run_on("CI", sha, created=1, completed=2)
    opts: dict[str, Any] = {"created": DEPLOY_S3, "completed": DONE_S3}
    opts.update(kw)
    w.run_on("Deploy", sha, event="workflow_run", run_name="Deploy " + sha, **opts)


def dispatch(
    w: World, names: str | None, head: str = S3, branch: str = "main", **kw: Any
) -> None:
    """A `workflow_dispatch` Deploy; `names` is the commit its title says (None: untitled)."""
    title = "Deploy " + names if names else None
    w.run_on("Deploy", head, event="workflow_dispatch", run_name=title, branch=branch, **kw)


def unfinished(state: str) -> dict[str, Any]:
    return {"status": state, "conclusion": None}


def pending(w: World, sha: str = S3) -> None:
    expect(w.status(sha), "pending", 3)
    assert w.writes() == []


def green(w: World, sha: str = S3) -> None:
    expect(w.status(sha), "green", 0)
    assert w.writes() == []


# ------------------------------------------------ 1: untitled dispatches are judged by head_sha


@pytest.mark.parametrize("head", [S1, S2])
def test_untitled_dispatch_at_an_older_head_rerun_after_the_deploy_is_pending(
    world: World, head: str
) -> None:
    # Clause (a) by head_sha for an untitled dispatch, clause (b) "last started after D started".
    # Catches: keeping "an untitled dispatch counts by head_sha as newer-than-nothing" (amendment
    # 2: skipped or counted green), and ordering it by created_at (5 < 21) instead of started.
    dispatch(world, None, head=head, created=5, started=40, completed=41)
    shipped(world)
    pending(world)


@pytest.mark.parametrize("head", [S1, S2])
def test_untitled_dispatch_at_an_older_head_created_after_the_deploy_is_pending(
    world: World, head: str
) -> None:
    # Same clauses, plain case (created and started after D). Catches: a fix that reads only the
    # re-run case (started != created) and leaves untitled dispatches always counting.
    shipped(world)
    dispatch(world, None, head=head, created=25, completed=26)
    pending(world)


@pytest.mark.parametrize("head", [S1, S2, SIDE])
def test_untitled_dispatch_from_another_branch_at_a_diverged_head_is_pending(
    world: World, head: str
) -> None:
    # Clause (a) judges an untitled dispatch by head_sha on ANY branch (older or diverged), and
    # the listing reads dispatches from every branch. Catches: judging untitled dispatches by
    # head_sha but listing only the default branch, or a fix that treats only titled dispatches
    # from other branches as rivals.
    shipped(world)
    dispatch(world, None, head=head, branch="feature", created=25, completed=26)
    pending(world)


@pytest.mark.parametrize("state", ["in_progress", "queued"])
def test_unfinished_untitled_dispatch_at_an_older_head_is_pending(
    world: World, state: str
) -> None:
    # Clause (b) "unfinished" for an untitled dispatch. Catches: an unfinished-run check that
    # applies to titled dispatches only.
    shipped(world)
    dispatch(world, None, head=S1, created=25, **unfinished(state))
    pending(world)


def test_failed_untitled_dispatch_at_an_older_head_after_the_deploy_is_pending(
    world: World,
) -> None:
    # "A rival gives pending whatever its conclusion": a failed one too. Catches: restricting the
    # untitled rule to successful runs.
    shipped(world)
    dispatch(world, None, head=S1, created=25, completed=26, conclusion="failure")
    pending(world)


def test_cancelled_untitled_dispatch_at_an_older_head_after_the_deploy_is_pending(
    world: World,
) -> None:
    # Whatever the conclusion: cancelled, untitled. Catches: the amendment 2 rule that a
    # cancelled untitled dispatch is skipped (naming no commit).
    shipped(world)
    dispatch(world, None, head=S1, created=25, completed=26, conclusion="cancelled")
    pending(world)


# ---- controls (green on main and with the fix)


def test_untitled_dispatch_at_the_head_after_the_deploy_stays_green(world: World) -> None:
    # Clause (a) fails: head_sha is S. Catches an over-broad fix that makes every newer
    # untitled dispatch a rival.
    shipped(world)
    dispatch(world, None, head=S3, created=25, completed=26)
    green(world)


def test_untitled_dispatch_at_the_head_rerun_after_the_deploy_stays_green(world: World) -> None:
    shipped(world)
    dispatch(world, None, head=S3, created=5, started=40, completed=41)
    green(world)


def test_untitled_dispatch_from_another_branch_at_the_head_stays_green(world: World) -> None:
    shipped(world)
    dispatch(world, None, head=S3, branch="feature", created=25, completed=26)
    green(world)


def test_untitled_dispatch_at_a_descendant_of_the_asked_commit_stays_green(world: World) -> None:
    # Asked S2 (D is the Deploy of S2); a later untitled dispatch whose head S3 is a descendant.
    shipped(world, S2)
    dispatch(world, None, head=S3, created=25, completed=26)
    green(world, S2)


def test_untitled_dispatch_from_another_branch_at_a_descendant_stays_green(world: World) -> None:
    shipped(world, S2)
    dispatch(world, None, head=S3, branch="feature", created=25, completed=26)
    green(world, S2)


def test_untitled_dispatch_at_an_older_head_that_ended_before_the_deploy_began_stays_green(
    world: World,
) -> None:
    # Unchanged: started and ended before D is below it.
    dispatch(world, None, head=S1, created=5, completed=6)
    shipped(world)
    green(world)


# ------------------------------------------------ 2: a titled rollback that overlaps the Deploy


@pytest.mark.parametrize("named", [S1, S2, S1[:7]])
def test_titled_rollback_started_before_and_finished_after_the_deploy_is_pending(
    world: World, named: str
) -> None:
    # Clause (b) "ended after D ended": started 15 < 21 (not after D started) but ended 30 > 22.
    # Catches: the amendment 2 start-time test alone (started before D, so below it).
    dispatch(world, named, created=15, started=15, completed=30)
    shipped(world)
    pending(world)


@pytest.mark.parametrize("state", ["in_progress", "queued"])
def test_titled_rollback_started_before_the_deploy_still_running_is_pending(
    world: World, state: str
) -> None:
    # Clause (b) "unfinished" while the overlap is still going. Catches: a fix that tests the
    # ended-after rule on a missing end time as "no end, so not after".
    dispatch(world, S1, created=15, started=15, **unfinished(state))
    shipped(world)
    pending(world)


def test_titled_rollback_started_before_the_deploy_and_finished_later_failed_is_pending(
    world: World,
) -> None:
    # Whatever the conclusion, for the overlap rule. Catches: ended-after limited to success.
    dispatch(world, S1, created=15, started=15, completed=30, conclusion="failure")
    shipped(world)
    pending(world)


def test_titled_rollback_overlapping_but_ended_before_the_deploy_ended_stays_green(
    world: World,
) -> None:
    # Boundary of the rule as written: started 15 (before D started 21) and ended 21.5 (before D
    # ended 22): neither clause of (b) holds. Catches an over-broad "any overlap is a rival" fix.
    dispatch(world, S1, created=15, started=15, completed=21.5)
    shipped(world)
    green(world)


def test_titled_dispatch_naming_the_head_that_overlaps_the_deploy_stays_green(
    world: World,
) -> None:
    dispatch(world, S3, created=15, started=15, completed=30)
    shipped(world)
    green(world)


# ------------------------------------------------ 3: unfinished or cancelled re-runs of old Deploys


def older_deploy(w: World, sha: str = S2, **kw: Any) -> None:
    """An automatic (`workflow_run`) Deploy of an older commit."""
    w.run_on("Deploy", sha, event="workflow_run", run_name="Deploy " + sha, **kw)


@pytest.mark.parametrize("state", ["in_progress", "queued", "waiting"])
@pytest.mark.parametrize("sha", [S1, S2])
def test_unfinished_rerun_of_an_older_workflow_run_deploy_is_pending(
    world: World, sha: str, state: str
) -> None:
    # Clauses (a) head_sha older and (b) unfinished (and started 25 > 21). Catches: D94's rule
    # that an unfinished run that is not a dispatch is skipped.
    shipped(world)
    older_deploy(world, sha, created=4, started=25, **unfinished(state))
    pending(world)


@pytest.mark.parametrize("sha", [S1, S2])
def test_cancelled_rerun_of_an_older_workflow_run_deploy_is_pending(
    world: World, sha: str
) -> None:
    # Clauses (a) and (b) "started after D started", conclusion cancelled: it may have deployed
    # part of the older commit. Catches: amendment 2's "a cancelled run that is not a dispatch is
    # skipped".
    shipped(world)
    older_deploy(world, sha, created=4, started=25, completed=26, conclusion="cancelled")
    pending(world)


def test_cancelled_rerun_of_an_older_deploy_without_a_title_is_pending(world: World) -> None:
    # Judged by head_sha when no title names a commit. Catches: a fix that needs the title.
    shipped(world)
    world.run_on("Deploy", S2, event="workflow_run", conclusion="cancelled", created=4,
                 started=25, completed=26)
    pending(world)


def test_cancelled_older_deploy_that_started_before_and_ended_after_the_deploy_is_pending(
    world: World,
) -> None:
    # Clause (b) "ended after D ended" for a cancelled non-dispatch run. Catches: only the
    # start-time test applied to cancelled runs.
    older_deploy(world, S2, created=15, started=15, completed=30, conclusion="cancelled")
    shipped(world)
    pending(world)


def test_successful_rerun_of_an_older_deploy_that_ended_after_the_deploy_is_pending(
    world: World,
) -> None:
    # Same, success. Catches: the same start-only fix.
    older_deploy(world, S2, created=15, started=15, completed=30)
    shipped(world)
    pending(world)


# ---- controls


def test_second_unfinished_deploy_of_the_head_stays_green(world: World) -> None:
    # Clause (a) fails: a run of S itself, unfinished, is not a rival.
    shipped(world)
    world.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S3,
                 status="in_progress", conclusion=None, created=25)
    green(world)


def test_cancelled_run_of_the_head_deploy_after_it_stays_green(world: World) -> None:
    shipped(world)
    world.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S3,
                 conclusion="cancelled", created=25, started=25, completed=26)
    green(world)


def test_rerun_of_the_head_deploy_itself_stays_green(world: World) -> None:
    shipped(world, started=40, completed=41)
    green(world)


def test_unfinished_run_of_a_descendant_stays_green(world: World) -> None:
    # Asked S2; a run of S3 (a descendant) still going is not older.
    shipped(world, S2)
    older_deploy(world, S3, created=25, **unfinished("in_progress"))
    green(world, S2)


@pytest.mark.parametrize("conclusion", ["success", "failure", "cancelled"])
@pytest.mark.parametrize("sha", [S1, S2])
def test_older_deploy_that_started_and_ended_before_the_deploy_began_stays_green(
    world: World, sha: str, conclusion: str
) -> None:
    # Unchanged: below D whatever its conclusion. Catches: treating every cancelled or failed
    # older run as a rival regardless of time.
    older_deploy(world, sha, created=4, started=4, completed=6, conclusion=conclusion)
    shipped(world)
    green(world)


@pytest.mark.parametrize("conclusion", ["success", "failure", "cancelled"])
def test_older_titled_rollback_below_the_deploy_stays_green(
    world: World, conclusion: str
) -> None:
    dispatch(world, S1, created=4, started=4, completed=6, conclusion=conclusion)
    shipped(world)
    green(world)


def test_unfinished_push_run_on_another_branch_stays_green(world: World) -> None:
    # Other events on other branches stay ignored, even an unfinished one at an older commit.
    shipped(world)
    world.run_on("Deploy", S1, event="push", branch="feature", created=25, **unfinished("queued"))
    green(world)


def test_cancelled_workflow_run_on_another_branch_stays_green(world: World) -> None:
    shipped(world)
    older_deploy(world, S1, branch="feature", created=25, started=25, completed=26,
                 conclusion="cancelled")
    green(world)
