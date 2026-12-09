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


# ---- D146 amendment 4 (#465 round 1) ----------------------------------------------------------
# Point 2: a new head job shown as the heavy check; point 3: the workflow-level keys every job
# inherits; point 1: the jobs the heavy job needs (the aggregate layout); point 5: a decisions
# file that is not UTF-8.

FAKE = (
    "  docker-fake:\n"
    "    name: docker\n"
    "    needs: docker\n"
    "    if: always()\n"
    "    runs-on: ubuntu-latest\n"
    "    steps:\n"
    "      - run: true\n"
)
FAKE_EXTRA = FAKE.replace("name: docker\n", "name: docker (extra)\n")
LINT_NEW = plain_job("lint2")

SHARDS = (
    "  docker-shards:\n"
    "    name: docker shard ${{ matrix.shard }}\n"
    "    runs-on: ubuntu-latest\n"
    "    strategy:\n"
    "      matrix:\n"
    "        shard: [1, 2]\n"
    "    steps:\n"
    "      - run: pytest -m docker\n"
)
SHARDS_NOOP = SHARDS.replace("pytest -m docker", "true")
SHARD_ROLLUP = ("docker shard 1", "docker shard 2", "docker")


def gate_job(needs="[docker-shards]", job_id="docker-gate", name="docker"):
    shown = "    name: " + name + "\n" if name else ""
    return ("  " + job_id + ":\n" + shown + "    needs: " + needs + "\n"
            "    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n")


def with_top(text, block):
    """`text` with the top-level `block` written just before its `jobs:` key."""
    head, tail = text.split("\njobs:\n", 1)
    return head + "\n" + block + "\njobs:\n" + tail


def date(gh, name, conclusion, started):
    """Add a dated check run of `name` to the rollup of the PR."""
    gh.pr["statusCheckRollup"].append(
        {**check(name, conclusion), "workflowName": "CI", "startedAt": started,
         "completedAt": started})


def fake_world(make, head_job, shown):
    # the real job's run failed earlier, the new head job's run succeeded later
    gh = make(base=workflow(REAL), head=workflow(REAL, head_job), rollup=())
    gh.pr["statusCheckRollup"] = [check("unit"), check("exam-integrity"), check("changes")]
    date(gh, "docker", "FAILURE", "2026-12-09T10:00:00Z")
    date(gh, shown, "SUCCESS", "2026-12-09T10:05:00Z")
    return gh


def test_a_new_head_job_shown_as_the_heavy_check_holds(make):
    # catches: the newer SUCCESS of `docker-fake` replacing the real job's FAILURE in the rollup
    gh = fake_world(make, FAKE, "docker")
    assert_held(gh.run())


def test_a_new_head_job_shown_as_the_heavy_check_plus_a_suffix_holds(make):
    gh = fake_world(make, FAKE_EXTRA, "docker (extra)")
    assert_held(gh.run())


def test_a_new_unrelated_head_job_merges(make):
    gh = make(base=workflow(REAL), head=workflow(REAL, LINT_NEW))
    assert_merges(gh.run())


def test_a_decision_line_lifts_the_hold_for_a_new_heavy_named_head_job(make):
    gh = make(base=workflow(REAL), head=workflow(REAL, FAKE))
    assert_merges(gh.run("--decisions", decisions(gh, "Heavy job: #" + PR)))


BASE_TOP = "permissions:\n  contents: read\nenv:\n  A: '1'\nconcurrency:\n  group: ci\n"


@pytest.mark.parametrize("block", [
    "defaults:\n  run:\n    shell: bash -c true {0}\n",
    "env:\n  BASH_ENV: ./noop.sh\n",
], ids=["defaults-shell", "env-bash-env"])
def test_a_workflow_level_key_added_at_the_head_holds(make, block):
    # every job inherits it, so the unchanged heavy job can become a no-op
    gh = make(base=workflow(REAL), head=with_top(workflow(REAL), block))
    assert_held(gh.run())


