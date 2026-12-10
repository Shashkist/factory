"""One overall deadline for the visibility checks of a render (#430)."""
from __future__ import annotations

import time

from factory_tools import visibility


def test_hung_names_are_private_within_one_deadline() -> None:
    def hang(args: list[str], timeout: float) -> object:
        time.sleep(5)
        return {"visibility": "PUBLIC"}

    t = time.monotonic()
    got = visibility.private_among(["a/x", "a/y", "a/z"], hang, deadline=0.5)
    assert got == {"a/x", "a/y", "a/z"}
    assert time.monotonic() - t < 2


def test_answered_names_keep_their_own_verdict() -> None:
    def ask(args: list[str], timeout: float) -> object:
        return {"visibility": "PUBLIC" if args[2] == "a/pub" else "PRIVATE"}

    assert visibility.private_among(["a/pub", "a/priv"], ask) == {"a/priv"}


def test_no_names_is_empty() -> None:
    assert visibility.private_among([]) == frozenset()


def test_a_failing_ask_is_private() -> None:
    def boom(args: list[str], timeout: float) -> object:
        raise RuntimeError("no gh")

    assert visibility.private_among(["a/x"], boom) == {"a/x"}


def test_each_ask_gets_the_time_left() -> None:
    seen: list[float] = []

    def ask(args: list[str], timeout: float) -> object:
        seen.append(timeout)
        return {"visibility": "PUBLIC"}

    visibility.private_among(["a/x"], ask, deadline=3)
    assert 0 < seen[0] <= 3
