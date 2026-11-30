"""Issue #139: the merge gate expands job names built from literal matrix values.

A job of the head's ci.yml named `docker shard ${{ matrix.shard }}` with
`strategy.matrix.shard: [1, 2, 3, 4]` is shown as the check runs `docker shard 1` ...
`docker shard 4`. The gate no longer holds on the name as "named by an expression": it expands
the names and judges those check runs (a red or missing leg holds, naming the leg). A name it
cannot expand (a context other than `matrix`, an expression function, a matrix key the matrix
does not list literally, `matrix.*` mixed with another context) still holds with the
expression reason, which names the job id.

Observable behaviour only: the real command against the fake gh of merge_gate_world. Multi-key
matrices, `include` and `exclude` are not pinned beyond "never a false MERGE".
"""

import pytest
from merge_gate_world import HERE, caller, check, holds, run_check, status_context
from test_issue_80_gate_pinned_workflows import (
    GATE,
    GATE_FILE,
    GATE_RUN,
    INT_RUN,
    INTEGRITY,
    good_callers,
    good_rollup,
    world,
)

EXPRESSION = "named by an expression"


@pytest.fixture
def tmp(tmp_path):
    return tmp_path


def job(job_id, name, matrix, runs_on="ubuntu-latest"):
    """A matrix job; `matrix` is the YAML text under `strategy:` (already indented)."""
    return (
        f"  {job_id}:\n    name: {name}\n    runs-on: {runs_on}\n    strategy:\n"
        f"      fail-fast: false\n{matrix}"
        "    steps:\n      - run: true\n"
    )


def listed(key, values):
    """`matrix:` with one key listed literally, as a block list."""
    body = "".join(f"          - {v}\n" for v in values)
    return f"      matrix:\n        {key}:\n{body}"


def legs(names, conclusion="SUCCESS"):
    return [check(n, conclusion) for n in names]


def shards(n):
    return [f"docker shard {i}" for i in range(1, n + 1)]


def gate_job():
    """The plain-named gate job behind the matrix legs (the Learning Factory shape)."""
    return (
        "  docker:\n    runs-on: ubuntu-latest\n    needs: docker-shard\n"
        "    steps:\n      - run: true\n"
    )


def judged(tmp, jobs, extra_checks, **kw):
    return world(tmp, rollup=good_rollup() + extra_checks, extra_jobs=jobs, **kw)


def assert_merge(result):
    assert result == (0, ["MERGE"]), result


def assert_expression_hold(result, job_id):
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    assert any(EXPRESSION in ln and f"'{job_id}'" in ln for ln in holds(lines)), (job_id, lines)


def assert_leg_hold(result, leg, others):
    """A HOLD line names `leg`, no expression hold is left, and no line names a green leg."""
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    assert not any(EXPRESSION in ln for ln in lines), result
    assert any(leg.lower() in ln.lower() for ln in holds(lines)), (leg, lines)
    for other in others:
        assert not any(
            other.lower() + " " in (ln.lower() + " ") for ln in holds(lines)
        ), (other, lines)


# ---- criterion 1: literal matrix values are expanded and judged ----------------------

@pytest.mark.parametrize("n", [4, 8])
def test_matrix_job_name_expands_and_all_green_legs_merge(tmp, n):
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}",
                listed("shard", range(1, n + 1)))]
    assert_merge(judged(tmp, jobs, legs(shards(n))).run())


def test_inline_list_matrix_expands_too(tmp):
    matrix = "      matrix:\n        shard: [1, 2, 3, 4]\n"
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}", matrix)]
    assert_merge(judged(tmp, jobs, legs(shards(4))).run())


def test_matrix_of_strings_expands(tmp):
    jobs = [job("suites", "suite ${{ matrix.suite }}", listed("suite", ["unit", "lint"]))]
    assert_merge(judged(tmp, jobs, legs(["suite unit", "suite lint"])).run())


def test_expression_without_inner_spaces_expands(tmp):
    jobs = [job("suites", "suite ${{matrix.suite}}", listed("suite", ["unit", "lint"]))]
    assert_merge(judged(tmp, jobs, legs(["suite unit", "suite lint"])).run())


def test_learning_factory_shape_matrix_legs_behind_a_plain_gate_job_merge(tmp):
    jobs = [
        job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 9))),
        gate_job(),
    ]
    assert_merge(judged(tmp, jobs, legs(shards(8)) + [check("docker")]).run())