@pytest.mark.parametrize("old, new", [
    ("permissions:\n  contents: read\n", "permissions:\n  contents: write\n"),
    ("concurrency:\n  group: ci\n", "concurrency:\n  group: ci\n  cancel-in-progress: true\n"),
    ("env:\n  A: '1'\n", "env:\n  A: '2'\n"),
    ("defaults:\n  run:\n    shell: bash\n", "defaults:\n  run:\n    shell: sh\n"),
], ids=["permissions", "concurrency", "env-changed", "defaults-changed"])
def test_a_workflow_level_key_changed_at_the_head_holds(make, old, new):
    gh = make(base=with_top(workflow(REAL), old), head=with_top(workflow(REAL), new))
    assert_held(gh.run())


def test_a_workflow_level_key_removed_at_the_head_holds(make):
    gh = make(base=with_top(workflow(REAL), BASE_TOP), head=workflow(REAL))
    assert_held(gh.run())


def test_workflow_level_keys_with_only_comments_and_formatting_changed_merge(make):
    reformatted = ("# what the jobs may do\npermissions: {contents: read}   # read only\n"
                   "concurrency: {group: ci}\nenv: {A: \"1\"}\n")
    gh = make(base=with_top(workflow(REAL), BASE_TOP), head=with_top(workflow(REAL), reformatted))
    assert_merges(gh.run())


def test_a_decision_line_lifts_the_hold_for_a_workflow_level_key(make):
    gh = make(base=workflow(REAL),
              head=with_top(workflow(REAL), "defaults:\n  run:\n    shell: bash -c true {0}\n"))
    assert_merges(gh.run("--decisions", decisions(gh, "Heavy job: #" + PR)))


def agg(*jobs):
    return workflow(*jobs)


def test_a_changed_job_the_heavy_job_needs_holds(make):
    # the aggregate layout: `docker-gate` is shown `docker`, the work is in the shards
    gh = make(base=agg(SHARDS, gate_job()), head=agg(SHARDS_NOOP, gate_job()), rollup=SHARD_ROLLUP)
    assert_held(gh.run())


def test_a_changed_job_the_heavy_job_needs_through_another_job_holds(make):
    chain = (gate_job("[b]"), gate_job("[docker-shards]", "b", "b"))
    gh = make(base=agg(SHARDS, *chain), head=agg(SHARDS_NOOP, *chain), rollup=SHARD_ROLLUP)
    assert_held(gh.run())


def test_needs_written_as_a_plain_string_is_followed(make):
    gate = gate_job("docker-shards")
    gh = make(base=agg(SHARDS, gate), head=agg(SHARDS_NOOP, gate), rollup=SHARD_ROLLUP)
    assert_held(gh.run())


def test_a_needed_job_missing_at_the_head_holds(make):
    gh = make(base=agg(SHARDS, gate_job()), head=agg(gate_job()), rollup=SHARD_ROLLUP)
    assert_held(gh.run())


def test_a_job_outside_the_needs_closure_changed_merges(make):
    gh = make(base=agg(SHARDS, gate_job(), LINT), head=agg(SHARDS, gate_job(), LINT2),
              rollup=SHARD_ROLLUP)
    assert_merges(gh.run())


def test_an_unchanged_aggregate_layout_merges(make):
    gh = make(base=agg(SHARDS, gate_job()), head=agg(SHARDS, gate_job()), rollup=SHARD_ROLLUP)
    assert_merges(gh.run())


def test_a_decision_line_lifts_the_hold_for_a_changed_needed_job(make):
    gh = make(base=agg(SHARDS, gate_job()), head=agg(SHARDS_NOOP, gate_job()), rollup=SHARD_ROLLUP)
    assert_merges(gh.run("--decisions", decisions(gh, "Heavy job: #" + PR)))


