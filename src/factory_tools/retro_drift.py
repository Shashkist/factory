"""``factory-tools retro drift``: the declared design against the code (spec section 20, item 3).

Offline and read-only (D106). Three checks: an import between two declared areas, a module the
spec's module map names that is gone from the tree, and an in-force decision whose ``Subject:``
file is gone. With ``--report`` only agenda section 3 of the retro report is rewritten.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from typing import Any

from factory_tools import profile as profile_mod
from factory_tools import retro

_SKIP_DIRS = {".git", ".hg", ".venv", "venv", "node_modules", "__pycache__", ".tox", ".mypy_cache"}
_MAP_HEADING = re.compile(r"^#{1,6}\s+module map\s*#*\s*$", re.I)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_ENTRY = re.compile(r"^## (D\d+)\b")
_SUBJECT = re.compile(r"^\s*subject:\s*`?([^`\s]+)`?\s*$", re.I)
_SECTION = re.compile(r"^#{1,6}\s+3\.\s+architecture drift[ \t]*$", re.I | re.M)
_ANY_HEADING = re.compile(r"^#{1,6}\s", re.M)


class NoVerdict(Exception):
    pass


def glob_regex(glob: str) -> re.Pattern[str]:
    """A repository-relative POSIX glob as a regex: ``**`` crosses ``/``, ``*`` and ``?`` do not."""
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif glob[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out)


def area_of(path: str, areas: dict[str, tuple[str, ...]]) -> str | None:
    for name, globs in areas.items():
        if any(glob_regex(g.removeprefix("./")).fullmatch(path) for g in globs):
            return name
    return None


def module_name(path: str) -> str:
    name = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
    return name.removesuffix(".__init__")


def python_files(root: Path) -> list[str]:
    out = []
    for p in root.rglob("*.py"):
        rel = p.relative_to(root)
        if p.is_file() and not _SKIP_DIRS.intersection(rel.parts):
            out.append(rel.as_posix())
    return sorted(out)


def imports(source: str) -> list[tuple[int, str]]:
    """The (line, absolute module) of every import statement; relative imports are ignored."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module))
    return found


def area_imports(root: Path, areas: dict[str, tuple[str, ...]]) -> list[str]:
    files = python_files(root)
    index: dict[str, str] = {}
    for f in files:
        index.setdefault(module_name(f), f)
    items = set()
    for f in files:
        src_area = area_of(f, areas)
        if src_area is None:
            continue
        try:
            text = (root / f).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line, mod in imports(text):
            target = index.get(mod)
            dst_area = area_of(target, areas) if target else None
            if dst_area is not None and dst_area != src_area:
                items.add(f"drift area-import {f}:{line} {src_area} -> {dst_area} {mod}")
    return sorted(items)


def module_map(text: str) -> list[str]:
    """The paths of the first fenced block after a ``Module map`` heading."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if not _MAP_HEADING.match(ln.strip()):
            continue
        for j in range(i + 1, len(lines)):
            fence = _FENCE.match(lines[j])
            if fence:
                paths = []
                for body in lines[j + 1 :]:
                    if body.strip().startswith(fence.group(1)):
                        break
                    s = body.strip()
                    if s and not s.startswith("#"):
                        paths.append(s)
                return paths
        return []
    return []


def decision_subjects(text: str) -> list[tuple[str, str]]:
    """The (D id, path) pairs of the in-force entries."""
    out: list[tuple[str, str]] = []
    entry: str | None = None
    in_force: bool | None = None
    for ln in text.splitlines():
        m = _ENTRY.match(ln)
        if m:
            entry, in_force = m.group(1), None
        elif ln.startswith("## "):
            entry = None
        elif entry is not None:
            if in_force is None and ln.strip():
                in_force = "in force" in ln.lower()
            s = _SUBJECT.match(ln)
            if s and in_force:
                out.append((entry, s.group(1)))
    return out


def replace_section(text: str, lines: list[str]) -> str | None:
    """``text`` with the body under the section 3 heading replaced; None without that heading."""
    m = _SECTION.search(text)
    if not m:
        return None
    nxt = _ANY_HEADING.search(text, m.end())
    tail = text[nxt.start() :] if nxt else ""
    return text[: m.end()] + "\n\n" + "\n".join(lines) + ("\n\n" if tail else "\n") + tail


def _read(path: Path, what: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise NoVerdict(f"cannot read {what} {path}: {exc}") from exc


def run_command(args: Any) -> int:
    report = Path(args.report) if args.report else None
    text = None
    if report is not None:
        try:
            text = report.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"retro drift: cannot read --report {report}: {exc}", file=sys.stderr)
            return 2
        if replace_section(text, []) is None:
            print(f"retro drift: {report} has no `3. Architecture drift` heading", file=sys.stderr)
            return 2
    prof, root, problems = retro.load_context(args.profile)
    if prof is None or problems:
        for p in problems or [f"cannot read {args.profile}"]:
            print(p, file=sys.stderr)
        return 4
    try:
        items = area_imports(root, prof.areas)
        spec = args.spec or (prof.planning.spec if prof.planning else None)
        if spec:
            for p in module_map(_read(root / spec, "--spec")):
                if not (root / p).exists():
                    items.append(f"drift missing-module {p}")
        dec = Path(root / (args.decisions or prof.owner_files.decisions))
        if args.decisions or dec.is_file():
            for d, p in decision_subjects(_read(dec, "--decisions")):
                if not (root / p).exists():
                    items.append(f"drift decision {d} {p}")
    except NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    items.sort()
    sys.stdout.buffer.write(("\n".join(items) if items else "no drift").encode("utf-8") + b"\n")
    if report is not None and text is not None:
        new = replace_section(text, items or ["No architecture drift."])
        assert new is not None
        report.write_text(new, encoding="utf-8", newline="\n")
    return 1 if items else 0


def add_parser(cmds: Any) -> None:
    d = cmds.add_parser("drift", help="the declared design against the code (offline, read-only)")
    d.add_argument("--profile", default=profile_mod.DEFAULT_PATH)
    d.add_argument("--spec", help="design spec with a `Module map` block")
    d.add_argument("--decisions", help="the decisions log")
    d.add_argument("--report", help="a retro report: agenda section 3 is rewritten")
    d.set_defaults(func=run_command)