@pytest.mark.parametrize("red", ["FAILURE", "CANCELLED"])
@pytest.mark.parametrize("bad", [1, 3, 4])
def test_one_red_leg_holds_naming_that_leg_without_the_expression_reason(tmp, bad, red):
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 5)))]
    checks = [check(n, red if n == f"docker shard {bad}" else "SUCCESS") for n in shards(4)]
    others = [n for n in shards(4) if n != f"docker shard {bad}"]
    assert_leg_hold(judged(tmp, jobs, checks).run(), f"docker shard {bad}", others)


def test_one_red_leg_behind_a_green_gate_job_still_holds_naming_the_leg(tmp):
    jobs = [
        job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 9))),
        gate_job(),
    ]
    checks = [check(n, "FAILURE" if n == "docker shard 6" else "SUCCESS") for n in shards(8)]
    result = judged(tmp, jobs, checks + [check("docker")]).run()
    assert_leg_hold(result, "docker shard 6", [n for n in shards(8) if n != "docker shard 6"])


@pytest.mark.parametrize("missing", [1, 2, 4])
def test_one_missing_leg_holds_naming_that_leg(tmp, missing):
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 5)))]
    present = [n for n in shards(4) if n != f"docker shard {missing}"]
    assert_leg_hold(judged(tmp, jobs, legs(present)).run(), f"docker shard {missing}", present)


def test_every_leg_missing_holds_naming_the_legs(tmp):
    jobs = [job("suites", "suite ${{ matrix.suite }}", listed("suite", ["unit", "lint"]))]
    code, lines = judged(tmp, jobs, []).run()
    assert code == 1 and "MERGE" not in lines, (code, lines)
    assert any("suite unit" in ln for ln in holds(lines)), lines
    assert any("suite lint" in ln for ln in holds(lines)), lines
    assert not any(EXPRESSION in ln for ln in lines), lines


def test_a_leg_that_is_still_running_holds(tmp):
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 5)))]
    checks = [
        {"__typename": "CheckRun", "name": n, "status": "IN_PROGRESS", "conclusion": ""}
        if n == "docker shard 2" else check(n)
        for n in shards(4)
    ]
    assert_leg_hold(judged(tmp, jobs, checks).run(), "docker shard 2", [])


# ---- criterion 2: names the gate cannot expand still hold ----------------------------

FROMJSON_NAME = "${{ fromJSON('[\"a\"]')[0] }}"
STILL_HOLD = {
    "github-context": ("run ${{ github.ref }}", listed("shard", [1, 2])),
    "inputs-context": ("run ${{ inputs.x }}", listed("shard", [1, 2])),
    "format-function": (
        "${{ format('docker shard {0}', matrix.shard) }}", listed("shard", [1, 2])
    ),
    "fromjson-function-name": (FROMJSON_NAME, listed("shard", [1, 2])),
    "tojson-of-matrix": ("docker ${{ toJSON(matrix.shard) }}", listed("shard", [1, 2])),
    "matrix-with-another-context": (
        "docker ${{ matrix.shard }} ${{ github.run_id }}", listed("shard", [1, 2])
    ),
    "matrix-with-inputs-in-one-expression": (
        "docker ${{ matrix.shard }}-${{ inputs.x }}", listed("shard", [1, 2])
    ),
    "matrix-from-fromjson": (
        "docker shard ${{ matrix.shard }}",
        "      matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}\n",
    ),
    "key-only-under-include": (
        "docker shard ${{ matrix.shard }}",
        "      matrix:\n        os: [ubuntu-latest]\n        include:\n          - shard: 1\n",
    ),
    "key-the-matrix-does-not-list": (
        "docker shard ${{ matrix.shard }}", listed("other", [1, 2])
    ),
    "no-strategy-at-all": ("docker shard ${{ matrix.shard }}", ""),
}


@pytest.mark.parametrize("case", sorted(STILL_HOLD))
def test_name_that_cannot_be_expanded_holds_with_the_expression_reason(tmp, case):
    name, matrix = STILL_HOLD[case]
    if matrix:
        text = job("odd", name, matrix)
    else:
        text = (
            "  odd:\n    name: " + name + "\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: true\n"
        )
    assert_expression_hold(judged(tmp, [text], legs(shards(2))).run(), "odd")


def test_non_matrix_expression_name_still_holds_even_with_a_matrix_elsewhere(tmp):
    """One expandable matrix job does not excuse another job's unreadable name."""
    jobs = [
        job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 5))),
        "  gate:\n    name: \"${{ 'acceptance / gate' }}\"\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: true\n",
    ]
    assert_expression_hold(judged(tmp, jobs, legs(shards(4))).run(), "gate")


