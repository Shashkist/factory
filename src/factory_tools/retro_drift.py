"""``factory-tools retro drift``: the declared design against the code (spec section 20, item 3).

Offline and read-only (D106). Four checks: an import between two declared areas, a module the
spec's module map names that is gone from the tree, the reverse (an unlisted file beside mapped
ones), and an in-force decision whose ``Subject:`` file is gone.
With ``--report`` only agenda section 3 of the retro report is rewritten.
"""

from __future__ import annotations

import ast
import os
import re
import sys
import warnings
from pathlib import Path
from typing import Any

from factory_tools import profile as profile_mod
from factory_tools import retro

_SKIP_DIRS = {".git", ".hg", ".venv", "venv", "node_modules", "__pycache__", ".tox", ".mypy_cache"}
_MAP_HEADING = re.compile(r"^#{1,6}\s+module map\s*#*\s*$", re.I)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_ENTRY = re.compile(r"^## (D\d+)\b")
_SUBJECT = re.compile(r"^\s*subject:\s*`?([^`\s]+)`?\s*$", re.I)
_SECTION = re.compile(r"^#{1,6}\s+3\.\s+architecture drift[ \t]*$", re.I)
_ANY_HEADING = re.compile(r"^#{1,6}\s")
_DRIVE = re.compile(r"^[A-Za-z]:")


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


def python_files(root: Path) -> list[str]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        rel = Path(dirpath).relative_to(root)
        out += [(rel / f).as_posix() for f in filenames if f.endswith(".py")]
    return sorted(out)


def safe_path(path: str) -> bool:
    """A repository-relative path: not absolute, no ``..`` segment."""
    p = path.replace("\\", "/")
    return not (p.startswith("/") or _DRIVE.match(p) or ".." in p.split("/"))


def imports(source: str) -> list[tuple[int, str, tuple[str, ...]]]:
    """The (line, absolute module, imported names) of every import statement.

    ``import a.b`` has no names; relative imports are ignored.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    found: list[tuple[int, str, tuple[str, ...]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node.lineno, a.name, ()) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module, tuple(a.name for a in node.names)))
    return found


def suffix_index(files: list[str]) -> dict[str, str]:
    """Every segment suffix of every file's module path, mapped to a file (shortest path first)."""
    index: dict[str, str] = {}
    for f in sorted(files, key=lambda x: (len(x), x)):
        segs = f.removesuffix(".py").split("/")
        if segs[-1] == "__init__":
            segs = segs[:-1]
        for i in range(len(segs)):
            index.setdefault("/".join(segs[i:]), f)
    return index


def area_imports(root: Path, areas: dict[str, tuple[str, ...]]) -> list[str]:
    files = python_files(root)
    index = suffix_index(files)

    def resolve(mod: str) -> str | None:
        return index.get(mod.replace(".", "/"))

    items = set()
    for f in files:
        src_area = area_of(f, areas)
        if src_area is None:
            continue
        try:
            text = (root / f).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line, mod, names in imports(text):
            targets: list[tuple[str, str | None]] = []
            for name in names or (None,):
                sub = resolve(f"{mod}.{name}") if name and name != "*" else None
                targets.append((f"{mod}.{name}", sub) if sub else (mod, resolve(mod)))
            for tmod, target in targets:
                dst_area = area_of(target, areas) if target else None
                if dst_area is not None and dst_area != src_area:
                    items.add(f"drift area-import {f}:{line} {src_area} -> {dst_area} {tmod}")
    return sorted(items)


def unmapped_modules(root: Path, mapped: list[str]) -> list[str]:
    """``*.py`` files (not ``__init__.py``) next to mapped files that the map does not list."""
    listed = {p.removeprefix("./") for p in mapped}
    dirs = {p.rpartition("/")[0] for p in listed}
    return [
        f
        for f in python_files(root)
        if f not in listed and f.rpartition("/")[0] in dirs and not f.endswith("__init__.py")
    ]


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
                in_force = ln.lstrip(" \t*_`>").lower().startswith("in force")
            s = _SUBJECT.match(ln)
            if s and in_force:
                out.append((entry, s.group(1)))
    return out


def replace_section(text: str, lines: list[str]) -> str | None:
    """``text`` with the body under the section 3 heading replaced; None without that heading.

    The heading is the first match outside a fenced block; the body runs to the next heading
    outside a fence. Every other byte, and the file's own line ending, are kept.
    """
    fence: str | None = None
    start = pos = 0
    end = len(text)
    head_found = False
    eol = "\n"
    for ln in text.splitlines(keepends=True):
        bare = ln.rstrip("\r\n")
        f = _FENCE.match(bare)
        if fence is not None:
            if f and f.group(1)[0] == fence[0] and len(f.group(1)) >= len(fence):
                fence = None
        elif f:
            fence = f.group(1)
        elif head_found and _ANY_HEADING.match(bare):
            end = pos
            break
        elif not head_found and _SECTION.match(bare):
            head_found, start = True, pos + len(ln)
            eol = ln[len(bare) :] or ("\r\n" if "\r\n" in text else "\n")
        pos += len(ln)
    if not head_found:
        return None
    head = text[:start]
    if not head.endswith(("\n", "\r")):
        head += eol
    tail = text[end:]
    body = eol + "".join(x + eol for x in lines) + (eol if tail else "")
    return head + body + tail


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
            with report.open(encoding="utf-8", newline="") as fh:
                text = fh.read()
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
            mapped = [p for p in module_map(_read(root / spec, "--spec")) if safe_path(p)]
            items += [f"drift missing-module {p}" for p in mapped if not (root / p).exists()]
            items += [f"drift unmapped-module {p}" for p in unmapped_modules(root, mapped)]
        dec = Path(root / (args.decisions or prof.owner_files.decisions))
        if args.decisions or dec.is_file():
            for d, p in decision_subjects(_read(dec, "--decisions")):
                if safe_path(p) and not (root / p).exists():
                    items.append(f"drift decision {d} {p}")
    except NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    items.sort()
    sys.stdout.buffer.write(("\n".join(items) if items else "no drift").encode("utf-8") + b"\n")
    if report is not None and text is not None:
        new = replace_section(text, items or ["No architecture drift."])
        assert new is not None
        with report.open("w", encoding="utf-8", newline="") as fh:
            fh.write(new)
    return 1 if items else 0


def add_parser(cmds: Any) -> None:
    d = cmds.add_parser("drift", help="the declared design against the code (offline, read-only)")
    d.add_argument("--profile", default=profile_mod.DEFAULT_PATH)
    d.add_argument("--spec", help="design spec with a `Module map` block")
    d.add_argument("--decisions", help="the decisions log")
    d.add_argument("--report", help="a retro report: agenda section 3 is rewritten")
    d.set_defaults(func=run_command)
