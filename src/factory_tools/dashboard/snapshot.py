#!/usr/bin/env python3
"""Build snapshot.json for the factory dashboard, for every repository in a repos.yaml.

Without --fixtures the data comes from the `gh` CLI (GH_TOKEN from the environment).
With --fixtures <dir>, repository owner/name is read from <dir>/<owner>__<name>/.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, cast

import yaml

from factory_tools import visibility
from factory_tools.dashboard.health import health
from factory_tools.progress import repo_rows

CLAIM_MARKER = "<!-- pulsesign-issue-claim"
CLAIM_END = "-->"
DAYS = 14
WORKFLOWS = ("CI", "Deploy", "Smoke")
GH_TIMEOUT = 60  # seconds, per gh call
TOKEN_VAR = "FACTORY_PRIVATE_READ_TOKEN"  # read token for private repositories
MAP_VAR = "FACTORY_APP_TOKENS"  # JSON map owner -> GitHub App installation token (D138)
SECRET_VARS = visibility.SECRET_VARS  # never in a gh child's environment
SLUG_RE = re.compile(r"[A-Za-z0-9-]+")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def parse_claim(body: str) -> dict[str, Any] | None:
    """The JSON inside a claim comment, or None if the comment is not a claim."""
    if CLAIM_MARKER not in body:
        return None
    try:
        parsed = json.loads(body.split(CLAIM_MARKER, 1)[1].split(CLAIM_END, 1)[0])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def current_claim(issue: int, comments: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The first claim comment that is not released wins (as scripts/issue_lock.py)."""
    for comment in comments:
        parsed = parse_claim(comment.get("body", ""))
        if parsed is not None and "released" not in parsed:
            return {
                "issue": issue,
                "session": parsed.get("session"),
                "step": parsed.get("step"),
                "branch": parsed.get("branch"),
                "heartbeat": parsed.get("heartbeat"),
            }
    return None


def label_values(issue: dict[str, Any], prefix: str) -> list[str]:
    names = [lb["name"] for lb in issue["labels"]]
    return [n[len(prefix):] for n in names if n.startswith(prefix)]


def count_issues(issues: list[dict[str, Any]]) -> dict[str, Any]:
    open_issues = [i for i in issues if i["state"] == "OPEN"]
    out: dict[str, Any] = {
        "open": len(open_issues),
        "closed": len(issues) - len(open_issues),
        "by_status": {},
        "by_phase": {},
        "by_priority": {},
    }
    for key, prefix in (
        ("by_status", "status:"),
        ("by_phase", "phase:"),
        ("by_priority", "priority:"),
    ):
        for issue in open_issues:
            for value in label_values(issue, prefix):
                out[key][value] = out[key].get(value, 0) + 1
    return out