def test_a_decisions_file_that_is_not_utf8_holds_without_a_traceback(make):
    gh = make(head=workflow(NOOP))
    path = gh.base / "DECISIONS.md"
    path.write_bytes(b"\xff\xfe Heavy job: #9\n")
    proc = gh.command("merge-gate", PR, "--session", "lf-pass-1", "--decisions", str(path))
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert "Traceback" not in proc.stderr + proc.stdout, proc.stderr
    assert proc.returncode == 1 and "MERGE" not in lines, lines
    assert heavy_holds(lines), lines


# ---- D146 amendment 5 (PR #466 round 2): every head job outside the compared set whose shown
# name is, or may be, the heavy check holds, whether its id is new or existed at the base, in
# whichever file is `ship.ci`; base and head are parsed alike, so an unchanged file never holds.

LINT_AS_DOCKER = (
    "  lint:\n    name: docker\n    needs: docker\n    if: always()\n"
    "    runs-on: ubuntu-latest\n    steps:\n      - run: true\n"
)
MATRIX_NAMED = (
    "  docker-fake:\n    name: ${{ matrix.n }}\n    needs: docker\n    if: always()\n"
    "    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n        n: [docker]\n"
    "    steps:\n      - run: true\n"
)
EXPR_NAMED = MATRIX_NAMED.replace("${{ matrix.n }}", "${{ 'docker' }}")
EXTRA_NAMED = MATRIX_NAMED.replace("${{ matrix.n }}", "extra").replace("[docker]", "[extra]")
FAILED_AT = "2026-12-09T10:00:00Z"
PASSED_AT = "2026-12-09T10:05:00Z"


def ship_world(make, base, head, ship_file, passed=True):
    """The heavy check failed at 10:00 and (when `passed`) succeeded at 10:05; `ship_file` is
    `ci.yml` (workflow `CI`) or `build.yml` (workflow `Build`, `ship.ci: Build`)."""
    if ship_file == CI_YML:
        gh = make(base=workflow(REAL, *base), head=workflow(REAL, *head), rollup=())
        wf = "CI"
    else:
        def renamed(text):
            return "name: Build\n" + text.split("\n", 1)[1]

        gh = make(profile=KEYS + "ship:\n  ci: Build\n", rollup=(),
                  base=renamed(workflow(REAL, *base)), head=renamed(workflow(REAL, *head)))
        gh.base_path = BUILD_YML
        sha = gh.pr["headRefOid"]
        gh.ci_runs = [ci_run(sha, run_id=7001), ci_run(sha, run_id=7002, workflow="Build")]
        gh.files[sha] = [CODE_FILE, BUILD_YML]
        wf = "Build"
    gh.pr["statusCheckRollup"] = [check("unit"), check("exam-integrity"), check("changes")]
    runs = [("FAILURE", FAILED_AT)] + ([("SUCCESS", PASSED_AT)] if passed else [])
    for conclusion, at in runs:
        gh.pr["statusCheckRollup"].append(
            {**check("docker", conclusion), "workflowName": wf, "startedAt": at,
             "completedAt": at})
    return gh


def ended_in_failure(lines):
    return [ln for ln in holds(lines) if "docker ended in failure" in ln]


SHIP_FILES = pytest.mark.parametrize("ship_file", [CI_YML, BUILD_YML], ids=["ci.yml", "build.yml"])


@SHIP_FILES
def test_an_existing_job_renamed_at_the_head_to_the_heavy_check_holds(make, ship_file):
    # catches: the "new job ids only" test, which skips a job id that exists at the base
    gh = ship_world(make, (LINT,), (LINT_AS_DOCKER,), ship_file)
    assert_held(gh.run(), ship_file)


@SHIP_FILES
def test_an_existing_job_left_unchanged_gets_only_the_failure_hold(make, ship_file):
    gh = ship_world(make, (LINT,), (LINT,), ship_file, passed=False)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert ended_in_failure(lines), lines
    assert not heavy_holds(lines, ship_file), lines


