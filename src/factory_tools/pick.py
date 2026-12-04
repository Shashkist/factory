"""``factory-tools pick``: the ready issues of every repository, best first.

Read-only. Leaves out claimed issues and issues with an open dependency. Order: incident p0,
p0, p1, p2, p3, no priority label; oldest first within a priority.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from factory_tools import claims, profile

READY = "status:ready"
NO_PRIORITY = 5

# "Depends on" counts at the start of a line, list item or bold text, or of a sentence;
# prose such as "no longer depends on #12" does not.
_DEPENDS = re.compile(
    r"(?:^[ \t]*(?:[-*+][ \t]+(?:\[[ xX]\][ \t]+)?)?\**[ \t]*|[.!?;][ \t]+)"
    r"depends on\b[\s*:]*([^\n]*)",
    re.IGNORECASE | re.MULTILINE,
)
_SENTENCE_END = re.compile(r"[.;](?:\s|$)|;")
_URL = r"https?://(?:www\.)?github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)"
_LINK = re.compile(r"\[[^\]]*\]\(([^)]*)\)")
_REF = re.compile(rf"{_URL}|(?:([\w.-]+/[\w.-]+))?#(\d+)")


def parse_depends(body: str, repo: str) -> list[tuple[str, int]]:
    """References after `Depends on`, in order, without duplicates; `none` is none."""
    out: list[tuple[str, int]] = []
    for line in _DEPENDS.findall(body or ""):
        line = _LINK.sub(r"\1", line)
        line = _SENTENCE_END.split(line, maxsplit=1)[0]
        if line.strip().lower().startswith("none"):
            continue
        for u_repo, u_n, other, number in _REF.findall(line):
            ref = (u_repo or other or repo, int(u_n or number))
            if ref not in out:
                out.append(ref)
    return out


DEFAULT_LABELS = {
    "ready": READY,
    "in-progress": "status:in-progress",
    "in-review": "status:in-review",
    "needs-owner": "status:needs-owner",
    "blocked": "status:blocked",
    "p0": "priority:p0",
    "p1": "priority:p1",
    "p2": "priority:p2",
    "p3": "priority:p3",
    "incident": "type:incident",
}
LIMIT = 200


def _rank(labels: set[str], names: dict[str, str] | None = None) -> int:
    names = names or DEFAULT_LABELS
    if names["p0"] in labels:
        return 0 if names["incident"] in labels else 1
    for n in (1, 2, 3):
        if names[f"p{n}"] in labels:
            return n + 1
    return NO_PRIORITY


def _label_names(profile_path: str) -> dict[str, str]:
    """The label names: `labels` of the profile over the defaults. Read leniently, so a
    profile that fails validation elsewhere still names its labels."""
    names = dict(DEFAULT_LABELS)
    try:
        data = yaml.safe_load(Path(profile_path).read_text(encoding="utf-8"))
        given = data["labels"]
        for key in names:
            if isinstance(given.get(key), str) and given[key]:
                names[key] = given[key]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        pass
    return names


def _dep_open(
    ref: tuple[str, int], known: list[str], states: dict[tuple[str, int], bool], run: claims.Run
) -> bool:
    repo = next((k for k in known if k.lower() == ref[0].lower()), ref[0])
    key = (repo, ref[1])
    if key not in states:
        try:
            view = json.loads(run(["issue", "view", str(ref[1]), "-R", repo, "--json", "state"]))
            states[key] = str(view["state"]).lower() == "open"
        except (RuntimeError, ValueError, KeyError):
            print(f"warning: cannot read {repo}#{ref[1]}; treated as open", file=sys.stderr)
            states[key] = True
    return states[key]


def pick(
    repos: list[str], names: dict[str, str], run: claims.Run = claims._run,
    claim_rows: list[claims.Row] | None = None, failed: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """(output lines best first, repositories that could not be read). A caller that already
    read the claims passes `claim_rows` and the `failed` list of that read."""
    label = names["ready"]
    failed = [] if failed is None else failed
    if claim_rows is None:
        claim_rows = claims.claimed(repos, run, failed)
    busy = {(r["repo"], r["number"]) for r in claim_rows}
    states: dict[tuple[str, int], bool] = {}
    rows: list[tuple[int, str, str]] = []
    for repo in repos:
        if repo in failed:  # unknown claims are not "none claimed"
            continue
        try:
            issues: list[dict[str, Any]] = json.loads(
                run([
                    "issue", "list", "-R", repo, "--state", "open", "--limit", str(LIMIT),
                    "--label", label, "--json", "number,title,labels,createdAt,body",
                ])
            )
        except (RuntimeError, ValueError):
            failed.append(repo)
            continue
        if len(issues) >= LIMIT:
            print(f"warning: {repo} returned {LIMIT} issues; the list may be cut", file=sys.stderr)
        for i in issues:
            labels = {lab["name"] for lab in i.get("labels", [])}
            if label not in labels or (repo, i["number"]) in busy:
                continue
            deps = parse_depends(i.get("body") or "", repo)
            if any(_dep_open(d, repos, states, run) for d in deps):
                continue
            rank = _rank(labels, names)
            prio = "-" if rank == NO_PRIORITY else "p0" if rank <= 1 else f"p{rank - 1}"
            line = f"{repo}#{i['number']}\t{prio}\t{i.get('title', '')}"
            rows.append((rank, i["createdAt"], line))
    return [r[2] for r in sorted(rows, key=lambda r: (r[0], r[1]))], failed


def _positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return n


def run_command(args: argparse.Namespace) -> int:
    repos = args.repo
    if not repos:
        path = Path(args.repos_file) if args.repos_file else None
        repos = claims.read_repos(path, "")[0]
    if not repos:
        print("no repository: pass --repo owner/name", file=sys.stderr)
        return 1
    lines, failed = pick(repos, _label_names(args.profile))
    for line in lines[: args.limit]:
        print(line)
    for repo in failed:
        print(f"cannot read {repo}", file=sys.stderr)
    return 1 if failed else 0


def add_commands(groups: Any) -> None:
    p = groups.add_parser("pick", help="the ready issues of every repository, best first")
    p.add_argument("--repo", action="append", help="owner/name; repeatable (default: repos.yaml)")
    p.add_argument("--profile", default=profile.DEFAULT_PATH)
    p.add_argument("--repos-file", help="repositories list (- repo: owner/name)")
    p.add_argument("--limit", type=_positive, help="print only the first N lines")
    p.set_defaults(func=run_command)
