"""``factory-tools sense``: deterministic write-time checks on files (D127).

Offline, no model, cheap. ``--hook`` reads one Claude Code PostToolUse event from stdin, so this
module keeps its top-level imports to the standard library; the profile (and its YAML reader) is
loaded only when a profile file exists, and the exam globs only for ``--staged``.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

BUILTIN_IDS = ("issue-body", "pr-body", "private-text", "decision-revert", "exam-and-code")
DEFAULT_PROFILE = ".factory/factory.yaml"
DEFAULT_EXAM = ("**/tests/acceptance/**",)

_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
_IP = re.compile(rf"(?<![\d.])(({_OCTET}\.{_OCTET}\.{_OCTET})\.{_OCTET})(?!\d|\.\d)")
# loopback, "this host" and the documentation ranges are not private addresses
_PUBLIC_IP = ("0.", "127.", "192.0.2.", "198.51.100.", "203.0.113.")
# a user's home folder under any spelling: the drive form (C:\Users, C:\\Users, c:/users), Git Bash
# /c/Users, WSL /mnt/c/Users (any case for these), and the Unix /home and macOS /Users with
# either separator, also the WSL home as Windows sees it (\\wsl.localhost\<distro>\home and
# \\wsl$\<distro>\home)
_HOME = re.compile(
    r"(?i:[a-z]:[\\/]+users[\\/]+|(?<![\w.~-])/(?:mnt/)?[a-z]/users/)\w[\w.-]*"
    r"|(?<![\w.~-])(?i:[\\/]{2}wsl(?:\.localhost|\$)[\\/]+[^\\/\s]+)?[\\/](?:home|Users)[\\/]\w[\w.-]*"
)
_SECRET = re.compile(
    r"\bgh[pos]_[A-Za-z0-9]{36,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{22,}"
    r"|\bAKIA[0-9A-Z]{16}(?![0-9A-Z])"
    r"|\bsk-ant-[A-Za-z0-9_-]{20,}"
    r"|\bxox[a-z]-[A-Za-z0-9-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
# host names that every machine of a kind shares: not an identifier of this one
_GENERIC_HOSTS = frozenset(
    {"localhost", "ubuntu", "debian", "fedora", "alpine", "linux", "windows", "runner", "docker"}
)
_REVERT = re.compile(r"\brevert\b", re.I)
_ALLOW = "sense: allow"
_GOAL = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)goal\b", re.I | re.M)
_ACCEPTANCE = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)acceptance\b", re.I | re.M)
_DEPENDS = re.compile(r"^\s*(?:\*\*)?depends on\b", re.I | re.M)
_CLOSES = re.compile(r"\b(?:closes|fixes|resolves)\s+#\d+", re.I)
_ATTRIBUTION = re.compile(r"co-authored-by:|generated with", re.I)
_D_HEADING = re.compile(r"^## D\d+\b")
_ANY_HEADING = re.compile(r"^#{1,2}\s")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    sensor: str
    mode: str
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.sensor} {self.mode}: {self.message}"


@lru_cache(maxsize=1)
def _host_pattern() -> re.Pattern[str] | None:
    import socket

    try:
        name = socket.gethostname()
    except OSError:
        return None
    if len(name) < 4 or name.lower() in _GENERIC_HOSTS:
        return None
    return re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I)


def _private_kind(line: str) -> str | None:
    if any(not m[1].startswith(_PUBLIC_IP) for m in _IP.finditer(line)):
        return "ip address"
    if _HOME.search(line):
        return "user home path"
    if _SECRET.search(line):
        return "secret token or key"
    host = _host_pattern()
    if host is not None and host.search(line):
        return "local machine id"
    return None


def _private_text(path: str, lines: list[str]) -> list[Finding]:
    out = []
    for n, line in enumerate(lines, 1):
        if _ALLOW in line:
            continue
        kind = _private_kind(line)
        if kind is not None:
            msg = f"private-looking text ({kind}); the value is not shown"
            out.append(Finding(path, n, "private-text", "blocking", msg))
    return out


def _issue_body(path: str, text: str) -> list[Finding]:
    checks = (
        (_GOAL, "no Goal section"),
        (_ACCEPTANCE, "no Acceptance criteria section"),
        (_DEPENDS, "no Depends on line"),
    )
    return [
        Finding(path, 0, "issue-body", "advisory", msg) for rx, msg in checks if not rx.search(text)
    ]


def _pr_body(path: str, lines: list[str]) -> list[Finding]:
    out = []
    if not _CLOSES.search("\n".join(lines)):
        out.append(Finding(path, 0, "pr-body", "advisory", "no 'Closes #<number>' line"))
    for n, line in enumerate(lines, 1):
        if _ATTRIBUTION.search(line):
            out.append(Finding(path, n, "pr-body", "advisory", "attribution line in the body"))
    return out


def _decision_revert(path: str, lines: list[str]) -> list[Finding]:
    last = None
    for n, line in enumerate(lines, 1):
        if _D_HEADING.match(line):
            last = n
    if last is None:
        return []
    for line in lines[last:]:
        if _ANY_HEADING.match(line):
            break
        if _REVERT.search(line):
            return []
    return [
        Finding(path, last, "decision-revert", "advisory", "the last decision has no revert line")
    ]


def _name_matches(candidates: Sequence[str], pattern: str) -> bool:
    if "/" not in pattern:
        return fnmatch.fnmatchcase(candidates[0].rsplit("/", 1)[-1], pattern)
    return any(fnmatch.fnmatchcase(c, p) for c in candidates for p in (pattern, "*/" + pattern))


def _candidates(path: Path) -> list[str]:
    out = [path.as_posix()]
    try:
        out.append(path.resolve().relative_to(Path.cwd().resolve()).as_posix())
    except (ValueError, OSError):
        pass
    return out


def _project(path: str, lines: list[str], sensor: Any) -> list[Finding]:
    if sensor.forbid is not None:
        rx = re.compile(sensor.forbid)
        msg = f"matches the forbidden pattern {sensor.forbid!r}"
        return [
            Finding(path, n, sensor.id, sensor.mode, msg)
            for n, line in enumerate(lines, 1)
            if rx.search(line)
        ]
    rx = re.compile(sensor.require)
    if any(rx.search(line) for line in lines):
        return []
    return [Finding(path, 0, sensor.id, sensor.mode, f"no line matches {sensor.require!r}")]


def sense_file(path: str | Path, profile: Any = None, kind: str | None = None) -> list[Finding]:
    """Every sensor whose pattern matches ``path``, sorted by line (stable per sensor)."""
    p = Path(path)
    data = p.read_bytes()
    shown = str(path)
    if b"\0" in data[:8192]:
        return []
    text = data.decode("utf-8", errors="replace")
    lines = [ln.removesuffix("\r") for ln in text.split("\n")]
    name = p.name
    out: list[Finding] = []
    if kind == "issue" or fnmatch.fnmatchcase(name, "issue-*.md") or name.endswith(".issue.md"):
        out += _issue_body(shown, text)
    if kind == "pr" or fnmatch.fnmatchcase(name, "pr-*.md") or name.endswith(".pr.md"):
        out += _pr_body(shown, lines)
    if name == "DECISIONS.md":
        out += _decision_revert(shown, lines)
    cands = _candidates(p)
    for sensor in getattr(profile, "sensors", ()):
        if _name_matches(cands, sensor.pattern):
            out += _project(shown, lines, sensor)
    out += _private_text(shown, lines)
    return sorted(out, key=lambda f: f.line)


def staged_findings(exam: Sequence[str] | None = None) -> list[Finding]:
    """One ``exam-and-code`` finding when the index mixes exam files with code outside docs/."""
    r = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if r.returncode != 0:
        raise OSError("not a git repository (git diff --cached failed)")
    from factory_tools.retro_drift import glob_regex

    rxs = [glob_regex(g.removeprefix("./")) for g in (exam or DEFAULT_EXAM)]
    names = [n for n in r.stdout.split("\0") if n]
    exam_files = [n for n in names if any(rx.fullmatch(n) for rx in rxs)]
    code = [n for n in names if n not in exam_files and not n.startswith("docs/")]
    if not (exam_files and code):
        return []
    msg = f"{len(exam_files)} exam file(s) and {len(code)} code file(s) staged together"
    return [Finding("(staged)", 0, "exam-and-code", "blocking", msg)]


def _load_profile() -> tuple[Any, list[str]]:
    """The working directory's profile: (profile or None, problem lines)."""
    path = Path(DEFAULT_PROFILE)
    if not path.is_file():
        return None, []
    from factory_tools import profile as profile_mod

    prof, problems = profile_mod.load_profile(path)
    return prof, [f"{p.path or '(file)'}: {p.message}" for p in problems]


