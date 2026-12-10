"""D146 amendment 6: the heavy-job compare reads names and scalars as written."""
import pytest
import yaml

from factory_tools.pipeline import merge_gate


def changed(base, head, heavy="docker"):
    def load(t):
        return yaml.load(t, Loader=merge_gate._UniqueKeyLoader)

    return merge_gate._heavy_changed(load(base), load(head), heavy)


BASE = "jobs:\n  a:\n    name: x\n    runs-on: u\n"


@pytest.mark.parametrize("name", ['"docker "', '" docker"', '"  docker  "', "|\n      docker"])
def test_a_new_job_named_docker_with_odd_white_space_holds(name):
    head = BASE + f"  b:\n    name: {name}\n    runs-on: u\n"
    assert changed(BASE, head)


def test_an_unrelated_new_job_does_not_hold():
    assert not changed(BASE, BASE + "  b:\n    name: other\n    runs-on: u\n")


PAIRS = [
    ("BUILD: true", "BUILD: yes"),
    ("BUILD: true", "BUILD: on"),
    ("timeout-minutes: 90.0", "timeout-minutes: 1:30.0"),
    ("matrix: {k: [true]}", "matrix: {k: [yes]}"),
]


@pytest.mark.parametrize("old,new", PAIRS)
def test_a_scalar_written_another_way_holds_and_unchanged_does_not(old, new):
    tpl = "jobs:\n  docker:\n    runs-on: u\n    x:\n      {}\n"
    assert changed(tpl.format(old), tpl.format(new))
    assert not changed(tpl.format(old), tpl.format(old))


def test_workflow_env_written_another_way_holds():
    tpl = "env:\n  F: {}\njobs:\n  docker:\n    runs-on: u\n"
    assert changed(tpl.format("false"), tpl.format("off"))
    assert not changed(tpl.format("false"), tpl.format("false"))


def test_an_unchanged_odd_int_never_holds():
    t = "jobs:\n  docker:\n    runs-on: u\n    timeout-minutes: 0_30\n"
    assert not changed(t, t)


@pytest.mark.parametrize("name", ['" "', '"\t"', '"  \n "', '""'])
def test_a_blank_name_is_shown_as_the_job_id(name):
    # D146 amendment 7: a job id `docker` with a name that is only white space is the heavy check.
    head = BASE + f"  docker:\n    name: {name}\n    runs-on: u\n"
    assert changed(BASE, head)


def test_a_blank_name_on_another_job_id_does_not_hold():
    assert not changed(BASE, BASE + '  b:\n    name: " "\n    runs-on: u\n')


def test_a_matrix_leg_that_is_blank_is_shown_as_the_job_id():
    head = BASE + (
        '  docker:\n    name: "${{ matrix.n }}"\n    runs-on: u\n'
        '    strategy:\n      matrix:\n        n: [" "]\n'
    )
    assert changed(BASE, head)
