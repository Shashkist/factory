"""The lessons ledger (D73): ``add``, ``list`` and ``check`` over one Markdown file.

Entries are ``## L<n> · <title>`` headings followed by ``key: value`` lines. Everything else in the
file (the preamble, unknown keys, other text) is kept as it is.
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory_tools import profile

STATUSES = ("open", "enforced", "verified", "retired")
ROLES = ("manager", "exam-writer", "implementer", "reviewer", "retro")
LAYERS = ("factory", "project", *ROLES)
PROSE = "prose only"
BUNDLED = Path(__file__).with_name("factory_lessons.md")
DEFAULT_CAP = 15
_HEADING = re.compile(r"^## L(\d+)\b")
_KEY = re.compile(r"^([a-z][a-z ]*?):[ \t]*(.*)$")
_ANY_HEADING = re.compile(r"^## ")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ 	]*$")
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_COUNT = re.compile(r"^[1-9]\d*$")
_LINK = re.compile(r"^(#\d+|[\w.-]+/[\w.-]+#\d+|D\d+|https://\S+)$")


def _fence_after(fence: str, line: str) -> str:
    """The open fence marker after ``line`` ("" when none), given the one open before it."""
    if fence:
        c = _FENCE_CLOSE.match(line)
        if c and c.group(1)[0] == fence[0] and len(c.group(1)) >= len(fence):
            return ""
        return fence
    o = _FENCE.match(line)
    if o and not (o.group(1)[0] == "`" and "`" in o.group(2)):
        return o.group(1)
    return ""


@dataclass
class Entry:
    number: int
    lines: list[str] = field(default_factory=list)  # heading first, then the body, as read

    def _keyed(self) -> list[tuple[int, re.Match[str]]]:
        """The ``key: value`` lines outside fenced code blocks."""
        found = []
        fence = ""
        for i, line in enumerate(self.lines[1:], 1):
            was = fence
            fence = _fence_after(fence, line)
            m = None if was or fence else _KEY.match(line)
            if m:
                found.append((i, m))
        return found

    def get(self, key: str) -> str | None:
        for _, m in self._keyed():
            if m.group(1) == key:
                return m.group(2).strip()
        return None

    def set(self, key: str, value: str) -> None:
        for i, m in self._keyed():
            if m.group(1) == key:
                self.lines[i] = f"{key}: {value}"
                return
        at = len(self.lines)
        while at > 1 and not self.lines[at - 1].strip():
            at -= 1
        self.lines.insert(at, f"{key}: {value}")

    @property
    def title(self) -> str:
        return self.lines[0].partition(" · ")[2].strip()

    @property
    def layer(self) -> str:
        """The ``layer`` value; an entry without the line is ``project``."""
        value = self.get("layer")
        return "project" if value is None else value

    @property
    def status(self) -> str:
        return self.get("status") or ""

    @property
    def count(self) -> int:
        value = self.get("count") or ""
        return int(value) if _COUNT.match(value) else 0


Block = Entry | list[str]  # an entry, or a free block (preamble, ``## Summary``, ...)


class Blocks(list[Block]):
    unclosed = False  # a code fence is still open at the end of the file


def parse(text: str) -> Blocks:
    """The document as ordered blocks.

    A ``## L<n>`` heading always starts an entry. Any other ``## `` heading starts a free block
    that lasts until the next ``## `` heading. Text before the first heading is a free block.
    Lines inside a fenced code block (three or more backticks or tildes, indented at most three
    spaces) are plain text; ``unclosed`` is set when a fence is still open at the end.
    """
    blocks = Blocks()
    fence = ""
    for line in text.splitlines():
        fence = _fence_after(fence, line)
        m = None if fence else _HEADING.match(line)
        if m:
            blocks.append(Entry(int(m.group(1)), [line]))
        elif not blocks or (not fence and _ANY_HEADING.match(line)):
            blocks.append([line])
        elif isinstance(blocks[-1], Entry):
            blocks[-1].lines.append(line)
        else:
            blocks[-1].append(line)
    blocks.unclosed = bool(fence)
    return blocks


def entries_of(blocks: list[Block]) -> list[Entry]:
    return [b for b in blocks if isinstance(b, Entry)]


def render(blocks: list[Block]) -> str:
    out: list[str] = []
    for b in blocks:
        out.extend(b.lines if isinstance(b, Entry) else b)
    return "\n".join(out) + "\n"


def write_text(path: Path, text: str) -> None:
    """Encode first (strict), then replace the file through a temp file in the same folder.

    Raises ``UnicodeEncodeError`` before anything on disk is touched. Bytes keep ``\n`` on Windows.
    """
    data = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def insert_entry(blocks: list[Block], entry: Entry) -> None:
    """Right after the last entry (before any free block that follows it).

    With no entry yet: before the first free block after the block of the first ``## `` heading.
    """
    at = max((i for i, b in enumerate(blocks) if isinstance(b, Entry)), default=-1) + 1
    if at == 0:
        if not blocks:
            blocks.append(["# Lessons"])
        first = next(
            (
                i
                for i, b in enumerate(blocks)
                if not isinstance(b, Entry) and _ANY_HEADING.match(b[0])
            ),
            None,
        )
        at = len(blocks) if first is None else first + 1
    prev = blocks[at - 1]
    lines = prev.lines if isinstance(prev, Entry) else prev
    if lines and lines[-1].strip():
        lines.append("")
    if at < len(blocks):
        entry.lines.append("")
    blocks.insert(at, entry)


def problems(entries: list[Entry]) -> list[str]:
    """One ``L<n>: ...`` line per fault."""
    found: list[str] = []
    numbers: dict[int, int] = {}
    causes: dict[str, int] = {}
    for e in entries:
        n = e.number
        numbers[n] = numbers.get(n, 0) + 1
        if numbers[n] == 2:
            found.append(f"L{n}: duplicate number")
        links = [x.strip() for x in (e.get("links") or "").split(",") if x.strip()]
        if not links or not all(_LINK.match(x) for x in links):
            found.append(f"L{n}: links must be #<n>, <owner>/<repo>#<n>, D<n> or https:// URLs")
        if not e.get("rule"):
            found.append(f"L{n}: empty rule")
        if not e.get("enforced by"):
            found.append(f"L{n}: empty enforced by")
        if e.status not in STATUSES:
            found.append(f"L{n}: unknown status {e.status!r}")
        if e.count < 1:
            found.append(f"L{n}: count must be a positive integer")
        if e.layer not in LAYERS:
            found.append(f"L{n}: unknown layer {e.layer!r} (one of {', '.join(LAYERS)})")
        cause = e.get("cause") or ""
        if not _SLUG.match(cause):
            found.append(f"L{n}: cause must be a kebab-case slug")
        elif cause in causes and causes[cause] != n:
            found.append(f"L{n}: duplicate cause {cause!r} (also L{causes[cause]})")
        else:
            causes.setdefault(cause, n)
    return found


class LedgerError(Exception):
    """The ledger cannot be located (a profile that exists but does not load)."""


def ledger_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    if not Path(profile.DEFAULT_PATH).is_file():
        return Path(".factory/LESSONS.md")
    prof, problems = profile.load_profile(profile.DEFAULT_PATH)
    if prof is None:
        raise LedgerError(
            "; ".join(
                f"{profile.DEFAULT_PATH}: {p.path + ': ' if p.path else ''}{p.message}"
                for p in problems
            )
        )
    return Path(prof.owner_files.decisions).parent / "LESSONS.md"


def _load(path: Path) -> Blocks:
    if not path.is_file():
        blocks = Blocks()
        blocks.append(["# Lessons"])
        return blocks
    return parse(path.read_text(encoding="utf-8-sig"))


def _locate(args: argparse.Namespace) -> Path | None:
    try:
        return ledger_path(args.file)
    except LedgerError as exc:
        print(f"lessons: {exc}")
        return None


def overlap(a: str, b: str) -> bool:
    """Layers overlap when one is factory, both are equal, or project meets a role."""
    return "factory" in (a, b) or a == b or (a == "project" and b in ROLES) or (
        b == "project" and a in ROLES
    )


_OPPOSITE_PREFIXES = ("never ", "do not ", "don't ")


def normalise_rule(rule: str) -> str:
    return " ".join(rule.lower().replace("’", "'").split()).rstrip(".,;:!? ")


def opposite(a: str, b: str) -> bool:
    """One normalised rule is the other with ``never``/``do not``/``don't`` in front, or with
    ``always`` replaced by ``never``."""
    a, b = normalise_rule(a), normalise_rule(b)
    for x, y in ((a, b), (b, a)):
        if any(x == p + y for p in _OPPOSITE_PREFIXES):
            return True
        if x.startswith("always "):
            rest = x[len("always ") :]
            if any(y == p + rest for p in _OPPOSITE_PREFIXES):
                return True
    return False


def _factory_path(args: argparse.Namespace) -> Path | None:
    """``--factory-file``, else the bundled ledger; an explicit ``--file`` alone means that ledger
    only (older callers pin its exact output), so then there is no default factory ledger."""
    if args.factory_file:
        return Path(args.factory_file)
    return None if args.file else BUNDLED


def factory_entries(path: Path) -> list[Entry]:
    """The ``layer: factory`` entries of a ledger file (none when it is missing)."""
    if not path.is_file():
        return []
    found = entries_of(parse(path.read_text(encoding="utf-8-sig")))
    return [e for e in found if e.layer == "factory"]


def line_of(e: Entry, factory: bool = False) -> str:
    mark = " [factory]" if factory else ""
    return (
        f"L{e.number}{mark} [{e.status}] {e.get('rule')} "
        f"(enforced by: {e.get('enforced by')}; seen {e.get('count')}x)"
    )


def _check(args: argparse.Namespace) -> int:
    path = _locate(args)
    if path is None:
        return 2
    if not path.is_file():
        print(f"no ledger at {path}: no lessons yet")
        return 0
    blocks = _load(path)
    found = problems(entries_of(blocks))
    if blocks.unclosed:
        found.append("unclosed code fence")
    for line in found:
        print(line)
    return 1 if found else 0


def _list(args: argparse.Namespace) -> int:
    if args.role and not args.orient:
        print("lessons: --role needs --orient")
        return 2
    path = _locate(args)
    if path is None:
        return 2
    blocks = _load(path)
    if blocks.unclosed:
        print("lessons: warning: unclosed code fence in the ledger", file=sys.stderr)
    entries = entries_of(blocks)
    if not args.orient:
        for e in entries:
            print(line_of(e))
        return 0
    live = [e for e in entries if e.status in ("open", "enforced")]
    own = [e for e in live if e.layer not in ROLES or e.layer == args.role]
    local_causes = {(e.get("cause") or "").strip().lower() for e in own}
    fpath = _factory_path(args)
    bundled: list[Entry] = []
    twins: list[Entry] = []
    if fpath and not (path.is_file() and fpath.resolve() == path.resolve()):
        found = [e for e in factory_entries(fpath) if e.status in ("open", "enforced")]
        hidden = {
            (e.get("cause") or "").strip().lower()
            for e in found
            if (e.get("cause") or "").strip().lower() in local_causes
        }
        bundled = [e for e in found if (e.get("cause") or "").strip().lower() not in hidden]
        # a local twin of a hidden bundled entry stands in the factory group, so the cap keeps it
        twins = [
            e
            for e in own
            if e.layer != "factory" and (e.get("cause") or "").strip().lower() in hidden
        ]

    def order(e: Entry) -> tuple[bool, int, int]:
        return (e.status != "open", -e.count, e.number)

    groups = [
        [e for e in own if e.layer == "factory"] + bundled + twins,
        [e for e in own if e.layer == args.role and args.role in ROLES and e not in twins],
        [e for e in own if e.layer not in ROLES and e.layer != "factory" and e not in twins],
    ]
    shown = [(e, g is groups[0] and e not in twins) for g in groups for e in sorted(g, key=order)]
    for e, factory in shown[: args.cap]:
        print(line_of(e, factory))
    if len(shown) > args.cap:
        print(f"... {len(shown) - args.cap} more: factory-tools lessons list")
    return 0


def _conflict(
    args: argparse.Namespace, cause: str, entries: list[Entry], factory_file: Path | None
) -> str | None:
    """The id of an overlapping live entry of another cause that this lesson contradicts."""
    others = [(e, "") for e in entries] + [
        (e, " [factory]") for e in (factory_entries(factory_file) if factory_file else [])
    ]
    for e, mark in others:
        if e.status not in ("open", "enforced", "verified"):
            continue
        if (e.get("cause") or "").strip().lower() == cause or not overlap(args.layer, e.layer):
            continue
        if args.about and e.get("about") == args.about:
            return f"L{e.number}{mark} (same about {args.about!r})"
        if opposite(args.rule, e.get("rule") or ""):
            return f"L{e.number}{mark} (opposite rule)"
    return None


def _add(args: argparse.Namespace) -> int:
    path = _locate(args)
    if path is None:
        return 2
    values = {
        "what": args.what,
        "title": args.title,
        "rule": args.rule,
        "cause": args.cause,
        "enforced-by": args.enforced_by,
        "root-cause": args.root_cause,
        "date": args.date or datetime.date.today().isoformat(),
        "layer": args.layer,
        "about": args.about or "",
    }
    for name, value in [*values.items(), *(("link", x) for x in args.link)]:
        if "".join(value.splitlines()) != value:
            print(f"lessons: --{name} must be a single line")
            return 2
    cause = args.cause.strip().lower()
    if not _SLUG.match(cause):
        print(f"lessons: --cause must be a kebab-case slug (a-z, 0-9, hyphens), got {args.cause!r}")
        return 2
    if args.layer not in LAYERS:
        print(f"lessons: --layer must be one of {', '.join(LAYERS)}, got {args.layer!r}")
        return 2
    if args.about is not None and not _SLUG.match(args.about):
        print(f"lessons: --about must be a kebab-case slug, got {args.about!r}")
        return 2
    bad = [x for x in args.link if "," in x or not _LINK.match(x.strip())]
    if bad:
        print(
            "lessons: --link must be #<n>, <owner>/<repo>#<n>, D<n> or https://, "
            f"without a comma, got {bad[0]!r}"
        )
        return 2
    blocks = _load(path)
    if blocks.unclosed:
        print(f"lessons: {path} has an unclosed code fence; close it first")
        return 2
    entries = entries_of(blocks)
    known = next((e for e in entries if (e.get("cause") or "").strip().lower() == cause), None)
    if known is None:
        for name in ("rule", "enforced-by"):
            if not values[name].strip():
                print(f"lessons: --{name} must not be blank")
                return 2
    if known is None:
        other = _conflict(args, cause, entries, _factory_path(args))
        if other:
            print(f"lessons: refused, conflicts with {other}")
            return 2
    links = [x.strip() for x in args.link]
    if known is not None:
        known.set("count", str(known.count + 1))
        old = [x.strip() for x in (known.get("links") or "").split(",") if x.strip()]
        new = [x for x in dict.fromkeys(links) if x not in old]
        known.set("cause", cause)
        known.set("links", ", ".join(old + new))
        if known.status in ("verified", "retired"):
            known.set("status", "open")
        message = f"L{known.number} recurred (count {known.count})"
    else:
        n = max((e.number for e in entries), default=0) + 1
        status = "open" if args.enforced_by == PROSE else "enforced"
        fields = [
            ("date", values["date"]),
            ("cause", cause),
            ("root cause", args.root_cause),
            ("what happened", args.what),
            ("links", ", ".join(dict.fromkeys(links))),
            ("rule", args.rule),
            ("enforced by", args.enforced_by),
            ("status", status),
            ("count", "1"),
            ("layer", args.layer),
            *([("about", args.about)] if args.about else []),
        ]
        head = f"## L{n} · {args.title}"
        insert_entry(blocks, Entry(n, [head, *(f"{k}: {v}" for k, v in fields)]))
        message = f"L{n} added ({status})"
    try:
        write_text(path, render(blocks))
    except UnicodeEncodeError:
        print("lessons: a value cannot be encoded as UTF-8; the ledger is unchanged")
        return 2
    print(message)
    return 0


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return n


def add_commands(groups: Any) -> None:
    g = groups.add_parser("lessons", help="the lessons ledger")
    cmds = g.add_subparsers(dest="command", required=True)
    file_help = "the ledger (default: beside the decisions file)"
    factory_help = "the factory ledger (default: the one bundled with the tools)"

    p = cmds.add_parser("check", help="validate the ledger")
    p.add_argument("--file", help=file_help)
    p.set_defaults(func=_check)
    p = cmds.add_parser("list", help="one line per lesson")
    p.add_argument("--file", help=file_help)
    p.add_argument("--orient", action="store_true", help="open and enforced lessons, capped")
    p.add_argument("--role", choices=ROLES, help="with --orient: add this role's lessons")
    p.add_argument("--factory-file", help=factory_help)
    p.add_argument("--cap", type=_positive, default=DEFAULT_CAP)
    p.set_defaults(func=_list)
    p = cmds.add_parser("add", help="add a lesson, or count a recurrence of its cause")
    p.add_argument("--file", help=file_help)
    p.add_argument("--cause", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--what", required=True)
    p.add_argument("--root-cause", required=True)
    p.add_argument("--rule", required=True)
    p.add_argument("--enforced-by", required=True)
    p.add_argument("--link", action="append", required=True)
    p.add_argument("--date", help="YYYY-MM-DD (default: today)")
    p.add_argument("--layer", default="project", help=f"one of {', '.join(LAYERS)}")
    p.add_argument("--about", help="a kebab-case subject key; two live lessons may not share one")
    p.add_argument("--factory-file", help=factory_help)
    p.set_defaults(func=_add)