def queue(issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open ready issues, highest priority first, then by number."""
    ready = []
    for i in issues:
        if i["state"] == "OPEN" and "ready" in label_values(i, "status:"):
            prio = (label_values(i, "priority:") or ["p9"])[0]
            ready.append(
                {"number": i["number"], "title": i["title"], "url": i["url"], "priority": prio}
            )
    return sorted(ready, key=lambda r: (r["priority"], r["number"]))


def parse_decisions(text: str) -> list[dict[str, str]]:
    return [
        {"id": m.group(1), "title": m.group(2).strip()}
        for m in re.finditer(r"^## (D\d+) · (.+)$", text, re.M)
    ]


def parse_owner_open(text: str) -> list[dict[str, str]]:
    return [
        {"id": m.group(1), "title": m.group(2).strip().removesuffix(".")}
        for m in re.finditer(r"^- \[ \] \*\*(O\d+) · (.+?)\*\*", text, re.M)
    ]


def throughput(issues: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    today = now.astimezone(UTC).date()
    first = today - timedelta(days=DAYS - 1)
    per_day = [0] * DAYS
    hours: list[float] = []
    incidents = 0
    for issue in issues:
        if issue["state"] == "OPEN" and "incident" in label_values(issue, "type:"):
            incidents += 1
        if issue["state"] != "CLOSED" or not issue.get("closedAt"):
            continue
        if issue.get("stateReason", "COMPLETED") not in ("COMPLETED", None):
            continue  # not planned / duplicate: superseded work is not throughput
        closed = parse_time(issue["closedAt"])
        offset = (closed.astimezone(UTC).date() - first).days
        if 0 <= offset < DAYS:
            per_day[offset] += 1
            hours.append((closed - parse_time(issue["createdAt"])).total_seconds() / 3600)
    return {
        "closed_per_day": per_day,
        "median_lead_time_hours": statistics.median(hours) if hours else 0,
        "open_incidents": incidents,
    }


def pr_summary(prs: list[dict[str, Any]]) -> dict[str, Any]:
    merged = sorted(
        (p for p in prs if p["state"] == "MERGED"), key=lambda p: p["mergedAt"], reverse=True
    )
    return {
        "open": [
            {"number": p["number"], "title": p["title"], "url": p["url"]}
            for p in prs
            if p["state"] == "OPEN"
        ],
        "merged": [
            {"number": p["number"], "title": p["title"], "url": p["url"],
             "merged_at": p["mergedAt"]}
            for p in merged
        ],
    }


def latest_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    latest: dict[str, dict[str, Any]] = {}
    for run in runs:
        if run.get("headBranch") != "main":
            continue
        name = run["workflowName"]
        if name not in latest or run["createdAt"] > latest[name]["createdAt"]:
            latest[name] = run
    return {
        n: {"status": r["status"], "conclusion": r["conclusion"], "url": r["url"]}
        for n, r in latest.items()
    }


_FACTS = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.facts\.json$")


def facts_order(names: Iterable[str]) -> list[str]:
    """The facts file names (`<date>.facts.json`, `<date>-<n>.facts.json`) oldest first, by date
    then number (no suffix is 1, and newer than `-1` of the same date); names with an impossible
    date and other names are ignored."""
    keyed = []
    for name in names:
        m = _FACTS.match(name)
        if not m:
            continue
        try:
            date.fromisoformat(m.group(1))
        except ValueError:
            continue
        keyed.append(((m.group(1), int(m.group(2) or 1), m.group(2) is None), name))
    return [n for _, n in sorted(keyed)]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def app_tokens() -> dict[str, str]:
    """Installation tokens by lower-case owner; a missing, blank or malformed map gives none."""
    raw = os.environ.get(MAP_VAR, "").strip()
    try:
        data = json.loads(raw) if raw else {}
    except (ValueError, RecursionError):  # a deeply nested map is as malformed as any other
        data = None
    if not isinstance(data, dict):
        print(f"warning: {MAP_VAR} is not a JSON object, installations ignored", file=sys.stderr)
        return {}
    return {str(k).lower(): v.strip() for k, v in data.items() if isinstance(v, str) and v.strip()}


def private_token(repo: str, tokens: dict[str, str] | None = None) -> str:
    """The owner's installation token wins over the legacy read token. `tokens` is the map
    already read by `app_tokens()` (the build reads it once); without it the map is read here."""
    owner = repo.split("/", 1)[0].lower()
    known = app_tokens() if tokens is None else tokens
    return known.get(owner) or os.environ.get(TOKEN_VAR, "").strip()


class GhError(RuntimeError):
    """A failed gh call; `stderr` is gh's own error text, apart from the command words."""

    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr


def gh_run(args: list[str], token: str | None = None, text: bool = True) -> Any:
    """Run gh; a `token` becomes GH_TOKEN for this call only (never an argument).
    With `text=False` the output is returned as bytes (the caller decodes it)."""
    env = {k: v for k, v in os.environ.items() if k not in SECRET_VARS}
    if token:
        env["GH_TOKEN"] = token
    # Text mode (the default, as before) lets subprocess decode; bytes only when asked.
    decode: dict[str, Any] = (
        {"text": True, "encoding": "utf-8", "errors": "replace"} if text else {}
    )
    try:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, timeout=GH_TIMEOUT, env=env, **decode,
        )
    except (subprocess.TimeoutExpired, OSError) as err:
        raise GhError("gh " + " ".join(args[:2]) + " failed: " + type(err).__name__) from err
    if proc.returncode != 0:
        stderr = proc.stderr
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        detail = (stderr or "").strip()
        raise GhError("gh " + " ".join(args[:2]) + " failed: " + detail, detail)
    return proc.stdout


