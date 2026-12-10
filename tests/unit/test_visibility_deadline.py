"""One overall deadline for the visibility checks of a render (#430)."""
from __future__ import annotations

import time
from pathlib import Path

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


def test_at_most_eight_asks_at_once() -> None:
    import threading

    lock = threading.Lock()
    now = peak = 0

    def ask(args: list[str], timeout: float) -> object:
        nonlocal now, peak
        with lock:
            now += 1
            peak = max(peak, now)
        time.sleep(0.005)
        with lock:
            now -= 1
        return {"visibility": "PUBLIC"}

    names = [f"a/n{i}" for i in range(400)]
    assert visibility.private_among(names, ask, deadline=60) == frozenset()
    assert 1 < peak <= 8


def test_process_exits_at_the_deadline_with_a_grandchild_holding_the_pipes(
    tmp_path: Path,
) -> None:
    import os
    import subprocess
    import sys
    import textwrap

    fake = tmp_path / "fakegh.py"
    fake.write_text(textwrap.dedent("""
        import subprocess, sys
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)"])
        sys.exit(0)
    """))
    runner = tmp_path / "run.py"
    runner.write_text(textwrap.dedent(f"""
        import sys
        from factory_tools import visibility
        real = visibility.subprocess.Popen
        def popen(cmd, **kw):
            return real([sys.executable, {str(fake)!r}] + cmd[1:], **kw)
        visibility.subprocess.Popen = popen
        print(sorted(visibility.private_among(["a/x", "a/y", "a/z"], deadline=4)))
    """))
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    t = time.monotonic()
    proc = subprocess.run(
        [sys.executable, str(runner)], capture_output=True, text=True, timeout=30, env=env
    )
    assert proc.returncode == 0, proc.stderr
    assert "a/x" in proc.stdout
    assert time.monotonic() - t < 4 + 6
