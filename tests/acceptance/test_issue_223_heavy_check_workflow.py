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

The older #190 exam keeps its meaning; its checks carry no `workflowName` and stay as they are.
Observable behaviour only: the real command against the fake gh of merge_gate_world.
"""

import json

import pytest
from merge_gate_world import CODE_FILE, EXAM_FILE, Gate, check, holds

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


class World(Gate):
    """The gate's world, plus the workflow files of the base branch.

    `base_workflows` maps a file name to the workflow name written in it; it is served at the
    base branch (as files, and as one directory listing). Empty: no workflow file at all.
    """

    base_workflows: dict[str, str] = {"ci.yml": "CI"}

    def write(self):
        super().write()
        state = self.state()
        ref = self.pr["baseRefName"]
        listing = [
            {"type": "file", "name": f, "path": WORKFLOWS + "/" + f}
            for f in self.base_workflows
        ]
        for contents in state["contents"].values():
            for f, wf in self.base_workflows.items():
                contents[WORKFLOWS + "/" + f + "@" + ref] = workflow_file(wf)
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


def test_real_matrix_legs_all_success_merge_beside_a_fake_one(make):
    gh = make(rollup_extra=[leg("docker (heavy)", "CI"), leg("docker (light)", "CI"),
                            leg("docker", FAKE_WF, "FAILURE")])
    assert gh.run() == (0, ["MERGE"])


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