def gh_json(args: list[str], token: str | None = None) -> Any:
    return json.loads(gh_run(args, token))


class Source:
    """Where the raw GitHub data comes from: recorded fixtures or the gh CLI."""

    def __init__(self, fixtures: Path | None, repo: str = "", private: bool = False,
                 tokens: dict[str, str] | None = None) -> None:
        self.fixtures = fixtures / repo.replace("/", "__") if fixtures else None
        self.repo = repo
        self.private = private
        self.token = private_token(repo, tokens) if private else ""
        if private and not self.token:
            print(f"warning: private repository {repo} not read: no installation token for owner",
                  file=sys.stderr)
        self.readable = not private or bool(self.token)   # a private repository needs the token

    def counts(self) -> dict[str, int] | None:
        """A private repository's two published numbers; None (n/a) without token or read."""
        if not self.readable:
            return None
        try:
            opened = [i for i in self.open_issues() if i["state"] == "OPEN"]
            return {
                "open": len(opened),
                "in_progress": sum("in-progress" in label_values(i, "status:") for i in opened),
            }
        except (RuntimeError, ValueError, KeyError, TypeError) as err:
            print(f"warning: private repository not read: {type(err).__name__}", file=sys.stderr)
            return None

    def open_issues(self) -> list[dict[str, Any]]:
        """Open issues with state and labels only (no titles), for the private counts."""
        if self.fixtures:
            return self.issues()
        return cast(list[dict[str, Any]], gh_json([
            "issue", "list", "-R", self.repo, "--state", "open", "--limit", "1000", "--json",
            "state,labels",
        ], self.token))

    def _fixture(self, name: str) -> Any:
        assert self.fixtures is not None
        path = self.fixtures / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def issues(self) -> list[dict[str, Any]]:
        if self.fixtures:
            return cast(list[dict[str, Any]], self._fixture("issues.json") or [])
        return cast(list[dict[str, Any]], gh_json([
            "issue", "list", "-R", self.repo, "--state", "all", "--limit", "1000", "--json",
            "number,title,state,stateReason,labels,createdAt,closedAt,url",
        ], self.token))

    def prs(self) -> list[dict[str, Any]]:
        if self.fixtures:
            return cast(list[dict[str, Any]], self._fixture("prs.json") or [])
        return cast(list[dict[str, Any]], gh_json([
            "pr", "list", "-R", self.repo, "--state", "all", "--limit", "100", "--json",
            "number,title,state,url,mergedAt,headRefName,isDraft",
        ]))

    def runs(self) -> list[dict[str, Any]]:
        if self.fixtures:
            return cast(list[dict[str, Any]], self._fixture("runs.json") or [])
        # One query per workflow, so a busy workflow cannot push the others out of the window.
        found: list[dict[str, Any]] = []
        for name in WORKFLOWS:
            try:
                found += cast(list[dict[str, Any]], gh_json([
                    "run", "list", "-R", self.repo, "--branch", "main", "--workflow", name,
                    "--limit", "1",
                    "--json", "databaseId,workflowName,status,conclusion,headBranch,createdAt,url",
                ]))
            except RuntimeError as err:
                if "could not find any workflows" not in str(err).lower():
                    # Degrade (the light shows n/a) but say why: auth, rate limit, network.
                    print(f"warning: run lookup for {name!r} failed: {err}", file=sys.stderr)
                # else: the workflow does not exist yet, so it has no run
        return found

    def doc(self, name: str) -> str:
        """docs/factory/<name> of the repository (DECISIONS.md, OWNER.md); empty if missing."""
        if self.fixtures:
            return read_text(self.fixtures / name)
        try:
            return str(gh_run(["api", f"repos/{self.repo}/contents/docs/factory/{name}",
                               "-H", "Accept: application/vnd.github.raw"]))
        except RuntimeError as err:
            print(f"warning: {name} of {self.repo} not read: {err}", file=sys.stderr)
            return ""

    def _retro_folders(self) -> list[str]:
        """Candidate retros folders of the repository: beside the decisions file of its profile
        (`owner_files.decisions`); a profile without it: `.factory/retros` (where
        `factory-tools retro` writes) then `docs/factory/retros`; no profile: `docs/factory/retros`
        first."""
        try:
            text = gh_run(["api", f"repos/{self.repo}/contents/.factory/factory.yaml",
                           "-H", "Accept: application/vnd.github.raw"], self.token or None)
            data = yaml.safe_load(text)
            if isinstance(data, dict):
                try:
                    decisions = data["owner_files"]["decisions"]
                except (KeyError, TypeError):
                    decisions = None
                if isinstance(decisions, str) and decisions.strip():
                    parts = decisions.split("/")
                    if all(re.fullmatch(r"[A-Za-z0-9._-]+", x) and x not in (".", "..")
                           for x in parts):
                        path = decisions
                        return [str(PurePosixPath(path).parent / "retros")]
                    return [".factory/retros", "docs/factory/retros"]
                return [".factory/retros", "docs/factory/retros"]
        except (RuntimeError, yaml.YAMLError):
            pass
        return ["docs/factory/retros", ".factory/retros"]

    def retro_facts(self) -> list[dict[str, Any]]:
        """The two newest committed retro facts (`retros/<date>.facts.json`), oldest first.
        A private repository is read only with the token; an unreadable file is skipped."""
        if not self.readable:
            return []
        try:
            texts: list[bytes | str]
            if self.fixtures:
                folder = self.fixtures / "retros"
                found_files = folder.glob("*.facts.json") if folder.is_dir() else []
                names = facts_order(p.name for p in found_files)[-2:]
                texts = [(folder / n).read_bytes() for n in names]
            else:
                listing, base, warned = None, "", False
                for path in self._retro_folders():
                    base = f"repos/{self.repo}/contents/{path}"
                    try:
                        listing = gh_json(["api", base], self.token or None)
                    except ValueError:
                        continue            # a body that cannot be parsed stays silent
                    except RuntimeError as err:
                        gh_text = (err.stderr if isinstance(err, GhError)
                                   else str(err).rpartition("failed: ")[2])
                        if not re.search(r"\bHTTP 404\b", gh_text) and not warned:
                            warned = True
                            print(f"warning: retros of {self.repo} not listed: "
                                  f"{type(err).__name__}", file=sys.stderr)
                        continue
                    if isinstance(listing, list):
                        break
                if not isinstance(listing, list):
                    return []
                names = facts_order(str(e.get("name", "")) for e in listing)[-2:]
                texts = [gh_run(["api", f"{base}/{n}", "-H", "Accept: application/vnd.github.raw"],
                                self.token or None, text=False) for n in names]
        except (RuntimeError, ValueError, KeyError, TypeError, AttributeError, OSError) as err:
            print(f"warning: retro facts of {self.repo} not read: {type(err).__name__}",
                  file=sys.stderr)
            return []
        found = []
        for name, text in zip(names, texts, strict=True):
            try:
                data = json.loads(text.decode("utf-8") if isinstance(text, bytes) else text)
            except (ValueError, RecursionError) as err:   # UnicodeDecodeError is a ValueError
                print(f"warning: retro facts {name} of {self.repo} skipped: {type(err).__name__}",
                      file=sys.stderr)
                continue
            if not isinstance(data, dict):
                print(f"warning: retro facts {name} of {self.repo} skipped: not an object",
                      file=sys.stderr)
                continue
            found.append(data)
        return found

    def comments(self, number: int) -> list[dict[str, Any]]:
        if self.fixtures:
            data = self._fixture(f"comments-{number}.json")
        else:
            data = gh_json(["issue", "view", str(number), "-R", self.repo, "--json", "comments"])
        return cast(list[dict[str, Any]], (data or {}).get("comments", []))


