"""Claim hooks (D165): a connected repository's own claim commands, run beside the Factory's.

The profile key `claim_hooks` maps `claim`, `heartbeat`, `release` and `status` to command
templates. A template is split with POSIX `shlex` rules first, then the placeholders are filled
into each argument; the command runs without a shell, in the repository clone, with a timeout.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

KEYS = ("claim", "heartbeat", "release", "status")
PLACEHOLDERS = ("issue", "session", "branch", "worktree", "step", "reason")
TIMEOUT = 60  # seconds
_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")


def template_problem(template: str) -> str | None:
    """Why a template is not usable (empty, unbalanced quotes, unknown placeholder), or None."""
    if not template.strip():
        return "must not be empty"
    try:
        shlex.split(template)
    except ValueError as exc:
        return f"cannot be split into arguments: {exc}"
    unknown = sorted({n for n in _PLACEHOLDER.findall(template) if n not in PLACEHOLDERS})
    if unknown:
        return "unknown placeholder {" + "}, {".join(unknown) + "}"
    return None


def read(profile_path: str | Path) -> dict[str, str]:
    """The valid hooks of the profile, read leniently ({} when there are none or the file
    cannot be read; `profile check` reports what is wrong)."""
    import yaml  # not at the top: `progress` runs without site-packages and imports claims

    try:
        data = yaml.safe_load(Path(profile_path).read_text(encoding="utf-8"))
        given = data["claim_hooks"]
        return {
            k: v for k, v in given.items()
            if k in KEYS and isinstance(v, str) and template_problem(v) is None
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        return {}


def root_of(profile_path: str | Path) -> Path:
    """The repository clone: the folder above the `.factory` folder of the profile."""
    return Path(profile_path).resolve().parent.parent


def run(template: str, values: dict[str, str], root: Path) -> int | str:
    """Run one hook. 0 when it succeeded, else its exit code or a short reason (a timeout, a
    command that cannot start)."""
    from factory_tools.claims import no_window  # claims imports this module

    try:
        argv = [
            _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), arg)
            for arg in shlex.split(template)
        ]
        done = subprocess.run(
            argv, cwd=root, capture_output=True, timeout=TIMEOUT, check=False,
            creationflags=no_window(),
        )
    except subprocess.TimeoutExpired:
        return f"timed out after {TIMEOUT} s"
    except (OSError, ValueError) as exc:
        return f"cannot start: {type(exc).__name__}"
    return done.returncode


def describe(result: int | str) -> str:
    return f"exit {result}" if isinstance(result, int) else result


def for_args(args: Any, name: str) -> tuple[str, Path] | None:
    """The template of hook `name` and the clone it runs in, from the profile `--profile`
    names (default: that of the working directory); None when there is none."""
    path = getattr(args, "profile", None) or ".factory/factory.yaml"
    template = read(path).get(name)
    return (template, root_of(path)) if template else None
