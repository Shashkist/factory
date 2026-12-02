"""Issue #180: a stale rerun's Deploy must not count as green for the commit asked about.

Background: #163 round 1, #151 and decision D63. A `workflow_run` Deploy's `head_sha` in the
REST API is the default branch's head when it fires, not the commit it deploys (Learning
Factory Deploy 46320801834: head f7e55cf, run title "Deploy 6d9994c..."). So when commit Y's own
Deploy failed and someone then reruns an OLDER commit X's CI, the rerun's Deploy skips as stale,
ends `success` and carries head_sha Y. `deploy-status Y` must not answer green for it.

Contract (exit codes: green 0, red 1, pending 3; D63 stays as written, this narrows it):

1. A `workflow_run` Deploy counts for the asked commit only when D63's test holds (the newest
   CI run created before the Deploy is at the commit or later, green, completed at or before the
   Deploy's `created_at`) AND one of these two holds:
   a. the CI run that completed last (by `updated_at`) at or before the Deploy's `created_at` is
      also the newest CI run created for the Deploy's `head_sha` (a rerun of an older CI run
      completes last but is not the newest created, so the Deploy it fires does not count);
   b. the Deploy names its commit (run title "Deploy <full sha>"), that commit is the asked
      one or a descendant of it, AND the named commit is at or after the head of the newest CI
      run created before the Deploy (the run D63's test picked). A Deploy that skipped as stale
      for an older commit X that it names does not count for X: the title says what the Deploy
      tried to deploy, and X is behind what CI had already passed.
   A Deploy that does not count is skipped like a cancelled run: the next older Deploy decides,
   and with none, the answer is pending.
2. D63's test is kept as a necessary condition even for a Deploy that names the asked commit:
   a skipped Deploy of the asked commit, created while a newer CI is still running, proves
   nothing (the real Learning Factory Deploy 46320801834 is such a Deploy for 6d9994c).
3. Replay: Y's own Deploy fails, then X's CI is rerun and its Deploy ends success carrying
   head_sha Y: `deploy-status Y` is red (Y's own failed Deploy decides); with Y's own Deploy
   still running it is pending. Never green.
4. Real history (tests/fixtures/issue_180_lf_deploys.json, read-only from the Learning Factory
   runs of 2026-11-29): f7e55cf shipped by Deploy 46323083821 at 23:25, not before; 6d9994c's
   own Deploy 46320801834 (13 s, head f7e55cf) shipped nothing, 6d9994c shipped with f7e55cf.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from deploy_status_world import OTHER, S1, S2, S3, SIDE, World
from test_issue_138_wait_budget import expect

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "issue_180_lf_deploys.json"


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def deploy(w: World, head: str, names: str | None, **kw: Any) -> None:
    """A `workflow_run` Deploy at `head`; `names` is the commit its run title says it deploys."""
    title = "Deploy " + names if names else None
    w.run_on("Deploy", head, event="workflow_run", run_name=title, **kw)


def two_ci(w: World, s1_done: float = 2, s2_done: float = 10) -> None:
    """CI of S1 (created 1) and of S2 (created 3, green at 10).

    A rerun keeps `created_at` and moves `updated_at`: `s1_done` after 10 is a rerun of S1's CI
    that finished last, `s2_done` after 10 is a rerun of S2's own CI.
    """
    w.run_on("CI", S1, created=1, completed=s1_done)
    w.run_on("CI", S2, created=3, completed=s2_done)


# ------------------------- 1: Y's Deploy failed, X's CI rerun, its stale Deploy says success


def test_a_stale_rerun_deploy_carrying_the_asked_head_is_not_green(world: World) -> None:
    two_ci(world, s1_done=20)  # X = S1, rerun, finished after Y's own Deploy
    deploy(world, S2, S2, conclusion="failure", created=10.5, completed=12)  # Y's own Deploy
    deploy(world, S2, S1, created=20.5, completed=21)  # the stale one: head Y, deploys nothing
    expect(world.status(S2), "red", 1)


def test_the_stale_rerun_deploy_while_y_s_own_deploy_runs_is_pending(world: World) -> None:
    two_ci(world, s1_done=20)
    deploy(world, S2, S2, status="in_progress", conclusion=None, created=10.5)
    deploy(world, S2, S1, created=20.5, completed=21)
    expect(world.status(S2), "pending", 3)


def test_the_stale_rerun_deploy_with_no_deploy_of_y_at_all_is_pending(world: World) -> None:
    two_ci(world, s1_done=20)
    deploy(world, S2, S1, created=20.5, completed=21)
    expect(world.status(S2), "pending", 3)


def test_the_stale_rerun_deploy_does_not_hide_a_green_one_of_y(world: World) -> None:
    two_ci(world, s1_done=20)
    deploy(world, S2, S2, created=10.5, completed=14)  # Y shipped
    deploy(world, S2, S1, conclusion="failure", created=20.5, completed=21)  # stale, whatever
    expect(world.status(S2), "green", 0)


def test_the_stale_rerun_deploy_naming_the_older_commit_does_not_count_for_it(
    world: World,
) -> None:
    # Asked X = S1. X's CI was rerun; Y = S2's own Deploy failed; the rerun's Deploy (head Y,
    # title "Deploy X") skipped as stale and ended success. X is behind S2's CI, the newest
    # created before that Deploy, so rule 1b fails and the Deploy does not count for X. The next
    # older Deploy that counts is Y's own failed one, which names a descendant of X: red.
    two_ci(world, s1_done=20)
    deploy(world, S2, S2, conclusion="failure", created=10.5, completed=12)
    deploy(world, S2, S1, created=20.5, completed=21)
    expect(world.status(S1), "red", 1)


def test_the_stale_rerun_deploy_at_a_docs_only_head_naming_the_older_commit_does_not_count(
    world: World,
) -> None:
    # Same, but main's head D = S3 is docs-only: no CI run at the Deploy's head. The newest CI
    # created before the Deploy is still S2's, so "Deploy S1" does not count for S1: red.
    two_ci(world, s1_done=20)
    deploy(world, S2, S2, conclusion="failure", created=10.5, completed=12)
    deploy(world, S3, S1, created=20.5, completed=21)
    expect(world.status(S1), "red", 1)


def test_concurrent_pushes_the_late_deploy_of_the_older_one_does_not_count_for_it(
    world: World,
) -> None:
    # Y1 = S1 < Y2 = S2 pushed together. CI(Y2) finishes first (10), Y2's Deploy fails; CI(Y1)
    # finishes later (15) and its Deploy, "Deploy Y1" with head Y2, skips as stale and ends
    # success. Y1 never reached the server and Y2's failed Deploy carries it: red, not green.
    two_ci(world, s1_done=15)
    deploy(world, S2, S2, conclusion="failure", created=10.5, completed=12)
    deploy(world, S2, S1, created=15.5, completed=16)
    expect(world.status(S1), "red", 1)


def test_an_untitled_green_deploy_stays_green_when_a_later_ci_at_its_head_is_created(
    world: World,
) -> None:
    # A workflow_dispatch CI at the same head, created after the Deploy, changes nothing.
    two_ci(world)
    deploy(world, S2, None, created=11, completed=13)
    world.run_on("CI", S2, event="workflow_dispatch", created=20, completed=21)
    expect(world.status(S2), "green", 0)


# ---------------------------- 2: the rule, both branches (CI order, or the Deploy names itself)


def test_ci_branch_the_rerun_of_the_newest_ci_itself_keeps_the_deploy_counting(
    world: World,
) -> None:
    two_ci(world, s2_done=15)  # S2's own CI rerun: it completes last and is the newest created
    deploy(world, S2, None, created=16, completed=18)  # no sha in its title: CI order decides
    expect(world.status(S2), "green", 0)


def test_ci_branch_a_rerun_of_an_older_ci_finishing_last_makes_an_untitled_deploy_not_count(
    world: World,
) -> None:
    two_ci(world, s1_done=20)
    deploy(world, S2, None, created=21, completed=23)  # no sha in its title
    expect(world.status(S2), "pending", 3)


def test_ci_branch_the_plain_order_still_counts_an_untitled_deploy(world: World) -> None:
    two_ci(world)
    deploy(world, S2, None, created=11, completed=13)
    expect(world.status(S2), "green", 0)


def test_title_branch_a_deploy_naming_the_asked_commit_counts_despite_a_late_rerun(
    world: World,
) -> None:
    two_ci(world, s1_done=12)  # last CI to complete is S1's rerun, not the newest created
    deploy(world, S2, S2, created=13, completed=15)
    expect(world.status(S2), "green", 0)


def test_title_branch_a_deploy_naming_a_descendant_counts_for_the_ancestor(
    world: World,
) -> None:
    two_ci(world, s1_done=12)
    deploy(world, S2, S2, created=13, completed=15)
    expect(world.status(S1), "green", 0)


def test_title_branch_a_failed_deploy_naming_the_asked_commit_is_red(world: World) -> None:
    two_ci(world, s1_done=12)
    deploy(world, S2, S2, conclusion="failure", created=13, completed=15)
    expect(world.status(S2), "red", 1)


def test_title_branch_a_deploy_naming_an_older_commit_does_not_count(world: World) -> None:
    two_ci(world, s1_done=12)
    deploy(world, S2, S1, created=13, completed=15)
    expect(world.status(S2), "pending", 3)


def test_title_branch_a_deploy_naming_a_commit_off_the_default_branch_does_not_count(
    world: World,
) -> None:
    two_ci(world, s1_done=12)
    deploy(world, S2, SIDE, created=13, completed=15)
    expect(world.status(S2), "pending", 3)


def test_title_branch_a_title_that_names_no_commit_is_not_a_naming_deploy(world: World) -> None:
    two_ci(world, s1_done=12)
    deploy(world, S2, "main, please", created=13, completed=15)
    expect(world.status(S2), "pending", 3)


def test_d63_still_holds_for_a_deploy_that_names_the_asked_commit(world: World) -> None:
    # Created while the newer commit's CI still runs: skipped as stale, proves nothing.
    world.run_on("CI", S1, created=1, completed=2)
    world.run_on("CI", S2, status="in_progress", conclusion=None, created=2.5)
    deploy(world, S2, S1, created=3, completed=4)
    expect(world.status(S1), "pending", 3)


def test_a_failed_stale_rerun_deploy_is_not_red_for_the_commit_that_shipped(
    world: World,
) -> None:
    two_ci(world, s1_done=20)
    deploy(world, S2, S2, created=10.5, completed=14)
    deploy(world, S3, S1, conclusion="failure", created=20.5, completed=21)
    expect(world.status(S2), "green", 0)


# --------------------------------- 3: the real history (Learning Factory, 2026-11-29, read-only)

DEPLOY_6D9994C = 46320801834
H6D9994C = "6d9994c628708d72c326fa56f69ccb6cb4663c1a"
HF7E55CF = "f7e55cf1de5eb9498ea2fdf118b7b6c0149ec219"
AFTER_THE_6D9994C_DEPLOY = "2026-11-29T22:59:52Z"  # it ended at 22:59:51
BEFORE_THE_F7E55CF_DEPLOY = "2026-11-29T23:23:40Z"  # its CI ended 23:23:37, the Deploy began :41
AFTER_THE_F7E55CF_DEPLOY = "2026-11-29T23:30:00Z"  # it ended at 23:25:08


def real_world(tmp_path: Path, at: str) -> World:
    """The real runs as they stood at `at`: a run that finished later is still in progress."""
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    w = World(tmp_path)
    runs = []
    for r in data["runs"]:
        if r["created"] > at:
            continue
        if r["updated"] > at:
            r = {**r, "status": "in_progress", "conclusion": None, "updated": r["created"]}
        runs.append(r)
    w.state["repos"][OTHER]["history"] = data["history"]
    w.state["repos"][OTHER]["runs"] = runs
    return w


def test_the_fixture_holds_the_real_deploy_with_its_head_and_title() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    run = next(r for r in data["runs"] if r["id"] == DEPLOY_6D9994C)
    assert run["sha"] == HF7E55CF and run["event"] == "workflow_run"
    assert run["name"].startswith("Deploy " + H6D9994C[:7])
    assert run["conclusion"] == "success"


def test_real_f7e55cf_is_pending_after_the_deploy_that_named_6d9994c(tmp_path: Path) -> None:
    # That Deploy carries head f7e55cf; it deployed 6d9994c (and, in 13 s, nothing).
    w = real_world(tmp_path, AFTER_THE_6D9994C_DEPLOY)
    expect(w.status(HF7E55CF, repo=OTHER), "pending", 3)


def test_real_6d9994c_is_pending_after_its_own_skipped_deploy(tmp_path: Path) -> None:
    # Deploy 46320801834 ran 13 s with main already at f7e55cf (whose CI was running): skipped.
    w = real_world(tmp_path, AFTER_THE_6D9994C_DEPLOY)
    expect(w.status(H6D9994C, repo=OTHER), "pending", 3)


def test_real_f7e55cf_is_not_green_while_its_deploy_has_not_yet_begun(tmp_path: Path) -> None:
    w = real_world(tmp_path, BEFORE_THE_F7E55CF_DEPLOY)
    expect(w.status(HF7E55CF, repo=OTHER), "pending", 3)


def test_real_f7e55cf_is_green_once_its_own_deploy_ended(tmp_path: Path) -> None:
    w = real_world(tmp_path, AFTER_THE_F7E55CF_DEPLOY)
    expect(w.status(HF7E55CF, repo=OTHER), "green", 0)


def test_real_6d9994c_is_green_once_f7e55cf_s_deploy_ended(tmp_path: Path) -> None:
    w = real_world(tmp_path, AFTER_THE_F7E55CF_DEPLOY)
    expect(w.status(H6D9994C, repo=OTHER), "green", 0)
