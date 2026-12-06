"""The one question that decides privacy: `gh repo view <name> --json visibility`.

Standard library only (`progress` runs as a plain file). The dashboard snapshot and
`progress render` both ask here, so every published place takes privacy from one source.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

GH_TIMEOUT = 10  # seconds: shorter than the publish watchdog (45), so a hung gh fails closed
# Never in the environment of any gh child, here or in the dashboard snapshot: the map of
# installation tokens, the legacy read token and the App's private key.
SECRET_VARS = ("FACTORY_APP_TOKENS", "FACTORY_PRIVATE_READ_TOKEN", "FACTORY_APP_PRIVATE_KEY")


def gh_json(args: list[str]) -> Any:
    env = {k: v for k, v in os.environ.items() if k not in SECRET_VARS}
    try:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=GH_TIMEOUT, env=env,
        )
    except (subprocess.TimeoutExpired, OSError) as err:
        raise RuntimeError("gh " + " ".join(args[:2]) + " failed: " + type(err).__name__) from err
    if proc.returncode != 0:
        raise RuntimeError("gh " + " ".join(args[:2]) + " failed: " + proc.stderr.strip())
    return json.loads(proc.stdout)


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