def _hook() -> int:
    from factory_tools import hook_io

    hook_io.start_watchdog(0)
    raw = hook_io.read_stdin(binary=True)
    try:
        event = json.loads(raw or "")
    except ValueError:
        return 0
    tool_input = event.get("tool_input") if isinstance(event, dict) else None
    if not isinstance(tool_input, dict):
        return 0
    file = tool_input.get("file_path") or tool_input.get("filePath")
    if not isinstance(file, str) or not file or not Path(file).is_file():
        return 0
    prof, problems = _load_profile()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 4
    try:
        found = sense_file(file, prof)
    except OSError:
        return 0
    blocking = [f for f in found if f.mode == "blocking"]
    for f in found:
        if f.mode != "blocking":
            print(f.render())
    for f in blocking:
        print(f.render(), file=sys.stderr)
    return 2 if blocking else 0


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("paths", nargs="*", metavar="PATH")
    parser.add_argument("--kind", choices=("issue", "pr"), help="force the issue or PR body sensor")
    parser.add_argument("--hook", action="store_true", help="read one PostToolUse event on stdin")
    parser.add_argument("--staged", action="store_true", help="check the staged files together")


def run_args(args: argparse.Namespace) -> int:
    # both entry points (the console script and `python -m`) come here: a path the console code
    # page cannot show must not turn a finding into a traceback
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if args.hook:
        return _hook()
    if not args.paths and not args.staged:
        print("sense: give a PATH, --hook or --staged")
        return 4
    prof, problems = _load_profile()
    if problems:
        print("\n".join(problems))
        return 4
    found: list[Finding] = []
    missing = False
    for path in args.paths:
        if not Path(path).is_file():
            print(f"{path}: no such file")
            missing = True
            continue
        try:
            found += sense_file(path, prof, args.kind)
        except OSError as exc:
            print(f"{path}: cannot read ({exc.strerror or type(exc).__name__})")
            missing = True
    if args.staged:
        try:
            found += staged_findings(getattr(prof, "exam", None))
        except OSError as exc:
            print(f"sense: {exc}")
            return 4
    for f in found:
        print(f.render())
    if missing:
        return 4
    return 2 if any(f.mode == "blocking" for f in found) else 0


def run(argv: Sequence[str]) -> int:
    """Entry for ``__main__``: this command without the rest of the CLI tree."""
    parser = argparse.ArgumentParser(prog="factory-tools sense")
    add_arguments(parser)
    return run_args(parser.parse_args(argv))


def add_commands(groups: Any) -> None:
    sp = groups.add_parser("sense", help="write-time sensors: cheap deterministic file checks")
    add_arguments(sp)
    sp.set_defaults(func=run_args)
