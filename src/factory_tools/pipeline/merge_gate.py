"""Deterministic merge gate (ported from Learning Factory D148): MERGE or HOLD from facts only.

Prints `MERGE`, or one `HOLD: <reason>` line per reason. Exit 0 / 1. Read-only.
"""

from __future__ import annotations

import base64
import json
import posixpath
import re
import urllib.parse
from collections.abc import Callable, Hashable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

from factory_tools import claims
from factory_tools import profile as profile_mod
from factory_tools.ci.exam_integrity import _globs, _is_ci_surface, _is_code, _is_exam

MAX_REVIEW_ROUNDS = 2
MAX_CI_ROUNDS = 5
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
EXAM_GATE = "acceptance / gate"
WORKFLOWS_REPO = "Shashkist/factory"
CI_FILE = ".github/workflows/ci.yml"
RAW = "Accept: application/vnd.github.raw+json"
# Ids are canonical (no leading zero): GitHub never pads its own URLs, but its API answers a
# padded job id with the job itself, so `job/0901` would be job 901 under another name (#365).
JOB_URL = re.compile(
    r"^https://github\.com/([^/\s]+/[^/\s]+)/actions/runs/([1-9]\d*)/job/([1-9]\d*)/?$"
)
VERDICT = re.compile(
    r"^Review round (\d+): (?:(APPROVE|CHANGES) at ([0-9a-fA-F]{7,40})"
    r"|(APPROVE) at ([0-9a-fA-F]{7,40}) \(rebase of ([0-9a-fA-F]{7,40})\))\s*$"
)
DECIDES = re.compile(r"^Decides: #(\d+) round (\d+)(?:[ .].*)?$")
D_HEADING = re.compile(r"^## D(\d+)\b")
DECISIONS = "docs/factory/DECISIONS.md"
PROFILE = ".factory/factory.yaml"
WORKFLOWS_DIR = ".github/workflows/"
CI_DEFAULT = profile_mod.Ship().ci
CLOSES = re.compile(r"^\s*closes\s+#(\d+)\s*$", re.IGNORECASE | re.MULTILINE)
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def closes_numbers(body: str) -> set[int]:
    """Issue numbers of the `Closes #n` lines of a PR body (read anywhere in the text)."""
    return {int(n) for n in CLOSES.findall(body)}


def _prose_lines(body: str) -> list[str]:
    """The lines of a body outside fenced code and HTML comments.

    Fences follow CommonMark: backtick or tilde, closed by a line of the same character, at least
    as long as the opener, with only white space after it; an unclosed fence runs to the end.
    """
    out: list[str] = []
    fence = ""
    comment = False
    for raw in body.split("\n"):
        line = raw.rstrip("\r")
        if fence:
            closer = r"^ {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*$"
            if re.match(closer, line):
                fence = ""
            continue
        if comment:
            comment = "-->" not in line
            continue
        opener = _FENCE_OPEN.match(line)
        if opener and not (opener.group(1)[0] == "`" and "`" in opener.group(2)):
            fence = opener.group(1)
            continue
        if "<!--" in line and "-->" not in line[line.rindex("<!--") :]:
            comment = True
            continue
        out.append(line)
    return out


def part_of_numbers(body: str, repo: str | None = None) -> set[int]:
    """Issue numbers of the lines that are only `Part of #n` (or `Part of <repo>#n`).

    A line counts up to three leading spaces, with plain spaces between the words, outside fenced
    code and HTML comments; nothing is stripped inside a line, and blockquote and list lines never
    match. `repo` is the pull request's own repository, the only qualified form that counts.
    """
    qualified = "(?:" + re.escape(repo) + ")?" if repo else ""
    pattern = re.compile(r"^ {0,3}part +of +" + qualified + r"#(\d+) *$", re.IGNORECASE)
    return {int(m.group(1)) for m in map(pattern.match, _prose_lines(body)) if m}


def replaces_refs(body: str) -> list[tuple[str, int]]:
    """The `Replaces #n` lines of a body as (repository or "", n), once each, in line order.

    A line counts under the `Part of #n` rules: up to three leading spaces, any case, one number
    and nothing else, outside fenced code and HTML comments; `Replaces <owner>/<repo>#n` names
    a pull request of another repository unless it is the PR's own.
    """
    pattern = re.compile(r"^ {0,3}replaces +(?:([\w.-]+/[\w.-]+))?#(\d+) *$", re.IGNORECASE)
    found: list[tuple[str, int]] = []
    for m in map(pattern.match, _prose_lines(body)):
        if m and (m.group(1) or "", int(m.group(2))) not in found:
            found.append((m.group(1) or "", int(m.group(2))))
    return found


def claimed_numbers(body: str, repo: str | None = None) -> set[int]:
    """Issue numbers a PR body claims: `Closes #n` lines and line-anchored `Part of #n` lines."""
    return closes_numbers(body) | part_of_numbers(body, repo)


def _is_exam_integrity(name: str) -> bool:
    """`exam-integrity`, or a reusable-workflow job named `<caller> / exam-integrity`."""
    return name == "exam-integrity" or name.endswith(" / exam-integrity")


def _check_reasons(checks: list[dict[str, Any]], exam_gate: str = EXAM_GATE) -> list[str]:
    if not checks:
        return ["no checks have run on this PR"]
    reasons = []
    for c in checks:
        name = c.get("name") or c.get("context") or "?"
        state = _check_state(c)
        if c.get("status", "COMPLETED") != "COMPLETED" or state in ("", "PENDING", "EXPECTED"):
            reasons.append(f"{name} is pending")
        elif state not in PASSED or (
            (_is_exam_integrity(name) or name == exam_gate) and state != "SUCCESS"
        ):
            reasons.append(f"{name} ended in {state.lower()}")
    if not any(_is_exam_integrity(c.get("name") or c.get("context") or "") for c in checks):
        reasons.append("exam-integrity has not run")
    if not any((c.get("name") or c.get("context")) == exam_gate for c in checks):
        reasons.append(f"{exam_gate} has not run")
    return reasons


def _stamp(c: dict[str, Any]) -> datetime | None:
    """When a run started (else completed); None when missing, unreadable or gh's null time."""
    raw = c.get("startedAt") or c.get("completedAt")
    try:
        then = datetime.fromisoformat(str(raw)) if raw else None
    except ValueError:
        return None
    if then is None or then.year <= 1:
        return None
    return then if then.tzinfo else then.replace(tzinfo=UTC)


