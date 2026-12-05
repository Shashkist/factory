"""Unit tests for the private-text matchers of factory_tools.sense (values built at run time)."""

from __future__ import annotations

import pytest

from factory_tools import sense

IP = ".".join(["10", "20", "30", "40"])


def kind(line: str) -> str | None:
    return sense._private_kind(line)


@pytest.mark.parametrize(
    "line", [f"host {IP}", "x " + ".".join(["255"] * 4), "1." * 3 + "1.", f"({IP})"]
)
def test_ip_is_flagged(line: str) -> None:
    assert kind(line) == "ip address"


@pytest.mark.parametrize(
    "line",
    ["1.2.3", "1.2.3.999", "256.1.1.1", "127.0.0.1", "0.0.0.0", "192.0.2.1", "1.2.3.4.5"],
)
def test_ip_near_misses_are_clean(line: str) -> None:
    assert kind(line) is None


def test_second_address_on_a_line_still_counts_after_a_documentation_one() -> None:
    assert kind(f"192.0.2.1 and {IP}") == "ip address"


@pytest.mark.parametrize(
    "line",
    ["C:" + r"\Users\bob\x", "d:/" + "Users/bob", "/" + "home/bob/x", "'/" + "Users/bob'"],
)
def test_home_paths_are_flagged(line: str) -> None:
    assert kind(line) == "user home path"


@pytest.mark.parametrize(
    "line", ["/" + "home/", "/usr/home/bob", r"C:\Windows\x", "/" + "home/<user>/x"]
)
def test_other_paths_are_clean(line: str) -> None:
    assert kind(line) is None


@pytest.mark.parametrize(
    ("line", "hit"),
    [
        ("gh" + "p_" + "a" * 36, True),
        ("gh" + "p_" + "a" * 35, False),
        ("github" + "_pat_" + "a" * 22, True),
        ("github" + "_pat_" + "a" * 21, False),
        ("AK" + "IA" + "A" * 16, True),
        ("AK" + "IA" + "A" * 15, False),
        ("AK" + "IA" + "A" * 17, False),
        ("-----" + "BEGIN OPENSSH PRIVATE" + " KEY-----", True),
    ],
)
def test_secret_shapes(line: str, hit: bool) -> None:
    assert (kind(line) == "secret token or key") is hit


def test_allow_marker_skips_the_line_and_value_is_not_echoed() -> None:
    got = sense._private_text("f", [f"{IP} sense: allow", IP])
    assert [f.line for f in got] == [2]
    assert IP not in got[0].message
