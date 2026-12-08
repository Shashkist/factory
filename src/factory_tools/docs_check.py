"""``factory-tools docs check``: documentation that says what the code does (D107).

Scans the Markdown files git tracks and reports commands that no longer exist, dead relative
links and repository paths that are gone, one line per finding. Report-only unless the profile
says ``docs_check: enforce``. Dated records (the profile's decisions and owner files, any
``STATE.md`` or ``history.md``) are not scanned, and a line ``<!-- docs-check: off -->`` stops
the check until ``<!-- docs-check: on -->`` (D145).
"""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from factory_tools import profile as profile_mod

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_SPAN = re.compile(r"(`+)(.+?)(?<!`)\1(?!`)")
_LINK = re.compile(r"\[[^\]]*\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
# A command position only: line start, after `$ `, `&&`, `||`, `;`, `|` or `(`, optionally `uv run`.
_FT = re.compile(
    r"(?:^|&&|\|\||[;|(])\s*(?:[$>]\s*)?(?:[A-Za-z_]\w*=[^\s;|&()]*\s+)*(?:uv\s+run\s+)?factory-tools\s+([A-Za-z][\w-]*)(?![\w-])"
)
_SCRIPT = re.compile(
    r"(?<![\w/.-])(?:python3?|uv\s+run(?:\s+python3?)?|bash|sh)\s+([^\s`'\"<>$*?{}\[\]]+\.(?:py|sh))(?![\w.])"
)
_DOT_SLASH = re.compile(r"^\s*(?:[$>]\s*)?\./([^\s`'\"<>$*?{}\[\];|&()]+)")
_SUFFIX = re.compile(r"(?::\d+){1,2}$|#[^\s#]+$")  # path:line, path:line:col, path#anchor
_OFF = "<!-- docs-check: off -->"
_ON = "<!-- docs-check: on -->"
_DEVICE = re.compile(r"(?i)nul(\..*)?$")  # the Windows device NUL, as in D145
_DATED_NAMES = {"state.md", "history.md"}
_MODULE = re.compile(r"(?<![\w/.-])python3?\s+-m\s+([A-Za-z_][\w.]*)")
_NOT_PATH = set("<>*?{}[]$")
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class GitError(Exception):
    """git cannot list the files; ``usage`` is set for "not a git repository" (always exit 2)."""

    def __init__(self, message: str, usage: bool = False) -> None:
        super().__init__(message)
        self.usage = usage


def _one_line(text: str) -> str:
    """Control characters written as escapes, so a finding stays on one line."""
    return _CONTROL.sub(lambda m: m.group(0).encode("unicode_escape").decode(), text)


def _subcommands() -> set[str]:
    """Top-level subcommands, read from the real parser."""
    from factory_tools import cli

    parser = cli.build_parser()
    for action in parser._actions:  # noqa: SLF001 - argparse has no public way to list them
        if isinstance(action, argparse._SubParsersAction):  # noqa: SLF001
            return set(action.choices)
    return set()


def code_and_prose(text: str) -> list[tuple[int, str, list[str], bool]]:
    """Per line: (number, prose with code spans blanked, code texts, in a fence).

    Outside a fence the code texts are the inline spans; inside, the whole line. Lines are
    split on a line feed only, as editors do; lines between the off and on markers are left out."""
    out: list[tuple[int, str, list[str], bool]] = []
    fence = ""
    off = False
    for n, line in enumerate(text.removesuffix("\n").split("\n"), 1):
        line = line.removesuffix("\r")
        m = _FENCE.match(line)
        if fence:
            closes = m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence)
            if closes and m and not m.group(2).strip():
                fence = ""
            elif not off:
                out.append((n, "", [line], True))
            continue
        if m:
            fence = m.group(1)
            continue
        if line.rstrip() in (_OFF, _ON):
            off = line.rstrip() == _OFF
            continue
        if off:
            continue
        spans = [s.group(2).strip() for s in _SPAN.finditer(line)]
        out.append((n, _SPAN.sub(lambda s: " " * len(s.group(0)), line), spans, False))
    return out


def link_target(raw: str) -> str | None:
    """The file part of a link target, or None when it is not a relative file link."""
    target = raw[1:-1] if raw.startswith("<") else raw
    if not target or target.startswith("#") or _SCHEME.match(target):
        return None
    target = re.split(r"[#?]", target, maxsplit=1)[0]
    return None if _NOT_PATH & set(target) else unquote(target) or None