def test_expandable_matrix_job_is_not_named_by_an_expression_hold(tmp):
    """Only the unreadable job is named; the matrix job's id is not in the HOLD lines."""
    jobs = [
        job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 5))),
        job("odd", "run ${{ github.ref }}", listed("shard", [1, 2])),
    ]
    code, lines = judged(tmp, jobs, legs(shards(4))).run()
    assert code == 1 and "MERGE" not in lines, (code, lines)
    assert any("'odd'" in ln and EXPRESSION in ln for ln in holds(lines)), lines
    assert not any("'docker-shard'" in ln for ln in holds(lines)), lines


# ---- criterion 3: the non-matrix expression name keeps holding -----------------------

def test_non_matrix_expression_name_of_the_gate_keeps_holding(tmp):
    jobs = [
        "  gate:\n    name: \"${{ 'acceptance / gate' }}\"\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: true\n"
    ]
    assert_expression_hold(judged(tmp, jobs, []).run(), "gate")


# ---- not pinned: multi-key, include, exclude never give a false MERGE ----------------

def test_multi_key_matrix_with_a_missing_combination_never_merges(tmp):
    matrix = "      matrix:\n        os: [linux, mac]\n        py: [1, 2]\n"
    jobs = [job("combo", "${{ matrix.os }} py${{ matrix.py }}", matrix)]
    present = ["linux py1", "linux py2", "mac py1"]
    code, lines = judged(tmp, jobs, legs(present)).run()
    assert code == 1 and "MERGE" not in lines, (code, lines)


def test_multi_key_matrix_with_a_red_leg_never_merges(tmp):
    matrix = "      matrix:\n        os: [linux, mac]\n        py: [1, 2]\n"
    jobs = [job("combo", "${{ matrix.os }} py${{ matrix.py }}", matrix)]
    checks = legs(["linux py1", "linux py2", "mac py1"]) + legs(["mac py2"], "FAILURE")
    code, lines = judged(tmp, jobs, checks).run()
    assert code == 1 and "MERGE" not in lines, (code, lines)


def test_include_that_adds_a_leg_which_did_not_run_never_merges(tmp):
    matrix = "      matrix:\n        shard: [1, 2]\n        include:\n          - shard: 3\n"
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}", matrix)]
    code, lines = judged(tmp, jobs, legs(shards(2))).run()
    assert code == 1 and "MERGE" not in lines, (code, lines)


# ---- review round 1 (D48): holes the first implementation left open -------------------

def never_merges(result):
    """A HOLD with at least one HOLD line, whatever its reason."""
    code, lines = result
    assert code == 1 and "MERGE" not in lines and holds(lines), result


def guarded_job(job_id, name, matrix):
    """A matrix job that may be skipped (`if:`), as Learning Factory's `docker` job."""
    text = job(job_id, name, matrix)
    return text.replace(
        "    runs-on:", "    if: github.event_name == 'pull_request'\n    runs-on:", 1
    )


# finding 1: a caller check must not be stood in for by a matrix leg of the same name

FAKE_CALLER = (
    "  fake:\n    name: ${{ matrix.c }}\n    strategy:\n      matrix:\n        c: [acceptance]\n"
    "    uses: ./.github/workflows/fake.yml\n"
)


def spoof_world(tmp, matrix_job):
    rollup = [
        check("Lint, types, unit tests"),
        run_check("acceptance", HERE, GATE_RUN, "11", "SKIPPED"),
        run_check(GATE, HERE, GATE_RUN, "14"),
        run_check(INTEGRITY, HERE, INT_RUN, "13"),
    ]
    callers = [caller("acceptance", GATE_FILE, if_="false"), good_callers()[1]]
    return world(tmp, rollup=rollup, callers=callers, extra_jobs=[matrix_job])


def test_matrix_named_job_calling_a_local_workflow_cannot_stand_in_for_a_skipped_exam_caller(tmp):
    never_merges(spoof_world(tmp, FAKE_CALLER).run())


def test_matrix_job_with_uses_holds_whatever_checks_exist(tmp):
    text = (
        "  reuse:\n    name: s ${{ matrix.c }}\n    strategy:\n      matrix:\n"
        "        c: [x, y]\n    uses: ./.github/workflows/reuse.yml\n"
    )
    names = ["s x", "s y", "s x / inner", "s y / inner"]
    never_merges(judged(tmp, [text], legs(names)).run())


# finding 2: a skipped matrix job is one SKIPPED check with the raw name, no legs

SKIPPED_RAW = "docker shard ${{ matrix.shard }}"


