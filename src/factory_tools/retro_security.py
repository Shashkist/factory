"""``factory-tools retro security``: the security pass of a retrospective (spec section 20, item 6).

Offline and read-only: reads the commits of a window with ``git`` (never ``gh``), an optional
dependency audit and an optional guard log. Writes no file. A secret is reported by file, line and
rule only: never the value, a part of it or a hash.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_WORKFLOW = re.compile(r"^\.github/workflows/[^/]+\.ya?ml$")
_SECRET_RULES = (
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36}")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
_PERM_ALL = re.compile(r"^\s*permissions:\s*write-all\b")
_PERM_SCOPE = re.compile(r"^\s*([A-Za-z][\w-]*):\s*write\s*(?:#.*)?$")
_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([\w.-]+/[\w.-]+(?:/[^\s@'\"]*)?)@([^\s'\"#]+)")
_PRT = re.compile(r"\bpull_request_target\b")
_SECRET_REF = re.compile(r"\$\{\{\s*secrets\.([A-Za-z0-9_]+)\s*\}\}")
_SHA = re.compile(r"[0-9a-f]{40}")
_BUILTIN_SECRETS = {"GITHUB_TOKEN"}
_VULNERABILITIES = {"secret", "dependency"}


class NoVerdict(Exception):
    pass


def _git(*args: str) -> str:
    cmd = ["git", "-c", "core.quotepath=off", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        lines = (r.stderr or "git failed").strip().splitlines()
        raise NoVerdict(lines[-1] if lines else "git failed")
    return r.stdout


def _window(since: str) -> tuple[list[str], str | None, date]:
    """The commits (oldest first), the base ref for the start-of-range files, the start date."""
    if _DATE.fullmatch(since):
        try:
            start = date.fromisoformat(since)
        except ValueError as exc:
            raise NoVerdict(f"bad date {since}") from exc
        floor = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp())
        rows = _git("log", "--no-merges", "--reverse", "--format=%H %ct", "HEAD").splitlines()
        hist = [r.split() for r in rows if r.strip()]
        shas = [h[0] for h in hist if int(h[1]) >= floor]
        base = None
        if shas:
            r = subprocess.run(
                ["git", "rev-parse", "--verify", "-q", shas[0] + "^"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )  # fmt: skip
            base = r.stdout.strip() if r.returncode == 0 else None
        return shas, base, start
    try:
        _git("rev-parse", "--verify", "-q", since + "^{commit}")
    except NoVerdict as exc:
        raise NoVerdict(f"unknown ref {since}") from exc
    shas = _git("rev-list", "--no-merges", "--reverse", f"{since}..HEAD").split()
    stamp = _git("show", "-s", "--format=%cI", since + "^{commit}").strip()
    return shas, since, datetime.fromisoformat(stamp).astimezone(UTC).date()


def added_lines(diff: str) -> Iterator[tuple[str, int, str]]:
    """``(file, line number, text)`` of every added line of a ``-U0`` diff."""
    path: str | None = None
    old_rem = new_rem = new_no = 0
    for raw in diff.splitlines():
        if old_rem > 0 or new_rem > 0:
            if raw.startswith("+"):
                if path:
                    yield path, new_no, raw[1:]
                new_no += 1
                new_rem -= 1
            elif raw.startswith("-"):
                old_rem -= 1
            elif raw.startswith(" "):
                new_no += 1
                new_rem -= 1
                old_rem -= 1
            continue
        if raw.startswith("+++ "):
            path = None if raw.endswith("/dev/null") else raw[6:]
        m = _HUNK.match(raw)
        if m:
            old_rem = int(m.group(1) or 1)
            new_no = int(m.group(2))
            new_rem = int(m.group(3) or 1)


def secret_rule(text: str) -> str | None:
    for rule, rx in _SECRET_RULES:
        if rx.search(text):
            return rule
    return None


def action_rule(text: str) -> str | None:
    """``owner/repo@x`` for a ``uses:`` line whose ref is not a 40 hex commit, else None."""
    m = _USES.match(text)
    if m and not _SHA.fullmatch(m.group(2)):
        return f"{m.group(1)}@{m.group(2)}"
    return None


def permission_rule(text: str, context: list[str] | None) -> str | None:
    """``write-all`` or ``<scope>-write``; the scope form needs a ``permissions:`` parent.

    ``context`` is the lines of the file above the added one, nearest last.
    """
    if _PERM_ALL.match(text):
        return "write-all"
    m = _PERM_SCOPE.match(text)
    if not m or context is None:
        return None
    indent = len(text) - len(text.lstrip())
    for above in reversed(context):
        if not above.strip():
            continue
        if len(above) - len(above.lstrip()) < indent:
            return f"{m.group(1)}-write" if above.strip().startswith("permissions:") else None
    return None


def new_secret_refs(text: str, known: set[str]) -> list[str]:
    return [n for n in _SECRET_REF.findall(text) if n not in known and n not in _BUILTIN_SECRETS]


def _base_secret_names(base: str | None) -> set[str]:
    if not base:
        return set()
    r = subprocess.run(
        ["git", "grep", "-h", "-o", "-E", r"secrets\.[A-Za-z0-9_]+", base, "--",
         ".github/workflows"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )  # fmt: skip
    return {x.split(".", 1)[1] for x in r.stdout.split()}


def scan_commits(shas: list[str], base: str | None) -> list[str]:
    known = _base_secret_names(base)
    found: list[str] = []
    for sha in shas:
        diff = _git("show", "--format=", "-p", "-U0", "--no-color", "--no-ext-diff",
                    "--no-renames", sha)  # fmt: skip
        files: dict[str, list[str]] = {}
        for path, no, text in added_lines(diff):
            at = f"{path}:{no}"
            rule = secret_rule(text)
            if rule:
                found.append(f"secret {at} {rule}")
            if not _WORKFLOW.match(path):
                continue
            if path not in files:
                files[path] = _git("show", f"{sha}:{path}").splitlines()
            perm = permission_rule(text, files[path][: no - 1])
            if perm:
                found.append(f"workflow-permissions {at} {perm}")
            act = action_rule(text)
            if act:
                found.append(f"unpinned-action {at} {act}")
            if _PRT.search(text.split("#", 1)[0]):
                found.append(f"pull-request-target {at} pull_request_target")
            for name in new_secret_refs(text, known):
                found.append(f"new-secret-ref {at} {name}")
    return list(dict.fromkeys(found))


def read_audit(path: str) -> list[str]:
    """``dependency <package> <vuln id>`` per vulnerability; descriptions are never read out."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        deps = data["dependencies"]
        out = []
        for dep in deps:
            for vuln in dep.get("vulns") or []:
                out.append(f"dependency {_word(dep['name'])} {_word(vuln['id'])}")
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise NoVerdict(f"{path}: not a readable audit ({type(exc).__name__})") from exc


