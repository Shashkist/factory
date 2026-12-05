"""Issue #275: rollbacks the server runs must not read green (review of #274, follow-up of #250).

Background: `deploy-status` still answered green while the server runs an older commit when
(1) an old rollback dispatch was re-run after the Deploy of the asked commit, (2) a rollback
was still running, (3) a rollback was cancelled (it may have deployed already), (4) a Deploy
was dispatched from another branch. Exit codes: green 0, red 1, pending 3.

Exam decisions (the manager records them as an amendment of D94):

1. Order by newest completion, not by `created_at`. A re-run keeps `created_at` and moves
   `run_started_at` and `updated_at`; the exam moves both to the re-run's time. A rollback
   dispatch (titled `Deploy <older sha>`) that was re-run after the Deploy of the asked commit
   began is newer than that Deploy: it stops the scan, the answer is pending. The same holds
   for a re-run of a `workflow_run` Deploy of an older commit. A re-run of the asked commit's
   own Deploy counts as before (green), and an older rollback that finished before the Deploy
   of the asked commit began stays below it (green).
2. A dispatch Deploy that has not completed (queued or in_progress) and names an older,
   diverged or unreadable commit stops the scan: pending, wherever it sits in the list.
   Unfinished runs that are not such a dispatch keep their D94 treatment (not pinned here).
3. A cancelled dispatch naming an older commit and newer than the Deploy of the asked commit
   stops the scan: pending (choice: stop, not skip; a cancelled rollback may have deployed).
   A cancelled dispatch that names the asked commit, or names no commit, does not stop it, and
   a cancelled run that is not a dispatch stays skipped (green below). A cancelled rollback that
   ended before the Deploy of the asked commit began stays below it (green).
4. Dispatch runs are listed on every branch (the tool lists runs with no branch filter for
   dispatches), so a Deploy dispatched from another branch that names an older or diverged
   commit and is newer than the Deploy of the asked commit gives pending. Runs that are not
   dispatches on other branches stay ignored (green), and an other-branch dispatch naming the
   asked commit does not stop the scan (green).

Timeline used (minutes after 10:00): CI of S3 runs 1 to 2, the automatic Deploy of S3 is created
at 21 and completes at 22.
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


def shipped_s3(w: World, **kw: Any) -> None:
    """CI of S3 green at 2, then the automatic Deploy of S3 (title names it), as `kw` says."""
    w.run_on("CI", S3, created=1, completed=2)
    opts: dict[str, Any] = {"created": DEPLOY_S3, "completed": DONE_S3}
    opts.update(kw)
    w.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S3, **opts)


def dispatch(w: World, names: str | None, head: str = S3, **kw: Any) -> None:
    """A `workflow_dispatch` Deploy; `names` is the commit its run title says (head_sha: main's)."""
    title = "Deploy " + names if names else None
    w.run_on("Deploy", head, event="workflow_dispatch", run_name=title, **kw)


def pending(w: World, sha: str = S3) -> None:
    r = w.status(sha)
    expect(r, "pending", 3)
    assert w.writes() == []


def green(w: World, sha: str = S3) -> None:
    expect(w.status(sha), "green", 0)
    assert w.writes() == []


# ------------------------------------------------ 1: a re-run of an old rollback (or old Deploy)


def test_rollback_created_before_the_deploy_but_rerun_after_it_is_not_green(world: World) -> None:
    # the rollback ran at 10:05 (created_at stays) and was re-run at 10:40: the server runs S1
    dispatch(world, S1, created=5, completed=41, started=40)
    shipped_s3(world)
    pending(world)


def test_rerun_of_an_old_rollback_with_a_short_sha_title_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S1[:7], created=5, completed=41, started=40)
    pending(world)


def test_rerun_of_an_old_rollback_to_a_middle_commit_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S2, created=5, completed=41, started=40)
    pending(world)


def test_rerun_of_an_old_workflow_run_deploy_is_not_green(world: World) -> None:
    world.run_on("CI", S2, created=1, completed=2)
    world.run_on("Deploy", S2, event="workflow_run", run_name="Deploy " + S2,
                 created=4, completed=41, started=40)  # S2's Deploy re-run at 10:40
    world.run_on("CI", S3, created=5, completed=20)
    world.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S3,
                 created=DEPLOY_S3, completed=DONE_S3)
    pending(world)


def test_rerun_rollback_that_finished_before_the_deploy_of_the_head_began_is_green(
    world: World,
) -> None:
    dispatch(world, S1, created=5, completed=20.5, started=19)  # re-run, but done before 10:21
    shipped_s3(world)
    green(world)


def test_rerun_of_the_deploy_of_the_head_itself_is_green(world: World) -> None:
    dispatch(world, S1, created=5, completed=6)
    shipped_s3(world, completed=41, started=40)  # S3's own Deploy re-run at 10:40
    green(world)


def test_rerun_of_the_head_deploy_after_a_rerun_rollback_is_green(world: World) -> None:
    dispatch(world, S1, created=5, completed=31, started=30)  # rollback re-run at 10:30
    shipped_s3(world, completed=41, started=40)  # then S3's Deploy re-run at 10:40: S3 runs
    green(world)


