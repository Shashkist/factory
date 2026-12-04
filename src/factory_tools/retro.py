"""``factory-tools retro due``: is a retrospective due for a repository (spec section 20).

Read-only. "Since the last retro" is measured from files (CI checks out with depth 1): the newest
report marked ``status: complete`` in the retros folder beside the decisions file.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from factory_tools import profile as profile_mod

_REPORT = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.md$")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class NoVerdict(Exception):
    pass


def _reports(folder: Path) -> list[tuple[date, int, Path]]:
    out = []
    for f in folder.glob("*.md") if folder.is_dir() else []:
        m = _REPORT.match(f.name)
        if m:
            try:
                out.append((date.fromisoformat(m.group(1)), int(m.group(2) or 1), f))
            except ValueError:
                continue
    return sorted(out)


def status_of(lines: list[str]) -> str | None:
    """The ``status:`` word in the first 15 lines of a report, lower case."""
    for line in lines[:15]:
        m = re.match(r"\s*status:\s*(\w+)", line)
        if m:
            return m.group(1).lower()
    return None


def _status(path: Path) -> str | None:
    try:
        return status_of(path.read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError):
        return None


def _closed_dates(repo: str, since: date) -> list[date]:
    cmd = ["gh", "issue", "list", "-R", repo, "--state", "closed",
           "--search", f"closed:>={since.isoformat()}", "--limit", "1000",
           "--json", "number,closedAt"]  # fmt: skip
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise NoVerdict((r.stderr or "gh failed").strip())
        items: Any = json.loads(r.stdout or "[]")
        if not isinstance(items, list):
            raise NoVerdict(f"gh issue list gave {type(items).__name__}, not a list")
        bad = [i for i in items if not (isinstance(i, dict) and isinstance(i.get("closedAt"), str))]
        if bad:
            raise NoVerdict(f"gh issue list gave {len(bad)} entries without a closedAt date")
        return [date.fromisoformat(i["closedAt"][:10]) for i in items]
    except (OSError, ValueError, TypeError) as exc:
        raise NoVerdict(f"gh issue list failed: {exc}") from exc


def _readme_date(readme: Path) -> date | None:
    try:
        found = _DATE.search(readme.read_text(encoding="utf-8"))
        return date.fromisoformat(found.group(0)) if found else None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise NoVerdict(f"{readme}: no readable start date ({exc})") from exc


def last_retro_date(folder: Path) -> date | None:
    """The date of the newest complete report, else the start date of README.md, else None."""
    complete = [r for r in _reports(folder) if _status(r[2]) == "complete"]
    if complete:
        return complete[-1][0]
    readme = folder / "README.md"
    if not readme.exists():
        return None
    start = _readme_date(readme)
    if start is None:
        raise NoVerdict(f"{readme} holds no YYYY-MM-DD start date")
    return start


def decide(
    repo: str,
    prof: profile_mod.ShippingProfile | None,
    today: date,
    root: Path = Path("."),
) -> tuple[bool, str]:
    cfg = prof.retro if prof else profile_mod.Retro()
    if cfg.off:
        return False, "retro is off in the profile"
    decisions = prof.owner_files.decisions if prof else profile_mod.OwnerFiles().decisions
    folder = root / Path(decisions).parent / "retros"
    reports = _reports(folder)
    if reports and _status(reports[-1][2]) == "unfinished":
        name = reports[-1][2].name
        return True, f"due: the newest retro report ({name}) is unfinished; resume it"
    since = last_retro_date(folder)
    if since is None:
        return True, "due: no retro has run yet"
    closed = sum(1 for d in _closed_dates(repo, since) if d >= since)
    days = (today - since).days
    reason = f"{closed} issues closed and {days} days since the last retro ({since})"
    if closed >= cfg.every_issues:
        return True, f"due: {reason}; limit {cfg.every_issues} issues"
    if days >= cfg.every_days:
        return True, f"due: {reason}; limit {cfg.every_days} days"
    return False, f"not due: {reason}; limits {cfg.every_issues} issues, {cfg.every_days} days"


def _iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None


def load_context(
    profile: str,
) -> tuple[profile_mod.ShippingProfile | None, Path, list[str]]:
    """The profile (None when the file is missing), the repository root, the profile problems."""
    path = Path(profile)
    resolved = path.resolve()
    root = resolved.parent.parent if resolved.parent.name == ".factory" else Path.cwd()
    if not path.is_file():
        return None, root, []
    prof, problems = profile_mod.load_profile(path)
    return prof, root, [f"{path}: {p.path or '(file)'}: {p.message}" for p in problems]


def run_command(args: Any) -> int:
    today = args.today or datetime.now(UTC).date()
    prof, root, problems = load_context(args.profile)
    if problems:
        for p in problems:
            print(p, file=sys.stderr)
        return 4
    try:
        due, why = decide(args.repo, prof, today, root)
    except NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    print(why)
    return 0 if due else 1


def add_commands(groups: Any) -> None:
    g = groups.add_parser("retro", help="the retrospective trigger")
    cmds = g.add_subparsers(dest="command", required=True)
    d = cmds.add_parser("due", help="exit 0 when a retro is due, 1 when not, 4 without a verdict")
    d.add_argument("--repo", required=True, help="owner/name")
    d.add_argument("--profile", default=profile_mod.DEFAULT_PATH)
    d.add_argument(
        "--today", type=_iso_date, help="YYYY-MM-DD, replaces the clock (default: today, UTC)"
    )
    d.set_defaults(func=run_command)
    from factory_tools import retro_collect  # imports this module

    retro_collect.add_parser(cmds)
    from factory_tools import retro_report

    retro_report.add_parsers(cmds)
    from factory_tools import retro_security

    retro_security.add_parser(cmds)
    from factory_tools import retro_drift

    retro_drift.add_parser(cmds)
