"""``factory-tools pick``: the ready issues of every repository, best first.

Read-only. Leaves out claimed issues and issues with an open dependency. Order: incident p0,
p0, p1, p2, p3, no priority label; oldest first within a priority. With a profile `debt` block
(D118) the oldest ready debt issue moves up to just behind the p0 issues once K, the claims
since the last debt claim, reaches `every_nth_claim` - 1; without the block the order is as above.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from factory_tools import claim_hooks, claims, debt, profile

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
    "debt": debt.DEFAULT_LABEL,
}
# The keys of DEFAULT_LABELS (and of a profile's `labels`) that are not types, plus `done`,
# which the starter profile and docs/profile.md carry. A type is never looked up among them.
STATUS_KEYS = ("ready", "in-progress", "in-review", "needs-owner", "blocked", "done")
PRIORITY_KEYS = ("p0", "p1", "p2", "p3")
LIMIT = 200


def _rank(labels: set[str], names: dict[str, str] | None = None) -> int:
    names = names or DEFAULT_LABELS
    if names["p0"] in labels:
        return 0 if names["incident"] in labels else 1
    for n in (1, 2, 3):
        if names[f"p{n}"] in labels:
            return n + 1
    return NO_PRIORITY


def read_labels(profile_path: str | Path) -> dict[str, str]:
    """The `labels` map of the profile, read leniently (a profile that fails validation
    elsewhere still names its labels): only non-empty string values, {} when unreadable."""
    try:
        data = yaml.safe_load(Path(profile_path).read_text(encoding="utf-8"))
        given = data["labels"]
        return {k: v for k, v in given.items() if isinstance(v, str) and v}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
        return {}


def _label_names(profile_path: str) -> dict[str, str]:
    """The label names: `labels` of the profile over the defaults."""
    given = read_labels(profile_path)
    return {key: given.get(key, name) for key, name in DEFAULT_LABELS.items()}


def _debt_config(profile_path: str) -> profile.Debt | None:
    """The `debt` block of the profile, read leniently: None (budget off) when there is none,
    the file cannot be read, or the block is invalid (one warning line)."""
    try:
        data = yaml.safe_load(Path(profile_path).read_text(encoding="utf-8"))
        block = data["debt"]
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        return None
    got, problems = profile.parse_debt(block)
    if got is None:
        why = "; ".join(f"{p.path}: {p.message}" for p in problems)
        print(f"warning: invalid debt block ({why}); the debt budget is off", file=sys.stderr)
    return got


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
    budget: profile.Debt | None = None, status_hook: Callable[[str, int], bool] | None = None,
) -> tuple[list[str], list[str]]:
    """(output lines best first, repositories that could not be read). A caller that already
    read the claims passes `claim_rows` and the `failed` list of that read. With a `budget`,
    the oldest ready debt issue goes first once enough claims came since the last debt one."""
    label = names["ready"]
    failed = [] if failed is None else failed
    if claim_rows is None:
        claim_rows = claims.claimed(repos, run, failed)
    busy = {(r["repo"], r["number"]) for r in claim_rows}
    states: dict[tuple[str, int], bool] = {}
    rows: list[tuple[int, str, str, str | None]] = []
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
            if status_hook is not None and not status_hook(repo, i["number"]):
                continue
            rank = _rank(labels, names)
            prio = "-" if rank == NO_PRIORITY else "p0" if rank <= 1 else f"p{rank - 1}"
            line = f"{repo}#{i['number']}\t{prio}\t{i.get('title', '')}"
            title = i.get("title", "")
            is_debt = budget is not None and debt.is_debt(title, labels, names["debt"])
            rows.append((rank, i["createdAt"], line, f"{repo}#{i['number']}" if is_debt else None))
    ordered = sorted(rows, key=lambda r: (r[0], r[1]))
    if budget is not None:
        ordered = _with_budget(
            ordered, budget, [r for r in repos if r not in failed], claim_rows, names, run
        )
    return [r[2] for r in ordered], failed


def _with_budget(
    ordered: list[tuple[int, str, str, str | None]], budget: profile.Debt, repos: list[str],
    claim_rows: list[claims.Row], names: dict[str, str], run: claims.Run,
) -> list[tuple[int, str, str, str | None]]:
    first = min((r for r in ordered if r[3]), key=lambda r: r[1], default=None)
    if first is None or first[0] <= 1:  # nothing to take, or a p0 already leads
        return ordered
    try:
        k = debt.claims_since_debt(repos, claim_rows, names["debt"], run)
    except RuntimeError as exc:
        print(f"warning: {exc}; the debt budget is off", file=sys.stderr)
        return ordered
    if k < budget.every_nth_claim - 1:
        return ordered
    print(f"debt budget: {first[3]} goes first ({k} claims since the last debt claim)",
          file=sys.stderr)
    rest = [r for r in ordered if r is not first]
    lead = sum(1 for r in rest if r[0] <= 1)
    return rest[:lead] + [first] + rest[lead:]


def _status_hook(
    profile_path: str, repos_file: str | None = None, use_list: bool = True
) -> Callable[[str, int], bool] | None:
    """The `claim_hooks.status` of each repository's own profile as a check: exit 0 is free,
    exit 1 is taken, anything else is taken too, with one stderr line (fail closed)."""
    found: dict[str, tuple[str | None, Path | None]] = {}

    def free(repo: str, number: int) -> bool:
        if repo not in found:
            hooks, root = claim_hooks.hooks_of(repo, profile_path, repos_file, use_list)
            found[repo] = (hooks.get("status"), root)
        template, root = found[repo]
        if template is None or root is None:
            return True
        values = dict.fromkeys(claim_hooks.PLACEHOLDERS, "") | {"issue": str(number)}
        result = claim_hooks.run(template, values, root)
        if result not in (0, 1):
            print(
                f"claim hook status failed for {repo}#{number}: {claim_hooks.describe(result)}; "
                "left out", file=sys.stderr,
            )
        return result == 0

    return free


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
    names, budget = _label_names(args.profile), _debt_config(args.profile)
    hook = _status_hook(args.profile, args.repos_file, not args.repo)
    lines, failed = pick(repos, names, budget=budget, status_hook=hook)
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
