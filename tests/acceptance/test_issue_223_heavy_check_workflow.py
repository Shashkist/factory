"""Issue #223: the heavy check counts only when it comes from the `ship.ci` workflow.

Follow-up of #190 (D83 item 5). The heavy-check rule used to match the check by name alone, so a
PR that adds a workflow with a trivial job named like the heavy check ("docker": `run: true`)
satisfied it without the real job running.

Contract pinned here (the issue leaves the wording of the HOLD line open)
-------------------------------------------------------------------------
  * A leg of the heavy check (`heavy_check`, or that name plus " (" and a matrix leg) counts only
    when its check run in `statusCheckRollup` carries `workflowName` equal to the profile's
    `ship.ci` (default "CI"; the profile is the base branch's, as in D83), AND the workflow file
    of that name exists on the BASE branch (`.github/workflows/`; the fake serves the file as
    `.github/workflows/<name lower-cased>.yml` with `name: <ship.ci>` and also lists it in a
    directory listing of `.github/workflows`, so the gate may find it either way).
  * Legs of the same name from any other workflow do not count. They neither satisfy the rule
    nor are they read as the heavy check's own result.
  * A hold for a heavy check that did not come from the right workflow names, on the line of the
    heavy check, the workflow the same-named check came from.
  * No workflow file of `ship.ci` on the base branch: nothing counts, the PR holds (line names the
    heavy check).

Corrections (D120 amendment 1, review round 1 of PR #357)
----------------------------------------------------------
  * Binding: a leg that carries a `detailsUrl` counts only when it binds as D29's
    `_binding_reason` does: `detailsUrl` -> the Actions run -> the run's `path` equals the file
    of the base branch's `ship.ci` workflow (the file found by `name:`) and the run's `head_sha`
    equals the PR head. An unreadable run holds (fail closed). A second workflow file that is
    also named like `ship.ci` does not count.
  * The every-check rule is unchanged: a same-named check of another workflow (or with an empty
    `workflowName`) that FAILS or is PENDING still holds the PR; it only never satisfies the
    heavy rule.
  * A commit status (`StatusContext`) never counts as a heavy leg. A missing `workflowName`
    counts as before only for a `CheckRun` that also has no `detailsUrl` (the #190 exam's
    fixtures; follow-up #358).

The older #190 exam keeps its meaning; its checks carry no `workflowName` and stay as they are.
Observable behaviour only: the real command against the fake gh of merge_gate_world.
"""

import json

import pytest
from merge_gate_world import (
    CODE_FILE,
    EXAM_FILE,
    GATE_FILE,
    HERE,
    INTEGRITY_FILE,
    Gate,
    caller,
    check,
    ci_run,
    ci_yml,
    holds,
    job_url,
    real_run,
    status_context,
)

CI_YML = ".github/workflows/ci.yml"
PROBE_YML = ".github/workflows/probe.yml"
WORKFLOWS = ".github/workflows"
KEYS = "heavy_check: docker\nchanges_check: changes\n"
FAKE_WF = "Sneaky Probe"


def leg(name, workflow, conclusion="SUCCESS", status="COMPLETED"):
    """A check run of `workflow`, as the rollup shows it (the run data of the world is not used)."""
    return {**check(name, conclusion, status), "workflowName": workflow}


def workflow_file(name):
    return "name: " + name + "\non:\n  pull_request:\njobs:\n  docker:\n    runs-on: x\n"


def head_ci_yml():
    """`ci.yml` of the world: the default callers of the D29 checks plus the heavy job."""
    return ci_yml(
        caller("acceptance", GATE_FILE),
        caller("exam-integrity", INTEGRITY_FILE, if_="github.event_name == 'pull_request'"),
        "  docker:\n    runs-on: x\n",
    )


