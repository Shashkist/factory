"""``factory-tools retro due``: is a retrospective due for a repository (spec section 20).

Read-only. "Since the last retro" is measured from files (CI checks out with depth 1): the newest
report marked ``status: complete`` in the retros folder beside the decisions file.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from factory_tools import profile as profile_mod
from factory_tools import progress

_REPORT = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.md$")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})", re.ASCII
)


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


def closed_date(value: str) -> date | None:
    """The UTC date of a whole ISO 8601 timestamp with ``Z`` or an offset, else None."""
    if not _TIMESTAMP.fullmatch(value):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(UTC).date()
    except (ValueError, OverflowError):
        return None


def _gh_failure(code: int, stderr: str | None) -> str:
    """A fixed phrase with the exit code and the first stderr line, scrubbed and capped."""
    lines = (stderr or "").strip().splitlines()
    first = progress.clean(lines[0], 80) if lines else ""
    return f"gh issue list failed with exit code {code}" + (f": {first}" if first else "")


def _closed_dates(repo: str, since: date) -> list[date]:
    cmd = ["gh", "issue", "list", "-R", repo, "--state", "closed",
           "--search", f"closed:>={since.isoformat()}", "--limit", "1000",
           "--json", "number,closedAt"]  # fmt: skip
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise NoVerdict(_gh_failure(r.returncode, r.stderr))
        if not r.stdout.strip():
            raise NoVerdict("gh issue list gave an empty reply")
        items: Any = json.loads(r.stdout)
        if not isinstance(items, list):
            raise NoVerdict(f"gh issue list gave {type(items).__name__}, not a list")
        bad = [i for i in items if not (isinstance(i, dict) and isinstance(i.get("closedAt"), str))]
        if bad:
            raise NoVerdict(f"gh issue list gave {len(bad)} entries without a closedAt date")
        days = [closed_date(i["closedAt"]) for i in items]
        unparsed = sum(1 for d in days if d is None)
        if unparsed:
            raise NoVerdict(
                f"gh issue list gave {unparsed} entries with a closedAt that is not a timestamp")
        return [d for d in days if d is not None]
    except RecursionError:
        raise NoVerdict("gh issue list gave JSON nested too deeply") from None
    except json.JSONDecodeError:
        raise NoVerdict("gh issue list gave a reply that is not JSON") from None
    except (OSError, ValueError, TypeError) as exc:
        raise NoVerdict(f"gh issue list failed: {type(exc).__name__}") from exc


def _readme_date(readme: Path, label: str) -> date | None:
    try:
        found = _DATE.search(readme.read_text(encoding="utf-8"))
        return date.fromisoformat(found.group(0)) if found else None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise NoVerdict(f"{label}: no readable start date ({type(exc).__name__})") from exc


def readme_label(decisions: str) -> str:
    """The README named relative to the repository root, never by an absolute path."""
    return posixpath.normpath((Path(decisions).parent / "retros" / "README.md").as_posix())


def last_retro_date(folder: Path, label: str) -> date | None:
    """The date of the newest complete report, else the start date of README.md, else None."""
    complete = [r for r in _reports(folder) if _status(r[2]) == "complete"]
    if complete:
        return complete[-1][0]
    readme = folder / "README.md"
    if not readme.exists():
        return None
    start = _readme_date(readme, label)
    if start is None:
        raise NoVerdict(f"{label} holds no YYYY-MM-DD start date")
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
    since = last_retro_date(folder, readme_label(decisions))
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
    label = profile_label(resolved, root)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        # The reason by class only: the message of an OSError repeats the path (D160).
        return None, root, [f"{label}: (file): cannot read the file ({type(exc).__name__})"]
    prof, problems = profile_mod.load_profile_text(text)
    return prof, root, [f"{label}: {p.path or '(file)'}: {p.message}" for p in problems]


def profile_label(resolved: Path, root: Path) -> str:
    """The profile named relative to the repository root when it lies under it, else by its
    file name only; never an absolute path, never `..` (D160)."""
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return resolved.name


def run_command(args: Any) -> int:
    today = args.today or datetime.now(UTC).date()
    try:
        prof, root, problems = load_context(args.profile)
        if problems:
            for p in problems:
                print(p, file=sys.stderr)
            return 4
        due, why = decide(args.repo, prof, today, root)
    except NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    except OSError as exc:  # D161: a stat or read error never prints a path, never exits 1
        name = type(exc).__name__
        print(f"no verdict: cannot read the profile or the retros folder ({name})", file=sys.stderr)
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