def _exists(path: Path, *, file: bool = False) -> bool:
    """Existence that never raises: a name over the limit or an embedded NUL is missing."""
    try:
        return path.is_file() if file else path.exists()
    except (OSError, ValueError):
        return False


def lookup(base: Path, target: str, root: Path) -> str:
    """``skip`` (outside the root, or through a symlink: never stat'ed), ``missing`` or ``ok``."""
    top = os.path.normpath(str(root))
    full = os.path.normpath(os.path.join(str(base), target))
    try:
        if os.path.commonpath([top, full]) != top:
            return "skip"
    except ValueError:
        return "skip"
    here = Path(top)
    try:
        parts = Path(os.path.relpath(full, top)).parts  # raises for a device name such as NUL
    except ValueError:
        return "skip"
    for part in parts:
        if part == ".":
            continue
        if os.name == "nt" and _DEVICE.match(part):
            return "skip"
        here = here / part
        try:
            if here.is_symlink() or here.is_junction():
                return "skip"
        except (OSError, ValueError):
            return "missing"
    return "ok" if _exists(Path(full)) else "missing"


def repo_path(token: str, root: Path) -> bool:
    """Whether an inline-code token is a repository path (D107: contains /, no space, ...)."""
    if "/" not in token or " " in token or "://" in token or token.startswith("-"):
        return False
    if _NOT_PATH & set(token):
        return False
    first = token.split("/", 1)[0]
    if first in ("", ".git") or not first.strip("."):
        return False
    return lookup(root, first, root) == "ok"


def _relative(path: str) -> bool:
    """A path with a folder that stays in the root; a bare name depends on the reader's folder."""
    absolute = path.startswith(("/", "~", "\\", "..")) or path[1:2] == ":"
    return "/" in path and not absolute


def module_missing(module: str, root: Path) -> bool:
    """A module under a package of the root (or of src/) that has no file or package."""
    top, *rest = module.split(".")
    for prefix in ("", "src/"):
        state = lookup(root, prefix + top, root)
        if state == "skip":
            return False
        if state == "ok":
            path = prefix + "/".join([top, *rest])
            states = {lookup(root, path, root), lookup(root, path + ".py", root)}
            return states == {"missing"}
    return False


def scan_text(text: str, rel: str, root: Path, commands: set[str]) -> list[tuple[int, str, str]]:
    found: list[tuple[int, str, str]] = []
    folder = (root / rel).parent
    for n, prose, codes, fenced in code_and_prose(text):
        for raw in _LINK.findall(prose):
            target = link_target(raw)
            if target is None:
                continue
            base = root if target.startswith("/") else folder
            if lookup(base, target.lstrip("/"), root) == "missing":
                found.append((n, "dead-link", target))
        for code in codes:
            for m in _FT.finditer(code):
                if m.group(1) not in commands:
                    found.append((n, "missing-command", f"factory-tools {m.group(1)}"))
            scripts = [m.group(1) for m in _SCRIPT.finditer(code) if _relative(m.group(1))]
            dot = _DOT_SLASH.match(code) if fenced else None
            if dot and not dot.group(1).startswith(".."):
                tail = re.split(r":\d|#", dot.group(1), maxsplit=1)[0]
                if lookup(root, tail, root) == "missing":
                    found.append((n, "missing-command", "./" + tail))
            for script in scripts:
                state = lookup(root, script, root)
                if state == "missing" or (state == "ok" and not _exists(root / script, file=True)):
                    found.append((n, "missing-command", script))
            for m in _MODULE.finditer(code):
                if module_missing(m.group(1), root):
                    found.append((n, "missing-command", f"python -m {m.group(1)}"))
            path = _SUFFIX.sub("", code)
            if not fenced and repo_path(path, root) and lookup(root, path, root) == "missing":
                found.append((n, "missing-file", path))
    return [(n, kind, _one_line(target)) for n, kind, target in found]


