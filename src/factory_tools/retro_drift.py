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

_SKIP_DIRS = {".git", ".hg", ".venv", "venv", "node_modules", "__pycache__", ".tox", ".mypy_cache",
              "build", "dist"}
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
        if any(_glob_matches(g.removeprefix("./"), path) for g in globs):
            return name
    return None


def _glob_matches(glob: str, path: str) -> bool:
    """``.`` is the whole repository, a bare folder name its files, else a glob."""
    if glob in ("", "."):
        return True
    if not any(c in glob for c in "*?") and path.startswith(glob.rstrip("/") + "/"):
        return True
    return glob_regex(glob).fullmatch(path) is not None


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


def suffix_candidates(files: list[str]) -> dict[str, list[str]]:
    """Every segment suffix of every file's module path, mapped to all files that match it."""
    index: dict[str, list[str]] = {}
    for f in sorted(files, key=lambda x: (len(x), x)):
        segs = f.removesuffix(".py").split("/")
        if segs[-1] == "__init__":
            segs = segs[:-1]
        for i in range(len(segs)):
            index.setdefault("/".join(segs[i:]), []).append(f)
    return index


def _root_holds(files: set[str], name: str) -> bool:
    """True when the repository root or a src folder holds the name as module or package."""
    return any(
        f == f"{r}{name}.py" or f.startswith(f"{r}{name}/") for r in ("", "src/") for f in files
    )


def _in_regular_package(cand: str, path: str, files: set[str]) -> bool:
    """True when the candidate is a submodule of a regular package (its folder has __init__.py)."""
    base = cand.removesuffix("/__init__.py").removesuffix(".py")
    folder = base[: -len(path)].rstrip("/")
    return (f"{folder}/__init__.py" if folder else "__init__.py") in files


def area_imports(root: Path, areas: dict[str, tuple[str, ...]]) -> list[str]:
    files = python_files(root)
    fileset = set(files)
    index = suffix_candidates(files)

    def resolve(mod: str, src: str, src_area: str) -> str | None:
        """The file the importer would load; None for the standard library or a tie."""
        top = mod.split(".", 1)[0]
        if top in sys.stdlib_module_names and not _root_holds(fileset, top):
            return None
        path = mod.replace(".", "/")
        cands = index.get(path, [])
        here = src.rpartition("/")[0]
        own = f"{here}/{path}" if here else path
        for c in cands:
            if c.removesuffix("/__init__.py").removesuffix(".py") == own:
                return c
        cands = [c for c in cands if not _in_regular_package(c, path, fileset)]
        for c in cands:
            if area_of(c, areas) == src_area:
                return c
        if len({a for a in (area_of(c, areas) for c in cands) if a}) > 1:
            return None
        return cands[0] if cands else None

    def target_of(mod: str, name: str | None, src: str, src_area: str) -> tuple[str, str | None]:
        """The module a (from-)import loads: ``mod.name`` only inside the package ``mod`` is."""
        base = resolve(mod, src, src_area)
        if not name or name == "*":
            return mod, base
        sub = f"{mod}.{name}"
        if base is None:
            if index.get(mod.replace(".", "/")):
                return mod, None
            found = resolve(sub, src, src_area)
            return (sub, found) if found else (mod, None)
        if base.endswith("/__init__.py") or base == "__init__.py":
            pkg = base.removesuffix("__init__.py")
            for f in sorted(fileset):
                if f == f"{pkg}{name}.py" or f.startswith(f"{pkg}{name}/"):
                    return sub, f
        return mod, base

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
            for tmod, target in [target_of(mod, n, f, src_area) for n in names or (None,)]:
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
    if fence is not None:
        raise ValueError("unclosed code fence in section 3")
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
        try:
            missing = replace_section(text, []) is None
        except ValueError:
            print(f"retro drift: {report} has an unclosed code fence in section 3", file=sys.stderr)
            return 2
        if missing:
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
