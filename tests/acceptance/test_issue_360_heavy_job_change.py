"""Issue #360 (D146): a PR that changes the heavy job in the `ship.ci` workflow holds.

On `pull_request` GitHub runs the PR's own copy of the `ship.ci` workflow, so a PR can turn the
heavy job (`docker`) into a no-op in `.github/workflows/ci.yml` and a genuine, green `CI/docker`
run from that very file satisfies the #190/#223 rules. D146 closes it, in the D27 style.

Contract pinned here (D146)
---------------------------
  * The gate reads the `ship.ci` workflow file of the base branch (as D120 amendment 1 finds it,
    by `name:`) and the same path at the PR head. The heavy job is every job of the base file
    whose shown name (`name:` or the job id) is the heavy check, or starts with it plus " (".
    When any heavy job's parsed definition differs between base and head, or the job or the file
    is missing at the head, the gate holds with a line that names the heavy check, the path and
    the decision line to write: `... "Heavy job: #<pr>" ...`.
  * Formatting, comments, key order and the other jobs of the file do not count.
  * The hold lifts only when the file given with `--decisions` has a line that STARTS with
    `Heavy job: #<pr>` followed by a space, a period or the end of the line.
  * A read failure of the head copy, a file that is not a YAML mapping, or a duplicate key holds
    (fail closed, never a traceback).
  * Without a `heavy_check` in the profile the rule does not exist.

The head copy is served at the head commit and, for a tolerant reader, at the head branch name;
the base copy at the base branch. Every case asserts on the text of the HOLD line itself (a name
every line prints proves nothing), and the green cases assert the exact `MERGE`.
"""

import json

import pytest
from merge_gate_world import (
    CODE_FILE,
    EXAM_FILE,
    GATE_FILE,
    INTEGRITY_FILE,
    Gate,
    caller,
    check,
    ci_run,
    ci_yml,
    holds,
    plain_job,
)

CI_YML = ".github/workflows/ci.yml"
BUILD_YML = ".github/workflows/build.yml"
WORKFLOWS = ".github/workflows"
KEYS = "heavy_check: docker\nchanges_check: changes\n"
PR = "9"
MISSING = object()  # a head copy that does not exist: the head read answers "not found"

CALLERS = (
    caller("acceptance", GATE_FILE),
    caller("exam-integrity", INTEGRITY_FILE, if_="github.event_name == 'pull_request'"),
)

REAL = (
    "  docker:\n"
    "    runs-on: ubuntu-latest\n"
    "    steps:\n"
    "      - run: docker build .\n"
)
NOOP = plain_job("docker")
LEG_REAL = (
    "  docker-matrix:\n"
    "    name: docker (${{ matrix.leg }})\n"
    "    runs-on: ubuntu-latest\n"
    "    strategy:\n"
    "      matrix:\n"
    "        leg: [heavy, light]\n"
    "    steps:\n"
    "      - run: docker build .\n"
)
LEG_NOOP = LEG_REAL.replace("docker build .", "true")
LINT = "  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: ruff check .\n"
LINT2 = "  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: ruff check src\n"


def workflow(*jobs):
    """A `ship.ci` workflow with the callers the world's exam checks are bound to, plus `jobs`."""
    return ci_yml(*CALLERS, *jobs)


