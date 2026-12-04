"""Issue #231: follow-ups of the merge gate's heavy-check rule (review of #229, #190 round 2).

Criteria tested through the real command against the fake gh of merge_gate_world
-------------------------------------------------------------------------------
  * AC1: the gate decides "no profile" only from a real 404 ANSWER. The error text of a failed
    call is `gh <command line> failed: <what gh said>`; "404" or "not found" that occurs only in
    the command line (repository `acme/web404`, base branch `hotfix/404-page`, base `a@4` which
    is encoded `a%404`) must not count: a 500 answer then HOLDs the PR, mentioning the profile.
    A real 404 answer (`(HTTP 404)` or `Not Found` after ` failed: `) still means no profile, in
    those same repositories and branches too (today's behaviour). The same holds for reading the
    workflows of the base branch: a failing read of the listing whose command line says 404 is a
    read failure ("cannot be read"), not "the base branch has no workflow named ...".
  * AC3: when the profile names no `changes_check`, the HOLD line of a skipped heavy check says
    "<check> was skipped and the profile names no path-filter check". The old wording ("no
    path-filter check did not succeed") is gone. With a `changes_check` that did not succeed the
    line keeps naming that check.

Not tested here (documentation, left to the implementer): AC2 (a sentence in D83 about
`changes_check` SUCCESS never excusing a skipped heavy check on a workflow change) and AC4
(docs/profile.md or D83 saying a newer factory-tools is installed before new profile keys reach
the base branch). No existing exam reads those documents that way.
"""

import json

import pytest
from merge_gate_world import CODE_FILE, EXAM_FILE, HERE, Gate, check, holds

CI_YML = ".github/workflows/ci.yml"
WORKFLOWS = ".github/workflows"
KEYS = "heavy_check: docker\nchanges_check: changes\n"
NO_CHANGES_KEYS = "heavy_check: docker\n"
ACME = "acme/web404"
SERVER_ERROR = {"__error__": "gh: HTTP 500: Server Error"}
BASES = ["main", "hotfix/404-page", "a@4"]


class World(Gate):
    """The gate's world, plus the repository `acme/web404` served like HERE."""

    base_workflow_error: dict | None = None

    def write(self):
        super().write()
        state = self.state()
        state["repos"][ACME] = state["repos"][HERE]
        ref = self.pr["baseRefName"]
        for contents in state["contents"].values():
            if self.base_workflow_error is not None:
                contents[WORKFLOWS + "@" + ref] = self.base_workflow_error
        for key in ("runs", "jobs", "contents"):
            state[key][ACME.lower()] = state[key][HERE.lower()]
        self.state_path.write_text(json.dumps(state), encoding="utf-8")


@pytest.fixture
def make(tmp_path):
    def build(rollup_extra=(), profile=KEYS, base="main", changes="SUCCESS"):
        extra = list(rollup_extra)
        if changes is not None:
            extra.insert(0, check("changes", changes))
        gh = World(
            tmp_path,
            statusCheckRollup=[check("unit"), check("exam-integrity"), *extra],
            baseRefName=base,
        )
        if profile is not None:
            gh.serve_profile("methodology: '0.1'\n" + profile)
        gh.pr["commits"] = [{"oid": "1" * 40}, {"oid": gh.pr["headRefOid"]}]
        gh.files = {"1" * 40: [EXAM_FILE], gh.pr["headRefOid"]: [CODE_FILE, CI_YML]}
        return gh

    return build


def profile_holds(lines):
    return [ln for ln in holds(lines) if "profile" in ln.lower()]


# ---- AC1: "404" / "not found" in the command line only is a failure, not "no profile" ----


@pytest.mark.parametrize("base", BASES)
@pytest.mark.parametrize("repo", [HERE, ACME])
def test_a_real_404_answer_still_means_no_profile(make, repo, base):
    # today's behaviour, pinned: only the answer counts, wherever the 404 text also occurs
    gh = make(profile=None, base=base)  # nothing served: the fake answers (HTTP 404)
    assert gh.run("--repo", repo) == (0, ["MERGE"])


@pytest.mark.parametrize(
    "answer",
    [
        {"__error__": "gh: Not Found (HTTP 404)"},
        {"__error__": "HTTP 404: Not Found (https://api.github.com/repos/acme/web404/x)"},
    ],
)
def test_a_real_404_answer_after_failed_means_no_profile_in_a_404_named_repository(make, answer):
    gh = make(profile=None, base="hotfix/404-page")
    gh.serve_profile(answer)
    assert gh.run("--repo", ACME) == (0, ["MERGE"])


