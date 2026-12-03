import pytest

from factory_tools.export import _chains, chain_words

P = "labs/*/tests/"
FIVE = (P + "[!u]*", P + "u[!n]*", P + "un[!i]*", P + "uni[!t]*", P + "unit[!/]*")


def test_a_valid_chain_is_recognised() -> None:
    assert chain_words(FIVE) == {(P, "unit"): set(FIVE)}


def test_a_chain_translates_to_a_deny_and_a_unit_glob() -> None:
    assert _chains((*FIVE, "docs/**")) == (
        (P + "*",),
        (P + "unit/*",),
        (P + "*/tests/*", P + "tests/*", "docs/**"),
    )


def test_a_chain_with_a_gap_is_refused_naming_the_first_leftover() -> None:
    gap = (FIVE[0], FIVE[1], FIVE[3], FIVE[4])
    assert chain_words(gap) == {}
    with pytest.raises(ValueError, match=r"tests/\[!u\]"):
        _chains(gap)


def test_a_chain_without_its_closing_glob_is_refused() -> None:
    with pytest.raises(ValueError, match="character class"):
        _chains(FIVE[:4])


def test_a_wrong_link_breaks_the_chain() -> None:
    bad = (*FIVE[:2], P + "un[!x]*", *FIVE[3:])
    with pytest.raises(ValueError, match=r"tests/\[!u\]"):
        _chains(bad)


def test_a_slash_class_alone_is_not_a_chain() -> None:
    with pytest.raises(ValueError):
        _chains((P + "[!/]*",))


@pytest.mark.parametrize("other", ["tests/[abc]*.py", P + "[!u-z]*", P + "[!un]*"])
def test_another_class_beside_a_chain_is_refused(other: str) -> None:
    with pytest.raises(ValueError, match="character class") as e:
        _chains((*FIVE, other))
    assert other in str(e.value)


def test_globs_without_classes_pass_unchanged() -> None:
    assert _chains(("a/**", "b/*")) == ((), (), ("a/**", "b/*"))


def test_two_chains_in_one_folder_are_refused_naming_a_glob() -> None:
    other = (P + "[!u]*", P + "u[!n]*", P + "un[!i]*", P + "uni[!/]*")
    with pytest.raises(ValueError, match=r"two negated-prefix chains") as e:
        _chains((*FIVE, *other))
    assert "uni[!/]*" in str(e.value)