def tracked_markdown(root: Path) -> list[str]:
    """Tracked Markdown files outside any ``retros`` folder; GitError when git cannot list them."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", "*.md"],
            capture_output=True,
            check=False,
            env={**os.environ, "LC_ALL": "C"},  # git's messages in English, so the test below holds
        )
    except OSError as exc:
        raise GitError(f"git cannot run: {exc.strerror or type(exc).__name__}") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        if "not a git repository" in err:
            raise GitError(f"{root} is not a git repository", usage=True)
        lines = err.splitlines()
        fatal = [ln for ln in lines if ln.startswith("fatal:")]
        line = fatal[-1] if fatal else (lines[0] if lines else "")
        raise GitError(f"git ls-files failed: {_one_line(line)}")
    text = proc.stdout.decode("utf-8", errors="surrogateescape")
    names = [f for f in text.split("\0") if f]
    return [f for f in names if "retros" not in f.split("/")[:-1]]


def dated(rel: str, records: tuple[str, ...]) -> bool:
    """A dated record: one of the profile's owner files, or a STATE.md or history.md."""
    lowered = posixpath.normpath(rel).lower()
    return lowered in {r.lower() for r in records} or posixpath.basename(lowered) in _DATED_NAMES


def check(root: Path, records: tuple[str, ...] = ()) -> list[str]:
    """Finding lines sorted by file then line number; ``records`` are paths not scanned."""
    files = tracked_markdown(root)
    records = tuple(posixpath.normpath(r.replace("\\", "/")).lower() for r in records)
    commands = _subcommands()
    found: list[tuple[str, int, str]] = []
    for rel in files:
        if dated(rel, records):
            continue
        path = root / rel
        if lookup(root, rel, root) != "ok" or not _exists(path, file=True):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            continue
        for n, kind, target in scan_text(text, rel, root, commands):
            found.append((rel, n, f"{_one_line(rel)}:{n}: {kind}: {target}"))
    found.sort(key=lambda f: f[:2])  # stable: one line keeps its order of appearance
    return list(dict.fromkeys(f[2] for f in found))


def _emit(text: str, stream: Any = None) -> None:
    """Print without ever raising on the stream's encoding: unencodable characters become ``?``."""
    out = stream or sys.stdout
    enc = getattr(out, "encoding", None) or "utf-8"
    try:
        text = text.encode(enc, errors="replace").decode(enc, errors="replace")
    except LookupError:
        text = text.encode("ascii", errors="replace").decode("ascii")
    print(text, file=out)


def run_command(args: Any) -> int:
    root = Path(args.root).resolve()
    prof_path = Path(args.profile) if args.profile else Path.cwd() / profile_mod.DEFAULT_PATH
    mode = "report"
    owners = profile_mod.OwnerFiles()
    if args.profile or prof_path.is_file():
        prof, problems = profile_mod.load_profile(prof_path)
        if prof is None:
            for p in problems:
                _emit(f"docs check: profile: {p.path or '(file)'}: {p.message}", sys.stderr)
            return 2
        mode = prof.docs_check
        owners = prof.owner_files
    try:
        lines = check(root, (owners.decisions, owners.owner))
        try:
            for line in lines:
                _emit(line)
            _emit(f"docs check: {len(lines)} finding(s)" if lines else "docs check: no drift")
            if sys.stdout is not None:  # None: closed at start
                sys.stdout.flush()  # buffered output fails here, inside the guard
        except OSError:
            _silence_stdout()  # a closed pipe: stop writing, never a traceback
    except GitError as exc:
        _emit(f"docs check: {exc}", sys.stderr)
        return 2 if exc.usage or mode == "enforce" else 0
    except Exception as exc:  # noqa: BLE001 - an unexpected error is one line, never a traceback
        _emit(f"docs check: unexpected error, skipped: {type(exc).__name__}", sys.stderr)
        return 2 if mode == "enforce" else 0
    return 1 if lines and mode == "enforce" else 0


def _silence_stdout() -> None:
    """Point stdout at the null device so the final flush cannot fail either."""
    try:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except (OSError, ValueError, AttributeError):
        pass


def add_commands(groups: Any) -> None:
    g = groups.add_parser("docs", help="documentation drift")
    cmds = g.add_subparsers(dest="command", required=True)
    c = cmds.add_parser("check", help="commands, links and files the docs name that are gone")
    c.add_argument("--root", default=".", help="repository to check (default: the current one)")
    c.add_argument("--profile", help="profile file (default: .factory/factory.yaml in the cwd)")
    c.set_defaults(func=run_command)
