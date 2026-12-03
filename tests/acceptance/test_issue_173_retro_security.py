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
from helpers import env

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
