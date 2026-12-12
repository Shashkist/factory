"""Claim hooks (D165): a connected repository's own claim commands, run beside the Factory's.

The profile key `claim_hooks` maps `claim`, `heartbeat`, `release` and `status` to command
templates. A template is split with POSIX `shlex` rules first, then the placeholders are filled
into each argument; the command runs without a shell, in the repository clone, with a timeout.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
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


def timeout() -> float:
    """The hook timeout in seconds: `LF_CLAIM_HOOK_TIMEOUT` (a positive float), else 60."""
    try:
        value = float(os.environ.get("LF_CLAIM_HOOK_TIMEOUT", ""))
    except ValueError:
        return TIMEOUT
    return value if value > 0 else TIMEOUT


def hooks_of(
    repo: str | None, profile_path: str | None, repos_file: str | None = None,
    use_list: bool = True,
) -> tuple[dict[str, str], Path | None]:
    """The hooks that apply to `repo` and the clone they run in.

    When the repositories list has an entry for `repo`, that entry decides: the hooks of the
    profile in its clone, or none (no clone key, a missing folder, no profile or no hooks; the
    missing folder is named once on stderr). Without an entry, or without a list, the profile
    at `profile_path` (default `.factory/factory.yaml`) applies, run in its own clone.
    `use_list=False` (`pick --repo`, repositories named by hand) skips the list.
    """
    from factory_tools import claims, profile  # profile imports this module

    path = Path(profile_path or ".factory/factory.yaml")
    if repo and use_list:
        listed = Path(repos_file or os.environ.get("LF_REPOS_FILE") or claims.REPOS_FILE)
        try:
            entries = claims._parse_repos_file(listed)
        except (OSError, ValueError):
            entries = []
        entry = next((e for e in entries if e["repo"].lower() == repo.lower()), None)
        if entry is not None:
            clone = entry.get("clone")
            if not clone:
                return {}, None
            if not Path(clone).is_dir():
                print(f"claim hooks: the clone folder {clone} of {repo} is missing",
                      file=sys.stderr)
                return {}, None
            path = Path(clone) / ".factory" / "factory.yaml"
    loaded, _ = profile.load_profile(path)
    if loaded is None or not loaded.claim_hooks:
        return {}, None
    return dict(loaded.claim_hooks), root_of(path)


def root_of(profile_path: str | Path) -> Path:
    """The repository clone: the folder above the `.factory` folder of the profile."""
    return Path(profile_path).resolve().parent.parent


def run(template: str, values: dict[str, str], root: Path) -> int | str:
    """Run one hook. 0 when it succeeded, else its exit code or a short reason (a timeout, a
    command that cannot start)."""
    from factory_tools.claims import no_window  # claims imports this module

    limit = timeout()
    try:
        argv = [
            _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), arg)
            for arg in shlex.split(template)
        ]
        done = subprocess.run(
            argv, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=limit, check=False, creationflags=no_window(),
        )
    except subprocess.TimeoutExpired:
        return f"timed out after {limit:g} s"
    except (OSError, ValueError) as exc:
        return f"cannot start: {type(exc).__name__}"
    return done.returncode


def describe(result: int | str) -> str:
    return f"exit {result}" if isinstance(result, int) else result


def for_args(args: Any, name: str) -> tuple[str, Path] | None:
    """The template of hook `name` and the clone it runs in for the command's `--repo`
    (see `hooks_of`); None when there is none."""
    hooks, root = hooks_of(
        getattr(args, "repo", None), getattr(args, "profile", None),
        getattr(args, "repos_file", None),
    )
    template = hooks.get(name)
    return (template, root) if template and root else None
