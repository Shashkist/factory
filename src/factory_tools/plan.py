"""`factory-tools plan check` (D129): source tags in a design, requirement coverage."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

DEFAULT_DESIGN = "docs/design.md"
_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
_TAG = re.compile(r"\[source: (?:user|assumption|README|code map|spec §\d+|file [^\]\s][^\]]*)\]")
_REQ = re.compile(r"R(\d+):")
_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CITE_LINE = re.compile(r"^\s*Design:")
_CITE = re.compile(r"Design: (R\d+(?:, R\d+)*)\s*$")
_ID = re.compile(r"R\d+")


def _prose(text: str) -> tuple[list[tuple[int, str]], int | None]:
    """(number, line) of every line outside fenced code (CommonMark fences), and the line
    where a fence that never closes starts (it runs to the end of the text)."""
    lines: list[tuple[int, str]] = []
    fence = ""
    opened = 0
    for no, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if fence:
            close = re.match(r"^ {0,3}(" + re.escape(fence[0]) + r"+)[ \t]*$", line)
            if close and len(close.group(1)) >= len(fence):
                fence = ""
            continue
        opener = _OPEN.match(line)
        if opener and not (opener.group(1)[0] == "`" and "`" in opener.group(2)):
            fence, opened = opener.group(1), no
            continue
        lines.append((no, line))
    return lines, (opened if fence else None)


def check_design(text: str, path: str) -> tuple[list[str], list[str]]:
    """(gap lines for the design's own rules, requirement ids `R<n>` in file order)."""
    gaps: list[str] = []
    reqs: list[str] = []
    lines, unclosed = _prose(text)
    for no, line in lines:
        item = _ITEM.match(line)
        if not item:
            continue
        body = item.group(1)
        if not _TAG.search(line):
            gaps.append(f"{path}:{no}: untagged claim: {body}")
        req = _REQ.match(body)
        if req:
            rid = f"R{req.group(1)}"
            if rid in reqs:
                gaps.append(f"duplicate requirement {rid}")
            else:
                reqs.append(rid)
    if unclosed:
        gaps.append(f"{path}:{unclosed}: unclosed fence")
    return gaps, reqs


def _cited(body: str) -> tuple[list[str], bool, bool]:
    """(ids on the first `Design:` line if well formed, whether a `Design:` line is malformed or
    repeated, whether the body has any `Design:` line)."""
    found = [line for _, line in _prose(body)[0] if _CITE_LINE.match(line)]
    ids: list[str] = []
    if found and (m := _CITE.fullmatch(found[0])):
        ids = _ID.findall(m[1])
    return ids, len(found) > 1 or (bool(found) and not ids), bool(found)


def check_issues(reqs: list[str], issues: list[dict[str, Any]]) -> list[str]:
    """Gap lines: issues citing nothing, badly or unknown ids, then requirements nobody cites."""
    gaps: list[str] = []
    covered: set[str] = set()
    for issue in issues:
        num = issue.get("number")
        if not isinstance(num, int) or isinstance(num, bool):
            gaps.append("issue without a number")
            continue
        ids, bad, has_line = _cited(str(issue.get("body") or ""))
        if bad:
            gaps.append(f"issue #{num} has a malformed Design line")
        elif not has_line:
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
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        print(f"cannot read the design: {args.design}")
        return 2
    if args.issues is not None and not args.issues:
        print("--issues needs the path of a JSON file")
        return 2
    gaps, reqs = check_design(text, args.design)
    if args.issues:
        try:
            issues = json.loads(Path(args.issues).read_text(encoding="utf-8-sig"))
            if not isinstance(issues, list) or not all(isinstance(i, dict) for i in issues):
                raise ValueError("not a list of issues")
        except (OSError, ValueError, RecursionError):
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