class World(Gate):
    """The gate's world, plus the workflow files of the base branch.

    `base_workflows` maps a file name to the workflow name written in it; it is served at the
    base branch (as files, and as one directory listing). Empty: no workflow file at all.
    """

    base_workflows: dict[str, str] = {"ci.yml": "CI"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Workflow runs served by `gh api repos/<o>/<r>/actions/runs/<id>` (id -> run object),
        # on top of the runs the world already serves for the exam gate checks.
        self.run_data: dict[str, dict] = {}

    def write(self):
        super().write()
        state = self.state()
        for runs in state["runs"].values():
            runs.update(self.run_data)
        ref = self.pr["baseRefName"]
        listing = [
            {"type": "file", "name": f, "path": WORKFLOWS + "/" + f}
            for f in self.base_workflows
        ]
        head = self.pr["headRefOid"]
        for contents in state["contents"].values():
            for f, wf in self.base_workflows.items():
                path = WORKFLOWS + "/" + f
                # D146 amendment 1: a PR that leaves the file alone has the same heavy job at
                # the head as at the base, so the head copy of the path is the base copy. The
                # head's ci.yml also keeps the callers the D29 checks are bound to.
                text = head_ci_yml() if (f, wf) == ("ci.yml", "CI") else workflow_file(wf)
                contents[path + "@" + ref] = text
                contents[path + "@" + head] = text
            contents[WORKFLOWS + "@" + ref] = {"__json__": listing}
        self.state_path.write_text(json.dumps(state), encoding="utf-8")


@pytest.fixture
def make(tmp_path):
    def build(rollup_extra=(), profile=KEYS, base_workflows=None, **over):
        extra = [check("changes"), *rollup_extra]
        gh = World(tmp_path, statusCheckRollup=[check("unit"), check("exam-integrity"), *extra],
                   **over)
        if base_workflows is not None:
            gh.base_workflows = base_workflows
        gh.serve_profile("methodology: '0.1'\n" + profile)
        gh.pr["commits"] = [{"oid": "1" * 40}, {"oid": gh.pr["headRefOid"]}]
        gh.files = {"1" * 40: [EXAM_FILE], gh.pr["headRefOid"]: [CODE_FILE, CI_YML]}
        return gh

    return build


def hold_lines(lines, *words):
    """The HOLD lines that contain every one of `words` (a line of another reason is no proof)."""
    return [ln for ln in holds(lines) if all(w in ln for w in words)]


# ---- criterion 3: a trivial same-named job in a new workflow holds; the real one merges ----


def test_the_real_heavy_check_of_the_ship_ci_workflow_merges(make):
    gh = make(rollup_extra=[leg("docker", "CI")])
    assert gh.run() == (0, ["MERGE"])


def test_a_trivial_same_named_job_in_a_new_workflow_holds_and_names_that_workflow(make):
    # catches: matching the heavy check by name only (the pre-#223 gate merges this)
    gh = make(rollup_extra=[leg("docker", FAKE_WF)])
    gh.files[gh.pr["headRefOid"]].append(PROBE_YML)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker", FAKE_WF), lines


def test_both_present_and_the_real_one_passed_merges(make):
    # catches: a gate that holds on the mere presence of a same-named check of another workflow
    gh = make(rollup_extra=[leg("docker", FAKE_WF), leg("docker", "CI")])
    assert gh.run() == (0, ["MERGE"])


def test_both_present_and_the_real_one_failed_holds(make):
    # catches: letting the trivial SUCCESS stand in for (or hide) the real failure
    gh = make(rollup_extra=[leg("docker", FAKE_WF), leg("docker", "CI", "FAILURE")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


@pytest.mark.parametrize("state", ["SKIPPED", "NEUTRAL", "CANCELLED"])
def test_the_real_one_not_success_and_a_fake_one_success_holds(make, state):
    # catches: counting a leg of any workflow when at least one of that name passed
    gh = make(rollup_extra=[leg("docker", "CI", state), leg("docker", FAKE_WF)])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker"), lines


def test_the_real_one_still_running_and_a_fake_one_success_holds(make):
    gh = make(rollup_extra=[leg("docker", "CI", "", "IN_PROGRESS"), leg("docker", FAKE_WF)])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker"), lines


def test_only_a_fake_one_and_no_real_one_holds(make):
    gh = make(rollup_extra=[leg("docker", FAKE_WF)])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker"), lines


# ---- criterion 2: the HOLD line says which workflow the same-named check came from ----------


def test_the_hold_line_names_the_workflow_the_check_came_from(make):
    # catches: a HOLD line that names the heavy check only
    gh = make(rollup_extra=[leg("docker", "Release")])
    code, lines = gh.run()
    assert code == 1, lines
    assert hold_lines(lines, "docker", "Release"), lines


def test_a_same_named_matrix_leg_of_another_workflow_does_not_count(make):
    # catches: applying the workflow test to the exact name only, not to "docker (leg)"
    gh = make(rollup_extra=[leg("docker (heavy)", FAKE_WF), leg("docker (light)", FAKE_WF)])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker", FAKE_WF), lines


def test_every_real_matrix_leg_still_needs_success_beside_a_fake_success(make):
    # catches: dropping the "every leg" rule of #190 for the right workflow
    gh = make(rollup_extra=[leg("docker (heavy)", "CI"), leg("docker (light)", "CI", "FAILURE"),
                            leg("docker (light)", FAKE_WF)])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker"), lines


def test_real_matrix_legs_all_success_beside_a_failing_fake_one_hold(make):
    # corrected (D120 amendment 1): the gate's every-check-passes rule still sees the foreign
    # failure; a filter for the heavy rule must not remove evidence from another rule
    gh = make(rollup_extra=[leg("docker (heavy)", "CI"), leg("docker (light)", "CI"),
                            leg("docker", FAKE_WF, "FAILURE")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_pending_same_named_check_of_another_workflow_holds(make):
    # catches: dropping foreign legs before the every-check rule (a pending check is no pass)
    gh = make(rollup_extra=[leg("docker", "CI"), leg("docker", FAKE_WF, "", "IN_PROGRESS")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_failing_same_named_check_of_another_workflow_holds_beside_a_real_success(make):
    gh = make(rollup_extra=[leg("docker", "CI"), leg("docker", "Release", "FAILURE")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_failing_same_named_check_with_an_empty_workflow_name_holds(make):
    # catches: dropping checks with an empty workflowName before the every-check rule
    gh = make(rollup_extra=[leg("docker", "CI"), leg("docker", "", "FAILURE")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_success_with_an_empty_workflow_name_never_satisfies_the_rule(make):
    gh = make(rollup_extra=[leg("docker", "")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


@pytest.mark.parametrize("workflow", ["CI 2", "CI (fork)", "Not CI", "CI2"])
def test_a_workflow_whose_name_only_looks_like_ship_ci_does_not_count(make, workflow):
    # catches: a prefix or substring match on the workflow name
    gh = make(rollup_extra=[leg("docker", workflow)])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker", workflow), lines


# ---- criterion 1: the workflow is the profile's ship.ci, and its file is on the base branch -


BUILD = {"build.yml": "Build", "ci.yml": "CI"}


def test_the_workflow_name_comes_from_ship_ci_of_the_profile(make):
    # catches: the name "CI" hard-coded in the gate
    gh = make(profile=KEYS + "ship:\n  ci: Build\n", base_workflows=BUILD,
              rollup_extra=[leg("docker", "Build")])
    # a Build run on the head, as in reality (#245: no run for head holds)
    head = gh.pr["headRefOid"]
    gh.ci_runs = [ci_run(head, run_id=7001), ci_run(head, run_id=7002, workflow="Build")]
    assert gh.run() == (0, ["MERGE"])


def test_with_another_ship_ci_the_default_ci_workflow_no_longer_counts(make):
    gh = make(profile=KEYS + "ship:\n  ci: Build\n", base_workflows=BUILD,
              rollup_extra=[leg("docker", "CI")])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker", "CI"), lines


def test_without_a_ship_key_the_workflow_is_ci(make):
    # the profile default of `ship.ci` is "CI"
    gh = make(profile=KEYS, rollup_extra=[leg("docker", "Build")], base_workflows=BUILD)
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker", "Build"), lines


def test_ship_ci_is_read_from_the_base_profile_not_from_the_pr_head(make):
    # catches: reading ship.ci from the head's profile (a PR could name its own workflow)
    gh = make(base_workflows=BUILD, rollup_extra=[leg("docker", "Build")], headRefName="f/5-x")
    gh.serve_profile("methodology: '0.1'\n" + KEYS + "ship:\n  ci: Build\n", ref="f/5-x")
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker", "Build"), lines


def test_the_ship_ci_workflow_file_missing_on_the_base_branch_holds(make):
    # catches: not checking that the workflow exists on the base branch (a PR that adds the
    # workflow named "CI" itself, with a trivial docker job, would pass)
    gh = make(base_workflows={}, rollup_extra=[leg("docker", "CI")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_workflow_file_of_another_name_on_the_base_branch_is_not_the_ship_ci_file(make):
    gh = make(base_workflows={"deploy.yml": "Deploy"}, rollup_extra=[leg("docker", "CI")])
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker"), lines


def test_the_base_workflow_file_is_asked_at_the_base_branch(make):
    # catches: not reading the workflow files of the base branch at all (the head's ci.yml is
    # read for other reasons, so only a read at the base ref counts)
    gh = make(rollup_extra=[leg("docker", "CI")], baseRefName="release-1.2", headRefName="f/5-x")
    gh.serve_profile("methodology: '0.1'\n" + KEYS, ref="release-1.2")
    assert gh.run() == (0, ["MERGE"])
    asked = [a for call in gh.calls() for a in call if "/contents/" + WORKFLOWS in a]
    assert any("?ref=release-1.2" in a for a in asked), gh.calls()


# ---- the rule did not move elsewhere: no profile, no rule; no workflow change keeps #190 ----


def test_without_the_heavy_check_key_a_same_named_check_of_any_workflow_is_irrelevant(make):
    gh = make(profile="", rollup_extra=[leg("docker", FAKE_WF)])
    assert gh.run() == (0, ["MERGE"])


def test_a_pr_without_a_workflow_change_and_a_real_check_merges(make):
    gh = make(rollup_extra=[leg("docker", "CI")])
    gh.files[gh.pr["headRefOid"]] = [CODE_FILE]
    assert gh.run() == (0, ["MERGE"])


# ---- binding (finding 1): detailsUrl -> run -> base ship.ci file path and the PR head --------

EVIL_YML = ".github/workflows/evil.yml"
LATER = "2026-12-04T10:05:00Z"
EARLIER = "2026-12-04T10:00:00Z"


def bound(gh, name, run_id, conclusion="SUCCESS", workflow="CI", path=CI_YML, head=None,
          started=None, status="COMPLETED", readable=True):
    """A leg with a detailsUrl into run `run_id`; the run (path, head sha) is served unless
    `readable` is False (the run endpoint then answers 404)."""
    c = {**leg(name, workflow, conclusion, status),
         "detailsUrl": job_url(HERE, run_id, str(int(run_id) + 1))}
    if started:
        c["startedAt"] = started
    if readable:
        gh.run_data[run_id] = real_run(head=head or gh.pr["headRefOid"], path=path)
    return c


def test_a_real_leg_bound_to_the_base_ci_file_and_the_head_merges(make):
    gh = make()
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "900"))
    assert gh.run() == (0, ["MERGE"])


def test_matrix_legs_all_bound_to_the_base_ci_file_merge(make):
    gh = make()
    gh.pr["statusCheckRollup"] += [bound(gh, "docker (heavy)", "900"),
                                   bound(gh, "docker (light)", "910")]
    assert gh.run() == (0, ["MERGE"])


def test_a_success_leg_of_another_workflow_file_named_ci_after_a_real_failure_holds(make):
    # catches: identifying the workflow by the `name:` the PR author writes (round 1 finding 1):
    # evil.yml is also `name: CI`; its newer docker SUCCESS must not replace the real FAILURE
    gh = make()
    gh.pr["statusCheckRollup"] += [
        bound(gh, "docker", "900", "FAILURE", started=EARLIER),
        bound(gh, "docker", "910", "SUCCESS", path=EVIL_YML, started=LATER),
    ]
    gh.files[gh.pr["headRefOid"]].append(EVIL_YML)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_success_leg_of_another_workflow_file_named_ci_after_a_real_skip_holds(make):
    gh = make()
    gh.pr["statusCheckRollup"] += [
        bound(gh, "docker", "900", "SKIPPED", started=EARLIER),
        bound(gh, "docker", "910", "SUCCESS", path=EVIL_YML, started=LATER),
    ]
    gh.files[gh.pr["headRefOid"]].append(EVIL_YML)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_success_leg_of_another_workflow_file_named_ci_alone_holds(make):
    gh = make()
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "910", path=EVIL_YML))
    gh.files[gh.pr["headRefOid"]].append(EVIL_YML)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_an_evil_matrix_leg_does_not_make_up_for_a_failed_real_leg(make):
    gh = make()
    gh.pr["statusCheckRollup"] += [
        bound(gh, "docker (heavy)", "900"),
        bound(gh, "docker (light)", "910", "FAILURE", started=EARLIER),
        bound(gh, "docker (light)", "920", path=EVIL_YML, started=LATER),
    ]
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_bound_leg_whose_run_is_of_another_commit_holds(make):
    # catches: not comparing the run's head_sha with the PR head (a stale run of the right file)
    gh = make()
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "900", head="9" * 40))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_bound_leg_whose_run_cannot_be_read_holds(make):
    # fail closed: the run endpoint answers 404
    gh = make()
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "900", readable=False))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_the_run_is_read_to_bind_a_leg(make):
    # catches: believing the `workflowName` of the rollup without reading the run
    gh = make()
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "900"))
    assert gh.run() == (0, ["MERGE"])
    asked = [a for call in gh.calls() for a in call if "/actions/runs/900" in a]
    assert asked, gh.calls()


def test_the_run_path_is_the_base_file_found_by_name_not_ci_yml(make):
    # catches: a hard-coded `.github/workflows/ci.yml` (here ship.ci is Build, in build.yml)
    gh = make(profile=KEYS + "ship:\n  ci: Build\n", base_workflows=BUILD)
    # a Build run on the head, as in reality (#245: no run for head holds)
    head = gh.pr["headRefOid"]
    gh.ci_runs = [ci_run(head, run_id=7001), ci_run(head, run_id=7002, workflow="Build")]
    gh.pr["statusCheckRollup"].append(
        bound(gh, "docker", "900", workflow="Build", path=".github/workflows/build.yml"))
    assert gh.run() == (0, ["MERGE"])


def test_with_another_ship_ci_a_run_of_ci_yml_does_not_bind(make):
    gh = make(profile=KEYS + "ship:\n  ci: Build\n", base_workflows=BUILD)
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "900", workflow="Build", path=CI_YML))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_run_of_a_workflow_file_missing_on_the_base_branch_does_not_bind(make):
    # the PR adds `.github/workflows/ci.yml` itself: the base has no such file
    gh = make(base_workflows={})
    gh.pr["statusCheckRollup"].append(bound(gh, "docker", "900"))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_leg_without_a_workflow_name_but_with_a_foreign_run_does_not_count(make):
    # the missing-key fallback is only for a check run that has no detailsUrl either
    gh = make()
    c = bound(gh, "docker", "900", path=EVIL_YML)
    del c["workflowName"]
    gh.pr["statusCheckRollup"].append(c)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


# ---- commit statuses (finding 3) and the missing-key fallback ----------------------------


def test_a_commit_status_named_like_the_heavy_check_never_counts(make):
    # catches: treating a StatusContext (it never has `workflowName`) as a leg of ship.ci
    gh = make(rollup_extra=[status_context("docker", "SUCCESS")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_commit_status_does_not_stand_in_for_a_failed_real_leg(make):
    gh = make(rollup_extra=[leg("docker", "CI", "FAILURE"), status_context("docker", "SUCCESS")])
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_commit_status_does_not_stop_a_real_leg_from_counting(make):
    gh = make(rollup_extra=[leg("docker", "CI"), status_context("docker", "SUCCESS")])
    assert gh.run() == (0, ["MERGE"])


def test_a_check_run_with_no_workflow_name_and_no_details_url_counts_as_before(make):
    # kept for the #190 exam's fixtures (follow-up #358)
    gh = make(rollup_extra=[check("docker")])
    assert gh.run() == (0, ["MERGE"])

