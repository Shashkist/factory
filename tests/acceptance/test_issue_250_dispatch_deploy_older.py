"""Issue #250: a manual dispatch Deploy of an older commit must not count for main's head.

Background: review of #249 (#180), item 4. A `workflow_dispatch` Deploy skipped the whole
freshness block of `deploy-status`. A manual rollback dispatch of an older commit X runs with
`head_sha` equal to main's head Y, so `deploy-status Y` answered green although the server runs
X. Contract (exit codes: green 0, red 1, pending 3):

1. A dispatched Deploy counts for a commit only when it deployed that commit or a descendant.
   What it deployed is named in the run title (`Deploy <full sha>`). A dispatch Deploy whose
   title names an older commit X than the asked one does not count for the asked one: it is
   skipped like a cancelled run, and with no other Deploy the answer is pending, never green.
2. A dispatch Deploy of main's head (the title names it) or one with no way to tell (no commit
   in the title) keeps today's answer: green when CI is green too. A `workflow_run` Deploy
   behaves as before.

The input form (a profile key naming the dispatch input that carries the commit) is NOT
covered: the profile has no such key (`ship` accepts only `ci` and `deploy`, any other key is
an error) and the REST run list carries no dispatch inputs, so only the title form is pinned.
"""

from pathlib import Path
from typing import Any

import pytest
from deploy_status_world import S1, S2, S3, World
from test_issue_138_wait_budget import expect, verdict


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def dispatch(w: World, head: str, names: str | None, **kw: Any) -> None:
    """A `workflow_dispatch` Deploy at `head`; `names` is the commit its run title says."""
    title = "Deploy " + names if names else None
    kw.setdefault("created", 3)
    w.run_on("Deploy", head, event="workflow_dispatch", run_name=title, **kw)


def ci_green_at_head(w: World) -> None:
    w.run_on("CI", S3, created=1, completed=2)


def not_green(w: World, sha: str) -> None:
    r = w.status(sha)
    assert r.returncode != 0, "exit 0 (green) for a Deploy of an older commit\n" + r.stdout
    assert verdict(r) != "green", "stdout: " + r.stdout + "\nstderr: " + r.stderr
    assert w.writes() == []


# ------------------------------------------------ 1: a dispatch of an older commit is not green


def test_dispatch_deploy_titled_with_an_older_commit_is_not_green_for_main_head(
    world: World,
) -> None:
    ci_green_at_head(world)
    dispatch(world, S3, S1)  # a rollback to S1, head_sha is main's head S3
    not_green(world, S3)
    expect(world.status(S3), "pending", 3)


def test_dispatch_deploy_titled_with_a_middle_commit_is_not_green_for_main_head(
    world: World,
) -> None:
    ci_green_at_head(world)
    dispatch(world, S3, S2)
    not_green(world, S3)


def test_dispatch_deploy_of_an_older_commit_does_not_hide_a_failed_deploy_of_the_head(
    world: World,
) -> None:
    ci_green_at_head(world)
    world.run_on("Deploy", S3, event="workflow_run", conclusion="failure", created=3, completed=4)
    dispatch(world, S3, S1, created=5, completed=6)  # the rollback, newer than the failure
    not_green(world, S3)


# ------------------------------------------------ 2: unchanged answers


def test_dispatch_deploy_titled_with_main_head_is_green(world: World) -> None:
    ci_green_at_head(world)
    dispatch(world, S3, S3)
    expect(world.status(S3), "green", 0)


def test_dispatch_deploy_with_no_commit_in_the_title_keeps_its_answer(world: World) -> None:
    ci_green_at_head(world)
    dispatch(world, S3, None)
    expect(world.status(S3), "green", 0)


def test_dispatch_deploy_of_the_asked_older_commit_counts_for_it(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    dispatch(world, S3, S1)  # deployed S1 itself
    expect(world.status(S1), "green", 0)


def test_dispatch_deploy_of_a_descendant_counts_for_the_asked_older_commit(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    dispatch(world, S3, S2)  # deployed S2, a descendant of the asked S1
    expect(world.status(S1), "green", 0)


def test_dispatch_deploy_of_main_head_is_red_when_it_failed(world: World) -> None:
    ci_green_at_head(world)
    dispatch(world, S3, S3, conclusion="failure")
    expect(world.status(S3), "red", 1)


def test_workflow_run_deploy_behaviour_is_unchanged(world: World) -> None:
    ci_green_at_head(world)
    world.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S3, created=3)
    expect(world.status(S3), "green", 0)


def test_workflow_run_deploy_with_no_title_is_still_green(world: World) -> None:
    ci_green_at_head(world)
    world.run_on("Deploy", S3, event="workflow_run", created=3)
    expect(world.status(S3), "green", 0)


# ------------------------------------------------ 3: a rollback over a green Deploy of the head


def green_deploy_of_head(w: World) -> None:
    w.run_on("Deploy", S3, event="workflow_run", run_name="Deploy " + S3, created=3, completed=4)


def test_rollback_dispatch_over_a_green_deploy_of_the_head_is_not_green(world: World) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S1, created=5, completed=6)  # the server now runs S1
    not_green(world, S3)
    expect(world.status(S3), "pending", 3)


def test_failed_rollback_dispatch_over_a_green_deploy_of_the_head_is_not_green(
    world: World,
) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S1, created=5, completed=6, conclusion="failure")
    not_green(world, S3)


def test_rollback_to_a_middle_commit_over_a_green_deploy_of_the_head_is_not_green(
    world: World,
) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S2, created=5, completed=6)
    not_green(world, S3)
    expect(world.status(S3), "pending", 3)


def test_rollback_dispatch_titled_with_a_short_sha_is_not_green(world: World) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S1[:7], created=5, completed=6)
    not_green(world, S3)
    expect(world.status(S3), "pending", 3)


def test_rollback_dispatch_titled_with_a_twelve_character_sha_is_not_green(world: World) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S1[:12], created=5, completed=6)
    not_green(world, S3)


def test_dispatch_titled_with_a_short_sha_of_the_head_stays_green(world: World) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S3[:7], created=5, completed=6)
    expect(world.status(S3), "green", 0)


def test_dispatch_titled_with_the_full_head_sha_over_a_green_deploy_stays_green(
    world: World,
) -> None:
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, S3, created=5, completed=6)
    expect(world.status(S3), "green", 0)


def test_rollback_dispatch_naming_an_unknown_commit_gives_a_verdict_not_green(
    world: World,
) -> None:
    unknown = "abcdef0123456789abcdef0123456789abcdef01"
    world.repo["unknown"] = [unknown]
    ci_green_at_head(world)
    green_deploy_of_head(world)
    dispatch(world, S3, unknown, created=5, completed=6)
    r = world.status(S3)
    assert r.returncode != 4, "exit 4 (error) for an unresolvable title: " + r.stdout + r.stderr
    not_green(world, S3)
    expect(world.status(S3), "pending", 3)


def test_rollback_dispatch_naming_an_unknown_short_sha_gives_a_verdict_not_green(
    world: World,
) -> None:
    world.repo["unknown"] = ["abcdef0"]
    ci_green_at_head(world)
    dispatch(world, S3, "abcdef0", created=5, completed=6)
    r = world.status(S3)
    assert r.returncode != 4, "exit 4 (error) for an unresolvable title: " + r.stdout + r.stderr
    expect(world.status(S3), "pending", 3)
