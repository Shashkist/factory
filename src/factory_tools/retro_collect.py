"""``factory-tools retro collect``: the deterministic facts of a retrospective (spec section 20).

Read-only: ``gh`` reads (issue, pr and run lists and views, issue events), the progress file and
the repository. Writes ``retro-facts.json`` and ``retro-facts.md`` into ``--out`` and nothing else.
"""

from __future__ import annotations

import json
import operator
import os
import re
import statistics
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from factory_tools import debt as debt_mod
from factory_tools import pick, progress, retro
from factory_tools import profile as profile_mod

JSON_NAME = "retro-facts.json"
MD_NAME = "retro-facts.md"
CLAIM_MARKER = "pulsesign-issue-claim"
NEEDS_OWNER = "status:needs-owner"
LIMIT = "1000"
POOL = 8
JOB_RUNS = 50
_SCRUB = re.compile(
    r"(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{6,}|github_pat_[A-Za-z0-9_]{6,}"
    r"|sk-[A-Za-z0-9_-]{6,}|AKIA[0-9A-Z]{8,}|xox[a-z]-[A-Za-z0-9-]{6,}"
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_OPS: dict[str, Callable[[float, float], bool]] = {
    "<": operator.lt, "<=": operator.le, ">": operator.gt,
    ">=": operator.ge, "==": operator.eq, "!=": operator.ne,
}  # fmt: skip
_ACTION = re.compile(r"Verify by:\s*(\S+)\s*(<=|>=|==|!=|<|>)\s*(-?\d+(?:\.\d+)?)")


# ``owner/name#n`` at the start of a token: a malformed owner or name (``owner#5``, ``a/b/c#5``,
# ``--help/x#6``, ``x@o/n#5``, ``a:b/c#5``) is no repository
_REF = re.compile(r"(?<![^\s(\[])([A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*)#(\d+)")
_BARE = re.compile(r"(?<![\w/.-])#(\d+)")
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*$")


def _stderr(text: str | None) -> str:
    """Raw tool stderr, never echoed as is: the shared scrub (paths, hosts, emails) first."""
    return progress.scrub((text or "").strip())


def scrub(text: str) -> str:
    """Replace token and email spans, found on the original text, once per merged span.

    An address is replaced whole: ``desk-support@acme.com`` is not cut at ``sk-support``.
    """
    spans = sorted(m.span() for rx in (_SCRUB, _EMAIL) for m in rx.finditer(text))
    merged: list[list[int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:  # overlapping or touching
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    out, pos = [], 0
    for start, end in merged:
        out += [text[pos:start], "[redacted]"]
        pos = end
    out.append(text[pos:])
    return "".join(out)


_COUNT = re.compile(r"^Count: (\d{1,18})\s*$", re.M)


def largest_count(issue: dict[str, Any], viewer: str | None = None) -> int:
    """The largest ``Count: <n>`` (at most 18 digits) of the body and the comments; 0 when none.

    With ``viewer`` only the comments that login wrote are read (state the tool decides from).
    """
    texts = [str(issue.get("body") or "")]
    for c in issue.get("comments") or []:
        who = c.get("author")
        login = who.get("login") if isinstance(who, dict) else who
        if viewer is None or login == viewer:
            texts.append(str(c.get("body") or ""))
    return max((int(n) for t in texts for n in _COUNT.findall(t)), default=0)


def _gh(*args: str) -> Any:
    """Run a read-only gh call; a paginated answer (one JSON array per page) is joined."""
    what = " ".join(args[:2])
    try:
        r = subprocess.run(
            ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
    except OSError as exc:
        raise retro.NoVerdict(f"gh {what} failed: {_stderr(str(exc))}") from exc
    if r.returncode != 0:
        raise retro.NoVerdict(f"gh {what} failed: {_stderr(r.stderr)}")
    text, pos, out = r.stdout, 0, []
    dec = json.JSONDecoder()
    try:
        while pos < len(text):
            if text[pos].isspace():
                pos += 1
                continue
            value, pos = dec.raw_decode(text, pos)
            if isinstance(value, list):
                out.extend(value)
            else:
                return value
    except ValueError as exc:
        raise retro.NoVerdict(f"gh {what}: unreadable output") from exc
    return out


def _capped(listed: list[dict[str, Any]]) -> bool:
    """A listing that holds LIMIT items may have been cut off at GitHub's cap."""
    return len(listed) >= int(LIMIT)


def _search(*args: str, search: str) -> list[dict[str, Any]]:
    """One ``gh ... list --search`` call (a search holds at most LIMIT results)."""
    found = _gh(*args, "--search", search, "--limit", LIMIT)
    return found if isinstance(found, list) else []


def _listing(repo: str, fields: str, *query: str) -> list[dict[str, Any]]:
    args = ("issue", "list", "-R", repo, "--json", fields)
    if "--search" in query:
        return _search(*args, *query[:2], search=query[3])
    found = _gh(*args, *query, "--limit", LIMIT)
    return found if isinstance(found, list) else []


def _state(repo: str, number: int) -> str:
    """The state of one issue the listings missed; ``unknown`` when it cannot be read."""
    try:
        got = _gh("issue", "view", str(number), "-R", repo, "--json", "state")
    except retro.NoVerdict:
        return "unknown"
    return str(got.get("state") or "unknown").lower() if isinstance(got, dict) else "unknown"


def _side_by_side(fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
    """Map independent gh calls over a pool of POOL threads; results in input order."""
    with ThreadPoolExecutor(max_workers=POOL) as pool:
        return list(pool.map(fn, items))


def list_runs(repo: str, days: list[date], fields: str) -> list[list[dict[str, Any]]]:
    """The run listing of each day (``gh run list --created``), POOL days at a time, in order.

    Shared by ``retro collect`` and ``flaky scan``; a day may hold LIMIT runs (see ``_capped``),
    the caller decides what a full day means. ``merged`` joins the days by run id."""
    return _side_by_side(
        lambda d: _gh("run", "list", "-R", repo, "--created", d.isoformat(), "--limit", LIMIT,
                      "--json", fields),
        days,
    )  # fmt: skip


def merged(per_day: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The runs of the day listings, one per run id (a run can be listed on two days)."""
    return list({r["databaseId"]: r for day in per_day for r in day}.values())


def _ts(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)).astimezone(UTC)
    except ValueError:
        return None


def _hours(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 3600


def _stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "median": None, "worst": None}
    return {
        "count": len(values),
        "median": round(statistics.median(values), 2),
        "worst": round(max(values), 2),
    }


class Window:
    """since 00:00 UTC up to the end of the until day."""

    def __init__(self, since: date, until: date) -> None:
        self.start = datetime.combine(since, datetime.min.time(), UTC)
        self.end = datetime.combine(until + timedelta(days=1), datetime.min.time(), UTC)
        self.first, self.last = since.isoformat(), until.isoformat()
        self.days = [since + timedelta(days=n) for n in range((until - since).days + 1)]

    def has(self, value: Any) -> bool:
        t = _ts(value) if value else None
        return t is not None and self.start <= t < self.end


def _names(issue: dict[str, Any]) -> list[str]:
    return [lb.get("name", "") for lb in issue.get("labels") or []]


def _issues(win: Window, issues: list[dict[str, Any]]) -> dict[str, Any]:
    closed = sorted((i for i in issues if win.has(i.get("closedAt"))), key=lambda i: i["number"])
    lead = []
    for i in closed:
        claims = [
            t
            for c in i.get("comments") or []
            if CLAIM_MARKER in (c.get("body") or "") and (t := _ts(c.get("createdAt")))
        ]
        end = _ts(i["closedAt"])
        if claims and end:
            lead.append(_hours(min(claims), end))
    return {
        "closed": len(closed),
        "closed_numbers": [i["number"] for i in closed],
        "lead_time_hours": _stats(lead),
    }


def _decides_lines(lines: list[str], number: int) -> int:
    """Lines that start with, or (amendment lines) contain, ``Decides: #<number>``."""
    decides = re.compile(rf"Decides: #{number}(?:\s|$)")
    return sum(
        1 for ln in lines if decides.match(ln) or (_AMENDMENT.match(ln) and decides.search(ln))
    )


def _prs(repo: str, win: Window, decisions: str, limit: int) -> dict[str, Any]:
    lines = decisions.splitlines()
    listed = _search("pr", "list", "-R", repo, "--state", "merged",
                     "--json", "number,headRefName,mergedAt,comments",
                     search=f"merged:{win.first}..{win.last}")  # fmt: skip
    merged = sorted((p for p in listed if win.has(p.get("mergedAt"))), key=lambda p: p["number"])

    def reds(branch: str) -> int:
        runs = _gh("run", "list", "-R", repo, "--branch", branch, "--limit", LIMIT,
                   "--json", "databaseId,conclusion")  # fmt: skip
        return sum(1 for r in runs if r.get("conclusion") == "failure")

    branches = list(dict.fromkeys(p.get("headRefName") or "" for p in merged))
    red = dict(zip(branches, _side_by_side(reds, branches), strict=True))
    items = []
    for p in merged:
        branch = p.get("headRefName") or ""
        rounds = sum(
            1
            for c in p.get("comments") or []
            if re.search(r"^Review round \d+:", c.get("body") or "", re.M)
        )
        items.append({
            "number": p["number"],
            "review_rounds": rounds,
            "red_ci_rounds": red[branch],
            "decides_lines": _decides_lines(lines, p["number"]),
            "past_limit": rounds > limit,
        })  # fmt: skip
    return {
        "merged": len(items),
        "past_limit_merges": sum(1 for i in items if i["past_limit"]),
        "items": items,
        "capped": _capped(listed),
    }


def _attempt(run: dict[str, Any]) -> int:
    try:
        return max(1, int(run.get("attempt") or 1))
    except (TypeError, ValueError):
        return 1


def _earlier_attempt(repo: str, run: dict[str, Any]) -> str | None:
    """The conclusion of the attempt before this run's latest one; None when it cannot be read
    (one stderr line names the run)."""
    rid, n = run["databaseId"], _attempt(run) - 1
    try:
        got = _gh("api", f"repos/{repo}/actions/runs/{rid}/attempts/{n}")
        if isinstance(got, dict) and got.get("conclusion"):
            return str(got["conclusion"])
    except retro.NoVerdict:
        pass
    print(f"attempt {n} of run {rid} unread, counting its pair as a flake candidate",
          file=sys.stderr)  # fmt: skip
    return None


def _flakes(repo: str, runs: list[dict[str, Any]]) -> int:
    """(workflow, SHA) pairs that look flaky (D140, amended by D156): a failed run followed by a
    later green one, or a green re-run whose earlier attempt failed (or cannot be read) with no
    later failed run of the pair."""

    def key(r: dict[str, Any]) -> tuple[str, str]:
        return str(r.get("workflowName")), str(r.get("headSha"))

    first_red: dict[tuple[str, str], datetime] = {}
    last_red: dict[tuple[str, str], datetime] = {}
    last_green: dict[tuple[str, str], datetime] = {}
    for r in runs:
        at = _ts(r.get("createdAt"))
        if at is None:
            continue
        if r.get("conclusion") == "failure":
            first_red[key(r)] = min(at, first_red.get(key(r), at))
            last_red[key(r)] = max(at, last_red.get(key(r), at))
        elif r.get("conclusion") == "success":
            last_green[key(r)] = max(at, last_green.get(key(r), at))
    pairs = {k for k, red in first_red.items() if k in last_green and last_green[k] > red}
    reruns = [
        r for r in runs
        if r.get("conclusion") == "success" and _attempt(r) > 1 and key(r) not in pairs
        and (at := _ts(r.get("createdAt"))) is not None
        and not (key(r) in last_red and last_red[key(r)] > at)
    ]  # fmt: skip
    befores = _side_by_side(lambda r: _earlier_attempt(repo, r), reruns)
    found = {
        key(r) for r, before in zip(reruns, befores, strict=True) if before in (None, "failure")
    }
    return len(pairs | found)


def _default_branch(repo: str) -> str:
    """The default branch of the repository; ``main`` when it cannot be read."""
    try:
        got = _gh("api", f"repos/{repo}")
    except retro.NoVerdict:
        print("default branch unread, counting main", file=sys.stderr)
        return "main"
    name = got.get("default_branch") if isinstance(got, dict) else None
    return str(name) if name else "main"


def _ci(repo: str, win: Window, default_branch: str = "main") -> dict[str, Any]:
    per_day = list_runs(
        repo, win.days,
        "databaseId,workflowName,headSha,headBranch,conclusion,createdAt,attempt",
    )  # fmt: skip
    runs = [r for r in merged(per_day) if win.has(r.get("createdAt"))]
    newest = sorted(
        runs, key=lambda r: (_ts(r.get("createdAt")), r["databaseId"]), reverse=True
    )[:JOB_RUNS]
    views = _side_by_side(
        lambda r: _gh("run", "view", str(r["databaseId"]), "-R", repo, "--json", "jobs"), newest
    )
    longest: dict[str, int] = {}
    for data in views:
        for j in data.get("jobs", []) if isinstance(data, dict) else []:
            a, b = _ts(j.get("startedAt")), _ts(j.get("completedAt"))
            if a and b:
                name = scrub(str(j.get("name", "")))
                longest[name] = max(longest.get(name, 0), int((b - a).total_seconds()))
    top = sorted(longest.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {
        "runs": len(runs),
        "runs_capped": any(_capped(day) for day in per_day),
        "runs_on_main": sum(1 for r in runs if r.get("headBranch") == default_branch),
        "red_runs_on_main": sum(
            1 for r in runs
            if r.get("headBranch") == default_branch and r.get("conclusion") == "failure"
        ),
        "flake_candidates": _flakes(repo, runs),
        "slowest_jobs": [{"name": n, "seconds": s} for n, s in top],
        "slowest_jobs_runs": len(newest),
    }


def _passes(win: Window) -> dict[str, Any]:
    env = os.environ.get("LF_PROGRESS_FILE")
    path = Path(env) if env else Path.home() / ".lf-factory" / "progress.jsonl"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    passes: list[dict[str, Any]] = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        kind = ev.get("kind") if isinstance(ev, dict) else None
        if kind == "pass-start":
            passes.append({"in": win.has(ev.get("at")), "steps": 0, "merges": 0, "result": None})
        elif passes and kind == "step":
            passes[-1]["steps"] += 1
            if ev.get("substep") == "merge" and ev.get("status") == "done":
                passes[-1]["merges"] += 1
        elif passes and kind == "pass-end":
            passes[-1]["result"] = ev.get("result")
    inside = [p for p in passes if p["in"]]
    return {
        "count": len(inside),
        "timeouts": sum(1 for p in inside if p["result"] == "timeout"),
        "empty": sum(1 for p in inside if not p["steps"]),
        "merges_per_pass": [p["merges"] for p in inside],
    }


def _errors(today: date, issues: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for i in issues:
        made = _ts(i.get("createdAt"))
        if "type:error" in _names(i) and str(i.get("state")).lower() == "open" and made:
            rows.append({
                "issue": i["number"],
                "title": scrub(str(i.get("title", ""))),
                "age_days": (today - made.date()).days,
                "count": largest_count(i),
            })  # fmt: skip
    rows.sort(key=lambda r: (-r["age_days"], -r["count"], r["issue"]))
    return {"open": rows}


def _debt(
    today: date, issues: list[dict[str, Any]], label: str, max_age: int
) -> dict[str, Any]:
    """The open debt issues, and the ones older than `max_age` days (by calendar date)."""
    rows = []
    mine = [
        i for i in issues
        if str(i.get("state")).lower() == "open"
        and debt_mod.is_debt(str(i.get("title", "")), _names(i), label)
    ]  # fmt: skip
    for i in mine:
        made = _ts(i.get("createdAt"))
        if made and (today - made.date()).days > max_age:
            rows.append({
                "issue": i["number"],
                "title": scrub(str(i.get("title", ""))),
                "age_days": (today - made.date()).days,
            })  # fmt: skip
    rows.sort(key=lambda r: (-r["age_days"], r["issue"]))
    return {"max_age_days": max_age, "open": len(mine), "over_age": rows}


def _incidents(win: Window, issues: list[dict[str, Any]]) -> dict[str, Any]:
    inc = [i for i in issues if "type:incident" in _names(i)]
    shut = [i for i in inc if win.has(i.get("closedAt"))]
    times = [
        _hours(a, b) for i in shut if (a := _ts(i.get("createdAt"))) and (b := _ts(i["closedAt"]))
    ]
    return {
        "opened": sum(1 for i in inc if win.has(i.get("createdAt"))),
        "closed": len(shut),
        "time_to_close_hours": _stats(times),
    }


def _git(root: Path, *args: str) -> str:
    """One git call; a failure (git missing, not a checkout, ...) is no verdict."""
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")  # fmt: skip
    except OSError as exc:
        raise retro.NoVerdict(f"git {args[0]} failed: {_stderr(str(exc))}") from exc
    if r.returncode != 0:
        raise retro.NoVerdict(f"git {args[0]} failed: {_stderr(r.stderr)}")
    return r.stdout


def _baseline(root: Path, win: Window, rel: str) -> str:
    """The file at the last commit committed before the window.

    Empty when there is no such commit (full history) or the file is not in it; a git failure,
    a root below the top level or a shallow clone missing that commit is no verdict.
    """
    if _git(root, "rev-parse", "--show-prefix").strip():
        raise retro.NoVerdict("git: the repository root is below the top level of the checkout")
    stamp = int(win.start.timestamp())
    for line in _git(root, "log", "--format=%H %ct").splitlines():
        sha, _, ct = line.partition(" ")
        if ct.isdigit() and int(ct) < stamp:
            path = Path(rel).as_posix()
            if not _git(root, "ls-tree", sha, "--", path).strip():
                return ""
            return _git(root, "show", f"{sha}:{path}")
    if _git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise retro.NoVerdict("git: shallow clone without the commit before the window")
    return ""


def _baseline_of(root: Path, win: Window, rel: str) -> str:
    """A baseline matters only for a file that exists now; without one every count is 0."""
    return _baseline(root, win, rel) if (root / rel).is_file() else ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _new_lines(now: str, then: str, prefix: re.Pattern[str]) -> int:
    fresh = Counter(ln for ln in now.splitlines() if prefix.match(ln))
    fresh.subtract(Counter(ln for ln in then.splitlines() if prefix.match(ln)))
    return sum(n for n in fresh.values() if n > 0)


_AMENDMENT = re.compile(
    r"^(?:#{2,6}\s+D\d+ amendment\b|(?:>\s*|-\s+)?\*\*(?:D\d+ amendment|Amendment\b|Amended\b))"
)  # the forms the decisions files use: headings, bold lines, a quote marker optional


def _decisions(now: str, then: str) -> dict[str, int]:
    head = re.compile(r"^## D(\d+)\b", re.M)
    return {
        "new_entries": len(set(head.findall(now)) - set(head.findall(then))),
        "amendments": _new_lines(now, then, _AMENDMENT),
        "reverts": _new_lines(now, then, re.compile(r"Reverts: D\d+")),
    }


def _owner(now: str, then: str) -> dict[str, int]:
    item = re.compile(r"^- \[([ x])\] \*\*O(\d+)", re.M)
    new = {i: m for m, i in item.findall(now)}
    old = {i: m for m, i in item.findall(then)}
    return {
        "added": len(set(new) - set(old)),
        "ticked": sum(1 for i, m in new.items() if m == "x" and old.get(i) != "x"),
    }


def _needs_owner(repo: str, win: Window, issues: list[dict[str, Any]]) -> float:
    def overlaps(i: dict[str, Any]) -> bool:
        made, shut = _ts(i.get("createdAt")), _ts(i.get("closedAt"))
        return not ((shut and shut < win.start) or (made and made >= win.end))

    todo = [i for i in issues if overlaps(i)]
    all_events = _side_by_side(
        lambda i: _gh("api", f"repos/{repo}/issues/{i['number']}/events", "--paginate"), todo
    )
    total = 0.0
    for i, events in zip(todo, all_events, strict=True):
        shut = _ts(i.get("closedAt"))
        end = min(win.end, shut) if shut else win.end
        on: datetime | None = None
        spans: list[tuple[datetime, datetime]] = []
        mine = [e for e in events if (e.get("label") or {}).get("name") == NEEDS_OWNER]
        for e in sorted(mine, key=lambda e: str(e.get("created_at"))):
            at = _ts(e.get("created_at"))
            if at is None:
                continue
            if e.get("event") == "labeled" and on is None:
                on = at
            elif e.get("event") == "unlabeled" and on is not None:
                spans.append((on, at))
                on = None
        if on is not None:
            spans.append((on, end))
        for a, b in spans:
            a, b = max(a, win.start), min(b, end)
            if b > a:
                total += (b - a).total_seconds() / 86400
    return round(total, 2)


def _previous(
    folder: Path,
    since: date,
    states: dict[int, str],
    read_state: Callable[[str, int], str] = lambda r, n: "unknown",
    repo: str = "",
) -> tuple[str | None, list[dict[str, Any]]]:
    done = [r for r in retro._reports(folder) if retro._status(r[2]) == "complete"]
    done = [r for r in done if r[0] <= since]
    if not done:
        return None, []
    actions: dict[tuple[str, int], dict[str, Any]] = {}
    under_actions = False
    for line in _read(done[-1][2]).splitlines():
        head = _HEADING.match(line)
        if head:
            under_actions = head.group(1).lower() == "actions"
        verify = _ACTION.search(line)
        cross = _REF.search(line) if under_actions else None
        bare = None if cross else _BARE.search(line)
        if not (verify and (cross or bare)):
            continue
        name, n = (cross.group(1), int(cross.group(2))) if cross else ("", int(bare.group(1)))  # type: ignore[union-attr]
        other = name if name and name.lower() != repo.lower() else None
        key = ((other or repo).lower(), n)
        if key in actions:
            continue
        text = verify.group(3)
        actions[key] = {
            "issue": n,
            "repo": other or repo,
            "state": read_state(other, n) if other
            else states[n] if n in states else read_state(repo, n),
            "verify_by": {
                "metric": verify.group(1),
                "op": verify.group(2),
                "value": float(text) if "." in text else int(text),
            },
        }  # fmt: skip
    return done[-1][2].name, sorted(actions.values(), key=lambda a: (a["issue"], a["repo"].lower()))


def _report_head(folder: Path, report: str | None) -> str | None:
    """The ``head:`` sha near the top of a report, None when it has none."""
    if report is None:
        return None
    for line in _read(folder / report).splitlines()[:15]:
        m = re.fullmatch(r"head:\s*([0-9a-f]{40})\s*", line)
        if m:
            return m.group(1)
    return None


def _lookup(facts: dict[str, Any], path: str) -> float | None:
    node: Any = facts
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node if isinstance(node, int | float) and not isinstance(node, bool) else None


def _flatten(node: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(node, dict):
        return [row for k in sorted(node) for row in _flatten(node[k], f"{prefix}{k}.")]
    if isinstance(node, bool):
        return [(prefix[:-1], str(node).lower())]
    ok = isinstance(node, int | float)
    return [(prefix[:-1], node)] if ok else []


def collect(
    repo: str,
    since: date,
    until: date,
    root: Path,
    prof: profile_mod.ShippingProfile | None,
    debt_label: str = debt_mod.DEFAULT_LABEL,
) -> dict[str, Any]:
    owned = prof.owner_files if prof else profile_mod.OwnerFiles()
    limits = prof.limits if prof else profile_mod.Limits()
    win = Window(since, until)
    fields = "number,title,state,labels,body,createdAt,closedAt,comments"
    queries = [  # closed since the window began, created in it, and everything still open
        ("--state", "closed", "--search", f"closed:>={win.first}"),
        ("--state", "all", "--search", f"created:{win.first}..{win.last}"),
        ("--state", "open"),
    ]
    parts = _side_by_side(lambda q: _listing(repo, fields, *q), queries)
    listed = list({i["number"]: i for part in parts for i in part}.values())
    decisions = _read(root / owned.decisions)
    facts: dict[str, Any] = {
        "repo": repo,
        "since": since.isoformat(),
        "until": until.isoformat(),
        "issues": {**_issues(win, listed), "capped": any(_capped(p) for p in parts)},
        "prs": _prs(repo, win, decisions, limits.review_rounds),
        "ci": _ci(repo, win, _default_branch(repo)),
        "passes": _passes(win),
        "incidents": _incidents(win, listed),
        "decisions": _decisions(decisions, _baseline_of(root, win, owned.decisions)),
        "owner": _owner(_read(root / owned.owner), _baseline_of(root, win, owned.owner)),
        "needs_owner": {"issue_days": _needs_owner(repo, win, listed)},
        "errors": _errors(until, listed),
        "debt": _debt(
            until, listed,
            debt_label,
            prof.debt.max_age_days if prof and prof.debt else profile_mod.Debt().max_age_days,
        ),
    }
    folder = root / Path(owned.decisions).parent / "retros"
    states = {i["number"]: str(i.get("state", "")).lower() for i in listed}
    report, actions = _previous(folder, since, states, lambda r, n: _state(r, n), repo)
    head = _report_head(folder, report)
    for a in actions:
        v = a["verify_by"]
        v["current"] = _lookup(facts, v["metric"])
        v["met"] = None if v["current"] is None else _OPS[v["op"]](v["current"], v["value"])
    facts["previous_retro"] = {
        "report": report,
        "head": head,
        "actions_open": sum(1 for a in actions if a["state"] == "open"),
        "actions_closed": sum(1 for a in actions if a["state"] == "closed"),
        "actions": actions,
    }
    return facts


def render(facts: dict[str, Any]) -> tuple[str, str]:
    rows = ["| Metric | Value |", "| --- | --- |"]
    rows += [f"| {k} | {v} |" for k, v in _flatten(facts)]
    return scrub(json.dumps(facts, indent=2, sort_keys=True) + "\n"), scrub("\n".join(rows) + "\n")


def since_last(root: Path, prof: profile_mod.ShippingProfile | None) -> date:
    owned = prof.owner_files if prof else profile_mod.OwnerFiles()
    folder = root / Path(owned.decisions).parent / "retros"
    label = retro.readme_label(owned.decisions)
    found = retro.last_retro_date(folder, label)
    if found is None:
        raise retro.NoVerdict(f"no complete retro report and no start date in {label}")
    return found


def run_command(args: Any) -> int:
    prof, root, problems = retro.load_context(args.profile)
    if problems:
        for p in problems:
            print(scrub(p), file=sys.stderr)
        return 4
    until = args.today or datetime.now(UTC).date()
    try:
        since = since_last(root, prof) if args.since == "last" else args.since
        text, md = render(
            collect(
                args.repo, since, until, root, prof,
                pick.read_labels(args.profile).get("debt", debt_mod.DEFAULT_LABEL),
            )
        )
    except retro.NoVerdict as exc:
        print(scrub(f"no verdict: {exc}"), file=sys.stderr)
        return 4
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / JSON_NAME).write_text(text, encoding="utf-8", newline="\n")
    (out / MD_NAME).write_text(md, encoding="utf-8", newline="\n")
    return 0


def _since(value: str) -> date | str:
    return value if value == "last" else retro._iso_date(value)


def add_parser(cmds: Any) -> None:
    c = cmds.add_parser("collect", help="write the facts since the last retro (JSON and Markdown)")
    c.add_argument("--since", type=_since, required=True, help="YYYY-MM-DD or last")
    c.add_argument("--repo", required=True, help="owner/name")
    c.add_argument("--profile", default=profile_mod.DEFAULT_PATH)
    c.add_argument("--out", default=".", help="folder for the two files (default: here)")
    c.add_argument("--today", type=retro._iso_date, help="YYYY-MM-DD, replaces the clock (UTC)")
    c.set_defaults(func=run_command)
