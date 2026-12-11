"""``factory-tools retro security``: the security pass of a retrospective (spec section 20, item 6).

Offline: reads the commits of a window with ``git`` (never ``gh``), an optional dependency audit
and an optional guard log. Writes a file only when ``--facts`` or ``--candidates`` is given
(``retro-facts.json``, and the ``retro-facts.md`` beside it, and the candidates file). A secret
is reported by file, line and rule only: never the value, a part of it or a hash. Every piece of
text copied from the repository into the output (a path, a rule taken from a workflow, a name
from an audit) passes the same secret filter as file content; git's own error text and the
command-line argument are never printed.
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

import yaml

from factory_tools.retro_collect import _OPS, JSON_NAME, MD_NAME, _lookup, render

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_WORKFLOW = re.compile(
    r"^\.github/(?:workflows/[^/]+|actions/(?:.+/)?action)\.ya?ml$"
)  # fmt: skip
_SECRET_RULES = (
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36}")),
    ("github-fine-grained-token", re.compile(r"github_pat_[A-Za-z0-9_]{82}")),
    ("anthropic-api-key", re.compile(r"sk-ant-[A-Za-z0-9_-]{40,}")),
    ("openai-api-key", re.compile(r"sk-proj-[A-Za-z0-9_-]{20,}")),
    ("google-api-key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("stripe-live-key", re.compile(r"\b[rs]k_live_[0-9A-Za-z]{16,}")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
_SECRET_REF = re.compile(r"\bsecrets(?:\.([A-Za-z_][\w-]*)|\[\s*['\"]([^'\"]+)['\"]\s*\])")
_EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.S)
_ALL_SECRETS = re.compile(r"\bsecrets\b(?!\s*[.\[])")
_SHA = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_BUILTIN_SECRETS = {"GITHUB_TOKEN"}
_VULNERABILITIES = {"secret", "dependency"}
_PATH_PLACEHOLDER = "redacted-path"
_SUBMODULE = "160000"
_ACTION_FILE = re.compile(r"(?:^|/)action\.ya?ml$")
KINDS = (
    "secret",
    "workflow-permissions",
    "unpinned-action",
    "pull-request-target",
    "new-secret-ref",
    "dependency",
)

Fact = tuple[str, str]


class NoVerdict(Exception):
    """The scan could not run. The message is a fixed reason: never git text or an argument."""


def _git(*args: str, ok: tuple[int, ...] = (0,)) -> bytes:
    try:
        r = subprocess.run(["git", *args], capture_output=True)
    except OSError as exc:
        raise NoVerdict("git is not available") from exc
    if r.returncode not in ok:
        raise NoVerdict("git could not read the history")
    return r.stdout


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _safe(value: Any, placeholder: str = "redacted") -> str:
    """One word for the output: a secret-shaped value is replaced, white space becomes ``_``."""
    text = str(value)
    if secret_rule(text):
        return placeholder
    return re.sub(r"\s+", "_", text.strip()) or "_"


def _window(since: str) -> tuple[str | None, date, int]:
    """The base of the range (None: all of HEAD's history) and the start date of the window.

    The third value is the last second outside the window (unix time): a tag is in the window
    only when dated strictly after it. The range is the commits reachable from HEAD and
    not from the base. A ref is its own base; for a date the base is the newest commit on HEAD's
    first-parent line committed before that date.
    """
    if since.startswith("-"):
        raise NoVerdict("unknown start of the window")
    if _DATE.fullmatch(since):
        try:
            start = date.fromisoformat(since)
        except ValueError as exc:
            raise NoVerdict("bad date") from exc
        floor = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp())
        rows = _text(_git("log", "--first-parent", "--format=%H %ct", "HEAD")).splitlines()
        for row in rows:
            sha, _, stamp = row.partition(" ")
            if stamp.isdigit() and int(stamp) < floor:
                return sha, start, floor - 1
        return None, start, floor - 1
    rev = _text(_git("rev-parse", "--verify", "-q", f"{since}^{{commit}}", ok=(0, 1, 128))).strip()
    if not rev:
        raise NoVerdict("unknown start of the window")
    stamp = _text(_git("show", "-s", "--format=%ct", rev)).strip()
    if not stamp.isdigit():
        raise NoVerdict("unknown start of the window")
    return rev, datetime.fromtimestamp(int(stamp), UTC).date(), int(stamp)


def secret_rule(text: str) -> str | None:
    for rule, rx in _SECRET_RULES:
        if rx.search(text):
            return rule
    return None


def added_lines(old: bytes, new: bytes) -> list[tuple[int, str]]:
    """``(line number, text)`` of the lines of ``new`` that ``old`` does not account for.

    A multiset comparison: a moved line is not added. Binary content is read as text.
    """
    pool = Counter(_text(old).split("\n")) if old else Counter()
    out = []
    for no, line in enumerate(_text(new).split("\n"), 1):
        if pool[line] > 0:
            pool[line] -= 1
        else:
            out.append((no, line))
    return out


# ---- workflow structure ---------------------------------------------------------------------


def _load(blob: bytes) -> dict[Any, Any] | None:
    if not blob:
        return None
    try:
        doc = yaml.safe_load(_text(blob))
    except (yaml.YAMLError, ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def _walk(node: Any, key: Any = None) -> Iterator[tuple[Any, Any]]:
    """Every scalar with the key it hangs under (the nearest mapping key)."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v, key)
    else:
        yield key, node


def _permission_rules(value: Any) -> list[str]:
    if isinstance(value, str):
        return ["write-all"] if value.strip() == "write-all" else []
    if isinstance(value, dict):
        return [f"{k}-write" for k, v in value.items() if str(v).strip() == "write"]
    return []


def action_rule(uses: str) -> str | None:
    """``name@ref`` for a ``uses`` value that is not pinned (40 hex, or a docker digest)."""
    uses = uses.strip()
    if uses.startswith("./") or not uses:
        return None
    if uses.startswith("docker://"):
        return None if _DIGEST.search(uses) else uses
    name, _, ref = uses.rpartition("@")
    if not name:
        return f"{ref}@none"
    return None if _SHA.fullmatch(ref) else f"{name}@{ref}"


def _triggers_pull_request_target(doc: dict[Any, Any]) -> bool:
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        return on.strip() == "pull_request_target"
    if isinstance(on, list | dict):
        return "pull_request_target" in on
    return False


def _jobs(doc: dict[Any, Any]) -> list[dict[Any, Any]]:
    jobs = doc.get("jobs")
    return [j for j in jobs.values() if isinstance(j, dict)] if isinstance(jobs, dict) else []


def _facts(doc: dict[Any, Any]) -> Counter[Fact]:
    facts: Counter[Fact] = Counter()
    for owner in (doc, *_jobs(doc)):
        for rule in _permission_rules(owner.get("permissions")):
            facts["workflow-permissions", rule] += 1
    if _triggers_pull_request_target(doc):
        facts["pull-request-target", "pull_request_target"] += 1
    for key, value in _walk(doc):
        if not isinstance(value, str):
            continue
        if key == "uses" and (unpinned := action_rule(value)):
            facts["unpinned-action", unpinned] += 1
        if key == "secrets" and value.strip() == "inherit":
            facts["new-secret-ref", "inherit"] += 1
        for dotted, quoted in _SECRET_REF.findall(value):
            facts["new-secret-ref", dotted or quoted] += 1
        for expr in _EXPRESSION.findall(value):
            if _ALL_SECRETS.search(expr):
                facts["new-secret-ref", "all-secrets"] += 1
    return facts


def _judge(old: dict[Any, Any] | None, new: dict[Any, Any] | None) -> Counter[Fact]:
    """The facts the new version adds over the old one (a missing old one adds all)."""
    if new is None:
        return Counter()
    facts = _facts(new)
    if old is not None:
        facts -= _facts(old)
        jobs = _jobs(new)
        covered = bool(jobs) and all("permissions" in j for j in jobs)
        if "permissions" in old and "permissions" not in new and not covered:
            facts["workflow-permissions", "permissions-removed"] += 1
        if "permissions" not in new:
            old_jobs, new_jobs = old.get("jobs"), new.get("jobs")
            if isinstance(old_jobs, dict) and isinstance(new_jobs, dict):
                for name, job in old_jobs.items():
                    kept = new_jobs.get(name)
                    if (
                        isinstance(job, dict)
                        and "permissions" in job
                        and isinstance(kept, dict)
                        and "permissions" not in kept
                    ):
                        facts["workflow-permissions", "permissions-removed"] += 1
    return +facts


# ---- scanning the window --------------------------------------------------------------------


class _Blobs:
    def __init__(self) -> None:
        self._cache: dict[str, bytes] = {}

    def get(self, sha: str) -> bytes:
        if not sha.strip("0"):
            return b""
        if sha not in self._cache:
            self._cache[sha] = _git("cat-file", "blob", sha)
        return self._cache[sha]


def _changes(sha: str, parent: str | None) -> dict[str, tuple[str, str, str, str, str]]:
    """``path -> (old blob, new blob, status letter, new mode, old mode)`` of a commit."""
    args = ["diff-tree", "-z", "-r", "--no-renames", "--no-commit-id"]
    args += [parent, sha] if parent else ["--root", sha]
    tokens = _text(_git(*args)).split("\0")
    out: dict[str, tuple[str, str, str, str, str]] = {}
    i = 0
    while i < len(tokens) - 1:
        if tokens[i].startswith(":"):
            f = tokens[i][1:].split(" ")
            out[tokens[i + 1]] = (f[2], f[3], f[4][:1], f[1], f[0])
            i += 2
        else:
            i += 1
    return out


def _known_secret_names(base: str | None, blobs: _Blobs) -> set[str]:
    """Secret names referenced by the workflows and composite actions at the start of the range."""
    if not base:
        return set()
    names: set[str] = set()
    for entry in _text(_git("ls-tree", "-r", "-z", base)).split("\0"):
        meta, _, path = entry.partition("\t")
        fields = meta.split()
        if len(fields) != 3 or fields[1] != "blob" or not _WORKFLOW.match(path):
            continue
        doc = _load(blobs.get(fields[2]))
        if doc is not None:
            names |= {r for k, r in _facts(doc) if k == "new-secret-ref"}
    return names


def _is_composite(doc: dict[Any, Any] | None) -> bool:
    runs = doc.get("runs") if doc else None
    return isinstance(runs, dict) and runs.get("using") == "composite"


def _not_judged(path: str, ents: list[tuple[str, str, str, str, str]], blobs: _Blobs) -> bool:
    """A changed workflow that does not parse, or a composite outside ``.github/actions/``."""
    if any(e[2] == "D" for e in ents):
        return False
    blob = blobs.get(ents[0][1])
    if _WORKFLOW.match(path):
        return _load(blob) is None
    return bool(_ACTION_FILE.search(path)) and _is_composite(_load(blob))


def _scan_commit(
    sha: str, parents: list[str], known: set[str], blobs: _Blobs, skipped: list[str]
) -> list[str]:
    found: list[str] = []
    per_parent = [_changes(sha, p) for p in parents] or [_changes(sha, None)]
    for path in sorted(set.intersection(*(set(c) for c in per_parent))):
        ents = [c[path] for c in per_parent]
        shown = _safe(path, _PATH_PLACEHOLDER)
        rule = secret_rule(path)
        if any(_SUBMODULE in (e[3], e[4]) for e in ents):
            if rule and all(e[2] == "A" for e in ents):
                found.append(f"secret {_PATH_PLACEHOLDER} {rule}")
            continue
        if rule and all(e[2] == "A" for e in ents):
            found.append(f"secret {_PATH_PLACEHOLDER} {rule}")
        # A merge is judged by what it adds over every parent (a resolution), not what it merges.
        adds = [added_lines(blobs.get(e[0]), blobs.get(e[1])) for e in ents]
        texts = [{t for _, t in a} for a in adds]
        for no, text in adds[0]:
            line_rule = secret_rule(text)
            if line_rule and all(text in t for t in texts):
                found.append(f"secret {shown}:{no} {line_rule}")
        if _not_judged(path, ents, blobs):
            skipped.append(f"not-judged {shown}")
        if _WORKFLOW.match(path):
            facts: Counter[Fact] | None = None
            for e in ents:
                old = _load(blobs.get(e[0]))
                one = _judge(old, _load(blobs.get(e[1])))
                facts = one if facts is None else facts & one
            for kind, name in sorted(facts or ()):
                if kind != "new-secret-ref" or name not in known | _BUILTIN_SECRETS:
                    found.append(f"{kind} {shown} {_safe(name)}")
    return found


def _tag_findings(since: int) -> list[str]:
    """``secret tag-message <rule>`` per annotated tag made in ``(since, HEAD's commit time]``.

    A tag on a tag is peeled all the way: every message in the chain is read.
    """
    fmt = "--format=%(objecttype) %(objectname) %(taggerdate:unix)"
    rows = _text(_git("for-each-ref", fmt, "refs/tags")).splitlines()
    until = int(_text(_git("show", "-s", "--format=%ct", "HEAD")).strip())
    found = []
    for row in rows:
        kind, _, rest = row.partition(" ")
        tag, _, made = rest.partition(" ")
        if kind != "tag" or not made.isdigit() or not since < int(made) <= until:
            continue
        seen: set[str] = set()
        while tag and tag not in seen and len(seen) < 32:
            seen.add(tag)
            head, _, message = _text(_git("cat-file", "tag", tag)).partition("\n\n")
            if rule := secret_rule(message):
                found.append(f"secret tag-message {rule}")
            fields = dict(line.partition(" ")[::2] for line in head.splitlines())
            tag = fields.get("object", "") if fields.get("type") == "tag" else ""
    return found


def scan_window(base: str | None, since: int = 0) -> tuple[list[str], list[str]]:
    """``(findings, not-judged lines)`` of the range."""
    blobs = _Blobs()
    known = _known_secret_names(base, blobs)
    rng = f"{base}..HEAD" if base else "HEAD"
    log = _text(_git("log", "-z", "--reverse", "--format=%H %P%n%B", rng))
    found: list[str] = []
    skipped: list[str] = []
    for record in log.split("\0"):
        head, _, message = record.lstrip("\n").partition("\n")
        ids = head.split()
        if not ids:
            continue
        rule = secret_rule(message)
        if rule:
            found.append(f"secret commit-message {rule}")
        found += _scan_commit(ids[0], ids[1:], known, blobs, skipped)
    found += _tag_findings(since)
    return list(dict.fromkeys(found)), list(dict.fromkeys(skipped))


# ---- audit and guard log --------------------------------------------------------------------


def read_audit(path: str) -> list[str]:
    """``dependency <package> <vuln id>`` per vulnerability; descriptions are never read out."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        out = []
        for dep in data["dependencies"]:
            for vuln in dep.get("vulns") or []:
                out.append(f"dependency {_safe(dep['name'])} {_safe(vuln['id'])}")
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise NoVerdict("the audit file is not a readable pip-audit JSON file") from exc


def read_guard_denials(path: str, start: date) -> Counter[str]:
    """Denials per rule whose ``at`` date is on or after ``start``; bad lines are ignored."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise NoVerdict("the guard log is not readable") from exc
    counts: Counter[str] = Counter()
    for line in text.splitlines():
        try:
            rec: Any = json.loads(line)
            if rec["decision"] != "deny" or date.fromisoformat(str(rec["at"])[:10]) < start:
                continue
            counts[_safe(rec["rule"])] += 1
        except (ValueError, KeyError, TypeError):
            continue
    return counts


def route(finding: str, visibility: str) -> str:
    kind = finding.split(" ", 1)[0]
    where = "advisory-draft" if visibility == "public" and kind in _VULNERABILITIES else "issue"
    return f"route {where} {finding}"


def count_kinds(findings: list[str]) -> dict[str, int]:
    """Findings per kind, keyed with ``-`` written ``_`` (the path ``security.counts.<key>``)."""
    kinds = Counter(f.split(" ", 1)[0] for f in findings)
    return {k.replace("-", "_"): kinds[k] for k in KINDS}


def candidates(findings: list[str], visibility: str) -> list[dict[str, str]]:
    """One candidate per kind with a finding routed to an issue, to drive its count to 0."""
    counts = count_kinds(findings)
    issues = (f for f in findings if route(f, visibility).startswith("route issue"))
    routed = {f.split(" ", 1)[0] for f in issues}
    out = []
    for kind in KINDS:
        if kind not in routed:
            continue
        key = kind.replace("-", "_")
        out.append(
            {
                "title": f"security: no new {kind} findings in the next period",
                "priority": "p2",
                "verify_by": f"security.counts.{key} == 0",
                "body": f"The retro security pass found {counts[key]} {kind} finding(s). "
                "The number counts findings added since the recorded head, "
                "not findings left in the tree. "
                "Run `factory-tools retro security` for the list.",
                "kind": "code",
            }
        )
    return out


def merge_facts(current: dict[str, Any], head: str, findings: list[str]) -> str:
    """The facts file text with the key ``security`` set (sorted keys, trailing newline).

    Raises ``ValueError`` for a security action without a usable ``op`` and ``value``.
    """
    counts = count_kinds(findings)
    data = {**current, "security": {"head": head, "counts": counts}}
    prev = data.get("previous_retro")
    for a in prev.get("actions", []) if isinstance(prev, dict) else []:
        v = a.get("verify_by") if isinstance(a, dict) else None
        if not isinstance(v, dict) or not str(v.get("metric", "")).startswith("security."):
            continue
        value = v.get("value")
        if v.get("op") not in _OPS or isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("--facts has a security action without a usable op and value")
        cur = _lookup(data, str(v["metric"]))
        v["current"] = cur
        v["met"] = None if cur is None else _OPS[v["op"]](cur, value)
    return json.dumps(data, sort_keys=True, indent=2) + "\n"


def _read_facts(path: str) -> dict[str, Any]:
    target = Path(path)
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("--facts is not a readable JSON file") from exc
    if not isinstance(data, dict):
        raise ValueError("--facts is not a JSON object")
    return data


def run_command(args: Any) -> int:
    try:
        current = _read_facts(args.facts) if args.facts else {}
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        base, start, stamp = _window(args.since)
        findings, skipped = scan_window(base, stamp)
        head = _text(_git("rev-parse", "HEAD")).strip() if args.facts else ""
        if args.audit:
            findings += read_audit(args.audit)
        guard: list[str] = []
        if args.guard_log:
            name = _safe(Path(args.guard_log).name)
            counts = read_guard_denials(args.guard_log, start)
            guard = [f"guard-denial {name} {r} count={n}" for r, n in sorted(counts.items())]
            guard.append(f"guard-denials total={sum(counts.values())}")
    except NoVerdict as exc:
        print(f"no verdict: {exc}", file=sys.stderr)
        return 4
    try:
        merged = merge_facts(current, head, findings) if args.facts else ""
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        for target in (args.facts, args.candidates):
            if target and (Path(target).is_dir() or not Path(target).resolve().parent.is_dir()):
                raise OSError(target)
        if args.facts:
            facts = Path(args.facts)
            facts.write_text(merged, encoding="utf-8")
            if facts.name == JSON_NAME and (facts.parent / MD_NAME).is_file():
                md = render(json.loads(merged))[1]
                (facts.parent / MD_NAME).write_text(md, encoding="utf-8", newline="\n")
        if args.candidates:
            text = json.dumps(candidates(findings, args.visibility), indent=2) + "\n"
            Path(args.candidates).write_text(text, encoding="utf-8")
    except OSError:
        print("error: cannot write the output file", file=sys.stderr)
        return 2
    out = [*findings, *skipped, *guard, *(route(f, args.visibility) for f in findings)]
    sys.stdout.buffer.write(("\n".join(out) + "\n" if out else "").encode("utf-8"))
    return 0


def add_parser(cmds: Any) -> None:
    s = cmds.add_parser("security", help="security findings of a window (offline, read-only)")
    s.add_argument("--since", required=True, help="a git ref or YYYY-MM-DD")
    s.add_argument("--visibility", choices=("public", "private"), default="public")
    s.add_argument("--audit", help="pip-audit JSON file")
    s.add_argument("--guard-log", help="JSON lines file of guard decisions")
    s.add_argument("--facts", help="retro facts JSON file to merge security.head and counts into")
    s.add_argument("--candidates", help="write one retro action candidate per finding kind")
    s.set_defaults(func=run_command)