def read_repos(path: Path) -> list[str]:
    """The `repo: owner/name` entries of a repos.yaml, in file order; other keys are ignored."""
    return [repo for repo, _ in read_entries(path)]


def read_entries(path: Path) -> list[tuple[str, bool]]:
    """(repo, is private) per entry, from the parser the progress events use; a name is private
    (any spelling) if any of its entries is private."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    found = [(name, private) for name, private, _ in repo_rows(data)]
    hidden = {repo.lower() for repo, private in found if private}
    return [(repo, repo.lower() in hidden) for repo, _ in found]


def reported_private(repo: str) -> bool:
    """Ask GitHub, fails closed: the shared check of `factory_tools.visibility`, which
    `progress render` asks too."""
    return visibility.reported_private(repo, gh_json)


def check_visibility(entries: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Ask GitHub about each name once; a repository it reports private is private."""
    asked: dict[str, bool] = {}
    out = []
    for repo, private in entries:
        if not private and repo.lower() not in asked:
            asked[repo.lower()] = reported_private(repo)
        out.append((repo, private or asked.get(repo.lower(), False)))
    return out


def tag(repo: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"repo": repo, **i} for i in items]


def add_counts(total: dict[str, Any], one: dict[str, Any]) -> None:
    total["open"] += one["open"]
    total["closed"] += one["closed"]
    for key in ("by_status", "by_phase", "by_priority"):
        for k, v in one[key].items():
            total[key][k] = total[key].get(k, 0) + v