def skipped_matrix(tmp, conclusion, extra=()):
    jobs = [guarded_job("docker-shard", SKIPPED_RAW, listed("shard", range(1, 5)))]
    return judged(tmp, jobs, [check(SKIPPED_RAW, conclusion), *extra]).run()


def test_skipped_matrix_job_shown_under_the_raw_name_does_not_hold_on_its_legs(tmp):
    assert_merge(skipped_matrix(tmp, "SKIPPED"))


def test_skipped_matrix_job_behind_a_skipped_gate_job_merges(tmp):
    jobs = [
        guarded_job("docker-shard", SKIPPED_RAW, listed("shard", range(1, 5))),
        gate_job(),
    ]
    rollup = [check(SKIPPED_RAW, "SKIPPED"), check("docker", "SKIPPED")]
    assert_merge(judged(tmp, jobs, rollup).run())


@pytest.mark.parametrize("conclusion", ["FAILURE", "SUCCESS", "CANCELLED"])
def test_raw_name_check_that_is_not_skipped_does_not_stand_for_the_legs(tmp, conclusion):
    never_merges(skipped_matrix(tmp, conclusion))


def test_skipped_raw_name_does_not_excuse_legs_that_ran_red(tmp):
    never_merges(skipped_matrix(tmp, "SKIPPED", [check("docker shard 2", "FAILURE")]))


# finding 3: a leg must not hide behind another check of the same name

def test_missing_leg_hidden_by_a_plain_job_of_the_same_name_holds(tmp):
    jobs = [
        "  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n",
        job("tt", "${{ matrix.t }}", listed("t", ["lint", "types"])),
    ]
    never_merges(judged(tmp, jobs, legs(["lint", "types"])).run())


def test_commit_status_does_not_stand_for_a_missing_leg(tmp):
    jobs = [job("docker-shard", "docker shard ${{ matrix.shard }}", listed("shard", range(1, 5)))]
    rollup = [status_context("docker shard 1")] + legs(shards(4)[1:])
    never_merges(judged(tmp, jobs, rollup).run())


# finding 4: legs with the same expanded name need one check run each

DUP_MATRIX = "      matrix:\n        o: [a, b]\n        p: [1, 2]\n"


def test_four_legs_with_two_names_and_two_checks_hold(tmp):
    jobs = [job("dup", "s ${{ matrix.o }}", DUP_MATRIX)]
    never_merges(judged(tmp, jobs, legs(["s a", "s b"])).run())


def test_four_legs_with_two_names_and_three_checks_hold(tmp):
    jobs = [job("dup", "s ${{ matrix.o }}", DUP_MATRIX)]
    never_merges(judged(tmp, jobs, legs(["s a", "s a", "s b"])).run())


def test_four_legs_with_two_names_and_four_green_checks_merge(tmp):
    jobs = [job("dup", "s ${{ matrix.o }}", DUP_MATRIX)]
    assert_merge(judged(tmp, jobs, legs(["s a", "s a", "s b", "s b"])).run())


def test_one_red_check_among_duplicate_named_legs_holds(tmp):
    jobs = [job("dup", "s ${{ matrix.o }}", DUP_MATRIX)]
    checks = legs(["s a", "s a", "s b"]) + legs(["s b"], "FAILURE")
    never_merges(judged(tmp, jobs, checks).run())


# finding 5: exclude compares type and value (1 is not true)

EXCLUDE_TRUE = "      matrix:\n        n: [1, true]\n        exclude:\n          - n: true\n"


def test_exclude_of_true_does_not_drop_the_leg_with_the_number_one(tmp):
    jobs = [job("ex", "s ${{ matrix.n }}", EXCLUDE_TRUE)]
    # the leg `s 1` is missing; a check for the excluded value must not stand for it
    never_merges(judged(tmp, jobs, legs(["s true"])).run())


def test_exclude_of_true_with_no_checks_at_all_holds(tmp):
    jobs = [job("ex", "s ${{ matrix.n }}", EXCLUDE_TRUE)]
    never_merges(judged(tmp, jobs, []).run())


# finding 6: values that YAML 1.1 reads differently from GitHub keep the expression hold

@pytest.mark.parametrize("value", ["on", "010", "1_000"])
def test_yaml_one_one_scalar_matrix_values_are_not_expanded(tmp, value):
    jobs = [job("odd", "s ${{ matrix.v }}", listed("v", [value, "plain"]))]
    names = [f"s {value}", "s plain", "s true", "s True", "s 8", "s 1000", "s 1_000"]
    result = judged(tmp, jobs, legs(names)).run()
    never_merges(result)
    assert any(EXPRESSION in ln and "'odd'" in ln for ln in holds(result[1])), result
