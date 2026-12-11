"""``factory-tools retro report init|check`` and ``retro actions`` (spec section 20, Outputs).

The deterministic part of a retrospective: the report skeleton with the nine agenda headings, the
check of a finished report, and the action issues (at most 7, the rest as a Watched list).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

from factory_tools import lessons, pick, retro
from factory_tools import profile as profile_mod

TITLES = (
    "Previous retro actions",
    "What went wrong",
    "Architecture drift",
    "Flaky tests",
    "Error triage",
    "Security review",
    "Tech debt",
    "Docs and design drift",
    "Improvements to the factory itself",
)
MAX_ACTIONS = 7
FACTORY_REPO = "Shashkist/factory"
LABEL = "from:retro"
LABEL_COLOR = "5319e7"
LABEL_DESCRIPTION = "Action opened by a retro"
RANK = {"p0": 0, "p1": 1, "p2": 2}
KINDS = ("methodology", "code")
_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*$")
_AGENDA = re.compile(r"^(\d)\.\s+(.*)$")
_WATCHED = re.compile(r"^#{1,6}\s+Watched\s*$", re.M)
_ACTIONS = re.compile(r"^#{1,6}\s+Actions\s*$", re.M)
_ITEM = re.compile(r"^(?:[-*]|\d+\.)\s+")
_LINK = re.compile(r"#\d+|https?://\S+|\bD\d+\b|\bL\d+\b")
_VERIFY = re.compile(r"\s*(\w+(?:\.\w+)*)\s*(<=|>=|==|!=|<|>)\s*(-?\d+(?:\.\d+)?)\s*")
_ISSUE_URL = re.compile(r"/issues/(\d+)")
_BODY = {
    2: "_Write each item with its evidence, root cause and a link._",
    9: "_Write the improvements to the factory itself, each with a link._",
}


def _usage(msg: str) -> int:
    print(msg, file=sys.stderr)
    return 2


def _folder(profile: str) -> Path:
    prof, root, _ = retro.load_context(profile)
    owned = prof.owner_files if prof else profile_mod.OwnerFiles()
    return root / Path(owned.decisions).parent / "retros"


def _previous_lines(facts: dict[str, Any], repo_now: str = "") -> list[str]:
    acts = (facts.get("previous_retro") or {}).get("actions") or []
    if not acts:
        return ["No actions from the previous retro."]
    lines = []
    for a in acts:
        v = a.get("verify_by") or {}
        met = v.get("met")
        verdict = "unknown" if met is None else "working" if met else "not working"
        own = (repo_now or str(facts.get("repo") or "")).lower()
        repo = str(a.get("repo") or "")
        ref = f"{repo}#" if repo and repo.lower() != own else "#"
        lines.append(
            f"- {ref}{a.get('issue')} {v.get('metric')} now {v.get('current')} "
            f"(target: {v.get('metric')} {v.get('op')} {v.get('value')}), "
            f"{a.get('state')}: {verdict}"
        )
    return lines


def _flaky_lines(facts: dict[str, Any]) -> list[str]:
    scan = facts.get("flaky")
    if not isinstance(scan, dict):
        return ["Not yet automated."]
    tests = scan.get("tests") or []
    if not tests:
        return ["No flaky tests in the period."]
    lines = []
    for t in tests:
        issue = f", #{t['issue']}" if t.get("issue") else ""
        lines.append(f"- {t.get('test')}: {t.get('flakes')} flakes{issue}")
    return lines


def _error_lines(facts: dict[str, Any]) -> list[str]:
    errors = facts.get("errors")
    if not isinstance(errors, dict):
        return ["Not yet automated."]
    rows = errors.get("open") or []
    if not rows:
        return ["No open error issues."]
    return [
        f"- #{e.get('issue')} {e.get('age_days')} days, count {e.get('count')}: {e.get('title')}"
        for e in rows
    ]


def _head_lines(root: Path | None = None) -> list[str]:
    """``head: <sha>`` of the checkout at the profile root; none outside git."""
    try:
        r = subprocess.run(
            ["git", "-C", str(root or Path.cwd()), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
        )
    except OSError:
        return []
    sha = r.stdout.strip()
    return [f"head: {sha}"] if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", sha) else []


def render(repo: str, day: date, facts: dict[str, Any], root: Path | None = None) -> str:
    out = [
        f"# Retro {day.isoformat()}", "", "status: unfinished", *_head_lines(root), f"repo: {repo}",
        f"period: {facts.get('since')} to {facts.get('until')}", "",
    ]  # fmt: skip
    for i, title in enumerate(TITLES, 1):
        body = (
            _previous_lines(facts, repo) if i == 1
            else _flaky_lines(facts) if i == 4
            else _error_lines(facts) if i == 5
            else [_BODY.get(i, "Not yet automated.")]
        )  # fmt: skip
        out += [f"## {i}. {title}", "", *body, ""]
    return "\n".join(out)


def run_init(args: Any) -> int:
    try:
        facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
        if not isinstance(facts, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as exc:
        return _usage(f"retro report init: cannot use --facts {args.facts}: {exc}")
    if args.flaky:
        try:
            facts["flaky"] = json.loads(Path(args.flaky).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return _usage(f"retro report init: cannot use --flaky {args.flaky}: {exc}")
        scan = facts["flaky"]
        tests = scan.get("tests") if isinstance(scan, dict) else None
        if not isinstance(tests, list) or not all(isinstance(t, dict) for t in tests):
            return _usage(
                f"retro report init: cannot use --flaky {args.flaky}: "
                "tests is not a list of objects"
            )
    text = render(args.repo, args.date, facts, retro.load_context(args.profile)[1])
    if args.dry_run:
        print(text)
        return 0
    folder = _folder(args.profile)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{args.date.isoformat()}.md"
    n = 1
    while path.exists():
        n += 1
        path = folder / f"{args.date.isoformat()}-{n}.md"
    path.write_text(text, encoding="utf-8", newline="\n")
    print(path)
    return 0


def _unlinked(lines: list[str]) -> list[str]:
    """The list items of ``lines`` (with their indented continuation) that hold no link."""
    items: list[list[str]] = []
    cur: list[str] | None = None
    for ln in lines:
        if _ITEM.match(ln):
            cur = [ln]
            items.append(cur)
        elif ln.strip() and ln[0].isspace() and cur is not None:
            cur.append(ln)
        elif ln.strip():
            cur = None
    texts = [" ".join(s.strip() for s in it) for it in items]
    return [t for t in texts if not _LINK.search(t)]


def problems(text: str) -> list[str]:
    lines = text.splitlines()
    found: list[tuple[int, int, str]] = []  # (line index, number, title)
    for i, ln in enumerate(lines):
        m = _HEADING.match(ln)
        a = _AGENDA.match(m.group(1)) if m else None
        if a:
            found.append((i, int(a.group(1)), a.group(2).strip().lower()))
    out = []
    if retro.status_of(lines) not in ("complete", "unfinished"):
        out.append("no `status: complete` or `status: unfinished` line in the first 15 lines")
    at: list[int] = []
    for n, title in enumerate(TITLES, 1):
        hit = next((f for f in found if f[1] == n and f[2] == title.lower()), None)
        if hit:
            at.append(hit[0])
        else:
            out.append(f"missing heading: {n}. {title}")
    if len(at) == len(TITLES):
        if at != sorted(at):
            out.append("the nine agenda headings are out of order")
        else:
            for t in _unlinked(lines[at[1] + 1 : at[2]]):
                out.append(f"item under heading 2 has no link (#n, URL, D<n> or L<n>): {t}")
    return out


def run_check(args: Any) -> int:
    try:
        text = Path(args.file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return _usage(f"retro report check: cannot read {args.file}: {exc}")
    found = problems(text)
    for p in found:
        print(p, file=sys.stderr)
    return 1 if found else 0


# ------------------------------------------------------------------------------ actions


def _gh(*args: str, stdin: str | None = None) -> str:
    r = subprocess.run(
        ["gh", *args], input=stdin, capture_output=True, text=True, encoding="utf-8",
        errors="replace",
    )  # fmt: skip
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {(r.stderr or '').strip()}")
    return r.stdout


# Optional candidate fields that reach a gh call or the report: strings when present.
_TEXT_FIELDS = ("body", "repo", "type", "public_title", "public_body")


def parse_candidates(
    raw: Any, names: dict[str, str] | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """The candidates ranked (p0 first, ties in file order), and the problems found."""
    if not isinstance(raw, list):
        return [], ["the candidates file is not a JSON list"]
    bad, good = [], []
    for i, c in enumerate(raw):
        raw_title = c.get("title", "") if isinstance(c, dict) else ""
        title = raw_title.strip() if isinstance(raw_title, str) else ""
        name = title or f"candidate {i + 1}"
        if not title:
            wrong = bool(raw_title) and not isinstance(raw_title, str)
            bad.append(f"{name}: " + ("title is not a string" if wrong else "no title"))
        elif not isinstance(c.get("priority"), str) or c["priority"] not in RANK:
            bad.append(f"{name}: priority is not p0, p1 or p2")
        elif not isinstance(c.get("verify_by"), str) or not _VERIFY.fullmatch(c["verify_by"]):
            bad.append(f"{name}: verify_by is not '<metric> <op> <value>'")
        elif c.get("kind") is not None and (
            not isinstance(c["kind"], str) or c["kind"] not in KINDS
        ):
            bad.append(f"{name}: kind is not methodology or code")
        elif isinstance(c.get("type"), str) and _is_not_a_type(c["type"], names or {}):
            bad.append(f"{name}: type {c['type']} is a status or priority key, not a type")
        elif nope := next(
            (k for k in _TEXT_FIELDS if c.get(k) is not None and not isinstance(c[k], str)), None
        ):
            bad.append(f"{name}: {nope} is not a string")
        else:
            good.append({**c, "title": title})
    return sorted(good, key=lambda c: RANK[c["priority"]]), bad


_MISSING_LABEL = re.compile(r"could not add label: '(.*)' not found")


def _is_not_a_type(value: str, names: dict[str, str]) -> bool:
    """A type is a type key: never a status or priority key, nor a name that resolves to the
    label of one (in the profile's `labels`, or by default)."""
    kind = value.removeprefix("type:")
    keys = (*pick.STATUS_KEYS, *pick.PRIORITY_KEYS)
    if kind in keys:
        return True
    taken = {names.get(k) or pick.DEFAULT_LABELS.get(k) for k in keys}
    return names.get(kind, f"type:{kind}") in taken


def _priority_label(c: dict[str, Any], own: bool, names: dict[str, str]) -> str:
    """The priority label: the profile's in the own repository, `priority:<p>` elsewhere."""
    p = str(c["priority"])
    return names.get(p, f"priority:{p}") if own else f"priority:{p}"


def _issue_labels(c: dict[str, Any], own: bool, names: dict[str, str]) -> list[str]:
    """The labels of an opened issue: ready and type only in the own repository. `names` is
    the lenient `labels` map of the profile (as `pick` reads it)."""
    labels = [LABEL, _priority_label(c, own, names)]
    if own:
        kind = str(c.get("type") or "feature").removeprefix("type:") or "feature"
        labels += [names.get("ready", pick.READY), names.get(kind, f"type:{kind}")]
    return labels


def _create_issue(
    repo: str, title: str, labels: list[str], body: str, fatal: tuple[str, ...] = (LABEL,)
) -> str:
    """`gh issue create`; a label the repo lacks is a warning, the issue is made without it,
    except the `fatal` ones (the create fails)."""
    while True:
        args = ["issue", "create", "-R", repo, "--title", title]
        for lb in labels:
            args += ["--label", lb]
        try:
            return _gh(*args, "--body-file", "-", stdin=body)
        except RuntimeError as exc:
            m = _MISSING_LABEL.search(str(exc))
            if not m or m.group(1) not in labels or m.group(1) in fatal:
                raise
            labels = [lb for lb in labels if lb != m.group(1)]
            print(f"retro actions: warning: label {m.group(1)} not in {repo}", file=sys.stderr)


def _target(c: dict[str, Any], client: str) -> str:
    """The repository a candidate is filed in: its kind wins over its repo."""
    if c.get("kind") == "methodology":
        return FACTORY_REPO
    return client if c.get("kind") == "code" else c.get("repo") or client


# Letters whose Unicode name does not give their ASCII spelling (the name rule below covers
# the rest): NFKD leaves them whole and the ASCII filter would delete them.
_LATIN = {
    "ß": "ss", "ẞ": "ss", "þ": "th", "Þ": "th", "ð": "d", "Ð": "d", "ı": "i",
    "ŋ": "n", "Ŋ": "n",
}  # fmt: skip
_LATIN_NAME = re.compile(
    r"LATIN (?:(?:SMALL|CAPITAL) (?:LETTER|LIGATURE)|LETTER SMALL CAPITAL)"
    r"(?: SMALL CAPITAL)? ([A-Z]{1,2})(?: WITH .*)?"
)


def _fold_char(ch: str) -> str:
    """One character as lowercase ASCII letters and digits ('' when it has none)."""
    if ch.isascii():
        return ch.lower() if ch.isalnum() else ""
    if ch in _LATIN:
        return _LATIN[ch]
    m = _LATIN_NAME.fullmatch(unicodedata.name(ch, ""))
    return m.group(1).lower() if m else ""


def _fold(text: str) -> str:
    """NFKD-fold, then spell each letter in ASCII by its name; keep ASCII letters and digits.

    NFKD (not NFKC) comes first so canonically equivalent texts fold the same and an accented
    letter becomes its base letter plus a mark, which is dropped.
    """
    return "".join(map(_fold_char, unicodedata.normalize("NFKD", text)))


def _unfoldable(text: str) -> bool:
    """True when a non-ASCII letter or decimal digit of the text folds to nothing."""
    return any(
        unicodedata.category(ch)[0] == "L" or unicodedata.category(ch) == "Nd"
        for ch in unicodedata.normalize("NFKD", text)
        if not ch.isascii() and not _fold_char(ch)
    )


def _public_text(c: dict[str, Any], client: str) -> tuple[str, str] | str:
    """The public title and body of a methodology candidate, or the problem with them."""
    title, body = (str(c.get(k) or "").strip() for k in ("public_title", "public_body"))
    name = c["title"].strip()
    if not title or not body:
        return f"{name}: no public_title and public_body"
    owner, _, repo = client.partition("/")
    copied = (title, body, str(c.get("verify_by") or ""), str(c.get("priority") or ""))
    joined = "\n".join(copied)
    flat = _fold(joined)
    if any(t and t in flat for t in map(_fold, (client, owner, repo))):
        return f"{name}: the public text names the client"
    if _unfoldable(joined):
        return f"{name}: the public text has letters that cannot be checked against the client name"
    return title, body


def _root(profile: str) -> Path:
    """The client repository root: the git top level, else the profile root, else the cwd."""
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )  # fmt: skip
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip()).resolve()
    except OSError:
        pass
    try:
        return retro.load_context(profile)[1].resolve()
    except Exception:  # noqa: BLE001 - any trouble reading a profile falls back to the cwd
        return Path.cwd().resolve()