def test_older_rollback_finished_before_the_deploy_of_the_head_began_is_green(
    world: World,
) -> None:
    dispatch(world, S1, created=5, completed=6)
    shipped_s3(world)
    green(world)


def test_older_rollback_finished_just_before_the_deploy_of_the_head_began_is_green(
    world: World,
) -> None:
    dispatch(world, S1, created=5, completed=20)
    shipped_s3(world)
    green(world)


# ------------------------------------------------ 2: a rollback that is still running


@pytest.mark.parametrize("state", ["in_progress", "queued"])
def test_running_rollback_newer_than_the_deploy_of_the_head_is_pending(
    world: World, state: str
) -> None:
    shipped_s3(world)
    dispatch(world, S1, created=25, status=state, conclusion=None)
    pending(world)


@pytest.mark.parametrize("state", ["in_progress", "queued"])
def test_running_rollback_created_before_the_deploy_of_the_head_is_pending(
    world: World, state: str
) -> None:
    dispatch(world, S1, created=5, status=state, conclusion=None)
    shipped_s3(world)
    pending(world)


def test_running_rollback_to_a_middle_commit_is_pending(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S2, created=25, status="in_progress", conclusion=None)
    pending(world)


def test_running_dispatch_naming_a_diverged_commit_is_pending(world: World) -> None:
    shipped_s3(world)
    dispatch(world, SIDE, created=25, status="in_progress", conclusion=None)
    pending(world)


def test_running_rollback_with_a_short_sha_title_is_pending(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S1[:7], created=25, status="in_progress", conclusion=None)
    pending(world)


# ------------------------------------------------ 3: a rollback that was cancelled


def test_cancelled_rollback_newer_than_the_deploy_of_the_head_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S1, created=25, completed=26, conclusion="cancelled")
    pending(world)


def test_cancelled_rollback_to_a_middle_commit_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S2, created=25, completed=26, conclusion="cancelled")
    pending(world)


def test_cancelled_rollback_with_a_short_sha_title_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S1[:7], created=25, completed=26, conclusion="cancelled")
    pending(world)


def test_cancelled_dispatch_naming_a_diverged_commit_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, SIDE, created=25, completed=26, conclusion="cancelled")
    pending(world)


def test_cancelled_rollback_that_ended_before_the_deploy_of_the_head_began_is_green(
    world: World,
) -> None:
    dispatch(world, S1, created=5, completed=6, conclusion="cancelled")
    shipped_s3(world)
    green(world)


def test_cancelled_dispatch_naming_the_head_stays_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S3, created=25, completed=26, conclusion="cancelled")
    green(world)


def test_cancelled_dispatch_naming_no_commit_stays_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, None, created=25, completed=26, conclusion="cancelled")
    green(world)


def test_cancelled_workflow_run_deploy_is_skipped_and_stays_green(world: World) -> None:
    shipped_s3(world)
    world.run_on("Deploy", S3, event="workflow_run", conclusion="cancelled",
                 created=25, completed=26)
    green(world)


def test_cancelled_workflow_run_deploy_titled_with_an_older_commit_stays_green(
    world: World,
) -> None:
    shipped_s3(world)
    world.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S1,
                 conclusion="cancelled", created=25, completed=26)
    green(world)


# ------------------------------------------------ 4: a Deploy dispatched from another branch


def test_dispatch_from_another_branch_naming_an_older_commit_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S1, head=SIDE, branch="feature", created=25, completed=26)
    pending(world)


def test_dispatch_from_another_branch_naming_a_middle_commit_is_not_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S2, head=SIDE, branch="feature", created=25, completed=26)
    pending(world)


def test_dispatch_from_another_branch_naming_a_diverged_commit_is_not_green(
    world: World,
) -> None:
    shipped_s3(world)
    dispatch(world, SIDE, head=SIDE, branch="feature", created=25, completed=26)
    pending(world)


def test_running_dispatch_from_another_branch_naming_an_older_commit_is_pending(
    world: World,
) -> None:
    shipped_s3(world)
    dispatch(world, S1, head=SIDE, branch="feature", created=25, status="in_progress",
             conclusion=None)
    pending(world)


def test_dispatch_from_another_branch_naming_the_head_stays_green(world: World) -> None:
    shipped_s3(world)
    dispatch(world, S3, head=SIDE, branch="feature", created=25, completed=26)
    green(world)


def test_dispatch_from_another_branch_older_than_the_head_deploy_stays_green(
    world: World,
) -> None:
    dispatch(world, S1, head=SIDE, branch="feature", created=5, completed=6)
    shipped_s3(world)
    green(world)


def test_automatic_run_on_another_branch_is_ignored_and_stays_green(world: World) -> None:
    shipped_s3(world)
    world.run_on("Deploy", SIDE, event="workflow_run", run_name="Deploy " + S1, branch="feature",
                 created=25, completed=26)
    green(world)


def test_push_run_on_another_branch_is_ignored_and_stays_green(world: World) -> None:
    shipped_s3(world)
    world.run_on("Deploy", SIDE, event="push", branch="feature", created=25, completed=26)
    green(world)
