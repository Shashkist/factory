"""Issue #365: follow-ups of the heavy-check rule (#223, D120): job binding, non-Actions checks,
the other-head HOLD wording and the docs.

Scope is D148: the issue's own criteria 1-6 only (the review notes moved to #473).

Contract pinned here (the issue leaves the wording of the HOLD lines open)
--------------------------------------------------------------------------
  * 1: a heavy leg with a `detailsUrl` is bound to its Actions job as well as to its run, as D29's
    `job_reason` binds an exam check: the job (`/actions/jobs/<id>`) is readable, its `run_id` is
    the run of the URL, its `head_sha` is the PR head, its name is the check's name and its
    conclusion equals the leg's. A leg whose job does not match does not count, so two `docker`
    entries with the same `detailsUrl` cannot let a newer SUCCESS stand in for the real FAILURE.
    (The "CheckRun with `workflowName: CI` and no `detailsUrl` does not count" half of the
    criterion is NOT pinned: the #223 exam, which stays as it is, has many cases that merge on
    exactly such a leg, and the criterion itself allows a D-entry instead.)
  * 2: a same-named check whose `detailsUrl` is not an Actions job URL is foreign: the HOLD line
    says "a same-named check came from ...", never "the workflow run of a leg cannot be read".
    A foreign check does not stop a genuine bound leg from counting (as in #223).
  * 4: a run of the `ship.ci` file at another head is named as such in the HOLD line (the word
    "head" or the run's head sha), never as "a same-named check came from <file>".
  * 3 and 5: the decision text (D120, D83) and `docs/profile.md` say what the code does.

Observable behaviour only: the real command against the fake gh of merge_gate_world.
"""

import json
import re
from pathlib import Path

import pytest
from merge_gate_world import (
    CODE_FILE,
    EXAM_FILE,
    GATE_FILE,
    HERE,
    INTEGRITY_FILE,
    JOB_ERROR,
    Gate,
    caller,
    check,
    ci_yml,
    holds,
    job_url,
    real_run,
)

ROOT = Path(__file__).resolve().parents[2]
CI_YML = ".github/workflows/ci.yml"
EVIL_YML = ".github/workflows/evil.yml"
WORKFLOWS = ".github/workflows"
KEYS = "heavy_check: docker\nchanges_check: changes\n"
OTHER_HEAD = "9" * 40
EARLIER = "2026-12-04T10:00:00Z"
LATER = "2026-12-04T10:05:00Z"


def head_ci_yml():
    return ci_yml(
        caller("acceptance", GATE_FILE),
        caller("exam-integrity", INTEGRITY_FILE, if_="github.event_name == 'pull_request'"),
        "  docker:\n    runs-on: x\n",
    )