def _newest_runs(
    checks: list[dict[str, Any]],
    legs: Callable[[], dict[str, int]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Only the newest runs of each check (by workflow and name, or status context) are kept.

    A name the head's workflow expands into k legs keeps its k newest completed runs (`legs`
    gives the leg counts, read only when a name has several runs); with fewer than k dated
    completed runs (a leg still running) every run is kept. A run that has not
    completed is always kept, and so are all runs of a check whose kept runs include a skipped
    or neutral one, so it cannot hide an older failure. Completed runs that cannot be ordered
    (a missing, unreadable, null or tied time) are all kept, each judged; the check is held
    when their results differ, never guessed from the order of the list.
    """
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for c in checks:
        key = (
            str(c.get("workflowName") or ""),
            str(c.get("name") or c.get("context") or "?"),
            str(c.get("_runpath") or ""),
        )
        groups.setdefault(key, []).append(c)
    kept: list[dict[str, Any]] = []
    reasons: list[str] = []
    for (_, name, _path), runs in groups.items():
        if len(runs) == 1:
            kept += runs
            continue
        k = max(1, legs().get(name, 1)) if legs else 1
        done = [r for r in runs if r.get("status", "COMPLETED") == "COMPLETED"]
        stamps = [_stamp(r) for r in done]
        known = [s for s in stamps if s is not None]
        newest = sorted(known, reverse=True)
        tied = len(newest) > k and newest[k - 1] == newest[k]
        if len(known) < len(done) or tied:
            kept += runs
            if len({(_check_state(r), r.get("status")) for r in runs}) > 1:
                reasons.append(f"{name} has runs that cannot be put in order")
            continue
        if len(newest) < k:  # fewer dated completed runs than legs: nothing to drop
            kept += runs
            continue
        top = [r for r, s in zip(done, stamps, strict=True) if s is not None and s >= newest[k - 1]]
        if any(_check_state(r) in ("SKIPPED", "NEUTRAL") for r in top):
            kept += runs
        else:
            kept += [r for r in runs if r in top or r not in done]
    return kept, reasons


def _count_reasons(pr: dict[str, Any], run: claims.Run, repo: str | None) -> list[str]:
    """Hold when the PR has more commits than `pr view` lists (it lists at most 100)."""
    base = f"repos/{repo}" if repo else "repos/{owner}/{repo}"
    path = f"{base}/pulls/{pr['number']}"
    listed = len(pr.get("commits") or [])
    try:
        count = int(json.loads(run(["api", path]))["commits"])
    except _READ_ERRORS as e:
        return [f"the number of commits cannot be read: {_read_error(e)}"]
    if count > listed:
        return [f"the PR has {count} commits and only {listed} could be read"]
    return []


def _check_state(c: dict[str, Any]) -> str:
    return (c.get("conclusion") or c.get("state") or "").upper()


def _clean(text: Any) -> str:
    """An author-controlled name for a HOLD line: printable characters only, at most 60."""
    return "".join(ch for ch in str(text) if ch.isprintable())[:60]


def _is_heavy_leg(c: dict[str, Any], heavy: str) -> bool:
    n = c.get("name") or c.get("context") or ""
    return n == heavy or n.startswith(heavy + " (")


def _may_count(c: dict[str, Any], ci: str) -> bool:
    """A leg that can be a leg of `ci`: a check run (never a commit status) whose details URL is
    an Actions job (#365; any other URL is a foreign check, whatever its workflow name), or
    without a details URL carries the workflow name `ci` or (an older `gh`) no workflow name."""
    if c.get("__typename") == "StatusContext":
        return False
    if c.get("detailsUrl"):
        return bool(JOB_URL.match(str(c["detailsUrl"])))
    return "workflowName" not in c or c["workflowName"] == ci


def _heavy_reasons(
    checks: list[dict[str, Any]],
    names: list[str],
    heavy: str,
    changes: str | None,
    ci: str = CI_DEFAULT,
    base_workflow: Callable[[], tuple[set[str], str | None]] | None = None,
    run_of: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    head: str = "",
    job_of: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    rollup: list[dict[str, Any]] | None = None,
) -> list[str]:
    """The heavy check must have run on a workflow change (every leg SUCCESS); a SKIPPED one is
    believed without a workflow change only when the path-filter check concluded SUCCESS.

    A leg counts only when it comes from the `ci` workflow (#223). A leg with a details URL is
    bound as D29 binds a check: its run (`run_of`) is of a file of the base branch named `ci`
    (`base_workflow()` gives those paths, or why there are none) and of the PR head `head`; a
    run that cannot be read holds. Its job (`job_of`) must be the leg's own (D29's `job_reason`,
    with the leg's conclusion), else it holds (#365). One job backs one entry: job ids are counted
    over the heavy entries of the whole `rollup` (default `checks`), before the newest-run filter
    drops any. A commit status never counts; a check run
    with neither a details URL nor a workflow name counts as before (an older `gh`).
    """
    every = [c for c in checks if _is_heavy_leg(c, heavy)]
    legs = [c for c in every if _may_count(c, ci)]
    foreign = {
        "a commit status" if c.get("__typename") == "StatusContext"
        else _clean(c.get("workflowName") or "no workflow")
        for c in every if c not in legs
    }
    other_head: set[str] = set()
    workflow_change = any(n.startswith(WORKFLOWS_DIR) for n in names)
    if base_workflow is not None and (
        workflow_change or any(_check_state(c) == "SKIPPED" for c in legs)
    ) and any("workflowName" in c or c.get("detailsUrl") for c in legs):
        paths, why = base_workflow()
        if why is not None:
            return [f"the {heavy} check cannot count: {why}"]
        ids: dict[str, int] = {}
        for c in [c for c in (checks if rollup is None else rollup) if _is_heavy_leg(c, heavy)]:
            m = JOB_URL.match(str(c.get("detailsUrl") or ""))
            if m:
                ids[m.group(3)] = ids.get(m.group(3), 0) + 1
        for job_id, n in sorted(ids.items()):
            if n > 1:
                return [f"the {heavy} check cannot count: job {job_id} backs more than one check"]
        bound = []
        for c in legs:
            if not c.get("detailsUrl"):
                bound.append(c)
                continue
            run = run_of(c) if run_of else None
            if run is None:
                return [f"the {heavy} check cannot count: the workflow run of a leg cannot be read"]
            if run.get("path") not in paths:
                foreign.add(_clean(run.get("path")))
            elif str(run.get("head_sha") or "").lower() != head:
                other_head.add(_clean(str(run.get("head_sha") or "?")[:7]))
            elif str(c.get("status", "COMPLETED")).upper() != "COMPLETED":
                bound.append(c)  # pending: the usual wording; only the job binding is skipped
            else:
                m = JOB_URL.match(str(c["detailsUrl"]))
                job = job_of(c) if job_of else None
                if job is not None:  # the heavy-leg side compares the conclusion case-blind
                    job = {**job, "conclusion": str(job.get("conclusion")).lower()}
                name = str(c.get("name") or "")
                why_job = job_reason(
                    name, m.group(2) if m else "", m.group(3) if m else "",
                    job, head, _check_state(c).lower(),
                )
                if why_job:
                    why_job = why_job.replace(name, _clean(name), 1)
                    return [f"the {heavy} check cannot count: {why_job}"]
                bound.append(c)
        legs = bound
    if workflow_change:
        if not legs or any(_check_state(c) != "SUCCESS" for c in legs):
            came = (
                f" (a same-named check came from {', '.join(sorted(foreign))})" if foreign else ""
            )
            if other_head:
                came += f" (a run of {ci} at another head: {', '.join(sorted(other_head))})"
            return [f"a workflow changed and the {heavy} check did not conclude success{came}"]
        return []
    if any(_check_state(c) == "SKIPPED" for c in legs) and not any(
        changes is not None
        and (c.get("name") or c.get("context")) == changes and _check_state(c) == "SUCCESS"
        for c in checks
    ):
        if not changes:
            return [f"{heavy} was skipped and the profile names no path-filter check"]
        return [f"{heavy} was skipped and {changes} did not succeed"]
    return []


def _heavy_job_reasons(
    gh: claims.Run, reads: _Reads, base: str, ci: str, heavy: str, pr: str, decisions: str,
) -> list[str]:
    """D146: a PR whose head changes a heavy job of the `ci` workflow file holds, unless the
    decisions file has a line starting `Heavy job: #<pr>`. D120's lookup decides a base branch
    without such a file, so the rule skips then."""
    files, why = _base_files(gh, base, ci)
    if why is not None:
        if why.startswith(NO_BASE_WORKFLOW):
            return []
        return [f"the {heavy} job cannot be compared: {why}"]
    line = re.compile(rf"Heavy job: #{re.escape(pr)}(?:[ .]|$)")
    try:
        with open(decisions, encoding="utf-8") as f:
            if any(line.match(ln) for ln in f.read().splitlines()):
                return []
    except (OSError, UnicodeDecodeError):
        pass
    reasons = []
    for path, text in sorted(files.items()):
        try:
            head_text = reads._api(
                "-H", RAW,
                f"repos/{{owner}}/{{repo}}/contents/{quote(path, safe='/')}?ref={reads.head}",
            )
            if head_text is None:
                raise ValueError("not readable")
            head_doc = yaml.load(head_text, Loader=_UniqueKeyLoader)
            changed = _heavy_changed(yaml.load(text, Loader=_UniqueKeyLoader), head_doc, heavy)
        except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
            changed = True
        if changed:
            reasons.append(
                f"the PR changes the {heavy} job in {path}; "
                f'a decision line "Heavy job: #{pr}" must name it'
            )
    return reasons


def _check_names(job_id: Any, job: Any) -> list[str]:
    """The check names a job may be shown under, resolved the same way on both sides: its
    matrix legs when it is named only by matrix expressions, `_EXPR` (may be anything) for any
    other expression, else its shown name. White space is normalised first (D146 amendment 6),
    and a name that is empty after that is shown as the job id (amendment 7), as `name: ""` is."""
    fallback = " ".join(str(job_id).split())

    def shown(n: str) -> str:
        return " ".join(n.split()) or fallback

    raw = job.get("name") if isinstance(job, dict) else None
    if "${{" in str(raw or ""):
        legs = _matrix_names(str(raw), job)
        if legs is not None:
            return [shown(n) for n in legs]
        return [_EXPR]
    return [shown(_shown(job_id, job))]


_EXPR = "${{ expression }}"
INHERITED = ("env", "defaults", "permissions", "concurrency")


def _heavy_changed(base: Any, head: Any, heavy: str) -> bool:
    """D146 amendment 4: a heavy job of the base file or a job it needs differs at the head, a
    head job not in the base is shown as the heavy check, or a workflow-level key every job
    inherits differs."""
    base_jobs, head_jobs = base["jobs"], head["jobs"]
    if not isinstance(head_jobs, dict):
        raise ValueError("jobs is not a mapping")

    want = " ".join(heavy.split())

    def is_heavy(j: Any, job: Any) -> bool:
        names = (" ".join(n.split()) for n in _check_names(j, job))
        return any(n in (want, _EXPR) or n.startswith(want + " (") for n in names)

    todo = [j for j, job in base_jobs.items() if is_heavy(j, job)]
    group: set[Any] = set()
    while todo:
        j = todo.pop()
        if j in group or j not in base_jobs:
            continue
        group.add(j)
        needs = base_jobs[j].get("needs") or []
        todo += [needs] if isinstance(needs, str) else list(needs)
    if any(j not in head_jobs or head_jobs[j] != base_jobs[j] for j in group):
        return True
    # Every head job that is not in the compared set and is not the base's own unchanged job
    # (new, or an existing one edited or renamed) holds when it is, or may be, the heavy check.
    if any(
        j not in group and base_jobs.get(j) != job and is_heavy(j, job)
        for j, job in head_jobs.items()
    ):
        return True
    return any(base.get(k) != head.get(k) for k in INHERITED)


def _leg_run(c: dict[str, Any], reads: _Reads) -> dict[str, Any] | None:
    """The workflow run behind a check's details URL, or None when it cannot be read."""
    m = JOB_URL.match(c.get("detailsUrl") or "")
    if not m or (reads.repo and m.group(1).lower() != reads.repo.lower()):
        return None
    return reads.run_of(m.group(1), m.group(2))


def _leg_job(c: dict[str, Any], reads: _Reads) -> dict[str, Any] | None:
    """The Actions job behind a check's details URL, or None when it cannot be read."""
    m = JOB_URL.match(c.get("detailsUrl") or "")
    return reads.job_of(m.group(1), m.group(3)) if m else None


def _with_run_path(c: dict[str, Any], heavy: str, reads: _Reads) -> dict[str, Any]:
    """A heavy leg with a details URL, marked with the file of its run: the same name from two
    workflow files are two checks, so a newer run of one cannot hide an older one of the other."""
    if not _is_heavy_leg(c, heavy) or c.get("__typename") == "StatusContext":
        return c
    if not c.get("detailsUrl"):
        return c
    run = _leg_run(c, reads)
    return {**c, "_runpath": str(run.get("path")) if run else "?"}


def _is_not_found(exc: Exception) -> bool:
    """True when gh's answer (the text after ` failed: `) carries the status 404, never the
    command line and never free text."""
    answer = str(exc).split(" failed: ", 1)[-1]
    return "(HTTP 404)" in answer or "HTTP 404:" in answer


NO_BASE_WORKFLOW = "the base branch has no workflow named "


def _base_workflow(gh: claims.Run, base: str, ci: str) -> tuple[set[str], str | None]:
    """The paths of the base branch's workflow files named `ci`, and why not when there is none
    (fails closed)."""
    files, why = _base_files(gh, base, ci)
    return set(files), why


def _base_files(gh: claims.Run, base: str, ci: str) -> tuple[dict[str, str], str | None]:
    """The base branch's workflow files named `ci` (path to text), and why not."""
    ref = urllib.parse.quote(base, safe="")
    found: dict[str, str] = {}
    try:
        where = WORKFLOWS_DIR.rstrip("/")
        listing = json.loads(gh(["api", f"repos/{{owner}}/{{repo}}/contents/{where}?ref={ref}"]))
        if not isinstance(listing, list):
            raise ValueError("not a directory listing")
        for entry in listing:
            path = str(entry["path"])
            if entry.get("type") != "file" or not path.endswith((".yml", ".yaml")):
                continue
            q = urllib.parse.quote(path, safe="/")
            try:
                data = json.loads(gh(["api", f"repos/{{owner}}/{{repo}}/contents/{q}?ref={ref}"]))
            except (RuntimeError, OSError) as exc:
                return {}, f"the workflows of the base branch cannot be read: {_read_error(exc)}"
            text = base64.b64decode(data["content"]).decode("utf-8")
            doc = yaml.safe_load(text)
            name = doc.get("name") if isinstance(doc, dict) else None
            if (name if isinstance(name, str) else path) == ci:
                found[path] = text
    except (RuntimeError, OSError) as exc:
        if _is_not_found(exc):
            return {}, NO_BASE_WORKFLOW + ci
        return {}, f"the workflows of the base branch cannot be read: {_read_error(exc)}"
    except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError) as exc:
        return {}, f"the workflows of the base branch cannot be read: {_read_error(exc)}"
    return (found, None) if found else ({}, NO_BASE_WORKFLOW + ci)


def _profile_rules(
    path: str | None, gh: claims.Run, base: str
) -> tuple[str | None, str | None, str, list[str], str]:
    """The heavy_check, changes_check, ship.ci and owner_files.decisions keys, and HOLD reasons.

    `--profile PATH` wins: that file only. Without it the profile is the one of the gate's
    repository at the PR's base branch (D83); not found means no rule, any other failure holds.
    The working directory's profile is never read.
    """
    if path is not None:
        prof, problems = profile_mod.load_profile(path)
    else:
        remote = _remote_profile(gh, base)
        if remote is None:
            return None, None, CI_DEFAULT, [], DECISIONS
        if isinstance(remote, str):
            return None, None, CI_DEFAULT, [remote], DECISIONS
        prof, problems = remote
    if prof is None:
        why = problems[0].message if problems else "invalid"
        return None, None, CI_DEFAULT, [f"the profile cannot be used: {why}"], DECISIONS
    return prof.heavy_check, prof.changes_check, prof.ship.ci, [], prof.owner_files.decisions


def _remote_profile(gh: claims.Run, base: str) -> Any:
    """None (no profile), a HOLD reason (str), or the loader's (profile, problems)."""
    ref = urllib.parse.quote(base, safe="")
    try:
        text = gh(["api", f"repos/{{owner}}/{{repo}}/contents/{PROFILE}?ref={ref}"])
    except (RuntimeError, OSError) as exc:
        if _is_not_found(exc):
            return None
        return f"the profile at the base branch cannot be read: {exc}"
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or data.get("type") != "file":
            raise ValueError("not a file")
        raw = data.get("content")
        if not isinstance(raw, str) or not raw:
            raise ValueError("no content")
        decoded = base64.b64decode(raw, validate=False)
        if base64.b64encode(decoded).decode() != "".join(raw.split()):
            raise ValueError("content is not base64")
        return profile_mod.load_profile_text(decoded.decode("utf-8"))
    except ValueError as exc:
        return f"the profile at the base branch cannot be used: {exc}"


class _NotPlain:
    """An int written as YAML 1.1 reads it but GitHub shows differently (`010`, `1_000`).

    Equal when written the same, so an unchanged file compares equal to itself."""

    def __init__(self, text: str = "") -> None:
        self.text = text

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _NotPlain) and other.text == self.text

    def __hash__(self) -> int:
        return hash(self.text)

    def __str__(self) -> str:
        return self.text


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that refuses a mapping with the same key twice (loaders keep the last)."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=deep)
            if isinstance(key, Hashable):
                if key in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"duplicate key {key!r}", key_node.start_mark
                    )
                seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _plain_int(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    text = str(getattr(node, "value", ""))
    return int(text) if re.fullmatch(r"0|-?[1-9][0-9]*", text) else _NotPlain(text)


def _source_form(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    """A bool, float or timestamp compares by how it is written (`true` is not `yes`)."""
    return _NotPlain(str(getattr(node, "value", "")))


_UniqueKeyLoader.add_constructor("tag:yaml.org,2002:int", _plain_int)
for _tag in ("bool", "float", "timestamp"):
    _UniqueKeyLoader.add_constructor(f"tag:yaml.org,2002:{_tag}", _source_form)


class _Reads:
    """The D29 reads of one decision (workflow runs, the head's ci.yml, compares), each made once.

    `gh` is scoped to the PR's repository: its `repos/{owner}/{repo}/` paths name it.
    """

    def __init__(self, gh: claims.Run, repo: str | None, wf_repo: str, head: str) -> None:
        self.gh, self.repo, self.wf_repo, self.head = gh, repo, wf_repo, head
        self.cache: dict[str, str | None] = {}
        self.file_read = False
        self.file_reasons: list[str] = []
        self.matrix: list[tuple[str, list[str]]] = []
        self.names: dict[str, list[str]] = {}

    def _api(self, *args: str) -> str | None:
        key = " ".join(args)
        if key not in self.cache:
            try:
                self.cache[key] = self.gh(["api", *args])
            except (RuntimeError, OSError):
                self.cache[key] = None
        return self.cache[key]

    def run_of(self, url_repo: str, run_id: str) -> dict[str, Any] | None:
        """The run, read in the PR's repository."""
        return self._actions("runs", url_repo, run_id)

    def job_of(self, url_repo: str, job_id: str) -> dict[str, Any] | None:
        """The Actions job, read in the PR's repository (D29 amendment 3)."""
        return self._actions("jobs", url_repo, job_id)

    def _actions(self, kind: str, url_repo: str, item_id: str) -> dict[str, Any] | None:
        """A run or job object, each read once.

        Without `--repo` the PR's repository has no name here, so it is also read under the
        repository the URL names: run and job ids are unique across GitHub, so both reads
        succeed only when the URL names the PR's repository.
        """
        texts = [self._api(f"repos/{{owner}}/{{repo}}/actions/{kind}/{item_id}")]
        if not self.repo:
            texts.append(self._api(f"repos/{url_repo}/actions/{kind}/{item_id}"))
        if any(t is None for t in texts):
            return None
        try:
            data = json.loads(texts[0] or "")
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def ci_jobs(self) -> dict[str, Any] | None:
        """The jobs of the head's ci.yml (raw form), or None when unreadable or a key repeats.

        The first read also records the file's own HOLD reasons (D29 amendments 1 and 2): a
        job `name:` with an expression, a shown name with ` / `, or a shown name whose white
        space is not single and inner only, cannot be tied to a check name.
        """
        text = self._api("-H", RAW, f"repos/{{owner}}/{{repo}}/contents/{CI_FILE}?ref={self.head}")
        if text is None:
            return None
        try:
            data = yaml.load(text, Loader=_UniqueKeyLoader)
        except yaml.YAMLError:
            return None
        jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs, dict):
            return None
        if not self.file_read:
            self.file_read = True
            owners: dict[str, list[str]] = {}
            expanded: set[str] = set()
            for j, job in jobs.items():
                raw = job.get("name") if isinstance(job, dict) else None
                legs = _matrix_names(str(raw), job) if "${{" in str(raw or "") else None
                if legs is not None:
                    self.matrix.append((str(raw), legs))
                    names = list(dict.fromkeys(legs))
                    expanded.update(names)
                elif "${{" in str(raw or ""):
                    self.file_reasons.append(
                        f"{CI_FILE}: job {j!r} is named by an expression ({raw}),"
                        " which GitHub may show under any check name"
                    )
                    names = [str(raw)]
                else:
                    names = [_shown(j, job)]
                self.names[j] = names
                for n in names:
                    if "${{" not in n:
                        owners.setdefault(n, []).append(str(j))
                        self.file_reasons += _name_reasons(j, n)
            for n, ids in owners.items():
                if len(ids) > 1 and n in expanded:
                    self.file_reasons.append(
                        f"{CI_FILE}: jobs {', '.join(map(repr, ids))} are all shown as {n!r},"
                        " so a check of that name cannot be told apart"
                    )
        return jobs

    def leg_counts(self) -> dict[str, int]:
        """How many legs each expanded matrix name has in the head's ci.yml."""
        self.ci_jobs()
        counts: dict[str, int] = {}
        for _, names in self.matrix:
            for n in names:
                counts[n] = counts.get(n, 0) + 1
        return counts

    def on_main(self, sha: str) -> bool:
        """The workflows repository's compare of main with `sha` says `behind` or `identical`."""
        try:
            status = json.loads(self._api(f"repos/{self.wf_repo}/compare/main...{sha}") or "")
        except ValueError:
            return False
        return isinstance(status, dict) and status.get("status") in ("behind", "identical")


def _name_reasons(job_id: Any, shown: str) -> list[str]:
    """The HOLD reasons for a literal shown name of a job."""
    if " / " in shown:
        return [
            f"{CI_FILE}: job {job_id!r} is shown as {shown!r},"
            " a name with ' / ' that a called workflow's checks also take"
        ]
    if shown != " ".join(shown.split()):
        return [
            f"{CI_FILE}: job {job_id!r} is shown as {shown!r},"
            " a name with leading, trailing or repeated white space that"
            " GitHub may show as another job's name"
        ]
    return []


MATRIX_EXPR = re.compile(r"\$\{\{\s*matrix\.([A-Za-z_][\w-]*)\s*\}\}")


def _literal(value: Any) -> str | None:
    """How GitHub shows a literal matrix value in a name, or None when it is not plain.

    Only strings and plain decimal ints count: a bool is how YAML 1.1 reads `on`, and an int
    that `_plain_int` refused is not a number GitHub would show as written.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and "${{" not in value:
        return value
    return None


def _same(a: Any, b: Any) -> bool:
    """Equal in type and value (`1` is not `true`)."""
    return type(a) is type(b) and bool(a == b)


def _matrix_names(name: str, job: Any) -> list[str] | None:
    """The shown name of every leg of a job named only by `${{ matrix.<key> }}` expressions.

    One entry per leg, so legs that share a name repeat it. None when the name has any other
    expression, the job calls a workflow (`uses:`), an axis is not a literal list of plain
    values, `include` adds legs, or an `exclude` entry cannot be read: the caller holds.
    """
    keys = MATRIX_EXPR.findall(name)
    if not keys or "${{" in MATRIX_EXPR.sub("", name):
        return None
    if not isinstance(job, dict) or "uses" in job:
        return None
    strategy = job.get("strategy")
    matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
    if not isinstance(matrix, dict) or "include" in matrix:
        return None
    excludes = matrix.get("exclude", [])
    axes = {k: v for k, v in matrix.items() if k != "exclude"}
    if not axes or not set(keys) <= set(axes):
        return None
    for values in axes.values():
        if not isinstance(values, list) or not values or any(_literal(v) is None for v in values):
            return None
    if not isinstance(excludes, list) or not all(
        isinstance(e, dict) and all(_literal(v) is not None for v in e.values()) for e in excludes
    ):
        return None
    combos: list[dict[str, Any]] = [{}]
    for k, values in axes.items():
        combos = [{**c, k: v} for c in combos for v in values]
    legs = []
    for c in combos:
        if any(all(k in c and _same(c[k], v) for k, v in e.items()) for e in excludes):
            continue
        n = name
        for k in keys:
            value = str(_literal(c[k])).replace("\\", "\\\\")
            n = re.sub(r"\$\{\{\s*matrix\." + re.escape(k) + r"\s*\}\}", value, n)
        legs.append(n)
    return legs


def _shown(job_id: Any, job: Any) -> str:
    """The name GitHub shows for a job: its `name:`, else its id."""
    name = job.get("name") if isinstance(job, dict) else None
    return str(name) if name else str(job_id)


def _names_of(job_id: Any, job: Any, reads: _Reads) -> list[str]:
    """Every name a job of the head's ci.yml is shown under: its legs when it is expanded."""
    return reads.names.get(job_id) or [_shown(job_id, job)]


def _matrix_reasons(checks: list[dict[str, Any]], reads: _Reads) -> list[str]:
    """A check run for every expanded leg, or the skipped job's single raw-name check run."""
    runs = [c for c in checks if c.get("__typename") == "CheckRun"]
    reasons = []
    for raw, legs in reads.matrix:
        skipped = any(
            c.get("name") == raw
            and c.get("status", "COMPLETED") == "COMPLETED"
            and str(c.get("conclusion") or "").upper() == "SKIPPED"
            for c in runs
        )
        if skipped:
            continue
        for n in dict.fromkeys(legs):
            have, want = sum(c.get("name") == n for c in runs), legs.count(n)
            if have < want:
                reasons.append(
                    f"{n} has not run" if not have else f"{n}: {have} of {want} legs ran"
                )
    return reasons


def _binding_reason(check: dict[str, Any], workflow: str, reads: _Reads) -> str | None:
    """Why a SUCCESS exam check is not backed by the pinned reusable workflow (D29), or None."""
    name = check.get("name") or check.get("context") or "?"
    if check.get("__typename") != "CheckRun":
        return f"{name} is a commit status, not a check run"
    caller, sep, _ = name.partition(" / ")
    if not sep:
        return f"{name} has no caller job part (`<caller> / <job>`)"
    m = JOB_URL.match(check.get("detailsUrl") or "")
    if not m:
        return f"{name}: details URL is not a job of a workflow run"
    url_repo, run_id, job_id = m.group(1), m.group(2), m.group(3)
    if reads.repo and url_repo.lower() != reads.repo.lower():
        return f"{name}: details URL is a run of {url_repo}, not of {reads.repo}"
    run = reads.run_of(url_repo, run_id)
    if run is None:
        return f"{name}: run {run_id} is not a readable workflow run of this repository"
    if run.get("path") != CI_FILE:
        return f"{name}: run {run_id} is of {run.get('path')}, not {CI_FILE}"
    if str(run.get("head_sha") or "").lower() != reads.head:
        return f"{name}: run {run_id} is not for head {reads.head[:7]}"
    called = f"{reads.wf_repo}/.github/workflows/{workflow}"
    refs = {
        str(r.get("path")): str(r.get("sha"))
        for r in run.get("referenced_workflows") or []
        if isinstance(r, dict) and str(r.get("path")).partition("@")[0].lower() == called.lower()
    }
    if not refs:
        return f"{name}: run {run_id} does not call {called}"
    pinned = {path for path, sha in refs.items() if reads.on_main(sha)}
    if not pinned:
        shas = ", ".join(sorted(sha[:7] for sha in refs.values()))
        return f"{name}: {workflow}@{shas} is not on main of {reads.wf_repo}"
    jobs = reads.ci_jobs()
    if jobs is None:
        return f"{name}: cannot read {CI_FILE} at head {reads.head[:7]} as YAML with unique keys"
    if any(name in _names_of(j, job, reads) for j, job in jobs.items()):
        return f"{name}: a job of {CI_FILE} is shown under the full check name"
    callers = [job for j, job in jobs.items() if caller in _names_of(j, job, reads)]
    if len(callers) != 1:
        return f"{name}: {CI_FILE} has {len(callers)} jobs named {caller!r}, not one"
    uses = callers[0].get("uses") if isinstance(callers[0], dict) else None
    if not isinstance(uses, str):
        return f"{name}: job {caller!r} has a `uses:` that is not a string"
    if uses not in pinned:
        return f"{name}: job {caller!r} does not use a {workflow} on main that run {run_id} called"
    return job_reason(name, run_id, job_id, reads.job_of(url_repo, job_id), reads.head)


def job_reason(
    name: str, run_id: str, job_id: str, job: dict[str, Any] | None, head: str,
    want: str = "success",
) -> str | None:
    """Why the details URL's job is not the check run's own Actions job (D29 amendment 3)."""
    if job is None:
        return f"{name}: job {job_id} is not a readable Actions job of this repository"
    if not isinstance(job.get("run_id"), int):
        return f"{name}: job {job_id} has no run_id"
    if not isinstance(job.get("name"), str):
        return f"{name}: job {job_id} has no name"
    if not isinstance(job.get("head_sha"), str):
        return f"{name}: job {job_id} has no head sha"
    if str(job["run_id"]) != run_id:
        return f"{name}: job {job_id} belongs to run {job['run_id']}, not run {run_id}"
    if job["head_sha"].lower() != head:
        return f"{name}: job {job_id} is not for head {head[:7]}"
    if job["name"] != name:
        return f"{name}: job {job_id} is named {job['name']!r}, not the check name"
    if job.get("status") != "completed" or job.get("conclusion") != want:
        return (
            f"{name}: job {job_id} is {job.get('status')}/{job.get('conclusion')},"
            f" not completed with {want}"
        )
    return None


def _binding_reasons(checks: list[dict[str, Any]], exam_gate: str, reads: _Reads) -> list[str]:
    """D29 for every SUCCESS exam gate and exam-integrity check (other states hold already)."""
    reasons = []
    for c in checks:
        name = c.get("name") or c.get("context") or ""
        state = _check_state(c)
        if c.get("status", "COMPLETED") != "COMPLETED" or state != "SUCCESS":
            continue
        if name == exam_gate:
            workflow = "junit-gate.yml"
        elif _is_exam_integrity(name):
            workflow = "exam-integrity.yml"
        else:
            continue
        reason = _binding_reason(c, workflow, reads)
        if reason:
            reasons.append(reason)
    return reasons + reads.file_reasons + _matrix_reasons(checks, reads)


def _time(raw: Any) -> datetime | None:
    """An ISO time as an aware datetime; None when missing or unreadable."""
    try:
        then = datetime.fromisoformat(str(raw)) if raw else None
    except ValueError:
        return None
    if then is None:
        return None
    return then if then.tzinfo else then.replace(tzinfo=UTC)


def _verdicts(
    comments: list[dict[str, Any]],
    author: str,
    closed_at: Any = None,
    late: list[tuple[int, str]] | None = None,
) -> list[tuple[int, str, str, str]]:
    """Verdicts as (round, kind, sha, rebased-from sha or "") in comment order.

    With `closed_at` (D151) a verdict posted after that time is left out and its (round, kind)
    is appended to `late`; a verdict exactly at `closed_at` counts. No readable `closed_at`: all.
    """
    cut = _time(closed_at)
    found = []
    for c in sorted(comments, key=lambda c: str(c.get("createdAt") or "")):
        if (c.get("author") or {}).get("login") != author:
            continue
        m = VERDICT.match((c.get("body") or "").split("\n", 1)[0])
        if m:
            posted = _time(c.get("createdAt"))
            if cut is not None and posted is not None and posted > cut:
                if late is not None:
                    late.append((int(m.group(1)), m.group(2) or m.group(4)))
                continue
            kind = m.group(2) or m.group(4)
            sha = (m.group(3) or m.group(5)).lower()
            found.append((int(m.group(1)), kind, sha, (m.group(6) or "").lower()))
    return found


def _differ(a: str, b: str) -> bool:
    """Two shas name different commits: neither is a prefix of the other (D159 item 1)."""
    return not (a.startswith(b) or b.startswith(a))


def _reapproves(v: tuple[int, str, str, str], nxt: tuple[int, str, str, str]) -> bool:
    """An APPROVE followed by an APPROVE whose rebase marker names the same commit.

    D159: the two shas must differ. The chain may cross a replaced PR (D95).
    """
    if v[1] != "APPROVE" or nxt[1] != "APPROVE" or not nxt[3]:
        return False
    return _differ(v[2], nxt[2]) and (v[2].startswith(nxt[3]) or nxt[3].startswith(v[2]))


def _re_approved(
    v: tuple[int, str, str, str],
    nxt: tuple[int, str, str, str],
    oids: list[str],
    after: tuple[int, str, str, str] | None = None,
    same_pr: bool = True,
) -> bool:
    """Two APPROVEs of one round, both marked as a rebase of the same base, the second later.

    D98: the first sha must sit before the second in the commit list. D141: when neither sha is
    listed (a later rebase replaced both), the pair counts if the very next verdict `after` is an
    APPROVE whose rebase marker names the second sha. D159: the two shas must differ (neither a
    prefix of the other), listed or not, and both verdicts must come from one PR (`same_pr`).
    The MERGE/HOLD result is also guarded by the "was not a CHANGES verdict" and strictly
    increasing round checks, so `after` mainly decides which reason is printed.
    """
    if not same_pr or v[0] != nxt[0] or v[1] != "APPROVE" or nxt[1] != "APPROVE":
        return False
    if not v[3] or not nxt[3] or not _differ(v[2], nxt[2]):
        return False
    if not (v[3].startswith(nxt[3]) or nxt[3].startswith(v[3])):
        return False
    at = [next((i for i, o in enumerate(oids) if o.startswith(x[2])), -1) for x in (v, nxt)]
    if at == [-1, -1]:
        return after is not None and _reapproves(nxt, after)
    return 0 <= at[0] < at[1]


def _cached_files(
    cache: dict[str, Any] | None, run: claims.Run, repo: str | None, oid: str
) -> dict[str, Any]:
    """`_commit_files`, fetched once per commit when a cache is given (errors are kept too)."""
    if cache is None:
        return _commit_files(run, repo, oid)
    key = oid.lower()
    if key not in cache:
        try:
            cache[key] = _commit_files(run, repo, oid)
        except _READ_ERRORS as e:
            cache[key] = e
    got = cache[key]
    if isinstance(got, Exception):
        raise got
    return dict(got)


def _classify(
    pr: dict[str, Any],
    run: claims.Run,
    repo: str | None,
    exam_paths: list[str] | None,
    decisions: str,
    cache: dict[str, Any],
) -> list[dict[str, Any]]:
    """Each commit of the PR, fetched once and classified once (D131 item 2).

    A record holds `oid`, `names` (file names with previous names), `error` (the read error, or
    None), `exam_only` and `decisions_only`. Decisions-only needs the commit to touch only the
    repository path of the decisions file, to have exactly one parent, and that parent to be
    the commit before it in the list (the first commit has no one to compare with). A commit
    answer with no `parents` key, a merge commit, an empty commit and a rename into the
    file are never decisions-only.
    """
    records: list[dict[str, Any]] = []
    prev: str | None = None
    for commit in pr.get("commits") or []:
        oid = commit["oid"]
        rec: dict[str, Any] = {
            "oid": oid, "names": [], "error": None, "exam_only": False, "decisions_only": False,
        }
        try:
            info = _cached_files(cache, run, repo, oid)
        except _READ_ERRORS as e:
            rec["error"] = e
        else:
            pairs = [(f["filename"], f.get("previous_filename")) for f in info.get("files", [])]
            names = [n for pair in pairs for n in pair if n]
            parents = info.get("parents")
            linear = (
                parents is not None
                and len(parents) == 1
                and (prev is None or str(parents[0].get("sha", "")).lower() == prev)
            )
            rec["names"] = names
            rec["exam_only"] = bool(names) and all(_is_exam(n, exam_paths) for n in names)
            rec["decisions_only"] = bool(names) and all(n == decisions for n in names) and linear
        records.append(rec)
        prev = oid.lower()
    return records


def _covering(
    pr: dict[str, Any],
    run: claims.Run,
    repo: str | None,
    decisions: str,
    records: list[dict[str, Any]] | None = None,
) -> list[str]:
    """The head and the commits before it back to the first one that is not decisions-only.

    `records` is the one classification of the PR's commits (`_classify`); without it the
    commits are classified here, against the repository path `decisions`.
    """
    if records is None:
        records = _classify(pr, run, repo, None, decisions, {})
    oids = [r["oid"].lower() for r in records]
    covered = [str(pr["headRefOid"]).lower()]
    for i in range(len(oids) - 1, 0, -1):
        if oids[i] != covered[-1]:
            continue
        # An unread commit is not decisions-only; _commit_reasons holds on it.
        if not records[i]["decisions_only"]:
            break
        covered.append(oids[i - 1])
    return covered


_CLOSES_Q = re.compile(r"^\s*closes\s+(?:([\w.-]+/[\w.-]+))?#(\d+)\s*$", re.IGNORECASE)


def _pr_url_repo(url: Any) -> tuple[str, str]:
    """(the URL before `/pull/` lower case, its `owner/name` lower case or "") of a PR URL."""
    base = str(url or "").split("/pull/")[0].lower()
    own = re.search(r"github\.com/([^/\s]+/[^/\s]+)$", base)
    return base, own.group(1) if own else ""


def _here(pr: dict[str, Any]) -> str:
    """The `owner/name` (lower case) of a PR from its URL, "" when it has none."""
    return _pr_url_repo(pr.get("url"))[1]


def _checked_comments(
    comments: Any, author: str, missing_time_ok: bool = False
) -> list[dict[str, Any]]:
    """The comments of a PR; ValueError when the answer is malformed (D154, D155).

    A verdict of `author` needs a readable `createdAt`; with `missing_time_ok` (the PR's own
    comments, D155 item 2) only a present but unreadable one is malformed.
    """
    if not isinstance(comments, list):
        raise ValueError("comments is not a list")
    for c in comments:
        if not isinstance(c, dict):
            raise ValueError("a comment is not an object")
        who = c.get("author")
        if who is not None and not (
            isinstance(who, dict) and isinstance(who.get("login", ""), str)
        ):
            raise ValueError("a comment author is not an object with a login")
        text = c.get("body")
        if text is not None and not isinstance(text, str):
            raise ValueError("a comment body is not a string")
        if (
            (who or {}).get("login") == author
            and VERDICT.match((text or "").split("\n", 1)[0])
            and not (missing_time_ok and "createdAt" not in c)
            and (not isinstance(c.get("createdAt"), str) or _time(c["createdAt"]) is None)
        ):
            raise ValueError("a verdict has no readable createdAt")
    return comments


def _closed_at(raw: Any) -> str:
    """`closedAt` of a closed replaced PR; ValueError when it is not an ISO 8601 string."""
    if not isinstance(raw, str) or _time(raw) is None:
        raise ValueError("closedAt is not an ISO 8601 time")
    return raw


def closed_issues(pr: dict[str, Any], here: str) -> set[tuple[str, int]]:
    """(owner/name lower case, number) of the issues a PR closes: references and body lines.

    An entry with no repository counts as `here`, the repository of the PR.
    """
    found: set[tuple[str, int]] = set()
    for r in pr.get("closingIssuesReferences") or []:
        repo = r.get("repository") or {}
        name = f"{(repo.get('owner') or {}).get('login') or ''}/{repo.get('name') or ''}"
        if name == "/":
            name = (r.get("url") or "").split("/issues/")[0].removeprefix("https://github.com/")
        found.add((name.lower() if name else here, int(r["number"])))
    for line in (pr.get("body") or "").split("\n"):
        m = _CLOSES_Q.match(line.rstrip("\r"))
        if m:
            found.add(((m.group(1) or here).lower(), int(m.group(2))))
    return found


def _replaced_verdicts(
    pr: dict[str, Any],
    gh: claims.Run,
    author: str,
    issues: set[tuple[str, int]],
    ignored: list[str],
    counted: set[int] | None = None,
    origin: dict[int, int] | None = None,
) -> tuple[list[tuple[int, str, str, str]], list[str]]:
    """The author's verdicts on the PRs named by `Replaces #n`, and the HOLD reasons.

    Only a closed, unmerged PR of this repository that closes one of `issues` counts (D134);
    any other reference adds one line to `ignored`. The PRs come in `createdAt` order. A PR's
    verdicts count up to its `closedAt` (D151); each later one adds one line to `ignored`. The
    numbers of the counted PRs are added to `counted`; `origin` maps each returned verdict's
    `id()` to the number of the PR it was posted on (D159 item 2).
    """
    here = _here(pr)
    seen: set[int] = set()
    found: list[tuple[str, int, list[tuple[int, str, str, str]]]] = []
    reasons: list[str] = []
    for repo, n in replaces_refs(pr.get("body") or ""):
        shown = f"{repo}#{n}" if repo else f"#{n}"
        if repo and repo.lower() != here:
            ignored.append(f"Replaces {shown} ignored: it is in another repository")
            continue
        if n in seen:
            continue
        seen.add(n)
        try:
            old = json.loads(gh(["pr", "view", str(n), "--json", _OLD_FIELDS]))
            if not isinstance(old, dict):
                raise ValueError("not a pull request")
            if not isinstance(old.get("state"), str):
                raise ValueError("the answer has no state")
            if "createdAt" in old and (  # D155 item 1; a missing key still sorts first
                not isinstance(old["createdAt"], str) or _time(old["createdAt"]) is None
            ):
                raise ValueError("createdAt is not an ISO 8601 time")
            closes = closed_issues(old, here)
        except _READ_ERRORS as e:
            reasons.append(f"replaced PR #{n} cannot be read: {_read_error(e)}")
            continue
        if old.get("mergedAt") or old.get("state") == "MERGED":
            ignored.append(f"Replaces {shown} ignored: that PR is merged")
        elif old.get("state") != "CLOSED":
            ignored.append(f"Replaces {shown} ignored: that PR is open, not closed")
        else:
            if closes & issues:
                late: list[tuple[int, str]] = []
                try:
                    comments = _checked_comments(old.get("comments"), author)
                    said = _verdicts(comments, author, _closed_at(old.get("closedAt")), late)
                except _READ_ERRORS as e:
                    reasons.append(f"replaced PR #{n} cannot be read: {_read_error(e)}")
                    continue
                ignored += [
                    f"replaced PR #{n}: the round {k} {kind} verdict was posted after the PR "
                    "closed and is ignored"
                    for k, kind in late
                ]
                if counted is not None:
                    counted.add(n)
                if origin is not None:
                    origin.update((id(v), n) for v in said)
                created = old.get("createdAt")
                found.append((created if isinstance(created, str) else "", n, said))
            else:
                names = ", ".join(
                    f"#{i}" if r == here else f"{r}#{i}" for r, i in sorted(closes)
                ) or "no issue"
                ignored.append(
                    f"Replaces {shown} ignored: it closes {names}, not the issue this PR closes"
                )
    return [v for _, _, vs in sorted(found, key=lambda f: f[:2]) for v in vs], reasons


_CLOSED_LIMIT = 1000
_CLOSED_FIELDS = "number,state,mergedAt,closedAt,closingIssuesReferences,body"


def _unnamed_reasons(
    pr: dict[str, Any], gh: claims.Run, issues: set[tuple[str, int]], named: set[int]
) -> list[str]:
    """HOLD reasons for closed, unmerged PRs of the issue that no `Replaces` names (D151)."""
    here = _here(pr)
    try:
        rows = json.loads(
            gh(["pr", "list", "--state", "closed", "--limit", str(_CLOSED_LIMIT),
                "--json", _CLOSED_FIELDS])
        )
        if not isinstance(rows, list):
            raise ValueError("not a list")
        if len(rows) >= _CLOSED_LIMIT:
            raise ValueError(f"the list is cut off at {_CLOSED_LIMIT} rows")
        missing = sorted(
            int(r["number"])
            for r in rows
            if not r.get("mergedAt")
            and r.get("state") != "MERGED"
            and int(r["number"]) not in named
            and int(r["number"]) != int(pr["number"])
            and closed_issues(r, here) & issues
        )
    except _READ_ERRORS as e:
        return [f"the closed pull requests cannot be read: {_read_error(e)}"]
    return [
        f"closed PR #{n} closes the same issue and is not named by a Replaces line"
        for n in missing
    ]


def _d_entries(path: str) -> list[tuple[int, str]]:
    """The D-entries of a decision log: `## D<n>` to the next `## ` line. Missing file: none."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    entries: list[tuple[int, list[str]]] = []
    current: list[str] | None = None
    for line in lines:
        m = D_HEADING.match(line)
        if m:
            current = []
            entries.append((int(m.group(1)), current))
        elif line.startswith("## "):
            current = None
        if current is not None:
            current.append(line)
    return [(n, "\n".join(body)) for n, body in entries]


def _decided_rounds(
    entries: list[tuple[int, str]], refs: set[int], rounds: list[int]
) -> dict[int, list[int]]:
    """For each round, the D-entries with a `Decides: #<n> round <k>` line for this PR or issue."""
    found: dict[int, list[int]] = {}
    for n, text in entries:
        for line in text.splitlines():
            m = DECIDES.match(line)
            if m and int(m.group(1)) in refs and int(m.group(2)) in rounds:
                ids = found.setdefault(int(m.group(2)), [])
                if n not in ids:
                    ids.append(n)
    return found


def _commit_files(run: claims.Run, repo: str | None, oid: str) -> dict[str, Any]:
    """The commit as `gh api` returns it.

    `gh api` has no `-R`: the repository is named in the path, or the `{owner}/{repo}`
    placeholder is filled from the current checkout (D17).
    """
    path = f"repos/{repo}/commits/{oid}" if repo else f"repos/{{owner}}/{{repo}}/commits/{oid}"
    # --paginate prints one JSON object per page, concatenated with no separator.
    text = run(["api", "--paginate", path])
    if not text.strip():
        raise ValueError("empty answer")
    decoder = json.JSONDecoder()
    merged: list[Any] = []
    parents: list[Any] | None = None
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        page, pos = decoder.raw_decode(text, pos)
        if not isinstance(page, dict):
            raise ValueError("a page is not an object")
        files = page.get("files")
        if not isinstance(files, list):
            raise ValueError("a page has no files list")
        if not all(_is_file_entry(f) for f in files):
            raise ValueError("a file entry is malformed")
        merged.extend(files)
        if parents is None and "parents" in page:
            parents = page["parents"]
            if not isinstance(parents, list) or not all(isinstance(p, dict) for p in parents):
                raise ValueError("the parents are not objects")
    if len(merged) >= MAX_COMMIT_FILES:
        # GitHub lists at most 3000 files of a commit and --paginate then stops without an
        # error, so a full list cannot be told apart from a cut one.
        raise ValueError(f"{len(merged)} files listed, GitHub lists at most {MAX_COMMIT_FILES}")
    return {"files": merged} if parents is None else {"files": merged, "parents": parents}


MAX_COMMIT_FILES = 3000


def _is_file_entry(f: Any) -> bool:
    """A file of a commit: a name, and a previous name that is a name when present."""
    return (
        isinstance(f, dict)
        and _is_name(f.get("filename"))
        and ("previous_filename" not in f or _is_name(f["previous_filename"]))
    )


def _is_name(v: Any) -> bool:
    """A file name: a string with something other than white space in it."""
    return isinstance(v, str) and bool(v.strip())


def _ci_workflow() -> str:
    """The PR's CI workflow: `ship.ci` of the project profile, `CI` when there is none."""
    if Path(profile_mod.DEFAULT_PATH).is_file():
        prof, _ = profile_mod.load_profile(profile_mod.DEFAULT_PATH)
        if prof is not None:
            return prof.ship.ci
    return profile_mod.Ship().ci


def _ci_run_shas(run: claims.Run, repo: str | None, branch: str, workflow: str) -> set[str]:
    """The head SHAs (lower case) of the branch's runs of the CI workflow, read through the API.

    Raises ValueError on an answer that is not the runs listing.
    """
    if not branch:
        raise ValueError("no head branch")
    base = f"repos/{repo}" if repo else "repos/{owner}/{repo}"
    path = f"{base}/actions/runs?branch={quote(branch, safe='/')}&per_page=100"
    text = run(["api", "--paginate", path])
    decoder = json.JSONDecoder()
    shas: set[str] = set()
    pages = 0
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        page, pos = decoder.raw_decode(text, pos)
        runs = page.get("workflow_runs") if isinstance(page, dict) else None
        if not isinstance(runs, list) or not all(isinstance(r, dict) for r in runs):
            raise ValueError("the answer is not a list of workflow runs")
        pages += 1
        shas |= {
            str(r["head_sha"]).lower()
            for r in runs
            if r.get("name") == workflow and r.get("head_sha")
        }
    if not pages:
        raise ValueError("the answer holds no page of workflow runs")
    return shas


def _decisions_path(path: str) -> str:
    """The path as a repository-relative POSIX path (`./`, `x/..` and backslashes resolved)."""
    return posixpath.normpath(path.replace("\\", "/"))


def _count_rounds(commits: list[tuple[str, bool, bool]], shas: set[str]) -> int:
    """CI rounds (D89): `(oid, exam_only, decisions_only)` in push order against the run SHAs.

    A run on a commit that is not exam-only is a round only if the commits since the previous
    run (up to it) hold one that is neither exam-only nor decisions-only.
    """
    rounds = 0
    real = False
    for oid, exam_only, decisions_only in commits:
        real = real or not (exam_only or decisions_only)
        if oid.lower() in shas and not exam_only:
            rounds += real
            real = False
    return rounds


_OLD_FIELDS = "number,state,mergedAt,createdAt,closedAt,body,comments,closingIssuesReferences"
_READ_ERRORS = (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError)


def _read_error(e: Exception) -> str:
    return str(e).split(" failed: ", 1)[-1].strip()[:200]


def _commit_reasons(
    pr: dict[str, Any],
    run: claims.Run,
    repo: str | None,
    exam_paths: list[str] | None = None,
    ci_paths: list[str] | None = None,
    ci_workflow: str | None = None,
    decisions: str = DECISIONS,
    seen: list[str] | None = None,
    records: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Exam-with-code mixing per commit, CI rounds, and (with globs given) exam with CI surface.

    A CI round is a CI run on a distinct head SHA whose commit is not exam-only, with a commit
    that is neither exam-only nor decisions-only since the previous run (D89). `records` is the
    one classification of the PR's commits (`_classify`); without it the commits are classified
    here, against the repository path `decisions`.
    """
    if records is None:
        records = _classify(pr, run, repo, exam_paths, decisions, {})
    reasons = []
    kinds: list[tuple[str, bool, bool]] = []
    all_names: list[str] = []
    for rec in records:
        oid = rec["oid"]
        if rec["error"] is not None:
            reasons.append(f"commit {oid[:7]} files cannot be read: {_read_error(rec['error'])}")
            kinds.append((oid, False, False))
            continue
        names = rec["names"]
        all_names += names
        if any(_is_exam(n, exam_paths) for n in names) and any(
            _is_code(n, exam_paths) for n in names
        ):
            reasons.append(f"commit {oid[:7]} changes tests/acceptance together with code")
        kinds.append((oid, rec["exam_only"], rec["decisions_only"]))
    if seen is not None:
        seen += all_names
    wf = ci_workflow or _ci_workflow()
    try:
        shas = _ci_run_shas(run, repo, pr.get("headRefName") or "", wf)
    except _READ_ERRORS as e:
        reasons.append(f"ci rounds cannot be read: {_read_error(e)}")
    else:
        head = str(pr.get("headRefOid") or "").lower()
        if head and head not in shas:
            reasons.append(f"ci rounds cannot be read: no {wf} run for head {head[:7]}")
        ci_rounds = _count_rounds(kinds, shas)
        if ci_rounds > MAX_CI_ROUNDS:
            reasons.append(f"ci round {ci_rounds} is over the limit of {MAX_CI_ROUNDS}")
    if (
        (exam_paths is not None or ci_paths is not None)
        and any(_is_exam(n, exam_paths) for n in all_names)
        and any(_is_ci_surface(n, ci_paths) for n in all_names)
    ):
        reasons.append("PR changes the exam together with the CI surface")
    return reasons


def _claim_reasons(pr: dict[str, Any], session: str, gh: claims.Run) -> list[str]:
    reasons = []
    pr_repo, own = _pr_url_repo(pr.get("url"))
    closed = claimed_numbers(pr.get("body") or "", own or None)
    for ref in pr.get("closingIssuesReferences") or []:
        ref_repo = (ref.get("url") or "").split("/issues/")[0].lower()
        if pr_repo and ref_repo and ref_repo != pr_repo:
            reasons.append(f"closes #{ref.get('number')} in another repository")
        else:
            closed.add(int(ref["number"]))
    if not closed:
        reasons.append("PR body has no `Closes #n` for the issue it ships")
    for n in sorted(closed):
        claim, _ = claims.find_claim(n, gh)
        if not claim or claim.get("session") != session:
            reasons.append(f"claim for #{n} is not held by session {session}")
    return reasons


def decide(
    pr_number: str,
    session: str,
    repo: str | None = None,
    author: str | None = None,
    exam_gate: str = EXAM_GATE,
    run: claims.Run = claims._run,
    workflows_repo: str = WORKFLOWS_REPO,
    exam_paths: list[str] | None = None,
    ci_paths: list[str] | None = None,
    decisions: str | None = None,
    notes: list[str] | None = None,
    profile: str | None = None,
    ignored: list[str] | None = None,
) -> list[str]:
    """The HOLD reasons for a pull request; empty means MERGE.

    Past the review-round limit (D36) every extra round needs a D-entry; the entries matched are
    appended to `notes`. `Replaces #n` references that are not counted (D134) are appended to
    `ignored`; the verdicts of the counted ones come before this PR's own.
    """
    gh = claims.scoped(run, repo)
    fields = (
        "number,author,body,headRefName,headRefOid,isCrossRepository,commits,statusCheckRollup,comments,"
        "url,closingIssuesReferences,baseRefName"
    )
    pr = json.loads(gh(["pr", "view", pr_number, "--json", fields]))
    head = pr["headRefOid"].lower()
    author = author or pr["author"]["login"]
    reads = _Reads(gh, repo, workflows_repo, head)
    base = str(pr.get("baseRefName") or "main")
    heavy, changes, ci, broken, from_profile = _profile_rules(profile, gh, base)
    # The repository path of the decisions file is the base profile's, normalised once; the file
    # the D-entries are read from is `--decisions` when given (D131).
    repo_decisions = _decisions_path(from_profile)
    read_decisions = decisions if decisions is not None else repo_decisions
    records = _classify(pr, run, repo, exam_paths, repo_decisions, {})
    rollup = pr.get("statusCheckRollup") or []
    if heavy:
        rollup = [_with_run_path(c, heavy, reads) for c in rollup]
    checks, reasons = _newest_runs(rollup, reads.leg_counts)
    reasons += broken
    reasons += _check_reasons(checks, exam_gate)
    reasons += _binding_reasons(checks, exam_gate, reads)
    if pr.get("isCrossRepository") is True:
        reasons.append("cross-repository pull request")

    raw = pr.get("comments")
    try:  # D155 item 2: a malformed own comment holds instead of reordering the verdicts
        own_comments = _checked_comments([] if raw is None else raw, author, True)
    except ValueError as e:
        reasons.append(f"the comments of this PR cannot be read: {e}")
        own_comments = []
    own = _verdicts(own_comments, author)
    issues = closed_issues(pr, _here(pr))
    counted: set[int] = set()
    origin: dict[int, int] = {}  # D159 item 2: id() of each verdict -> the PR it was posted on
    earlier, unread = _replaced_verdicts(
        pr, gh, author, issues, ignored if ignored is not None else [], counted, origin
    )
    past_limit = any(v[0] > MAX_REVIEW_ROUNDS for v in own)
    if past_limit:
        reasons += unread  # D134 am. 1: an unreadable replaced PR holds only past the limit
    if counted:
        here = _here(pr)
        named = {n for r, n in replaces_refs(pr.get("body") or "") if not r or r.lower() == here}
        unnamed = _unnamed_reasons(pr, gh, issues, named)
        if past_limit:  # D151: only past the limit
            reasons += unnamed
    verdicts = earlier + own
    origin.update((id(v), 0) for v in own)  # 0: this PR (a replaced PR has its own number)
    covered = _covering(pr, run, repo, repo_decisions, records)
    for_head = [v for v in own if any(o.startswith(v[2]) for o in covered)]
    if not for_head or for_head[-1][1] != "APPROVE":
        reasons.append(f"no APPROVE verdict for head {head[:7]}")
    extra = [v for v in verdicts if v[0] > MAX_REVIEW_ROUNDS]
    if extra:
        if verdicts[-1][1] != "APPROVE" or not any(
            o.startswith(verdicts[-1][2]) for o in covered
        ):
            reasons.append("the latest verdict is not an APPROVE at the head, past the limit")
        refs = {int(pr["number"])}
        refs |= {i for r, i in issues if r == _here(pr)}
        numbers = sorted({v[0] for v in extra})
        decided = _decided_rounds(_d_entries(read_decisions), refs, numbers)
        for k in numbers:
            if k not in decided:
                reasons.append(
                    f"review round {k} is over the limit of {MAX_REVIEW_ROUNDS} "
                    "and no D-entry names it"
                )
        # The span that asks for the extra rounds: from the first verdict at the limit, or the
        # verdict just before the first extra round if that comes earlier, to the latest. Round
        # labels alone cannot be trusted here: a verdict labelled low may sit inside the span.
        first_extra = next(i for i, v in enumerate(verdicts) if v[0] > MAX_REVIEW_ROUNDS)
        at_limit = next(i for i, v in enumerate(verdicts) if v[0] >= MAX_REVIEW_ROUNDS)
        if first_extra == 0:
            reasons.append(
                f"review round {verdicts[0][0]} was not asked for by a CHANGES verdict on this PR"
            )
        tail = verdicts[max(0, min(at_limit, first_extra - 1)):]
        oids = [c["oid"].lower() for c in pr.get("commits") or []]
        again: list[bool] = []
        for i, (v, nxt) in enumerate(zip(tail, tail[1:], strict=False)):
            after = tail[i + 2] if i + 2 < len(tail) else None
            pr_of = origin.get(id(v))  # unknown origin never pairs (fails closed)
            one = pr_of is not None and pr_of == origin.get(id(nxt))
            again.append(_re_approved(v, nxt, oids, after, one) and not (again and again[-1]))
        for (v, nxt), re in zip(zip(tail, tail[1:], strict=False), again, strict=True):
            if v[1] != "CHANGES" and not (re or _reapproves(v, nxt)):
                reasons.append(f"review round {v[0]} was not a CHANGES verdict, more followed")
        for (a, b), re in zip(zip(tail, tail[1:], strict=False), again, strict=True):
            if b[0] <= a[0] and not re:
                reasons.append(f"review round {b[0]} follows round {a[0]}, not strictly after it")
        if notes is not None:
            by_entry: dict[int, list[int]] = {}
            for k, ids in decided.items():
                for n in ids:
                    by_entry.setdefault(n, []).append(k)
            notes += [
                f"D{n} decides " + ", ".join(f"round {k}" for k in sorted(ks))
                for n, ks in sorted(by_entry.items())
            ]

    names: list[str] = []
    reasons += _count_reasons(pr, run, repo)
    reasons += _commit_reasons(
        pr, run, repo, exam_paths, ci_paths, seen=names, ci_workflow=ci, records=records,
    )
    if heavy:
        reasons += _heavy_reasons(
            checks, names, heavy, changes, ci, lambda: _base_workflow(gh, base, ci),
            lambda c: _leg_run(c, reads), head, lambda c: _leg_job(c, reads), rollup,
        )
        reasons += _heavy_job_reasons(
            gh, reads, base, ci, heavy, str(pr["number"]), read_decisions
        )
    return reasons + _claim_reasons(pr, session, gh)


def run_command(args: Any) -> int:
    notes: list[str] = []
    ignored: list[str] = []
    reasons = decide(
        args.pr, args.session, args.repo, args.author, args.exam_gate,
        workflows_repo=args.workflows_repo,
        exam_paths=_globs(args.exam_paths),
        ci_paths=_globs(args.ci_paths),
        decisions=args.decisions,
        notes=notes,
        profile=args.profile,
        ignored=ignored,
    )
    for r in reasons:
        print("HOLD: " + r)
    for line in ignored:
        print(line)
    if not reasons:
        for note in notes:
            print(note)
        print("MERGE")
    return 1 if reasons else 0