def _append_to_section(text: str, heading: re.Pattern[str], lines: list[str]) -> str | None:
    """``text`` with ``lines`` at the end of the section of ``heading`` (None if it has none)."""
    m = heading.search(text)
    if not m:
        return None
    nxt = re.search(r"^#{1,6}\s", text[m.end() :], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    out = text[:end].rstrip("\n") + "\n" + "\n".join(lines) + "\n"
    return out + ("\n" + text[end:] if end < len(text) else "")


def _with_actions(text: str, opened: list[str], watched: list[str]) -> str:
    """``text`` with the opened actions and the Watched entries at the end of their sections."""
    if opened:
        done = _append_to_section(text, _ACTIONS, opened)
        if done is None:
            m = _WATCHED.search(text)
            head, tail = (text[: m.start()], text[m.start() :]) if m else (text, "")
            head = head.rstrip("\n") + "\n\n## Actions\n\n" + "\n".join(opened) + "\n\n"
            done = head + tail
        text = done
    if watched:
        done = _append_to_section(text, _WATCHED, watched)
        if done is None:
            done = text.rstrip("\n") + "\n\n## Watched\n\n" + "\n".join(watched) + "\n"
        text = done
    return text


def _write_report(report: Path, text: str) -> None:
    """Replace the report in one step, so a killed run leaves the old or the new file."""
    tmp = report.with_name(report.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, report)


def _section(text: str, heading: re.Pattern[str]) -> list[str]:
    m = heading.search(text)
    if not m:
        return []
    rest = text[m.end() :]
    nxt = re.search(r"^#{1,6}\s", rest, re.M)
    return (rest[: nxt.start()] if nxt else rest).splitlines()


def _listed_actions(text: str) -> int:
    """How many action items the report already lists under its Actions heading."""
    return sum(1 for ln in _section(text, _ACTIONS) if _ITEM.match(ln))


def _action_line(repo: str, c: dict[str, Any], own: str, number: str, verify: str) -> str:
    """The Actions line of an opened issue (the repository named when it is not ``own``)."""
    mine = "" if repo.lower() == own.lower() else repo
    return f"- {mine}#{number} ({c['priority']}) Verify by: {' '.join(verify.split())}"


_ACTION_REF = re.compile(r"^(?:[-*]|\d+\.)\s+(?:([\w.-]+/[\w.-]+))?#(\d+)\b")


def _listed_numbers(text: str, own: str) -> set[tuple[str, int]]:
    """The (repository, number) of the issues the Actions section lists."""
    out = set()
    for ln in _section(text, _ACTIONS):
        m = _ACTION_REF.match(ln)
        if m:
            out.add(((m.group(1) or own).lower(), int(m.group(2))))
    return out


def _watched_lines(text: str) -> set[str]:
    """The Watched entries without their bullet."""
    out = set()
    for ln in _section(text, _WATCHED):
        m = re.match(r"^[-*]\s+(.*?)\s*$", ln)
        if m:
            out.add(m.group(1))
    return out


def _watch_line(c: dict[str, Any], repo: str) -> str:
    """The Watched entry written for a candidate (after its bullet)."""
    return f"{c['title']} ({c['priority']}, {repo}; {' '.join(c['verify_by'].split())})"


def run_actions(args: Any) -> int:
    try:
        return _run_actions(args)
    except OSError as exc:  # a report that cannot be written
        print(f"retro actions: cannot write the report: {exc}", file=sys.stderr)
        return 1


def _run_actions(args: Any) -> int:
    try:
        raw = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
        report = Path(args.report)
        text = report.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        return _usage(f"retro actions: cannot read the input: {exc}")
    pp = Path(getattr(args, "profile", profile_mod.DEFAULT_PATH))
    names = pick.read_labels(pp)
    ranked, bad = parse_candidates(raw, names)
    if bad:
        return _usage("retro actions: nothing posted. " + "; ".join(bad))
    texts: dict[int, tuple[str, str]] = {}  # id(candidate) -> the title and body that are sent
    for c in ranked:
        own = c.get("body") or ""
        target = _target(c, args.repo).lower()
        if target != FACTORY_REPO.lower() or args.repo.lower() == target:
            texts[id(c)] = (c["title"], own)
        elif getattr(args, "visibility", "private") == "public":
            if c.get("kind") != "methodology":
                texts[id(c)] = (c["title"], own)
                continue
            try:
                root = _root(getattr(args, "profile", profile_mod.DEFAULT_PATH))
                rel = report.resolve().relative_to(root).as_posix()
            except ValueError:
                return _usage("retro actions: nothing posted. the report is outside the repository")
            link = f"https://github.com/{args.repo}/blob/HEAD/{rel}"
            texts[id(c)] = (c["title"], f"{own}\n\nRetro: {link}".lstrip("\n"))
        else:
            pub = _public_text(c, args.repo)
            if isinstance(pub, str):
                return _usage(f"retro actions: nothing posted. {pub}")
            texts[id(c)] = pub
    known: dict[str, dict[str, int | None]] = {}  # repo -> title -> number (None: not open yet)
    todo = []
    adopt: list[tuple[str, dict[str, Any], int]] = []  # open, made by a run killed before listing
    listed = _listed_numbers(text, args.repo)
    watched_before = _watched_lines(text)
    try:
        for c in ranked:
            repo = _target(c, args.repo)
            if repo.lower() not in (args.repo.lower(), FACTORY_REPO.lower()):
                print(f"retro actions: refused {repo}: not the reviewed repo", file=sys.stderr)
                continue
            if repo not in known:
                out = _gh(
                    "issue", "list", "-R", repo, "--label", LABEL, "--limit", "1000",
                    "--json", "number,title",
                )  # fmt: skip
                known[repo] = {
                    str(i.get("title")).strip(): i.get("number") for i in json.loads(out or "[]")
                }
            title, text_sent = texts[id(c)]
            if title in known[repo]:
                number = known[repo][title]
                known[repo][title] = None
                if isinstance(number, int) and (repo.lower(), number) not in listed:
                    listed.add((repo.lower(), number))
                    adopt.append((repo, c, number))
            elif _watch_line(c, repo) in watched_before:
                known[repo][title] = None
            else:
                known[repo][title] = None
                todo.append((repo, c, title, text_sent))
    except (RuntimeError, ValueError) as exc:
        return _usage(f"retro actions: {exc}")
    watched: list[str] = []
    room = max(MAX_ACTIONS - _listed_actions(text) - len(adopt), 0)
    if not args.dry_run and adopt:
        lines = [_action_line(repo, c, args.repo, str(n), c["verify_by"]) for repo, c, n in adopt]
        text = _with_actions(text, lines, [])
        _write_report(report, text)
    for repo, c, _, _ in todo[room:]:
        watched.append("- " + _watch_line(c, repo))
    code = 0
    labelled: set[str] = set()
    for repo, c, title, text_sent in todo[:room]:
        if args.dry_run:
            print(f"would open {repo} {title}")
            continue
        verify = " ".join(c["verify_by"].split())
        body = f"{text_sent}\n\nVerify by: {verify}\n".lstrip("\n")
        if repo not in labelled:
            labelled.add(repo)
            try:
                _gh(
                    "label", "create", LABEL, "-R", repo, "--color", LABEL_COLOR,
                    "--description", LABEL_DESCRIPTION,
                )  # fmt: skip
            except RuntimeError as exc:
                if "already exists" not in str(exc):
                    print(f"retro actions: warning: {exc}", file=sys.stderr)
        try:
            own = repo.lower() == args.repo.lower()
            labels = _issue_labels(c, own, names)
            fatal = (LABEL, _priority_label(c, own, names)) if own else (LABEL,)
            url = _create_issue(repo, title, labels, body, fatal)
        except RuntimeError as exc:
            print(f"retro actions: {exc}", file=sys.stderr)
            code = 1
            watched.append("- " + _watch_line(c, repo))
            continue
        m = _ISSUE_URL.search(url)
        ref = f"{repo}#{m.group(1)}" if m else repo
        print(f"opened {ref} {title}")
        line = _action_line(repo, c, args.repo, m.group(1) if m else "?", verify)
        text = _with_actions(text, [line], [])
        _write_report(report, text)
    if not args.dry_run and watched:
        _write_report(report, _with_actions(text, [], watched))
    return code


def promotions(ledgers: list[list[lessons.Entry]]) -> list[tuple[str, int, int]]:
    """(cause, seen, ledgers) for each cause seen at least twice, most seen first."""
    seen: dict[str, list[int]] = {}
    for entries in ledgers:
        here: dict[str, int] = {}
        for e in entries:
            cause = e.get("cause")
            if cause and e.status != "retired":
                here[cause] = here.get(cause, 0) + e.count
        for cause, n in here.items():
            seen.setdefault(cause, []).append(n)
    found = [(c, sum(n), len(n)) for c, n in seen.items() if sum(n) >= 2]
    return sorted(found, key=lambda t: (-t[1], t[0]))


def run_promote(args: Any) -> int:
    ledgers = []
    seen_paths: set[Path] = set()
    for path in args.ledger:
        try:
            key = Path(path).resolve()
            if key in seen_paths:
                continue
            seen_paths.add(key)
            ledgers.append(lessons.entries_of(lessons.parse(Path(path).read_text("utf-8-sig"))))
        except (OSError, UnicodeDecodeError) as exc:
            return _usage(f"retro promote: cannot read {path}: {exc}")
    found = promotions(ledgers)
    for cause, n, k in found:
        print(f"promote {cause} seen {n}x in {k} ledger{'' if k == 1 else 's'}")
    if not found:
        print("no promotion candidates")
    return 0


def run_lessons(args: Any) -> int:
    by_layer: dict[str, list[lessons.Entry]] = {}
    for path in args.ledger:
        try:
            text = Path(path).read_text("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            return _usage(f"retro report lessons: cannot read {path}: {exc}")
        for e in lessons.entries_of(lessons.parse(text)):
            try:
                new = date.fromisoformat(e.get("date") or "") >= args.since
            except ValueError:
                new = False
            if new:
                by_layer.setdefault(e.layer, []).append(e)
    unknown = [e for k, v in by_layer.items() if k not in lessons.LAYERS for e in v]
    groups = [(k, by_layer.get(k, [])) for k in lessons.LAYERS] + [("unknown", unknown)]
    for layer, found in groups:
        if found:
            print(f"## {layer}")
            for e in found:
                print(f"L{e.number} {e.title}")
    if not by_layer:
        print("no new lessons")
    return 0


def add_parsers(cmds: Any) -> None:
    r = cmds.add_parser("report", help="the retro report: init a skeleton, check a finished one")
    sub = r.add_subparsers(dest="report_command", required=True)
    i = sub.add_parser("init", help="write the report skeleton with the nine agenda headings")
    i.add_argument("--repo", required=True, help="owner/name")
    i.add_argument("--date", type=retro._iso_date, required=True, help="YYYY-MM-DD")
    i.add_argument("--facts", required=True, help="retro-facts.json of `retro collect`")
    i.add_argument("--flaky", help="the --json file of `flaky scan`: fills item 4")
    i.add_argument("--profile", default=profile_mod.DEFAULT_PATH)
    i.add_argument("--dry-run", action="store_true", help="print the report, write nothing")
    i.set_defaults(func=run_init)
    c = sub.add_parser("check", help="exit 0 when the report is valid, 1 when not")
    c.add_argument("file")
    c.set_defaults(func=run_check)
    ls = sub.add_parser("lessons", help="the lessons dated since a day, grouped by layer")
    ls.add_argument("--ledger", action="append", required=True, help="a ledger, repeatable")
    ls.add_argument("--since", type=retro._iso_date, required=True, help="YYYY-MM-DD")
    ls.set_defaults(func=run_lessons)
    a = cmds.add_parser("actions", help="open the action issues (at most 7), list the rest")
    a.add_argument("--repo", required=True, help="owner/name, the default repository")
    a.add_argument("--candidates", required=True, help="JSON list of candidate actions")
    a.add_argument("--report", required=True, help="the report the actions are recorded in")
    a.add_argument("--dry-run", action="store_true", help="post and write nothing")
    a.add_argument(
        "--visibility", choices=("public", "private"), default="private",
        help="visibility of the --repo repository (default private)",
    )  # fmt: skip
    a.set_defaults(func=run_actions)
    p = cmds.add_parser("promote", help="the causes seen at least twice over lessons ledgers")
    p.add_argument("--ledger", action="append", required=True, help="a lessons ledger, repeatable")
    p.set_defaults(func=run_promote)
