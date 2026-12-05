"""`factory-tools plan check` (D129): source tags in a design, requirement coverage."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

DEFAULT_DESIGN = "docs/design.md"
_ITEM = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(.*\S)\s*$")
_TAG = re.compile(r"\[source: (?:user|assumption|README|code map|spec §\d+|file [^\]\s][^\]]*)\]")
_REQ = re.compile(r"R(\d+):")
_CITE = re.compile(r"^\s*Design:(.*)$", re.MULTILINE)
_ID = re.compile(r"\bR\d+\b")


def check_design(text: str, path: str) -> tuple[list[str], list[str]]:
    """(gap lines for untagged claims, requirement ids `R<n>` in file order)."""
    gaps: list[str] = []
    reqs: list[str] = []
    fenced = False
    for no, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        item = None if fenced else _ITEM.match(line)
        if not item:
            continue
        body = item.group(1)
        if not _TAG.search(line):
            gaps.append(f"{path}:{no}: untagged claim: {body}")
        req = _REQ.match(body)
        if req:
            reqs.append(f"R{req.group(1)}")
    return gaps, reqs


def check_issues(reqs: list[str], issues: list[dict[str, Any]]) -> list[str]:
    """Gap lines: issues citing nothing or unknown ids, then requirements nobody cites."""
    gaps: list[str] = []
    covered: set[str] = set()
    for issue in issues:
        num = issue.get("number")
        ids = [i for m in _CITE.finditer(str(issue.get("body") or "")) for i in _ID.findall(m[1])]
        if not ids:
            gaps.append(f"issue #{num} cites no design section")
        for i in dict.fromkeys(ids):
            if i in reqs:
                covered.add(i)
            else:
                gaps.append(f"issue #{num} cites unknown requirement {i}")
    gaps += [f"uncovered requirement {r}" for r in reqs if r not in covered]
    return gaps


def run(args: argparse.Namespace) -> int:
    path = Path(args.design)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        print(f"cannot read the design: {args.design}")
        return 2
    gaps, reqs = check_design(text, args.design)
    if args.issues:
        try:
            issues = json.loads(Path(args.issues).read_text(encoding="utf-8"))
            if not isinstance(issues, list) or not all(isinstance(i, dict) for i in issues):
                raise ValueError("not a list of issues")
        except (OSError, ValueError):
            print(f"cannot read the issues: {args.issues}")
            return 2
        gaps += check_issues(reqs, issues)
    for gap in gaps:
        print(gap)
    return 1 if gaps else 0


def add_commands(groups: Any) -> None:
    plan = groups.add_parser("plan", help="checks on the design and the plan")
    cmds = plan.add_subparsers(dest="command", required=True)
    chk = cmds.add_parser("check", help="source tags in the design, requirement coverage")
    chk.add_argument("--design", default=DEFAULT_DESIGN, help="(default: %(default)s)")
    chk.add_argument("--issues", help="JSON list of {number, title, body} (gh issue list --json)")
    chk.set_defaults(func=run)