class World(Gate):
    """The gate's world with a base copy and a head copy of the `ship.ci` file.

    `base_text` is served at the base branch under `base_path` (and listed in the directory
    listing of `.github/workflows`). `head_text` is served at the head commit and the head
    branch under the same path: a text, None (the file does not exist at the head), or a dict the
    fake serves specially (`{"__error__": ...}`).
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.base_path = CI_YML
        self.base_text = workflow(REAL)
        self.head_text = workflow(REAL)

    def write(self):
        super().write()
        state = self.state()
        ref = self.pr["baseRefName"]
        name = self.base_path.rsplit("/", 1)[1]
        listing = [{"type": "file", "name": name, "path": self.base_path}]
        for contents in state["contents"].values():
            contents[self.base_path + "@" + ref] = self.base_text
            contents[WORKFLOWS + "@" + ref] = {"__json__": listing}
            for at in (self.pr["headRefOid"], self.pr["headRefName"]):
                key = self.base_path + "@" + at
                if self.head_text is None:
                    contents.pop(key, None)
                else:
                    contents[key] = self.head_text
        self.state_path.write_text(json.dumps(state), encoding="utf-8")


@pytest.fixture
def make(tmp_path):
    def build(head=None, base=None, profile=KEYS, rollup=("docker",), **over):
        legs = [{**check(n), "workflowName": "CI"} for n in rollup]
        gh = World(tmp_path, statusCheckRollup=[check("unit"), check("exam-integrity"),
                                               check("changes"), *legs], **over)
        gh.serve_profile("methodology: '0.1'\n" + profile)
        gh.pr["commits"] = [{"oid": "1" * 40}, {"oid": gh.pr["headRefOid"]}]
        gh.files = {"1" * 40: [EXAM_FILE], gh.pr["headRefOid"]: [CODE_FILE, CI_YML]}
        if base is not None:
            gh.base_text = base
        if head is MISSING:
            gh.head_text = None
        elif head is not None:
            gh.head_text = head
        return gh

    return build


def decisions(gh, *lines):
    path = gh.base / "DECISIONS.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def heavy_holds(lines, path=CI_YML):
    """The HOLD lines that name the heavy check, the workflow path and the decision line."""
    return [ln for ln in holds(lines) if "docker" in ln and path in ln
            and "Heavy job: #" + PR in ln]


def assert_held(result, path=CI_YML):
    code, lines = result
    assert code == 1 and "MERGE" not in lines, lines
    assert heavy_holds(lines, path), lines


def assert_merges(result):
    assert result == (0, ["MERGE"]), result


def assert_held_closed(gh, path=CI_YML):
    """A fail-closed hold: a HOLD line about the heavy job (check name and path), no traceback."""
    proc = gh.command("merge-gate", PR, "--session", "lf-pass-1")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert "Traceback" not in proc.stderr + proc.stdout, proc.stderr
    assert proc.returncode == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "docker" in ln and path in ln], lines


# ---- criterion 1: a PR that edits the heavy job does not get MERGE on that job alone ---------


def test_a_green_heavy_check_from_a_head_file_that_made_the_job_a_noop_holds(make):
    # catches: the #190/#223 gate, which sees a genuine CI/docker run of the base file path
    gh = make(head=workflow(NOOP))
    assert_held(gh.run())


def test_the_hold_line_names_the_heavy_check_the_path_and_the_decision_line(make):
    gh = make(head=workflow(NOOP))
    code, lines = gh.run()
    assert code == 1, lines
    [line] = heavy_holds(lines)
    assert line.startswith("HOLD: "), line


@pytest.mark.parametrize("edit", [
    "  docker:\n    runs-on: ubuntu-latest\n    steps:\n      - run: docker build --pull .\n",
    "  docker:\n    if: false\n    runs-on: ubuntu-latest\n    steps:\n"
    "      - run: docker build .\n",
    "  docker:\n    runs-on: ubuntu-latest\n    continue-on-error: true\n    steps:\n"
    "      - run: docker build .\n",
    "  docker:\n    runs-on: ubuntu-latest\n    steps:\n      - run: docker build .\n"
    "      - run: echo extra\n",
    "  docker:\n    runs-on: self-hosted\n    steps:\n      - run: docker build .\n",
], ids=["step-changed", "if-false", "continue-on-error", "step-added", "runner-changed"])
def test_any_change_of_the_heavy_job_definition_holds(make, edit):
    gh = make(head=workflow(edit))
    assert_held(gh.run())


def test_a_decision_line_for_this_pr_lifts_the_hold(make):
    gh = make(head=workflow(NOOP))
    log = decisions(gh, "## D200", "Heavy job: #" + PR, "reviewed the change")
    assert_merges(gh.run("--decisions", log))


@pytest.mark.parametrize("line", ["Heavy job: #9", "Heavy job: #9 (reviewed)", "Heavy job: #9.",
                                  "Heavy job: #9. The job was reviewed."])
def test_the_decision_line_forms_that_lift_the_hold(make, line):
    gh = make(head=workflow(NOOP))
    assert_merges(gh.run("--decisions", decisions(gh, "D200", line)))


@pytest.mark.parametrize("line", [
    "We looked at Heavy job: #9 and moved on",
    "> see Heavy job: #9",
    "Heavy job: #10",
    "Heavy job: #90",
    "Heavy job: #9x",
    "Heavy job: #99 and Heavy job: #19",
    "Heavy job: 9",
    "heavy job #9",
], ids=["mid-line", "quoted", "other-pr", "pr-with-a-zero", "pr-with-a-letter", "longer-numbers",
        "no-hash", "no-colon"])
def test_a_decision_line_that_does_not_name_this_pr_at_the_start_does_not_lift(make, line):
    # catches: a substring or prefix match on the number
    gh = make(head=workflow(NOOP))
    assert_held(gh.run("--decisions", decisions(gh, "D200", line)))


def test_a_pr_number_that_continues_with_a_digit_on_another_line_does_not_lift(make):
    gh = make(head=workflow(NOOP))
    log = decisions(gh, "Heavy job: #90", "Heavy job: #10", "Heavy job: #91 round 1")
    assert_held(gh.run("--decisions", log))


def test_a_missing_decisions_file_holds(make):
    gh = make(head=workflow(NOOP))
    assert_held(gh.run("--decisions", str(gh.base / "no-such-file.md")))


def test_without_a_decisions_file_option_the_hold_stands(make):
    gh = make(head=workflow(NOOP))
    assert_held(gh.run())


def test_the_decision_line_also_lifts_a_matrix_job_change(make):
    gh = make(base=workflow(LEG_REAL), head=workflow(LEG_NOOP), rollup=("docker (heavy)",
                                                                       "docker (light)"))
    assert_merges(gh.run("--decisions", decisions(gh, "Heavy job: #" + PR)))


# ---- criterion 2: changes that are not the heavy job do not hold -----------------------------


def test_an_unchanged_ship_ci_file_merges(make):
    gh = make()
    assert_merges(gh.run())


def test_a_pr_that_changes_only_another_job_of_the_file_merges(make):
    gh = make(base=workflow(REAL, LINT), head=workflow(REAL, LINT2))
    assert_merges(gh.run())


def test_a_pr_that_adds_another_job_to_the_file_merges(make):
    gh = make(base=workflow(REAL), head=workflow(REAL, LINT))
    assert_merges(gh.run())


def test_a_pr_that_changes_a_job_whose_name_only_starts_like_the_heavy_check_merges(make):
    # `dockerfile-lint` is not `docker` and not `docker (`: a prefix match would hold
    other = "  dockerfile-lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: {}\n"
    gh = make(base=workflow(REAL, other.format("hadolint a")),
              head=workflow(REAL, other.format("hadolint b")))
    assert_merges(gh.run())


def test_comments_and_blank_lines_do_not_count(make):
    commented = (
        "  # the heavy job\n"
        "  docker:\n"
        "\n"
        "    runs-on: ubuntu-latest   # runner\n"
        "    steps:\n"
        "      # build it\n"
        "      - run: docker build .\n"
    )
    gh = make(head=workflow(commented))
    assert_merges(gh.run())


def test_a_reformatted_heavy_job_does_not_count(make):
    # same parsed mapping: flow style, other key order, quotes, other indentation
    reformatted = (
        "  docker: {steps: [{run: \"docker build .\"}], runs-on: 'ubuntu-latest'}\n"
    )
    gh = make(head=workflow(reformatted))
    assert_merges(gh.run())


def test_the_heavy_job_moved_inside_the_file_does_not_count(make):
    gh = make(base=workflow(REAL, LINT), head=workflow(LINT, REAL))
    assert_merges(gh.run())


def test_a_pr_that_does_not_touch_the_ship_ci_file_merges(make):
    gh = make()
    gh.files[gh.pr["headRefOid"]] = [CODE_FILE]
    assert_merges(gh.run())


def test_without_a_heavy_check_in_the_profile_the_rule_does_not_apply(make):
    gh = make(head=workflow(NOOP), profile="", rollup=())
    assert_merges(gh.run())


def test_a_decision_line_for_another_pr_is_not_needed_when_the_job_is_unchanged(make):
    gh = make()
    assert_merges(gh.run("--decisions", decisions(gh, "Heavy job: #10")))


# ---- criterion 3: removed job, missing file, matrix legs ------------------------------------


def test_the_heavy_job_removed_at_the_head_holds(make):
    gh = make(base=workflow(REAL, LINT), head=workflow(LINT))
    assert_held(gh.run())


def test_the_heavy_job_renamed_at_the_head_holds(make):
    # the base job `docker` is gone from the head under that shown name
    gh = make(head=workflow(REAL.replace("  docker:", "  docker-old:")))
    assert_held(gh.run())


def test_the_ship_ci_file_missing_at_the_head_holds(make):
    gh = make(head=MISSING)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "docker" in ln and CI_YML in ln], lines


def test_a_missing_file_at_the_head_lifts_only_the_heavy_job_hold(make):
    # D146 amendment 3: the decision line lifts the #360 hold, not the older fail-closed reads
    gh = make(head=MISSING)
    code, lines = gh.run("--decisions", decisions(gh, "Heavy job: #" + PR))
    assert code == 1 and "MERGE" not in lines, lines
    assert not [ln for ln in lines if "changes the docker job" in ln], lines
    assert heavy_holds(lines) == [], lines
    assert [ln for ln in holds(lines) if "cannot read" in ln and CI_YML in ln], lines


def test_a_matrix_job_made_a_noop_holds(make):
    # shown name `docker (${{ matrix.leg }})`: the legs are `docker (heavy)` and `docker (light)`
    gh = make(base=workflow(LEG_REAL), head=workflow(LEG_NOOP),
              rollup=("docker (heavy)", "docker (light)"))
    assert_held(gh.run())


def test_a_matrix_job_changed_in_its_matrix_holds(make):
    gh = make(base=workflow(LEG_REAL), head=workflow(LEG_REAL.replace("[heavy, light]", "[heavy]")),
              rollup=("docker (heavy)",))
    assert_held(gh.run())


def test_an_unchanged_matrix_job_merges(make):
    gh = make(base=workflow(LEG_REAL, LINT), head=workflow(LEG_REAL, LINT2),
              rollup=("docker (heavy)", "docker (light)"))
    assert_merges(gh.run())


def test_a_job_named_by_name_key_is_a_heavy_job_even_when_its_id_differs(make):
    base = "  build-image:\n    name: docker\n    runs-on: ubuntu-latest\n    steps:\n" \
           "      - run: docker build .\n"
    gh = make(base=workflow(base), head=workflow(base.replace("docker build .", "true")))
    assert_held(gh.run())


def test_a_job_whose_id_is_the_heavy_check_but_whose_name_differs_is_not_a_heavy_job(make):
    # the shown name wins over the id: this job is shown as `Build image`, a change is not a hold
    base = "  docker:\n    name: Build image\n    runs-on: ubuntu-latest\n    steps:\n" \
           "      - run: docker build .\n"
    gh = make(base=workflow(base), head=workflow(base.replace("docker build .", "true")))
    code, lines = gh.run()
    assert heavy_holds(lines) == [], lines


def test_both_a_matrix_and_a_plain_heavy_job_are_compared(make):
    # the plain job is unchanged, the matrix job is not: any heavy job that differs holds
    gh = make(base=workflow(REAL, LEG_REAL), head=workflow(REAL, LEG_NOOP),
              rollup=("docker", "docker (heavy)", "docker (light)"))
    assert_held(gh.run())


def test_the_path_in_the_hold_line_is_the_ship_ci_file_found_by_name(make):
    # ship.ci is `Build`, in build.yml: the hold names that path
    base = "name: Build\n" + workflow(REAL).split("\n", 1)[1]
    head = "name: Build\n" + workflow(NOOP).split("\n", 1)[1]
    gh = make(profile=KEYS + "ship:\n  ci: Build\n", base=base, head=head)
    gh.base_path = BUILD_YML
    gh.pr["statusCheckRollup"][-1]["workflowName"] = "Build"
    head_sha = gh.pr["headRefOid"]
    gh.ci_runs = [ci_run(head_sha, run_id=7001), ci_run(head_sha, run_id=7002, workflow="Build")]
    gh.files[head_sha] = [CODE_FILE, BUILD_YML]
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert heavy_holds(lines, BUILD_YML), lines


# ---- criterion 4: fail closed ---------------------------------------------------------------


def test_a_server_error_reading_the_head_copy_holds_without_a_traceback(make):
    gh = make(head={"__error__": "gh: HTTP 500: server error"})
    assert_held_closed(gh)


def test_a_head_copy_that_is_not_valid_yaml_holds(make):
    gh = make(head="name: CI\njobs: [unclosed\n  docker: {\n")
    assert_held_closed(gh)


def test_a_head_copy_that_is_not_a_mapping_holds(make):
    gh = make(head="- name: CI\n- jobs: x\n")
    assert_held_closed(gh)


def test_an_empty_head_copy_holds(make):
    gh = make(head="")
    assert_held_closed(gh)


def test_a_head_copy_whose_jobs_is_not_a_mapping_holds(make):
    gh = make(head="name: CI\non:\n  pull_request:\njobs:\n  - docker\n")
    assert_held_closed(gh)


def test_a_duplicate_job_key_in_the_head_copy_holds(make):
    # the second `docker:` (last key wins in plain YAML) equals the base job: a loader that
    # lets the last key win sees no change, which is exactly the hole
    gh = make(head=workflow(NOOP, REAL))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "docker" in ln and CI_YML in ln], lines


def test_a_duplicate_key_inside_the_heavy_job_of_the_head_copy_holds(make):
    twice = (
        "  docker:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n"
        "    steps:\n      - run: docker build .\n"
    )
    gh = make(head=workflow(twice))
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert [ln for ln in holds(lines) if "docker" in ln and CI_YML in ln], lines


def test_a_duplicate_key_in_the_head_copy_is_not_lifted_by_a_wrong_decision_line(make):
    gh = make(head=workflow(NOOP, REAL))
    code, lines = gh.run("--decisions", decisions(gh, "Heavy job: #10"))
    assert code == 1 and "MERGE" not in lines, lines
