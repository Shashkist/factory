"""Issue #253: a titled Deploy is decided by its title alone; no drain of the CI history.

Follow-ups of the #180 review (rule (a) = the CI that completed last is the newest created for
the Deploy's head; rule (b) = the run title `Deploy <full sha>` names the commit CI had passed).
D91 lets a Deploy count through (a) OR (b), so a stale Deploy whose title names an OLDER commit
(which proves it is stale) still got a second chance through (a), and (a) reads the whole CI
history (up to 10 pages) each time (b) fails.

Contract (exit codes: green 0, red 1, pending 3):

1. A Deploy whose run title is `Deploy <full 40-char sha>` is decided by (b) alone. The race:
   CI(X) created 10, rerun done 100; CI(Y) created 30, done 101; Deploy(Y) (head Y, title
   "Deploy Y") created 102, failure; a stale Deploy (head Y, title "Deploy X") created 105,
   success. `deploy-status Y` is red, not green.
2. An untitled Deploy keeps today's verdicts (decided by (a), as before).
3. For a titled Deploy `deploy-status` reads only the CI runs it needs: with a long CI history
   behind the answer it does not page through all of it (only page 1 of the CI workflow's runs
   is read when the answer is on page 1).

Times are minutes after 10:00 (the unit is irrelevant to the rule). X = S1, Y = S2.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from deploy_status_world import S1, S2, World
from test_issue_138_wait_budget import expect

CI_ID = 101  # the id of the CI workflow in World
OLD_RUNS = 250  # three pages of CI history (100 to a page) behind the answer


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def deploy(w: World, head: str, names: str | None, **kw: Any) -> None:
    """A `workflow_run` Deploy at `head`; `names` is the commit its run title says it deploys."""
    title = "Deploy " + names if names else None
    w.run_on("Deploy", head, event="workflow_run", run_name=title, **kw)


def race(w: World, stale_title: str | None) -> None:
    """The race of item 1; `stale_title` is the commit the stale Deploy names (None: untitled)."""
    w.run_on("CI", S1, created=10, completed=100)  # X, rerun
    w.run_on("CI", S2, created=30, completed=101)  # Y
    deploy(w, S2, S2, conclusion="failure", created=102, completed=103)  # Y's own Deploy
    deploy(w, S2, stale_title, created=105, completed=106)  # the stale one, success


def old_history(w: World) -> None:
    """A long CI history at X, older than everything else (more than two pages)."""
    for i in range(OLD_RUNS):
        w.run_on("CI", S1, created=-1000 + i, completed=-1000 + i + 0.5)


def ci_pages_read(w: World) -> list[int]:
    """The page numbers of the CI workflow's run list that the command asked for."""
    calls = json.loads(w.state_path.read_text(encoding="utf-8"))["calls"]
    pages = []
    for args in calls:
        for a in args:
            m = re.search(rf"actions/workflows/{CI_ID}/runs\?(?:.*&)?page=(\d+)", a)
            if m:
                pages.append(int(m.group(1)))
    return pages


# ------------------------------------------------ 1: the race answers red


def test_the_race_a_titled_stale_deploy_naming_the_older_commit_answers_red(world: World) -> None:
    race(world, S1)
    expect(world.status(S2), "red", 1)


def test_the_race_does_not_hide_y_s_green_deploy(world: World) -> None:
    # The same race, but Y's own Deploy succeeded: the stale one is skipped, Y's decides.
    world.run_on("CI", S1, created=10, completed=100)
    world.run_on("CI", S2, created=30, completed=101)
    deploy(world, S2, S2, created=102, completed=103)
    deploy(world, S2, S1, conclusion="failure", created=105, completed=106)
    expect(world.status(S2), "green", 0)


def test_the_race_with_no_deploy_of_y_is_pending_not_green(world: World) -> None:
    world.run_on("CI", S1, created=10, completed=100)
    world.run_on("CI", S2, created=30, completed=101)
    deploy(world, S2, S1, created=105, completed=106)
    expect(world.status(S2), "pending", 3)


def test_a_titled_deploy_naming_the_asked_commit_still_counts_whatever_the_ci_order(
    world: World,
) -> None:
    # Title rule alone: "Deploy Y" at the end of a rerun of X's CI is Y's Deploy, green.
    world.run_on("CI", S1, created=10, completed=100)
    world.run_on("CI", S2, created=30, completed=95)
    deploy(world, S2, S2, created=105, completed=106)
    expect(world.status(S2), "green", 0)


# ------------------------------------------------ 2: an untitled Deploy keeps today's verdicts


def test_untitled_the_same_race_keeps_today_s_verdict(world: World) -> None:
    # An untitled stale Deploy cannot be told apart by title: rule (a) decides as before, and
    # the newest CI completed last is Y's, so it counts and answers green (D91, unchanged).
    race(world, None)
    expect(world.status(S2), "green", 0)


def test_untitled_a_rerun_of_an_older_ci_finishing_last_does_not_count(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=20)
    world.run_on("CI", S2, created=3, completed=10)
    deploy(world, S2, None, created=21, completed=23)
    expect(world.status(S2), "pending", 3)


def test_untitled_the_plain_order_still_counts(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, created=3, completed=10)
    deploy(world, S2, None, created=11, completed=13)
    expect(world.status(S2), "green", 0)


def test_untitled_a_failed_deploy_after_the_rerun_of_the_newest_ci_is_red(world: World) -> None:
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, created=3, completed=15)  # S2's own CI rerun, last and newest
    deploy(world, S2, None, conclusion="failure", created=16, completed=18)
    expect(world.status(S2), "red", 1)


# ------------------------------------------------ 3: only the CI runs it needs are read


def test_a_stale_titled_deploy_does_not_page_through_the_ci_history(world: World) -> None:
    old_history(world)
    world.run_on("CI", S1, created=1, completed=20)  # X rerun, finished last
    world.run_on("CI", S2, created=3, completed=10)
    deploy(world, S2, S2, conclusion="failure", created=11, completed=12)
    deploy(world, S2, S1, created=21, completed=22)  # titled, names X: stale
    expect(world.status(S2), "red", 1)
    assert ci_pages_read(world) != [], "the CI runs were read through the API"
    assert max(ci_pages_read(world)) == 1, "CI pages read: " + str(ci_pages_read(world))


def test_the_race_does_not_page_through_the_ci_history(world: World) -> None:
    old_history(world)
    race(world, S1)
    expect(world.status(S2), "red", 1)
    assert max(ci_pages_read(world)) == 1, "CI pages read: " + str(ci_pages_read(world))


def test_a_titled_deploy_that_counts_does_not_page_through_the_ci_history(world: World) -> None:
    old_history(world)
    world.run_on("CI", S1, created=1, completed=12)
    world.run_on("CI", S2, created=3, completed=10)
    deploy(world, S2, S2, created=13, completed=15)
    expect(world.status(S2), "green", 0)
    assert max(ci_pages_read(world)) == 1, "CI pages read: " + str(ci_pages_read(world))

