"""The one question that decides privacy: `gh repo view <name> --json visibility`.

Standard library only (`progress` runs as a plain file). The dashboard snapshot and
`progress render` both ask here, so every published place takes privacy from one source.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Any

GH_TIMEOUT = 10  # seconds: shorter than the publish watchdog (45), so a hung gh fails closed
# Never in the environment of any gh child, here or in the dashboard snapshot: the map of
# installation tokens, the legacy read token and the App's private key.
SECRET_VARS = ("FACTORY_APP_TOKENS", "FACTORY_PRIVATE_READ_TOKEN", "FACTORY_APP_PRIVATE_KEY")


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    """Kill the child and what it started (a hung child holds the pipes open)."""
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=5
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)  # POSIX only
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def gh_json(args: list[str], timeout: float = GH_TIMEOUT) -> Any:
    env = {k: v for k, v in os.environ.items() if k not in SECRET_VARS}
    try:
        proc = subprocess.Popen(
            ["gh", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace", env=env, start_new_session=os.name != "nt",
        )
    except OSError as err:
        raise RuntimeError("gh " + " ".join(args[:2]) + " failed: " + type(err).__name__) from err
    try:
        stdout, stderr = proc.communicate(timeout=max(timeout, 0.01))
    except subprocess.TimeoutExpired as err:
        _kill_tree(proc)
        for pipe in (proc.stdout, proc.stderr):
            if pipe:
                pipe.close()
        raise RuntimeError("gh " + " ".join(args[:2]) + " failed: TimeoutExpired") from err
    if proc.returncode != 0:
        raise RuntimeError("gh " + " ".join(args[:2]) + " failed: " + stderr.strip())
    return json.loads(stdout)


def reported_private(repo: str, ask: Callable[[list[str]], Any] = gh_json) -> bool:
    """Ask GitHub; fails closed. A failed call, output that is not JSON, a `visibility` that is
    not a clear PUBLIC, and any answer that is not a JSON object or exactly `[]` count as private.
    Only an object without a `visibility` key, or `[]`, says nothing: the list's word stands."""
    try:
        answer = ask(["repo", "view", repo, "--json", "visibility"])
    except (RuntimeError, ValueError) as err:
        print(f"warning: visibility of {repo} not read, treated as private: {err}", file=sys.stderr)
        return True
    if isinstance(answer, dict) and "visibility" in answer:
        return str(answer["visibility"]).strip().lower() != "public"
    return not (isinstance(answer, dict) or answer == [])


def private_among(
    names: list[str],
    ask: Callable[[list[str], float], Any] = gh_json,
    deadline: float = GH_TIMEOUT,
) -> frozenset[str]:
    """The names reported private (or unclear), all asked at once under ONE overall deadline;
    a name not answered by then counts as private. Each `ask` call gets the time left."""
    end = time.monotonic() + deadline
    pool = ThreadPoolExecutor(max_workers=max(1, len(names)))
    try:
        futures = {
            n: pool.submit(
                reported_private, n,
                lambda a: ask(a, max(end - time.monotonic(), 0.01)),
            )
            for n in names
        }
        wait(futures.values(), timeout=max(end - time.monotonic(), 0))
        out = set()
        for n, f in futures.items():
            if not f.done() or f.exception() is not None or f.result():
                out.add(n)
        for n in out:
            if not futures[n].done():
                print(f"warning: visibility of {n} not read in time, private", file=sys.stderr)
        return frozenset(out)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