def read_guard_denials(path: str, start: date) -> Counter[str]:
    """Denials per rule whose ``at`` date is on or after ``start``; bad lines are ignored."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise NoVerdict(f"{path}: not readable ({type(exc).__name__})") from exc
    counts: Counter[str] = Counter()
    for line in text.splitlines():
        try:
            rec: Any = json.loads(line)
            if rec["decision"] != "deny" or date.fromisoformat(str(rec["at"])[:10]) < start:
                continue
            counts[_word(rec["rule"])] += 1
        except (ValueError, KeyError, TypeError):
            continue
    return counts


def _word(value: Any) -> str:
    return re.sub(r"\s+", "_", str(value).strip()) or "_"


def route(finding: str, visibility: str) -> str:
    kind = finding.split(" ", 1)[0]
    where = "advisory-draft" if visibility == "public" and kind in _VULNERABILITIES else "issue"
    return f"route {where} {finding}"


def run_command(args: Any) -> int:
    try:
        shas, base, start = _window(args.since)
        findings = scan_commits(shas, base)
        if args.audit:
            findings += read_audit(args.audit)
        guard: list[str] = []
        if args.guard_log:
            name = Path(args.guard_log).name
            counts = read_guard_denials(args.guard_log, start)
            guard = [f"guard-denial {name} {r} count={n}" for r, n in sorted(counts.items())]
            guard.append(f"guard-denials total={sum(counts.values())}")
    except NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    out = [*findings, *guard, *(route(f, args.visibility) for f in findings)]
    sys.stdout.buffer.write(("\n".join(out) + "\n" if out else "").encode("utf-8"))
    return 0


def add_parser(cmds: Any) -> None:
    s = cmds.add_parser("security", help="security findings of a window (offline, read-only)")
    s.add_argument("--since", required=True, help="a git ref or YYYY-MM-DD")
    s.add_argument("--visibility", choices=("public", "private"), default="public")
    s.add_argument("--audit", help="pip-audit JSON file")
    s.add_argument("--guard-log", help="JSON lines file of guard decisions")
    s.set_defaults(func=run_command)