def test_a_server_error_with_404_in_the_repository_name_holds_not_no_profile(make):
    gh = make(profile=None)
    gh.serve_profile(SERVER_ERROR)
    code, lines = gh.run("--repo", ACME)
    assert code == 1 and "MERGE" not in lines, lines
    assert profile_holds(lines), lines


def test_a_server_error_with_404_in_the_base_branch_holds_not_no_profile(make):
    gh = make(profile=None, base="hotfix/404-page")
    gh.serve_profile(SERVER_ERROR)
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    assert profile_holds(lines), lines


def test_a_server_error_with_an_encoded_at_sign_in_the_base_holds_not_no_profile(make):
    # base `a@4` is sent as `a%404`: the command line then contains "404"
    gh = make(profile=None, base="a@4")
    gh.serve_profile(SERVER_ERROR)
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    assert profile_holds(lines), lines


def test_a_forbidden_answer_with_404_in_the_command_line_holds(make):
    gh = make(profile=None, base="hotfix/404-page")
    gh.serve_profile({"__error__": "gh: HTTP 403: Resource forbidden", "__code__": 4})
    code, lines = gh.run("--repo", ACME)
    assert code == 1 and "MERGE" not in lines, lines
    assert profile_holds(lines), lines


def test_a_failing_profile_call_with_404_in_the_command_line_holds_without_a_workflow_change(make):
    gh = make(profile=None, base="hotfix/404-page")
    gh.serve_profile(SERVER_ERROR)
    gh.files = {"1" * 40: [EXAM_FILE], gh.pr["headRefOid"]: [CODE_FILE]}
    code, lines = gh.run("--repo", ACME)
    assert code == 1 and profile_holds(lines), lines


def wf_leg(name, workflow="CI"):
    return {**check(name), "workflowName": workflow}


def test_a_failing_workflow_listing_with_404_in_the_command_line_is_a_read_failure(make):
    # a workflow change with the heavy check from the `CI` workflow: the gate reads the base
    # branch's workflows; a 500 answer is "cannot be read", not "has no workflow named CI"
    gh = make(rollup_extra=[wf_leg("docker")], base="hotfix/404-page")
    gh.base_workflow_error = SERVER_ERROR
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    heavy = [ln for ln in holds(lines) if "docker" in ln]
    assert heavy, lines
    assert all("no workflow named" not in ln for ln in heavy), heavy
    assert any("cannot be read" in ln for ln in heavy), heavy


def test_a_real_404_for_the_workflow_listing_still_means_no_such_workflow(make):
    gh = make(rollup_extra=[wf_leg("docker")], base="hotfix/404-page")
    gh.base_workflow_error = {"__error__": "gh: Not Found (HTTP 404)"}
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    assert any("docker" in ln and "no workflow named" in ln for ln in holds(lines)), lines


# ---- AC3: the HOLD line when the profile names no path-filter check ----


def no_workflow_change(gh):
    gh.files = {"1" * 40: [EXAM_FILE], gh.pr["headRefOid"]: [CODE_FILE]}


def test_skipped_heavy_check_without_changes_check_says_the_profile_names_none(make):
    gh = make(rollup_extra=[check("docker", "SKIPPED")], profile=NO_CHANGES_KEYS, changes=None)
    no_workflow_change(gh)
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    assert any(
        ln.startswith("HOLD: ")
        and "docker was skipped and the profile names no path-filter check" in ln
        for ln in lines
    ), lines


def test_the_old_wording_no_path_filter_check_did_not_succeed_is_gone(make):
    gh = make(rollup_extra=[check("docker", "SKIPPED")], profile=NO_CHANGES_KEYS, changes=None)
    no_workflow_change(gh)
    code, lines = gh.run("--repo", HERE)
    assert code == 1, lines
    assert not any("no path-filter check did not succeed" in ln for ln in lines), lines


@pytest.mark.parametrize("state", ["FAILURE", "SKIPPED"])
def test_skipped_heavy_check_with_a_named_changes_check_that_did_not_succeed_names_it(make, state):
    gh = make(rollup_extra=[check("docker", "SKIPPED")], changes=state)
    no_workflow_change(gh)
    code, lines = gh.run("--repo", HERE)
    assert code == 1 and "MERGE" not in lines, lines
    named = [ln for ln in holds(lines) if "docker was skipped" in ln]
    assert named, lines
    assert all("changes" in ln and "did not succeed" in ln for ln in named), named
    assert all("names no path-filter check" not in ln for ln in named), named


def test_skipped_heavy_check_with_changes_check_success_still_merges(make):
    gh = make(rollup_extra=[check("docker", "SKIPPED")])
    no_workflow_change(gh)
    assert gh.run("--repo", HERE) == (0, ["MERGE"])
