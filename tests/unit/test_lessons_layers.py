"""Unit tests of the layer overlap rule and the opposite-rule normaliser (#267, D126)."""

import argparse

import pytest

from factory_tools import lessons

ROLES = list(lessons.ROLES)


def test_default_factory_ledger_is_the_bundled_one_unless_a_file_is_explicit() -> None:
    ns = argparse.Namespace
    assert lessons._factory_path(ns(file=None, factory_file=None)) == lessons.BUNDLED
    assert lessons._factory_path(ns(file="x.md", factory_file=None)) is None
    assert str(lessons._factory_path(ns(file="x.md", factory_file="f.md"))) == "f.md"
    assert lessons.BUNDLED.is_file()


@pytest.mark.parametrize("other", ["factory", "project", *ROLES])
def test_factory_overlaps_every_layer_both_ways(other: str) -> None:
    assert lessons.overlap("factory", other)
    assert lessons.overlap(other, "factory")


@pytest.mark.parametrize("layer", ["factory", "project", *ROLES])
def test_equal_layers_overlap(layer: str) -> None:
    assert lessons.overlap(layer, layer)


@pytest.mark.parametrize("role", ROLES)
def test_project_and_a_role_overlap_both_ways(role: str) -> None:
    assert lessons.overlap("project", role)
    assert lessons.overlap(role, "project")


def test_two_different_roles_never_overlap() -> None:
    for a in ROLES:
        for b in ROLES:
            assert lessons.overlap(a, b) == (a == b)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("  Run   the\tSuite. ", "run the suite"),
        ("Stop!?", "stop"),
        ("Keep it, ok;", "keep it, ok"),
    ],
)
def test_normalise_rule(text: str, expected: str) -> None:
    assert lessons.normalise_rule(text) == expected


@pytest.mark.parametrize(
    "a,b",
    [
        ("Always do x.", "never do x"),
        ("run x", "Do not  run x"),
        ("run x", "don't run x!"),
        ("run x", "NEVER run x"),
    ],
)
def test_opposites_in_both_directions(a: str, b: str) -> None:
    assert lessons.opposite(a, b)
    assert lessons.opposite(b, a)


@pytest.mark.parametrize(
    "a,b",
    [
        ("run x", "run x"),
        ("never run x", "never run x"),
        ("never run x", "do not run x"),
        ("always run x", "never run y"),
        ("always run x", "run x"),
        ("", ""),
    ],
)
def test_not_opposites(a: str, b: str) -> None:
    assert not lessons.opposite(a, b)
