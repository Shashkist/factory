"""Issue #164 (D64, follow-ups of #158 / #147): private repositories, counts, privacy and journal rules.

Items 1-3 are behaviour of `python -m factory_tools.dashboard build` run against a fake `gh` (the same
mechanism as the #147 exam: a `sitecustomize` that sends every `gh` subprocess to a script, which logs the
call and answers from data). Items 4 and 5 are rules the methodology skill states.

CHOICES FOR THE MANAGER TO RECORD (the issue leaves them open)

 1. The private count call is `gh issue list -R <repo> --state open --json <fields>` where the fields hold
    `state` and `labels` and never `title`. Any `--limit` is the implementer's choice; the fake answers like
    GitHub (newest first, default limit 30), so the call must cope with a repository that has more than 30
    open issues and more than 1000 closed ones.
 2. Privacy is per case-insensitive name: one private entry makes every spelling private. Which spelling is
    drawn, or whether the spellings merge into one tab, is not pinned: only that no text of the repository is
    published and no content call (`issue`, `pr`, `run`, `api .../contents`) reaches it with the job token.
 3. Build-time visibility: the build asks GitHub. The fake answers `gh repo view <repo> --json visibility`
    (also with `--jq`) and `gh api repos/<repo>` (also with `--jq`); any other way of asking is not understood
    and counts as not asking. A repository the list calls public (key `public` or no key) that GitHub reports
    PRIVATE is drawn as private: the tab says "private repository" and the placeholder carries the counts (or
    "n/a" without the read token). The token used for the visibility question itself is not pinned.
 4. The skill rules are checked on "items" (a paragraph or a list item of `SKILL.md`, and of the generated
    OpenCode copy). Item 4: one item holds `private`, `--repo` and `progress add` (or "event"). Item 5: one
    item holds `private`, the four public journals (decisions, owner, state, history) and a negation; one item
    holds `private`, `runner-state`, `--note`, `pass-end` and a negation. The wording is free.
 6. Item 6 (the `gh_run` call) is a refactor; one case pins that an ordinary private repository still counts
    right and that the read token still goes to its calls and nowhere else.

All values are synthetic: fake repositories, titles that start with PRIV or PUB, sentinel tokens that are not
token-shaped.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env
from test_issue_6_dashboard import NOW, decisions_md, issue, owner_md, pr
from test_issue_147_private_repos import SITECUSTOMIZE, page_of, tab_text

PUB = "Shashkist/Learning_factory"
VAULT = "acme/vault"
SECRET = "acme/secret"
TOKEN_VAR = "FACTORY_PRIVATE_READ_TOKEN"
READ_TOKEN = "SENTINEL-READ-TOKEN-164a"
JOB_TOKEN = "SENTINEL-JOB-TOKEN-164b"

PRIV_TEXT = {
    "issue title": "PRIVTITLE-ready-164",
    "lane title": "PRIVLANE-inprogress-164",
    "closed title": "PRIVCLOSED-164",
    "PR title": "PRIVPR-open-164",
    "decision": "PRIVDECISION-164",
    "owner item": "PRIVOWNER-164",
}
PUB_TEXT = ["PUBTITLE-ready-164", "PUBPR-open-164", "PUBDECISION-164", "PUBOWNER-164"]

FAKE_GH = '''\
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args, "gh_token": os.environ.get("GH_TOKEN")}) + "\\n")
data = json.load(open(os.environ["FAKE_GH_DATA"], encoding="utf-8"))["repos"]


def opt(*names):
    for i, a in enumerate(args):
        if a in names and i + 1 < len(args):
            return args[i + 1]
    return None


def find():
    for a in args:
        s = a.lstrip("/")
        if s.startswith("repos/"):
            s = "/".join(s.split("/")[1:3])
        if s.lower() in data:
            return data[s.lower()]
    return None


def fail(msg):
    sys.stderr.write(msg + "\\n")
    sys.exit(1)


repo = find()
if repo is None:
    fail("HTTP 404: Not Found")
vis = repo["visibility"]
jq = opt("--jq", "-q")
if args[:2] == ["issue", "list"]:
    state = (opt("--state", "-s") or "open").lower()
    limit = int(opt("--limit", "-L") or 30)
    fields = (opt("--json") or "number,title").split(",")
    items = [i for i in repo["issues"] if state == "all" or i["state"].lower() == state]
    items.sort(key=lambda i: -i["number"])
    print(json.dumps([{k: i.get(k) for k in fields} for i in items[:limit]]))
elif args[:2] == ["issue", "view"]:
    print(json.dumps({"comments": []}))
elif args[:2] == ["pr", "list"]:
    print(json.dumps(repo["prs"]))
elif args[:2] == ["run", "list"]:
    print("[]")
elif args[:2] == ["repo", "view"]:
    full = {"visibility": vis, "isPrivate": vis == "PRIVATE", "private": vis == "PRIVATE"}
    if jq:
        key = jq.strip(". ")
        print(str(full.get(key, full)).lower() if key in ("isPrivate", "private") else full.get(key, json.dumps(full)))
    else:
        want = (opt("--json") or "").split(",")
        print(json.dumps({k: v for k, v in full.items() if k in want} or full))
elif args[:1] == ["api"]:
    path = next((a.lstrip("/") for a in args[1:] if a.lstrip("/").startswith("repos/")), "")
    if "/contents/" in path:
        name = path.rsplit("/", 1)[1]
        print({"DECISIONS.md": repo["decisions"], "OWNER.md": repo["owner"]}.get(name, ""))
    else:
        full = {"private": vis == "PRIVATE", "visibility": vis.lower(), "full_name": path[6:]}
        if jq:
            key = jq.strip(". ")
            print(str(full.get(key, json.dumps(full))).lower() if key == "private" else full.get(key, json.dumps(full)))
        else:
            print(json.dumps(full))
else:
    print("[]")
'''


# ---- data ---------------------------------------------------------------------------------------------

def private_repo(extra_closed: int = 0, extra_open: int = 0) -> dict:
    """The seeded private repository. Open issues are OLD (low numbers), closed ones newer, as in a mature repository."""
    opened = [
        issue(1, PRIV_TEXT["lane title"], "OPEN", ["status:in-progress", "priority:p1"]),
        issue(2, PRIV_TEXT["issue title"], "OPEN", ["status:ready", "priority:p1"]),
        issue(3, "PRIVTITLE-ready-3-164", "OPEN", ["status:ready", "priority:p2"]),
    ]
    n = 4
    for k in range(extra_open):
        labels = ["status:in-progress"] if k == 0 else ["status:ready"]
        opened.append(issue(n, f"PRIVTITLE-bulk-{k}", "OPEN", labels))
        n += 1
    closed = []
    for k in range(1 + extra_closed):
        title = PRIV_TEXT["closed title"] if k == 0 else f"PRIVCLOSED-bulk-{k}"
        closed.append(issue(n, title, "CLOSED", ["status:done"], created="2026-11-20T03:00:00Z",
                            closed="2026-11-20T10:00:00Z", reason="COMPLETED"))
        n += 1
    return {
        "visibility": "PRIVATE",
        "issues": opened + closed,
        "prs": [pr(30, PRIV_TEXT["PR title"], "OPEN")],
        "decisions": decisions_md([("D1", PRIV_TEXT["decision"])]),
        "owner": owner_md([("O1", PRIV_TEXT["owner item"])], []),
    }


def public_repo() -> dict:
    return {
        "visibility": "PUBLIC",
        "issues": [issue(7, "PUBTITLE-ready-164", "OPEN", ["status:ready", "priority:p1"])],
        "prs": [pr(20, "PUBPR-open-164", "OPEN")],
        "decisions": decisions_md([("D1", "PUBDECISION-164")]),
        "owner": owner_md([("O1", "PUBOWNER-164")], []),
    }


def repos_yaml(entries: list[tuple[str, str | None]]) -> str:
    """(repo, visibility line value or None for no key); the first entry is the default."""
    out = ""
    for n, (repo, vis) in enumerate(entries):
        out += f"- repo: {repo}\n  default: {'true' if n == 0 else 'false'}\n"
        if vis is not None:
            out += f"  visibility: {vis}\n"
    return out


def build_with_gh(root: Path, entries: list[tuple[str, str | None]], repos: dict, token: str | None):
    """Run the real build against the fake gh. Returns (process, out dir, gh calls)."""
    (root / "list.yaml").write_text(repos_yaml(entries), encoding="utf-8")
    fake = root / "fake_gh.py"
    fake.write_text(FAKE_GH, encoding="utf-8")
    data = root / "data.json"
    data.write_text(json.dumps({"repos": {k.lower(): v for k, v in repos.items()}}), encoding="utf-8")
    site = root / "site_py"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
    log = root / "gh_calls.jsonl"
    e = env({"GH_TOKEN": JOB_TOKEN, "FAKE_GH_LOG": str(log), "FAKE_GH_DATA": str(data),
             "HOME": str(root), "USERPROFILE": str(root)})
    e.pop(TOKEN_VAR, None)
    if token is not None:
        e[TOKEN_VAR] = token
    e["PYTHONPATH"] = str(site) + os.pathsep + e["PYTHONPATH"]
    out = root / "site"
    cwd = root / "cwd"
    cwd.mkdir()
    p = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(root / "list.yaml"),
                        "--out", str(out), "--now", NOW], cwd=cwd, env=e, capture_output=True, text=True,
                       encoding="utf-8", timeout=180)
    calls = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    return p, out, calls


def published(out: Path) -> str:
    return "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in sorted(out.rglob("*")) if f.is_file())


def names(call: dict, repo: str) -> bool:
    return any(repo.lower() in a.lower() for a in call["args"])


def is_content_call(call: dict) -> bool:
    """A call that reads the repository's issues, pull requests, runs, comments or files (not a visibility question)."""
    a = call["args"]
    if a[:1] == ["api"]:
        return any("/contents/" in x for x in a)
    return a[:2] in (["issue", "list"], ["issue", "view"], ["pr", "list"], ["run", "list"])