def first_claim(
    per_repo: list[tuple[Source, list[dict[str, Any]]]],
    comments: Callable[[Source, int], list[dict[str, Any]]],
) -> dict[str, Any] | None:
    """The first live claim: in-progress issues before in-review, repositories in order."""
    for status in ("in-progress", "in-review"):
        for src, issues in per_repo:
            for issue in issues:
                if issue["state"] == "OPEN" and status in label_values(issue, "status:"):
                    found = current_claim(issue["number"], comments(src, issue["number"]))
                    if found:
                        return {"repo": src.repo, **found}
    return None


def build(sources: list[Source], now: datetime) -> dict[str, Any]:
    # a private repository is never read for text: only its two counts (see Source.counts)
    per_repo = [(s, [] if s.private else s.issues()) for s in sources]
    fetched: dict[tuple[str, int], list[dict[str, Any]]] = {}

    def comments(src: Source, number: int) -> list[dict[str, Any]]:   # one fetch per issue
        if (src.repo, number) not in fetched:
            fetched[(src.repo, number)] = src.comments(number)
        return fetched[(src.repo, number)]

    claim = first_claim(per_repo, comments)
    totals: dict[str, Any] = {
        "open": 0, "closed": 0, "by_status": {}, "by_phase": {}, "by_priority": {},
    }
    repos: dict[str, Any] = {}
    all_issues: list[dict[str, Any]] = []
    ready: list[dict[str, Any]] = []
    lanes: list[dict[str, Any]] = []
    open_prs: list[dict[str, Any]] = []
    merged: list[dict[str, Any]] = []
    runs: dict[str, Any] = {}
    decisions: list[dict[str, Any]] = []
    owner_open: list[dict[str, Any]] = []
    for src, issues in per_repo:
        if src.private:
            repos[src.repo] = {
                "visibility": "private",
                "private_counts": src.counts(),
                "issues": count_issues([]),
                "claim": None,
                "throughput": throughput([], now),
                "health": health(src.retro_facts()),
            }
            continue
        counts = count_issues(issues)
        own = first_claim([(src, issues)], comments)
        repos[src.repo] = {
            "issues": counts,
            "claim": own and {k: v for k, v in own.items() if k != "repo"},
            "throughput": throughput(issues, now),
            "health": health(src.retro_facts()),
        }
        add_counts(totals, counts)
        all_issues += issues
        ready += tag(src.repo, queue(issues))
        for i in issues:
            statuses = label_values(i, "status:")
            if i["state"] == "OPEN" and ("in-progress" in statuses or "in-review" in statuses):
                lanes.append({"repo": src.repo, "issue": i["number"], "title": i["title"]})
        prs = pr_summary(src.prs())
        open_prs += tag(src.repo, prs["open"])
        merged += tag(src.repo, prs["merged"])
        runs[src.repo] = {
            n: {"repo": src.repo, "workflow": n, **r} for n, r in latest_runs(src.runs()).items()
        }
        decisions += tag(src.repo, parse_decisions(src.doc("DECISIONS.md")))
        owner_open += tag(src.repo, parse_owner_open(src.doc("OWNER.md")))
    merged.sort(key=lambda p: p["merged_at"], reverse=True)
    return {
        "generated_at": now.isoformat(),
        "issues": totals,
        "repos": repos,
        "lanes": lanes,
        "queue": sorted(ready, key=lambda r: (r["priority"], r["number"])),
        "claim": claim,
        "prs": {"open": open_prs, "merged": merged},
        "runs": runs,
        "server": None,
        "decisions": decisions,
        "owner_open": owner_open,
        "throughput": throughput(all_issues, now),
    }