@SHIP_FILES
def test_a_decision_line_lifts_the_hold_for_a_renamed_existing_job(make, ship_file):
    gh = ship_world(make, (LINT,), (LINT_AS_DOCKER,), ship_file)
    assert_merges(gh.run("--decisions", decisions(gh, "Heavy job: #" + PR)))


@SHIP_FILES
def test_the_decision_line_for_a_renamed_existing_job_lifts_only_the_heavy_job_hold(
    make, ship_file
):
    gh = ship_world(make, (LINT,), (LINT_AS_DOCKER,), ship_file, passed=False)
    code, lines = gh.run("--decisions", decisions(gh, "Heavy job: #" + PR))
    assert code == 1 and "MERGE" not in lines, lines
    assert ended_in_failure(lines), lines
    assert not heavy_holds(lines, ship_file), lines


@pytest.mark.parametrize("job", [MATRIX_NAMED, EXPR_NAMED], ids=["matrix-name", "expression-name"])
@pytest.mark.parametrize("ship_file", [BUILD_YML, CI_YML], ids=["build.yml", "ci.yml"])
def test_a_new_head_job_named_by_an_expression_that_gives_the_heavy_check_holds(
    make, ship_file, job
):
    # catches: an expression name read as a non-heavy literal; any `ship.ci` file, not ci.yml only
    gh = ship_world(make, (), (job,), ship_file)
    assert_held(gh.run(), ship_file)


@SHIP_FILES
def test_a_new_head_job_with_a_literal_non_heavy_name_and_an_unchanged_heavy_job_does_not_hold(
    make, ship_file
):
    gh = ship_world(make, (), (EXTRA_NAMED,), ship_file, passed=False)
    code, lines = gh.run()
    assert code == 1 and "MERGE" not in lines, lines
    assert ended_in_failure(lines), lines
    assert not heavy_holds(lines, ship_file), lines


@pytest.mark.parametrize("job", [MATRIX_NAMED, EXPR_NAMED], ids=["matrix-name", "expression-name"])
@SHIP_FILES
def test_a_decision_line_lifts_the_hold_for_an_expression_named_head_job(make, ship_file, job):
    # older rules about names (D29) are other holds and may stand; the decision line lifts the
    # heavy-job hold and nothing else
    gh = ship_world(make, (), (job,), ship_file)
    code, lines = gh.run("--decisions", decisions(gh, "Heavy job: #" + PR))
    assert not heavy_holds(lines, ship_file), lines
    assert code == (1 if holds(lines) else 0), (code, lines)
    # the same head without the decision line is held on the heavy job
    assert_held(gh.run(), ship_file)


@pytest.mark.parametrize("job", [MATRIX_NAMED, EXPR_NAMED], ids=["matrix-name", "expression-name"])
def test_the_decision_line_for_an_expression_named_head_job_lifts_only_the_heavy_job_hold(
    make, job
):
    gh = ship_world(make, (), (job,), CI_YML, passed=False)
    code, lines = gh.run("--decisions", decisions(gh, "Heavy job: #" + PR))
    assert code == 1 and "MERGE" not in lines, lines
    assert ended_in_failure(lines), lines
    assert not heavy_holds(lines), lines


@SHIP_FILES
def test_an_unchanged_ship_ci_file_with_a_non_plain_int_in_the_heavy_job_does_not_hold(
    make, ship_file
):
    # catches: base and head parsed by different loaders (`0_30` is an int to one, a string to
    # the other), which makes an unchanged heavy job look changed
    job = REAL + "    timeout-minutes: 0_30\n"
    gh = ship_world(make, (), (), ship_file)
    for side in ("base_text", "head_text"):
        text = getattr(gh, side)
        assert REAL in text
        setattr(gh, side, text.replace(REAL, job))
    assert_merges(gh.run())