def private_issue_lists(calls: list[dict], repo: str) -> list[dict]:
    return [c for c in calls if c["args"][:2] == ["issue", "list"] and names(c, repo)]


def opt(call: dict, *flags: str) -> str | None:
    a = call["args"]
    for i, x in enumerate(a):
        if x in flags and i + 1 < len(a):
            return a[i + 1]
    return None


# ---- item 1: private counts come from their own open-only call ----------------------------------------

def test_item1_every_issue_list_call_for_a_private_repository_asks_for_open_issues_only(tmp_path):
    p, _, calls = build_with_gh(tmp_path, [(PUB, "public"), (VAULT, "private")],
                                {PUB: public_repo(), VAULT: private_repo()}, READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    lists = private_issue_lists(calls, VAULT)
    assert lists, "the private repository was not read although the token is set"
    for c in lists:
        assert (opt(c, "--state", "-s") or "").lower() == "open", f"counts must come from an open-only call: {c['args']}"


def test_item1_the_private_issue_call_asks_for_state_and_labels_and_never_for_titles(tmp_path):
    p, _, calls = build_with_gh(tmp_path, [(PUB, "public"), (VAULT, "private")],
                                {PUB: public_repo(), VAULT: private_repo()}, READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    lists = private_issue_lists(calls, VAULT)
    assert lists, "the private repository was not read although the token is set"
    for c in lists:
        fields = set((opt(c, "--json") or "").split(","))
        assert {"state", "labels"} <= fields, f"state and labels are needed to count: {c['args']}"
        assert "title" not in fields, f"a private title is requested although the counts do not need it: {c['args']}"


def test_item1_a_private_repository_with_over_a_thousand_closed_issues_still_counts_its_open_ones(tmp_path):
    repo = private_repo(extra_closed=1005, extra_open=32)   # 35 open (2 in progress), 1006 closed, open ones oldest
    p, out, _ = build_with_gh(tmp_path, [(PUB, "public"), (VAULT, "private")], {PUB: public_repo(), VAULT: repo}, READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    t = tab_text(page_of(tmp_path, out), "vault")
    assert "private repository, 35 open / 2 in progress" in t, f"tab says {t!r}"
    assert not [n for n, s in PRIV_TEXT.items() if s in published(out)]


def test_item6_an_ordinary_private_repository_still_counts_right_and_the_token_goes_to_its_calls_only(tmp_path):
    p, out, calls = build_with_gh(tmp_path, [(PUB, "public"), (VAULT, "private")],
                                  {PUB: public_repo(), VAULT: private_repo()}, READ_TOKEN)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "private repository, 3 open / 1 in progress" in tab_text(page_of(tmp_path, out), "vault")
    for c in calls:
        assert not any(READ_TOKEN in a or JOB_TOKEN in a for a in c["args"]), f"a token is in an argument: {c['args']}"
        if is_content_call(c) and names(c, VAULT):
            assert c["gh_token"] == READ_TOKEN, c["args"]
        if is_content_call(c) and names(c, PUB):
            assert c["gh_token"] == JOB_TOKEN, c["args"]
    assert READ_TOKEN not in published(out) + p.stdout + p.stderr
    assert all(s in published(out) for s in PUB_TEXT)


# ---- item 2: privacy is decided per case-insensitive name ---------------------------------------------

ORDERS = {
    "private spelling first": [(SECRET, "private"), ("Acme/Secret", None)],
    "private spelling last": [("Acme/Secret", None), (SECRET, "private")],
    "second spelling says public": [(SECRET, "private"), ("ACME/SECRET", "public")],
}


@pytest.mark.parametrize("token", [READ_TOKEN, None], ids=["with token", "without token"])
@pytest.mark.parametrize("order", list(ORDERS))
def test_item2_if_any_entry_of_a_name_is_private_no_spelling_of_it_is_published(tmp_path, order, token):
    entries = [(PUB, "public"), *ORDERS[order]]
    p, out, calls = build_with_gh(tmp_path, entries, {PUB: public_repo(), SECRET: private_repo()}, token)
    assert p.returncode == 0, p.stdout + p.stderr
    blob = published(out)
    leaked = [n for n, s in PRIV_TEXT.items() if s in blob] + [n for n in ("PRIVTITLE-ready-3-164",) if n in blob]
    assert not leaked, f"published files hold text of the private repository: {leaked}"
    for c in calls:
        if is_content_call(c) and names(c, SECRET):
            assert token is not None, f"the repository was read without the read token: {c['args']}"
            assert c["gh_token"] == token, f"a spelling of the private repository was read with another token: {c['args']}"
    assert all(s in blob for s in PUB_TEXT), "the public repository lost its text"


# ---- item 3: visibility is checked at build time ------------------------------------------------------

@pytest.mark.parametrize("token", [READ_TOKEN, None], ids=["with token", "without token"])
@pytest.mark.parametrize("listed", ["public", None], ids=["listed public", "no visibility key"])
def test_item3_a_repository_listed_public_that_github_now_reports_private_is_redacted(tmp_path, listed, token):
    p, out, calls = build_with_gh(tmp_path, [(PUB, "public"), (VAULT, listed)],
                                  {PUB: public_repo(), VAULT: private_repo()}, token)
    assert p.returncode == 0, p.stdout + p.stderr
    blob = published(out)
    leaked = [n for n, s in PRIV_TEXT.items() if s in blob] + [n for n in ("PRIVTITLE-ready-3-164",) if n in blob]
    assert not leaked, f"a repository GitHub reports private is published: {leaked}"
    page = page_of(tmp_path, out)
    t = tab_text(page, "vault")
    assert "private repository" in t, f"tab says {t!r}"
    if token is None:
        assert "n/a" in t and "3 open" not in t, t
    else:
        assert "private repository, 3 open / 1 in progress" in t, t
    for c in calls:
        if is_content_call(c) and names(c, VAULT):
            assert token is not None, f"the repository was read without the read token: {c['args']}"
            assert c["gh_token"] == token, c["args"]
    # a repository GitHub reports public stays public: the check does not redact everything
    assert all(s in blob for s in PUB_TEXT), "the public repository lost its text"
    assert "private repository" not in tab_text(page, "Learning_factory")


# ---- items 4 and 5: the skill states the rules ---------------------------------------------------------

SKILLS = {
    "skill": ROOT / "plugin" / "skills" / "factory" / "SKILL.md",
    "opencode copy": ROOT / "plugin" / "opencode" / ".opencode" / "skills" / "factory" / "SKILL.md",
}
NEGATION = re.compile(r"(?i)\b(never|not|no|nor|without|must not|mustn't|don't|do not|none)\b")


def items_of(path: Path) -> list[str]:
    """Paragraphs and list items of a markdown file, one string each (line breaks folded)."""
    text = path.read_text(encoding="utf-8")
    out: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        for chunk in re.split(r"\n(?=\s*(?:[-*]|\d+\.)\s)", para):
            out.append(re.sub(r"\s+", " ", chunk).strip())
    return out


def has(item: str, *patterns: str) -> bool:
    return all(re.search(p, item, re.I) for p in patterns)


@pytest.mark.parametrize("which", list(SKILLS))
def test_item4_the_skill_says_work_on_a_private_repository_always_passes_repo_to_progress_add(which):
    found = [i for i in items_of(SKILLS[which]) if has(i, r"\bprivate\b", r"--repo", r"progress add|\bevents?\b",
                                                     r"\b(always|every|each|must|never|no event)\b")]
    assert found, "no rule says that work on a private repository always passes --repo to `progress add`"


@pytest.mark.parametrize("which", list(SKILLS))
def test_item5_the_skill_says_the_public_journals_never_name_a_private_repositorys_issues(which):
    found = [i for i in items_of(SKILLS[which]) if has(i, r"\bprivate\b", r"\bdecisions?\b", r"\bowner\b", r"\bstate\b",
                                                     r"\bhistory\b", r"\b(issues?|names?|numbers?|titles?)\b")
             and NEGATION.search(i)]
    assert found, "no rule says that the decisions, owner, state and history files never name a private repository's issues"


@pytest.mark.parametrize("which", list(SKILLS))
def test_item5_the_skill_says_runner_state_notes_and_pass_end_results_never_name_a_private_repositorys_issues(which):
    found = [i for i in items_of(SKILLS[which]) if has(i, r"\bprivate\b", r"runner-state", r"--note", r"pass-end",
                                                     r"\b(issues?|names?|numbers?|titles?)\b")
             and NEGATION.search(i)]
    assert found, "no rule says that `runner-state --note` and `pass-end` results never name a private repository's issues"
