"""The lessons ledger (D73): ``add``, ``list`` and ``check`` over one Markdown file.

Entries are ``## L<n> · <title>`` headings followed by ``key: value`` lines. Everything else in the
file (the preamble, unknown keys, other text) is kept as it is.
"""

from __future__ import annotations

import argparse
import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory_tools import profile

STATUSES = ("open", "enforced", "verified", "retired")
PROSE = "prose only"
DEFAULT_CAP = 15
_HEADING = re.compile(r"^## L(\d+)\b")
_KEY = re.compile(r"^([a-z][a-z ]*?):[ \t]*(.*)$")
_LINK = re.compile(r"^(#\d+|[\w.-]+/[\w.-]+#\d+|D\d+|https://\S+)$")


@dataclass
class Entry:
    number: int
    lines: list[str] = field(default_factory=list)  # heading first, then the body, as read

    def get(self, key: str) -> str | None:
        for line in self.lines[1:]:
            m = _KEY.match(line)
            if m and m.group(1) == key:
                return m.group(2).strip()
        return None

    def set(self, key: str, value: str) -> None:
        for i, line in enumerate(self.lines[1:], 1):
            m = _KEY.match(line)
            if m and m.group(1) == key:
                self.lines[i] = f"{key}: {value}"
                return
        at = len(self.lines)
        while at > 1 and not self.lines[at - 1].strip():
            at -= 1
        self.lines.insert(at, f"{key}: {value}")

    @property
    def status(self) -> str:
        return self.get("status") or ""

    @property
    def count(self) -> int:
        try:
            return int(self.get("count") or "")
        except ValueError:
            return 0


def parse(text: str) -> tuple[list[str], list[Entry]]:
    """(preamble lines, entries). Text after an entry's last field belongs to that entry."""
    preamble: list[str] = []
    entries: list[Entry] = []
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            entries.append(Entry(int(m.group(1)), [line]))
        elif entries:
            entries[-1].lines.append(line)
        else:
            preamble.append(line)
    return preamble, entries


def render(preamble: list[str], entries: list[Entry]) -> str:
    out = list(preamble)
    for e in entries:
        while out and not out[-1].strip():
            out.pop()
        if out:
            out.append("")
        out.extend(e.lines)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out) + "\n"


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
        cause = e.get("cause")
        if cause:
            if cause in causes and causes[cause] != n:
                found.append(f"L{n}: duplicate cause {cause!r} (also L{causes[cause]})")
            causes.setdefault(cause, n)
    return found


def ledger_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    prof, _ = profile.load_profile(profile.DEFAULT_PATH)
    if prof is not None:
        return Path(prof.owner_files.decisions).parent / "LESSONS.md"
    return Path(".factory/LESSONS.md")


def _load(path: Path) -> tuple[list[str], list[Entry]]:
    if not path.is_file():
        return ["# Lessons"], []
    return parse(path.read_text(encoding="utf-8"))


def line_of(e: Entry) -> str:
    return (
        f"L{e.number} [{e.status}] {e.get('rule')} "
        f"(enforced by: {e.get('enforced by')}; seen {e.get('count')}x)"
    )


def _check(args: argparse.Namespace) -> int:
    path = ledger_path(args.file)
    if not path.is_file():
        print(f"no ledger at {path}: no lessons yet")
        return 0
    found = problems(_load(path)[1])
    for line in found:
        print(line)
    return 1 if found else 0


def _list(args: argparse.Namespace) -> int:
    entries = _load(ledger_path(args.file))[1]
    if not args.orient:
        for e in entries:
            print(line_of(e))
        return 0
    shown = [e for e in entries if e.status in ("open", "enforced")]
    shown.sort(key=lambda e: (e.status != "open", -e.count, e.number))
    for e in shown[: args.cap]:
        print(line_of(e))
    if len(shown) > args.cap:
        print(f"... {len(shown) - args.cap} more: factory-tools lessons list")
    return 0


def _add(args: argparse.Namespace) -> int:
    path = ledger_path(args.file)
    preamble, entries = _load(path)
    known = next((e for e in entries if e.get("cause") == args.cause), None)
    if known is not None:
        known.set("count", str(known.count + 1))
        old = known.get("links") or ""
        known.set("links", ", ".join([x for x in (old, *args.link) if x]))
        if known.status in ("verified", "retired"):
            known.set("status", "open")
        message = f"L{known.number} recurred (count {known.count})"
    else:
        n = max((e.number for e in entries), default=0) + 1
        status = "open" if args.enforced_by == PROSE else "enforced"
        fields = [
            ("date", args.date or datetime.date.today().isoformat()),
            ("cause", args.cause),
            ("root cause", args.root_cause),
            ("what happened", args.what),
            ("links", ", ".join(args.link)),
            ("rule", args.rule),
            ("enforced by", args.enforced_by),
            ("status", status),
            ("count", "1"),
        ]
        entries.append(Entry(n, [f"## L{n} · {args.title}", *(f"{k}: {v}" for k, v in fields)]))
        message = f"L{n} added ({status})"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(preamble, entries), encoding="utf-8")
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

    p = cmds.add_parser("check", help="validate the ledger")
    p.add_argument("--file", help=file_help)
    p.set_defaults(func=_check)
    p = cmds.add_parser("list", help="one line per lesson")
    p.add_argument("--file", help=file_help)
    p.add_argument("--orient", action="store_true", help="open and enforced lessons, capped")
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
    p.set_defaults(func=_add)