class World(Gate):
    """The gate's world plus the base branch's `ci.yml` (`name: CI`) and a run table."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.run_data: dict[str, dict] = {}

    def write(self):
        super().write()
        state = self.state()
        for runs in state["runs"].values():
            runs.update(self.run_data)
        ref = self.pr["baseRefName"]
        head = self.pr["headRefOid"]
        listing = [{"type": "file", "name": "ci.yml", "path": CI_YML}]
        for contents in state["contents"].values():
            contents[CI_YML + "@" + ref] = head_ci_yml()
            contents[CI_YML + "@" + head] = head_ci_yml()
            contents[WORKFLOWS + "@" + ref] = {"__json__": listing}
        self.state_path.write_text(json.dumps(state), encoding="utf-8")


@pytest.fixture
def make(tmp_path):
    def build(rollup_extra=(), profile=KEYS, workflow_change=True, **over):
        extra = [check("changes"), *rollup_extra]
        gh = World(tmp_path, statusCheckRollup=[check("unit"), check("exam-integrity"), *extra],
                   **over)
        gh.serve_profile("methodology: '0.1'\n" + profile)
        gh.pr["commits"] = [{"oid": "1" * 40}, {"oid": gh.pr["headRefOid"]}]
        changed = [CODE_FILE, CI_YML] if workflow_change else [CODE_FILE]
        gh.files = {"1" * 40: [EXAM_FILE], gh.pr["headRefOid"]: changed}
        return gh

    return build


def hold_lines(lines, *words):
    return [ln for ln in holds(lines) if all(w in ln for w in words)]


def leg(gh, name, run_id, job_id, conclusion="SUCCESS", started=None, head=None, path=CI_YML,
        job=None, serve_run=True):
    """A `CI` leg whose details URL is job `job_id` of run `run_id`. `job` changes what the fake
    serves for that job (a dict of fields; None removes a field), the run is `path` at `head`."""
    c = {**check(name, conclusion), "workflowName": "CI",
         "detailsUrl": job_url(HERE, run_id, job_id)}
    if started:
        c["startedAt"] = started
    if serve_run:
        gh.run_data[run_id] = real_run(head=head or gh.pr["headRefOid"], path=path)
    if job is not None:
        gh.jobs[job_id] = job
    return c


def no_such_run_wording(line):
    return "cannot be read" not in line


# ---- criterion 1: a heavy leg is bound to its job -------------------------------------------


def test_two_legs_with_the_same_details_url_a_newer_success_cannot_replace_the_real_failure(make):
    # The repro of the issue: one job (901) failed; a second entry names the same job and says
    # SUCCESS, newer. The job's conclusion equals only the FAILURE entry's.
    # catches: the newest-run selection alone deciding (main merges this), or a binding that
    # compares the job's conclusion with "success" only and not with the leg's own conclusion
    gh = make()
    gh.pr["statusCheckRollup"] += [
        leg(gh, "docker", "900", "901", "FAILURE", started=EARLIER,
            job={"conclusion": "failure"}),
        leg(gh, "docker", "900", "901", "SUCCESS", started=LATER),
    ]
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_two_legs_with_the_same_details_url_the_real_failure_listed_last_holds_too(make):
    # catches: a fix that depends on the order of the rollup entries
    gh = make()
    gh.pr["statusCheckRollup"] += [
        leg(gh, "docker", "900", "901", "SUCCESS", started=LATER),
        leg(gh, "docker", "900", "901", "FAILURE", started=EARLIER,
            job={"conclusion": "failure"}),
    ]
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


@pytest.mark.parametrize(
    "job",
    [
        pytest.param({"conclusion": "failure"}, id="job-conclusion-differs-from-the-leg"),
        pytest.param({"head_sha": OTHER_HEAD}, id="job-is-of-another-head"),
        pytest.param({"name": "lint"}, id="job-has-another-name"),
        pytest.param({"run_id": 4242}, id="job-belongs-to-another-run"),
        pytest.param(None, id="job-cannot-be-found"),
        pytest.param(JOB_ERROR, id="job-endpoint-errors"),
    ],
)
def test_a_success_leg_whose_job_does_not_match_does_not_count(make, job):
    # catches (one mutation per parameter): not reading the job at all; comparing no run id /
    # head / name / conclusion; treating an unreadable job as fine (D29's job_reason holds all
    # six)
    gh = make()
    c = leg(gh, "docker", "900", "901")
    if job is None:
        gh.jobs["901"] = None
    else:
        gh.jobs["901"] = job
    gh.pr["statusCheckRollup"].append(c)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_matrix_leg_whose_job_does_not_match_holds_beside_a_genuine_one(make):
    # catches: binding only the first leg, or only when there is a single leg
    gh = make()
    gh.pr["statusCheckRollup"] += [
        leg(gh, "docker (heavy)", "900", "901"),
        leg(gh, "docker (light)", "910", "911", job={"head_sha": OTHER_HEAD}),
    ]
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


def test_a_skipped_leg_the_job_says_succeeded_is_not_believed(make):
    # The leg's conclusion must equal the job's also when no workflow changed (a SKIPPED heavy
    # check is believed when `changes` succeeded; here the job contradicts the leg).
    # catches: binding only on a workflow change
    gh = make(workflow_change=False)
    gh.pr["statusCheckRollup"].append(leg(gh, "docker", "900", "901", "SKIPPED"))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker"), lines


# controls: the binding must not hold what is genuine


def test_a_genuine_single_leg_bound_to_its_job_merges(make):
    gh = make()
    gh.pr["statusCheckRollup"].append(leg(gh, "docker", "900", "901"))
    assert gh.run() == (0, ["MERGE"])


def test_genuine_matrix_legs_each_bound_to_its_own_job_merge(make):
    gh = make()
    gh.pr["statusCheckRollup"] += [
        leg(gh, "docker (heavy)", "900", "901"),
        leg(gh, "docker (light)", "910", "911"),
    ]
    assert gh.run() == (0, ["MERGE"])


def test_a_skipped_leg_the_job_says_was_skipped_is_believed_when_changes_succeeded(make):
    # catches: comparing the job's conclusion with "success" only (a job's conclusion is
    # lower-case in the API, the rollup's upper-case: equal when they are the same word)
    gh = make(workflow_change=False)
    gh.pr["statusCheckRollup"].append(
        leg(gh, "docker", "900", "901", "SKIPPED", job={"conclusion": "skipped"}))
    assert gh.run() == (0, ["MERGE"])


def test_a_failed_leg_with_a_failed_job_still_holds(make):
    gh = make()
    gh.pr["statusCheckRollup"].append(
        leg(gh, "docker", "900", "901", "FAILURE", job={"conclusion": "failure"}))
    code, lines = gh.run()
    assert code == 1 and hold_lines(lines, "docker"), lines


# ---- criterion 2: a same-named check that is not an Actions job is foreign -----------------

THIRD_PARTY = [
    pytest.param("https://circleci.com/gh/o/r/123", id="third-party-app"),
    pytest.param("https://github.com/" + HERE + "/actions/runs/900", id="a-run-not-a-job"),
    pytest.param("https://ci.example.com/build/docker?run=900/job/901", id="job-words-in-a-query"),
]


@pytest.mark.parametrize("url", THIRD_PARTY)
def test_a_same_named_check_that_is_not_an_actions_job_is_reported_as_foreign(make, url):
    # catches: the run lookup failing for a URL that was never an Actions job and the failure
    # being worded as an unreadable run (main: "the workflow run of a leg cannot be read")
    gh = make()
    gh.pr["statusCheckRollup"].append({**check("docker"), "detailsUrl": url})
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    found = hold_lines(lines, "docker", "came from")
    assert found, lines
    assert all(no_such_run_wording(ln) for ln in found), found


def test_a_third_party_check_claiming_workflow_ci_is_foreign_too(make):
    # the app writes `workflowName: CI` itself; the URL is what counts
    # catches: trusting workflowName when the URL is not an Actions job
    gh = make()
    gh.pr["statusCheckRollup"].append(
        {**check("docker"), "workflowName": "CI", "detailsUrl": "https://circleci.com/gh/o/r/1"})
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    found = hold_lines(lines, "docker", "came from")
    assert found and all(no_such_run_wording(ln) for ln in found), lines


def test_a_foreign_success_does_not_stop_a_genuine_bound_leg_from_counting(make):
    # as in #223 (a same-named check of another workflow beside the real one merges)
    # catches: a hold on the mere presence of a non-Actions same-named check (main holds this:
    # the run behind its URL "cannot be read")
    gh = make()
    gh.pr["statusCheckRollup"] += [
        {**check("docker"), "detailsUrl": "https://circleci.com/gh/o/r/123"},
        leg(gh, "docker", "900", "901"),
    ]
    assert gh.run() == (0, ["MERGE"])


def test_a_foreign_failure_beside_a_genuine_leg_still_holds(make):
    # the every-check-passes rule still sees the third-party failure
    gh = make()
    gh.pr["statusCheckRollup"] += [
        {**check("docker", "FAILURE"), "detailsUrl": "https://circleci.com/gh/o/r/123"},
        leg(gh, "docker", "900", "901"),
    ]
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines


def test_an_actions_job_of_this_repository_that_cannot_be_read_still_holds_as_unreadable(make):
    # the fail-closed wording stays for a real Actions job URL whose run is gone
    # catches: a fix that calls every unreadable run foreign
    gh = make()
    gh.pr["statusCheckRollup"].append(leg(gh, "docker", "900", "901", serve_run=False))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker", "cannot be read"), lines


# ---- criterion 4: a run at another head is reported as such ---------------------------------


def test_a_run_of_the_ship_ci_file_at_another_head_is_reported_as_such(make):
    # main: "(a same-named check came from .github/workflows/ci.yml)", a file that IS ship.ci
    # catches: leaving the other-head run in the "came from <file>" list
    gh = make()
    gh.pr["statusCheckRollup"].append(leg(gh, "docker", "900", "901", head=OTHER_HEAD))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    found = hold_lines(lines, "docker")
    assert found, lines
    for ln in found:
        assert "came from " + CI_YML not in ln, ln
        assert "head" in ln.lower() or OTHER_HEAD[:7] in ln, ln


def test_a_run_of_another_file_is_still_reported_as_coming_from_that_file(make):
    # control, green on main: the wording stays for a run of a file that is not ship.ci
    # catches: rewording every foreign run as an other-head run
    gh = make()
    gh.pr["statusCheckRollup"].append(leg(gh, "docker", "900", "901", path=EVIL_YML))
    gh.files[gh.pr["headRefOid"]].append(EVIL_YML)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert hold_lines(lines, "docker", "came from", EVIL_YML), lines


def test_a_run_at_the_pr_head_of_the_ship_ci_file_is_not_reported_as_another_head(make):
    # control: the genuine leg merges, and no HOLD line talks about another head
    gh = make()
    gh.pr["statusCheckRollup"].append(leg(gh, "docker", "900", "901"))
    assert gh.run() == (0, ["MERGE"])


# ---- criteria 3 and 5: the documents say what the code does ---------------------------------


def section(text, heading):
    """The part of DECISIONS.md from `## <heading>` to the next `## D` heading."""
    start = re.search(r"^## " + re.escape(heading) + r"\b", text, re.M)
    assert start, heading
    nxt = re.search(r"^## D\d+ ", text[start.end():], re.M)
    return text[start.start(): start.end() + nxt.start()] if nxt else text[start.start():]


def decisions():
    return (ROOT / "docs/factory/DECISIONS.md").read_text(encoding="utf-8")


def test_d120_says_a_pr_renaming_the_ship_ci_file_holds_and_is_merged_by_hand():
    # catches: no word about the rename in D120 (main)
    text = section(decisions(), "D120")
    sentences = [s for s in re.split(r"(?<=[.;])\s+|\n", text) if re.search(r"renam", s, re.I)]
    assert any(
        re.search(r"ship\.ci|workflow file", s) and re.search(r"hold", s, re.I)
        and re.search(r"by hand", s, re.I)
        for s in sentences
    ), sentences


def test_d83_revert_line_names_profile_rules():
    # catches: the revert line still naming the function that no longer exists
    text = section(decisions(), "D83")
    revert = [ln for ln in text.splitlines() if ln.startswith("**Revert.**")]
    assert revert, text[:200]
    assert "_profile_rules()" in revert[0], revert[0]
    assert "_profile_keys()" not in revert[0], revert[0]


def heavy_bullet():
    text = (ROOT / "docs/profile.md").read_text(encoding="utf-8")
    bullets = [ln for ln in text.splitlines() if ln.startswith("- `heavy_check`")]
    assert len(bullets) == 1, bullets
    return bullets[0]


def test_profile_md_says_a_commit_status_never_counts():
    # catches: the doc of #223 round 0 (main says nothing of commit statuses)
    assert re.search(r"commit status\w*[^.]*never|never[^.]*commit status",
                     heavy_bullet(), re.I), heavy_bullet()


def test_profile_md_says_a_leg_is_bound_to_its_run():
    # catches: no mention of the run behind the details URL (main)
    bullet = heavy_bullet()
    assert re.search(r"details ?url|detailsUrl", bullet, re.I), bullet
    assert re.search(r"bound|binds|binding", bullet, re.I), bullet


def test_profile_md_describes_the_check_run_without_workflow_name_or_details_url():
    # the rule today: only a check run with NEITHER key counts as before
    bullet = heavy_bullet()
    assert re.search(r"neither", bullet, re.I), bullet
    assert "workflowName" in bullet and re.search(r"detailsUrl|details URL", bullet), bullet
