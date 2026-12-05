"""Bounded stdin and a whole-process watchdog for Claude Code hook scripts (#230).

A hook blocked in sys.stdin.read() never exits when its parent died or the pipe stays open, and
orphans pile up. Read in a daemon thread with a bounded join, and kill the process at WATCHDOG_S.
"""

from __future__ import annotations

import os
import sys
import threading

STDIN_TIMEOUT_S = 10.0
WATCHDOG_S = 30.0


def read_stdin(timeout: float | None = None, binary: bool = False) -> str | None:
    """All of stdin, or None if it did not close within `timeout` seconds (env
    LF_HOOK_STDIN_TIMEOUT). With `binary` the bytes are decoded as UTF-8, whatever the console
    code page is."""
    if timeout is None:
        timeout = float(os.environ.get("LF_HOOK_STDIN_TIMEOUT") or STDIN_TIMEOUT_S)
    box: list[str] = []

    def read() -> None:
        buf = getattr(sys.stdin, "buffer", None) if binary else None
        box.append(buf.read().decode("utf-8-sig", errors="replace") if buf else sys.stdin.read())

    t = threading.Thread(target=read, daemon=True)
    t.start()
    t.join(timeout)
    return box[0] if box else None


def start_watchdog(exit_code: int) -> threading.Timer:
    """Hard-exit the process with `exit_code` after WATCHDOG_S (env LF_HOOK_WATCHDOG_S)."""
    s = float(os.environ.get("LF_HOOK_WATCHDOG_S") or WATCHDOG_S)
    timer = threading.Timer(s, os._exit, (exit_code,))
    timer.daemon = True
    timer.start()
    return timer