AUTHORIZE = (  # (anchor in the static page, markup written after it)
    (
        '>Connect repository</button>',
        '\n    <a id="authorize-app" class="btn" '
        'href="https://github.com/apps/{slug}/installations/new" '
        'target="_blank" rel="noopener noreferrer">Authorize repository</a>',
    ),
    (
        'Runner: waiting for the first live update...</p>',
        '\n    <p class="muted">The App is read-only and needed only for private repositories; '
        "you can remove it in your GitHub settings.</p>",
    ),
)


def page(html: str, slug: str) -> str:
    """index.html with the Authorize repository link, only for a safe App slug (else unchanged)."""
    slug = slug.strip()
    if SLUG_RE.fullmatch(slug) is None:
        return html
    for anchor, markup in AUTHORIZE:
        html = html.replace(anchor, anchor + markup.format(slug=slug), 1)
    return html


HUB_URL_RE = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?")  # an origin only
HUB_KEY_RE = re.compile(r"sb_publishable_[A-Za-z0-9_-]+")  # publishable only
CSP_TAG = """<meta http-equiv="Content-Security-Policy" content="default-src 'self'">"""


def hub_config(url: str, key: str) -> dict[str, str] | None:
    """The Hub origin and publishable key, or None when either is unset or unsafe."""
    url, key = url.strip().rstrip("/"), key.strip()
    if HUB_URL_RE.fullmatch(url) is None or HUB_KEY_RE.fullmatch(key) is None:
        return None
    return {"url": url, "publishable_key": key}


def hub_page(html: str, hub: dict[str, str] | None) -> str:
    """index.html whose CSP lets the page reach the Hub origin and that carries the address and key
    as two meta tags (else unchanged)."""
    if hub is None or CSP_TAG not in html:
        return html
    policy = f"default-src 'self'; connect-src 'self' {hub['url']}"
    wide = CSP_TAG.replace("default-src 'self'", policy)
    tags = (
        f'<meta name="factory-hub-url" content="{hub["url"]}">\n'
        f'<meta name="factory-hub-key" content="{hub["publishable_key"]}">'
    )
    return html.replace(CSP_TAG, wide + "\n" + tags, 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="factory_tools.dashboard", description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write snapshot.json and the page files")
    b.add_argument("--repos", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--fixtures")
    b.add_argument("--now")
    args = ap.parse_args(argv)
    now = parse_time(args.now) if args.now else datetime.now(UTC)
    fixtures = Path(args.fixtures) if args.fixtures else None
    entries = read_entries(Path(args.repos))
    if fixtures is None:
        entries = check_visibility(entries)
    tokens = app_tokens()  # once per build, so a malformed map warns once
    sources = [Source(fixtures, r, p, tokens) for r, p in entries]
    snap = build(sources, now)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "snapshot.json").write_text(
        json.dumps(snap, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    static = Path(__file__).resolve().parent / "static"
    for name in ("app.js", "styles.css", "theme.js"):
        shutil.copyfile(static / name, out / name)
    slug = os.environ.get("FACTORY_APP_SLUG", "")
    html = (static / "index.html").read_bytes().decode("utf-8")   # bytes: no newline translation
    hub = hub_config(
        os.environ.get("FACTORY_HUB_URL", ""), os.environ.get("FACTORY_HUB_PUBLISHABLE_KEY", "")
    )
    (out / "index.html").write_bytes(hub_page(page(html, slug), hub).encode("utf-8"))
    return 0
