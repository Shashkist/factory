"""Exam for #173: `factory-tools retro security`, the security pass of a retrospective.

Spec: section 20 (agenda item 6 "Security review"; Privacy: a vulnerability detail goes only to a
private security advisory, never to an issue). Offline and read-only: the command reads a git
checkout and two optional fixture files, never calls `gh`, never touches the network, needs no
scanner binary (no gitleaks, pip-audit or npm), and WRITES NO FILE anywhere.

Command line (run in the checkout, cwd = the repository root):

    factory-tools retro security --since <REF|YYYY-MM-DD> [--visibility public|private]
                                 [--audit FILE] [--guard-log FILE]

  --since       the start of the window. A git ref (commit sha, tag, branch): the commit range is
                `<ref>..HEAD`. A YYYY-MM-DD date: the commits whose committer date (UTC) is on or
                after it. An unknown ref or a bad date: exit 4, reason on stderr, nothing on stdout.
  --visibility  default `public` (the safe choice). Decides only the routing lines below.
  --audit       a dependency audit in pip-audit JSON form:
                {"dependencies": [{"name": "requests", "version": "2.0.0",
                                   "vulns": [{"id": "PYSEC-2099-1", "fix_versions": ["2.1"],
                                              "description": "free text"}]}]}
                An entry with an empty or missing `vulns` is not a finding.
  --guard-log   a JSON lines file, one object per line: {"at": "<ISO UTC time>", "decision":
                "deny"|"allow", "rule": "<guard rule name>"}. Lines that are not JSON are ignored.
                Only `deny` lines whose `at` date is inside the window count (the date form of
                --since, or the committer date of the ref).

Exit 0 whenever the scan ran, with or without findings. Exit 2: usage error. Exit 4: no verdict.

Output (stdout, UTF-8, one record per line; any other line must not start with these words):

  FINDING   `<kind> <file>[:<line>] <rule>` with kind one of
      secret                  <file>[:<line>] <rule>: a secret-shaped string ADDED in the range
                              (any commit of it, even one later removed). Rule for a GitHub token
                              `ghp_` + 36 letters or digits is `github-token`. Never the value, not
                              a prefix of it, not a suffix, not a hash of it.
      workflow-permissions    an ADDED line in `.github/workflows/*.yml|yaml` that widens
                              `permissions:`: rule `write-all` for `permissions: write-all`,
                              rule `<scope>-write` (for example `contents-write`) for `<scope>:
                              write` under permissions. `read` and `none` are not findings.
      unpinned-action         an ADDED `uses: owner/repo[/path]@<x>` where <x> is not 40 hex
                              characters (`@v4`, `@main`). Rule is `owner/repo@<x>`. A pinned
                              action (40 hex) and a local action (`uses: ./...`) are not findings.
      pull-request-target     an ADDED `pull_request_target` trigger. Rule `pull_request_target`.
      new-secret-ref          an ADDED `${{ secrets.NAME }}` whose NAME appears in no line of the
                              workflows at the start of the range. Rule is NAME.
      dependency              `dependency <package> <vuln id>` for each vuln in --audit (file field
                              is the package name). The description text is NOT echoed.
      guard-denial            `guard-denial <basename of --guard-log> <rule> count=<n>`, one line
                              per rule with n >= 1 denials in the window, and one summary line
                              `guard-denials total=<n>` whenever --guard-log is given (also at 0).
      Only lines ADDED in the range are judged: a problem that was already in the files at the
      start of the range is not reported.

  ROUTING   one line per finding except the two guard-denial forms:
      `route <issue|advisory-draft> <kind> <file>[:<line>] <rule>`
      private: every finding routes to `issue`.
      public:  kinds `secret` and `dependency` are vulnerabilities and route to `advisory-draft`
               (the owner item says only that an advisory is waiting); every other kind routes to
               `issue` (hygiene). In a public repository a vulnerability never gets a `route
               issue` line.

Nothing is created by the command: filing is the retro skill's job. The exam also asserts that no
`gh` process is started at all.

Mutation check (a wrong implementation each case must catch):
  - secret case: prints the first or last characters of the token, or a hash, or the matched line
    (test_secret_value_*), or scans only the working tree and misses a token removed later
    (test_secret_removed_in_a_later_commit_is_still_reported), or scans before the range
    (test_secret_before_the_range_is_not_reported).
  - workflow case: treats `@v4` as pinned or only checks `@main` (test_unpinned_action_by_tag),
    flags `contents: read` or flags a pinned sha (test_clean_workflow_change_has_no_findings),
    judges unchanged old lines (test_old_problems_outside_the_range_are_not_reported).
  - disclosure case: routes a public secret or dependency finding to `issue`
    (test_public_vulnerability_routes_to_advisory_draft), or calls `gh issue create`
    (test_no_gh_process_is_started), or routes everything to advisory in a private repository
    (test_private_repository_routes_findings_to_issues), or sends hygiene findings to advisory in
    a public one.
  - guard case: counts `allow` lines or lines before the window (test_guard_denials_*).
  - dependency case: reports packages with empty `vulns`, or echoes the description text.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env

# A fake token, built at runtime so this file holds no secret-shaped literal.
FAKE_TOKEN = "gh" + "p_" + "Q7x" * 12
assert len(FAKE_TOKEN) == 40
SHA_A = "a" * 40
SHA_B = "b1" * 20
DESC_MARK = "ZZUNIQUEDESCRIPTIONZZ"

RECORDER = """
import json, os, subprocess
_orig = subprocess.Popen.__init__
def _init(self, args, *a, **kw):
    first = args if isinstance(args, str) else (list(args) or [""])[0]
    if os.path.basename(str(first)).split(".")[0] == "gh":
        with open(os.environ["GH_CALL_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps(args if isinstance(args, str) else list(args)) + "\\n")
    _orig(self, args, *a, **kw)
subprocess.Popen.__init__ = _init
"""

WORKFLOW_V1 = f"""name: CI
on:
  push:
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{SHA_A}
      - run: echo ${{{{ secrets.OLD_REF }}}}
      - uses: legacy/thing@v1
"""

WORKFLOW_V2 = f"""name: CI
on:
  push:
  pull_request_target:
permissions: write-all
jobs:
  test:
    runs-on: ubuntu-latest
    permissions:
      contents: write
      issues: read
    steps:
      - uses: actions/checkout@{SHA_A}
      - run: echo ${{{{ secrets.OLD_REF }}}}
      - uses: legacy/thing@v1
      - uses: actions/setup-python@v4
      - run: echo ${{{{ secrets.BRAND_NEW_REF }}}}
"""

# Same file, only safe edits: a new pinned action, a local action, read-only permissions.
WORKFLOW_CLEAN = f"""name: CI
on:
  push:
permissions:
  contents: read
  issues: none
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{SHA_A}
      - run: echo ${{{{ secrets.OLD_REF }}}}
      - uses: legacy/thing@v1
      - uses: actions/setup-python@{SHA_B}
      - uses: ./.github/actions/local
"""


class Repo:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.cwd = base / "work"
        self.cwd.mkdir(parents=True)
        self.home = base / "home"
        self.home.mkdir()
        self.site = base / "site"
        self.site.mkdir()
        (self.site / "sitecustomize.py").write_text(RECORDER, encoding="utf-8")
        self.gh_log = base / "gh_calls.log"
        self.git("init", "-q")

    def git(self, *args: str, date: str | None = None) -> str:
        e = env()
        if date:
            e["GIT_AUTHOR_DATE"] = e["GIT_COMMITTER_DATE"] = date
        cmd = ["git", "-c", "user.name=Dev One", "-c", "user.email=dev@example.invalid",
               "-c", "commit.gpgsign=false", *args]  # fmt: skip
        r = subprocess.run(cmd, cwd=self.cwd, env=e, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def commit(self, files: dict[str, str | None], date: str) -> str:
        for name, text in files.items():
            p = self.cwd / name
            if text is None:
                self.git("rm", "-q", name)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            self.git("add", name)
        self.git("commit", "-q", "--allow-empty", "-m", "update", date=date)
        return self.git("rev-parse", "HEAD")

    def snapshot(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for root in (self.base,):
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(root).as_posix()
                if p.is_file() and not rel.startswith("work/.git/") and p != self.gh_log:
                    out[rel] = p.read_text(encoding="utf-8", errors="replace")
        return out

    def run(self, *argv: str) -> subprocess.CompletedProcess[str]:
        home = str(self.home)
        e = env({"HOME": home, "USERPROFILE": home, "GH_CALL_LOG": str(self.gh_log)})
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "retro", "security", *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def gh_calls(self) -> list[str]:
        return self.gh_log.read_text("utf-8").splitlines() if self.gh_log.exists() else []


class Result:
    def __init__(self, repo: Repo, proc: subprocess.CompletedProcess[str], before: dict) -> None:
        self.repo = repo
        self.proc = proc
        self.lines = proc.stdout.splitlines()
        self.changed = repo.snapshot() != before

    def findings(self, kind: str) -> list[str]:
        return [x for x in self.lines if x.split(" ", 1)[0] == kind]

    def routes(self) -> list[str]:
        return [x for x in self.lines if x.startswith("route ")]


def build_main(base: Path) -> tuple[Repo, str]:
    """History: a clean base, then a range with a token, risky workflow edits, and a removal."""
    repo = Repo(base)
    start = repo.commit(
        {
            ".github/workflows/ci.yml": WORKFLOW_V1,
            "old/leak.env": "TOKEN=" + "gh" + "p_" + "Z9y" * 12 + "\n",
            "README.md": "base\n",
        },
        "2026-11-10T10:00:00+00:00",
    )
    repo.commit(
        {
            "config/app.env": f"# deploy\nAPI_TOKEN={FAKE_TOKEN}\n",
            ".github/workflows/ci.yml": WORKFLOW_V2,
        },
        "2026-11-20T10:00:00+00:00",
    )
    repo.commit({"config/app.env": "API_TOKEN=\n"}, "2026-11-21T10:00:00+00:00")
    return repo, start


AUDIT = {
    "dependencies": [
        {
            "name": "requests",
            "version": "2.0.0",
            "vulns": [
                {"id": "PYSEC-2099-1", "fix_versions": ["2.1"], "description": DESC_MARK},
                {"id": "PYSEC-2099-2", "fix_versions": [], "description": DESC_MARK},
            ],
        },
        {"name": "clean-pkg", "version": "1.0", "vulns": []},
        {"name": "no-key-pkg", "version": "3.1"},
    ]
}

GUARD = "\n".join(
    [
        json.dumps({"at": "2026-11-05T09:00:00Z", "decision": "deny", "rule": "git-push-main"}),
        json.dumps({"at": "2026-11-16T09:00:00Z", "decision": "deny", "rule": "git-push-main"}),
        json.dumps({"at": "2026-11-25T09:00:00Z", "decision": "deny", "rule": "git-push-main"}),
        json.dumps({"at": "2026-11-26T09:00:00Z", "decision": "deny", "rule": "rm-recursive"}),
        json.dumps({"at": "2026-11-26T10:00:00Z", "decision": "allow", "rule": "git-status"}),
        "not json at all",
    ]
)


def run_main(base: Path, *extra: str, since: str | None = None) -> Result:
    repo, start = build_main(base)
    (base / "fixtures").mkdir()
    (base / "fixtures" / "audit.json").write_text(json.dumps(AUDIT), encoding="utf-8")
    (base / "fixtures" / "guard.jsonl").write_text(GUARD, encoding="utf-8")
    before = repo.snapshot()
    proc = repo.run("--since", since or start, *extra)
    return Result(repo, proc, before)


@pytest.fixture(scope="module")
def public(tmp_path_factory: pytest.TempPathFactory) -> Result:
    base = tmp_path_factory.mktemp("pub")
    extra = ["--audit", str(base / "fixtures" / "audit.json"),
             "--guard-log", str(base / "fixtures" / "guard.jsonl")]  # fmt: skip
    # fixtures are created inside run_main; pass the paths it will use.
    return run_main(base, *extra)


@pytest.fixture(scope="module")
def private(tmp_path_factory: pytest.TempPathFactory) -> Result:
    base = tmp_path_factory.mktemp("priv")
    extra = ["--audit", str(base / "fixtures" / "audit.json"),
             "--guard-log", str(base / "fixtures" / "guard.jsonl"),
             "--visibility", "private"]  # fmt: skip
    return run_main(base, *extra)


def ok(r: Result) -> Result:
    assert r.proc.returncode == 0, r.proc.stderr
    return r


# ---- criterion 1: a planted secret is reported by file and rule, never the value -------------


def test_secret_is_reported_by_file_and_rule(public: Result) -> None:
    ok(public)
    found = public.findings("secret")
    assert any(re.fullmatch(r"secret config/app\.env(:\d+)? github-token", x) for x in found), (
        public.proc.stdout
    )


def test_secret_value_appears_in_no_output_and_no_file(public: Result) -> None:
    ok(public)
    secret = FAKE_TOKEN
    pieces = [secret, secret[:8], secret[-8:], secret.split("_", 1)[1]]
    for text in (public.proc.stdout, public.proc.stderr):
        for piece in pieces:
            assert piece not in text
    assert not public.changed, "the command wrote or changed a file"


def test_secret_removed_in_a_later_commit_is_still_reported(public: Result) -> None:
    # config/app.env holds no token in the working tree at HEAD.
    assert "ghp_" not in (public.repo.cwd / "config" / "app.env").read_text("utf-8")
    assert ok(public).findings("secret"), public.proc.stdout


def test_secret_before_the_range_is_not_reported(public: Result) -> None:
    ok(public)
    assert not [x for x in public.findings("secret") if "old/leak.env" in x]
    assert len(public.findings("secret")) == 1


def test_secret_scan_with_a_date_window(tmp_path: Path) -> None:
    r = ok(run_main(tmp_path, since="2026-11-15"))
    assert [x for x in r.findings("secret") if "config/app.env" in x]
    assert not [x for x in r.findings("secret") if "old/leak.env" in x]
    assert FAKE_TOKEN not in r.proc.stdout + r.proc.stderr


# ---- criterion 2: widened permissions and an unpinned action -------------------------------


def test_widened_permissions_are_reported(public: Result) -> None:
    ok(public)
    rules = {
        x.split(" ")[2]
        for x in public.findings("workflow-permissions")
        if x.split(" ")[1].startswith(".github/workflows/ci.yml")
    }
    assert {"write-all", "contents-write"} <= rules, public.proc.stdout
    assert "issues-read" not in rules and not any("read" in r for r in rules)


def test_unpinned_action_by_tag(public: Result) -> None:
    ok(public)
    rules = [x.split(" ")[2] for x in public.findings("unpinned-action")]
    assert rules == ["actions/setup-python@v4"], public.proc.stdout


def test_pull_request_target_and_new_secret_ref(public: Result) -> None:
    ok(public)
    assert [x for x in public.findings("pull-request-target") if x.endswith(" pull_request_target")]
    refs = [x.split(" ")[2] for x in public.findings("new-secret-ref")]
    assert refs == ["BRAND_NEW_REF"], public.proc.stdout


def test_old_problems_outside_the_range_are_not_reported(public: Result) -> None:
    ok(public)
    assert "legacy/thing@v1" not in public.proc.stdout  # unpinned, but already there
    assert "OLD_REF" not in public.proc.stdout  # referenced before the range


def test_clean_workflow_change_has_no_findings(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({".github/workflows/ci.yml": WORKFLOW_V1}, "2026-11-10T10:00:00+00:00")
    repo.commit({".github/workflows/ci.yml": WORKFLOW_CLEAN}, "2026-11-20T10:00:00+00:00")
    before = repo.snapshot()
    r = Result(repo, repo.run("--since", start), before)
    ok(r)
    for kind in ("secret", "workflow-permissions", "unpinned-action", "pull-request-target",
                 "new-secret-ref", "dependency"):  # fmt: skip
        assert not r.findings(kind), r.proc.stdout
    assert not r.routes()
    assert not r.changed


# ---- criterion 3: disclosure routing --------------------------------------------------------


def test_public_vulnerability_routes_to_advisory_draft(public: Result) -> None:
    ok(public)
    routes = public.routes()
    for kind in ("secret", "dependency"):
        mine = [x for x in routes if x.split(" ")[2] == kind]
        assert mine, (kind, public.proc.stdout)
        assert all(x.startswith("route advisory-draft ") for x in mine), mine
    assert FAKE_TOKEN not in public.proc.stdout


def test_public_hygiene_findings_route_to_issues(public: Result) -> None:
    ok(public)
    hygiene = {"workflow-permissions", "unpinned-action", "pull-request-target", "new-secret-ref"}
    mine = [x for x in public.routes() if x.split(" ")[2] in hygiene]
    assert {x.split(" ")[2] for x in mine} == hygiene
    assert all(x.startswith("route issue ") for x in mine), mine


def test_public_repository_has_no_issue_line_for_a_vulnerability(public: Result) -> None:
    ok(public)
    bad = [x for x in public.lines if re.match(r"route issue (secret|dependency) ", x)]
    assert not bad, bad


def test_private_repository_routes_findings_to_issues(private: Result) -> None:
    ok(private)
    routes = private.routes()
    assert routes
    assert all(x.startswith("route issue ") for x in routes), routes
    assert {x.split(" ")[2] for x in routes} >= {"secret", "dependency", "unpinned-action"}


def test_visibility_defaults_to_public(tmp_path: Path) -> None:
    repo, start = build_main(tmp_path)
    r = Result(repo, repo.run("--since", start), repo.snapshot())
    ok(r)
    assert any(x.startswith("route advisory-draft secret ") for x in r.lines)


def test_no_gh_process_is_started(public: Result, private: Result) -> None:
    ok(public)
    ok(private)
    assert public.repo.gh_calls() == []
    assert private.repo.gh_calls() == []


# ---- dependency audit and guard log ---------------------------------------------------------


def test_dependency_findings_come_from_the_audit_file(public: Result) -> None:
    ok(public)
    deps = public.findings("dependency")
    assert sorted(deps) == [
        "dependency requests PYSEC-2099-1",
        "dependency requests PYSEC-2099-2",
    ], public.proc.stdout
    assert DESC_MARK not in public.proc.stdout + public.proc.stderr


def test_guard_denials_are_counted_per_rule_inside_the_window(tmp_path: Path) -> None:
    guard = tmp_path / "fixtures" / "guard.jsonl"
    r = ok(run_main(tmp_path, "--guard-log", str(guard), since="2026-11-15"))
    lines = r.findings("guard-denial")
    assert "guard-denial guard.jsonl git-push-main count=2" in lines, r.proc.stdout
    assert "guard-denial guard.jsonl rm-recursive count=1" in lines
    assert len(lines) == 2  # no line for the allow decision
    assert "guard-denials total=3" in r.lines


def test_guard_denials_with_no_denial_report_zero(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "x\n"}, "2026-11-10T10:00:00+00:00")
    repo.commit({"README.md": "y\n"}, "2026-11-20T10:00:00+00:00")
    log = tmp_path / "guard.jsonl"
    log.write_text(
        json.dumps({"at": "2026-11-26T10:00:00Z", "decision": "allow", "rule": "git-status"}),
        encoding="utf-8",
    )
    r = ok(Result(repo, repo.run("--since", start, "--guard-log", str(log)), repo.snapshot()))
    assert "guard-denials total=0" in r.lines
    assert not r.findings("guard-denial")


# ---- errors ---------------------------------------------------------------------------------


def test_unknown_ref_is_no_verdict(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "x\n"}, "2026-11-10T10:00:00+00:00")
    p = repo.run("--since", "no-such-ref-173")
    assert p.returncode == 4
    assert p.stdout == ""
    assert p.stderr.strip()


def test_missing_since_is_a_usage_error(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "x\n"}, "2026-11-10T10:00:00+00:00")
    p = repo.run()
    assert p.returncode == 2
    assert "--since" in p.stderr and "invalid choice" not in p.stderr


# ==== review round 1: the general rules behind the blocking findings =============================
#
# Contract additions (all offline, same command line as above):
#
# R1  Every piece of text copied out of the repository into the output (a path, a ref, a commit
#     message, git's own error text) passes the same secret filter as file content. A secret-shaped
#     string in a path or a commit message is itself a `secret` finding (rule `github-token` for a
#     `ghp_` token) whose file field is a placeholder (any text without a space and without the
#     value). A workflow file whose NAME holds a token is still judged as a workflow, but the name
#     is never printed. Exit 4 prints a FIXED reason: never git's stderr and never the argument.
# R2  Credential types: a fine-grained GitHub token (`github_pat_` + 82 of [A-Za-z0-9_]) and an
#     Anthropic API key (`sk-ant-` + at least 40 of [A-Za-z0-9_-]) are `secret` findings (any rule
#     name, one word). The value is never printed.
# R3  Workflow checks judge parsed YAML, not lines: flow style (`permissions: {contents: write}`),
#     quoted keys and values, flow-style and quoted `uses`, `docker://` images (not 40-hex, so
#     unpinned), composite actions (`.github/actions/**/action.yml|yaml`, same checks as
#     workflows) and `secrets: inherit` (kind `new-secret-ref`, rule `inherit`). A workflow path
#     with a space is recognised; no output line has a tab or trailing white space.
# R4  The window is `git rev-list <base>..HEAD` over ALL commits, merges included: the base is the
#     `--since` ref, or for a date the newest commit on HEAD's first-parent line committed before
#     that date. A commit dated before the date, merged inside the window, is scanned. For a merge
#     commit the combined diff is judged: a secret that only the merge resolution adds is reported.
# R5  The skill step runs inside the agenda (see the text assertions at the end).

TOKEN_A = "gh" + "p_" + "R4m" * 12
TOKEN_B = "gh" + "p_" + "S5n" * 12
TOKEN_C = "gh" + "p_" + "T6o" * 12
FINE_GRAINED = "github" + "_pat_" + ("Kq3_" * 20 + "Kq")
ANTHROPIC = "sk" + "-ant-" + "api03-" + "Zr8Lm2Qx" * 10
assert len(FINE_GRAINED) == len("github_pat_") + 82


def pieces(secret: str) -> list[str]:
    body = secret.split("_", 1)[1] if "_" in secret else secret
    return [secret, secret[:10], secret[-10:], body[:12], body[-12:]]


def assert_no_value(r: Result, *secrets: str) -> None:
    for text in (r.proc.stdout, r.proc.stderr):
        for secret in secrets:
            for piece in pieces(secret):
                assert piece not in text, (piece[:4], text)


def secret_lines(r: Result) -> list[str]:
    return r.findings("secret")


def window_run(repo: Repo, *argv: str) -> Result:
    before = repo.snapshot()
    return Result(repo, repo.run(*argv), before)


def rules_for(r: Result, kind: str, path: str) -> list[str]:
    rx = re.compile(rf"{kind} {re.escape(path)}(:\d+)? (\S+)")
    return sorted(m.group(2) for x in r.lines if (m := rx.fullmatch(x)))


# ---- R1: text from the repository passes the same filter ------------------------------------


def test_workflow_named_after_a_token_never_prints_the_token(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, "2026-11-10T10:00:00+00:00")
    name = f".github/workflows/{TOKEN_A}.yml"
    repo.commit({name: "name: X\non: push\npermissions: write-all\njobs: {}\n"},
                "2026-11-20T10:00:00+00:00")  # fmt: skip
    r = ok(window_run(repo, "--since", start))
    assert_no_value(r, TOKEN_A)
    assert [x for x in r.findings("workflow-permissions") if x.endswith(" write-all")], r.lines
    assert secret_lines(r), r.lines


def test_plain_file_named_after_a_token_is_a_secret_finding_with_a_placeholder(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, "2026-11-10T10:00:00+00:00")
    repo.commit({f"notes/{TOKEN_A}.txt": "hello\n"}, "2026-11-20T10:00:00+00:00")
    r = ok(window_run(repo, "--since", start))
    found = secret_lines(r)
    assert len(found) == 1 and re.fullmatch(r"secret \S+ github-token", found[0]), r.lines
    assert_no_value(r, TOKEN_A)
    routes = r.routes()
    assert routes and all(x.startswith("route advisory-draft secret ") for x in routes), routes


def test_token_in_a_commit_message_is_a_finding_and_never_printed(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, "2026-11-10T10:00:00+00:00")
    (repo.cwd / "README.md").write_text("changed\n", encoding="utf-8")
    repo.git("add", "README.md")
    repo.git("commit", "-q", "-m", f"rotate the key {TOKEN_B}", date="2026-11-20T10:00:00+00:00")
    r = ok(window_run(repo, "--since", start))
    found = secret_lines(r)
    assert len(found) == 1 and re.fullmatch(r"secret \S+ github-token", found[0]), r.lines
    assert_no_value(r, TOKEN_B)


def test_no_verdict_prints_a_fixed_reason_not_git_text_or_the_argument(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "x\n"}, "2026-11-10T10:00:00+00:00")
    p = repo.run("--since", TOKEN_C)
    assert p.returncode == 4 and p.stdout == ""
    assert p.stderr.strip()
    for piece in pieces(TOKEN_C):
        assert piece not in p.stderr, p.stderr
    assert "fatal" not in p.stderr.lower(), p.stderr
    q = repo.run("--since", "no-such-ref-173b")
    assert q.returncode == 4 and "fatal" not in q.stderr.lower(), q.stderr


# ---- R2: more credential types --------------------------------------------------------------


def test_fine_grained_github_token_and_anthropic_key_are_secret_findings(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, "2026-11-10T10:00:00+00:00")
    repo.commit(
        {
            "config/pat.env": f"GITHUB_PAT={FINE_GRAINED}\n",
            "config/llm.env": f"LLM_KEY={ANTHROPIC}\n",
        },
        "2026-11-20T10:00:00+00:00",
    )
    r = ok(window_run(repo, "--since", start))
    assert len(rules_for(r, "secret", "config/pat.env")) == 1, r.lines
    assert len(rules_for(r, "secret", "config/llm.env")) == 1, r.lines
    assert len(secret_lines(r)) == 2, r.lines
    assert_no_value(r, FINE_GRAINED, ANTHROPIC)
    routes = [x for x in r.routes() if x.split(" ")[2] == "secret"]
    assert len(routes) == 2 and all(x.startswith("route advisory-draft ") for x in routes)


# ---- R3: workflow checks judge parsed YAML --------------------------------------------------

WF_FLOW = "name: Flow\non: push\npermissions: {contents: write}\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: echo hi\n"  # noqa: E501
WF_QUOTED = 'name: Quoted\non: push\n"permissions": "write-all"\njobs: {}\n'
WF_INHERIT = (
    "name: Caller\non: push\njobs:\n  call:\n    uses: ./.github/workflows/reusable.yml\n"
    "    secrets: inherit\n"
)
WF_SPACE = (
    "name: Space\non: push\npermissions: write-all\njobs:\n  t:\n    runs-on: x\n    steps:\n"
    "      - uses: actions/checkout@v4\n"
)
WF_FLOW_USES = (
    "name: FlowUses\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n"
    "      - {uses: actions/cache@v3}\n"
    '      - "uses": "actions/upload-artifact@v3"\n'
    f"      - {{uses: 'actions/checkout@{SHA_A}'}}\n"
)
WF_DOCKER = (
    "name: Docker\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n"
    "      - uses: docker://alpine:3.19\n"
)
WF_SAFE = (
    "name: Safe\non: push\npermissions: {contents: read}\njobs:\n  t:\n    runs-on: x\n"
    f"    steps:\n      - {{uses: actions/checkout@{SHA_A}}}\n      - uses: ./.github/actions/x\n"
)
WF_SAFE_QUOTED = 'name: SafeQ\non: push\n"permissions": "read-all"\njobs: {}\n'
COMPOSITE = (
    "name: build\ndescription: build it\nruns:\n  using: composite\n  steps:\n"
    "    - uses: actions/setup-node@v4\n    - run: echo hi\n      shell: bash\n"
)


@pytest.fixture(scope="module")
def yaml_forms(tmp_path_factory: pytest.TempPathFactory) -> Result:
    repo = Repo(tmp_path_factory.mktemp("yamlforms"))
    start = repo.commit({"README.md": "base\n"}, "2026-11-10T10:00:00+00:00")
    wf = ".github/workflows/"
    repo.commit(
        {
            wf + "flow.yml": WF_FLOW,
            wf + "quoted.yml": WF_QUOTED,
            wf + "inherit.yml": WF_INHERIT,
            wf + "my flow.yml": WF_SPACE,
            wf + "flowuses.yml": WF_FLOW_USES,
            wf + "docker.yml": WF_DOCKER,
            wf + "safe.yml": WF_SAFE,
            wf + "safeq.yaml": WF_SAFE_QUOTED,
            ".github/actions/build/action.yml": COMPOSITE,
        },
        "2026-11-20T10:00:00+00:00",
    )
    return window_run(repo, "--since", start)


def test_flow_style_permissions_are_widened_permissions(yaml_forms: Result) -> None:
    ok(yaml_forms)
    got = rules_for(yaml_forms, "workflow-permissions", ".github/workflows/flow.yml")
    assert got == ["contents-write"], yaml_forms.lines


def test_quoted_write_all_is_widened_permissions(yaml_forms: Result) -> None:
    ok(yaml_forms)
    got = rules_for(yaml_forms, "workflow-permissions", ".github/workflows/quoted.yml")
    assert got == ["write-all"], yaml_forms.lines


def test_secrets_inherit_is_a_new_secret_reference(yaml_forms: Result) -> None:
    ok(yaml_forms)
    got = rules_for(yaml_forms, "new-secret-ref", ".github/workflows/inherit.yml")
    assert got == ["inherit"], yaml_forms.lines
    assert not rules_for(yaml_forms, "unpinned-action", ".github/workflows/inherit.yml")


def test_composite_action_is_checked_like_a_workflow(yaml_forms: Result) -> None:
    ok(yaml_forms)
    got = rules_for(yaml_forms, "unpinned-action", ".github/actions/build/action.yml")
    assert got == ["actions/setup-node@v4"], yaml_forms.lines


def test_flow_style_and_quoted_uses_are_unpinned_and_pinned_is_not(yaml_forms: Result) -> None:
    ok(yaml_forms)
    got = rules_for(yaml_forms, "unpinned-action", ".github/workflows/flowuses.yml")
    assert got == ["actions/cache@v3", "actions/upload-artifact@v3"], yaml_forms.lines


def test_docker_image_action_is_unpinned(yaml_forms: Result) -> None:
    ok(yaml_forms)
    got = rules_for(yaml_forms, "unpinned-action", ".github/workflows/docker.yml")
    assert len(got) == 1 and "alpine" in got[0], yaml_forms.lines


def test_workflow_path_with_a_space_is_recognised_and_lines_have_no_tab(
    yaml_forms: Result,
) -> None:
    ok(yaml_forms)
    rx = re.compile(r"(\S+) \.github/workflows/my[ _]flow\.yml(:\d+)? (\S+)")
    perms = [m.group(3) for x in yaml_forms.lines if (m := rx.fullmatch(x)) and m.group(1) == "workflow-permissions"]  # noqa: E501
    pins = [m.group(3) for x in yaml_forms.lines if (m := rx.fullmatch(x)) and m.group(1) == "unpinned-action"]  # noqa: E501
    assert perms == ["write-all"] and pins == ["actions/checkout@v4"], yaml_forms.lines
    for x in yaml_forms.lines:
        assert "\t" not in x and x == x.rstrip(), repr(x)


def test_safe_yaml_forms_have_no_findings(yaml_forms: Result) -> None:
    ok(yaml_forms)
    bad = [x for x in yaml_forms.lines if "safe.yml" in x or "safeq.yaml" in x]
    assert not bad, bad


# ---- R4: the window is the commits reachable from HEAD and not from the start --------------


def build_merge_history(base: Path, token_in: str) -> tuple[Repo, str]:
    repo = Repo(base)
    c0 = repo.commit({"README.md": "base\n", "conf.txt": "a\n"}, "2026-11-10T10:00:00+00:00")
    repo.git("branch", "-M", "main")
    repo.git("checkout", "-q", "-b", "feat")
    if token_in == "branch":
        repo.commit({"feature.env": f"KEY={TOKEN_A}\n"}, "2026-11-12T10:00:00+00:00")
    else:
        repo.commit({"conf.txt": "feat\n"}, "2026-11-12T10:00:00+00:00")
    repo.git("checkout", "-q", "main")
    if token_in == "branch":
        repo.commit({"README.md": "main work\n"}, "2026-11-16T10:00:00+00:00")
        repo.git("merge", "--no-ff", "-q", "-m", "merge feat", "feat", date="2026-11-17T10:00:00+00:00")  # noqa: E501
    else:
        repo.commit({"conf.txt": "main\n"}, "2026-11-16T10:00:00+00:00")
        cmd = ["git", "-c", "user.name=Dev One", "-c", "user.email=dev@example.invalid",
               "-c", "commit.gpgsign=false",
               "merge", "--no-ff", "-q", "-m", "merge feat", "feat"]  # fmt: skip
        e = env({"GIT_AUTHOR_DATE": "2026-11-17T10:00:00+00:00",
                 "GIT_COMMITTER_DATE": "2026-11-17T10:00:00+00:00"})  # fmt: skip
        conflict = subprocess.run(cmd, cwd=repo.cwd, env=e, capture_output=True, text=True)
        assert conflict.returncode != 0, "the merge was expected to conflict"
        (repo.cwd / "conf.txt").write_text(f"value={TOKEN_B}\n", encoding="utf-8")
        repo.git("add", "conf.txt")
        repo.git("commit", "-q", "-m", "merge feat", date="2026-11-17T10:00:00+00:00")
    return repo, c0


def test_branch_commit_dated_before_since_but_merged_inside_the_window_is_scanned(
    tmp_path: Path,
) -> None:
    repo, _ = build_merge_history(tmp_path, "branch")
    r = ok(window_run(repo, "--since", "2026-11-15"))
    assert len(rules_for(r, "secret", "feature.env")) == 1, r.lines
    assert_no_value(r, TOKEN_A)


def test_branch_commit_merged_inside_a_ref_window_is_scanned(tmp_path: Path) -> None:
    repo, c0 = build_merge_history(tmp_path, "branch")
    r = ok(window_run(repo, "--since", c0))
    assert len(rules_for(r, "secret", "feature.env")) == 1, r.lines


def test_secret_added_only_by_a_merge_resolution_is_reported(tmp_path: Path) -> None:
    repo, c0 = build_merge_history(tmp_path, "resolution")
    assert TOKEN_B in (repo.cwd / "conf.txt").read_text("utf-8")
    r = ok(window_run(repo, "--since", c0))
    assert len(rules_for(r, "secret", "conf.txt")) == 1, r.lines
    assert_no_value(r, TOKEN_B)


# ---- R5: the skill step runs inside the retro agenda, through the capped action path --------
#
# Text the implementer must write (stable phrases, wording around them is free):
#   plugin/agents/retro.md, in step 4 (the "4." step that writes the action candidates and runs
#   `factory-tools retro actions`):
#     - the command `factory-tools retro security` is named, BEFORE `retro actions` in that step;
#     - the words `route issue` appear within 250 characters of the word `candidate`
#       (a `route issue` line becomes an action candidate, and the 7-issue cap of
#       `retro actions` is the only path that opens issues);
#     - a sentence that names `--dry-run`, `skip` and `advisory` within 250 characters of each other
#       (advisory drafts are skipped in a dry run).
#   plugin/skills/retro/SKILL.md: within 800 characters after `retro security`, the text
#   `retro actions` (the skill hands the route lines to the capped path, it opens nothing itself).

AGENT = ROOT / "plugin" / "agents" / "retro.md"
SKILL = ROOT / "plugin" / "skills" / "retro" / "SKILL.md"


def actions_step() -> str:
    text = AGENT.read_text(encoding="utf-8")
    m = re.search(r"^4\. .*?(?=^5\. )", text, re.S | re.M)
    assert m, "the retro agent has no numbered step 4"
    assert "retro actions" in m.group(0), "step 4 is no longer the actions step"
    return m.group(0)


def test_security_command_runs_in_the_actions_step_before_actions_are_opened() -> None:
    step = actions_step()
    assert "retro security" in step, step
    assert step.index("retro security") < step.index("retro actions")


def test_route_issue_lines_become_candidates_under_the_cap() -> None:
    step = actions_step()
    assert re.search(r"route issue.{0,250}candidate|candidate.{0,250}route issue", step, re.S)
    assert "7" in step


def test_advisory_drafts_are_skipped_in_a_dry_run() -> None:
    step = actions_step().lower()
    hit = []
    for m in re.finditer(r"advisor", step):
        near = step[max(0, m.start() - 250) : m.end() + 250]
        if "--dry-run" in near and "skip" in near:
            hit.append(m)
    assert hit, "step 4 does not say advisory drafts are skipped under --dry-run"


def test_skill_hands_security_routes_to_the_capped_action_path() -> None:
    text = SKILL.read_text(encoding="utf-8")
    i = text.find("retro security")
    assert i >= 0, "the skill does not mention the security command"
    assert "retro actions" in text[i: i + 800]
