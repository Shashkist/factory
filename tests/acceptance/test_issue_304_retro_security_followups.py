"""Exam for #304: follow-ups of the retro security pass (#173).

Background: `factory-tools retro security` (exam: test_issue_173_retro_security.py, which stays the
contract for everything not named here). Offline, real git repositories in tmp dirs, no network, no
`gh`. Token-shaped values are built at runtime from pieces: this file holds no secret literal.

Interface added by #304 (the implementer must meet it; wording of the human text is free):

1. Sha window. `retro report init` writes the line `head: <40 hex>` into the header of the report
   (inside the first 15 lines, next to `status:`), the sha of `HEAD` of the checkout it runs in; it
   writes no such line when the directory is not a git checkout, and still succeeds. The next
   security pass uses that sha as `--since` (the existing ref form: the range is `<sha>..HEAD`, so
   content that arrived by a fast-forward is inside it). A date stays the fallback (unchanged).
   The report still passes `retro report check`.
2. Facts and candidates, both opt-in (without the flags the command still writes no file, as in
   #173; the flags are added to the existing command, nothing else of its line changes):
     factory-tools retro security --since REF|DATE [--visibility ..] [--audit F] [--guard-log F]
                                  [--facts FILE] [--candidates FILE]
     --facts FILE       (NOT the `retro report init --facts` input: here FILE is merged INTO.) Set
                        the key `security` in the JSON object in FILE (create the file when it is
                        missing; keep every other key as it was; keys sorted, trailing newline):
                        {"security": {"head": "<40 hex, sha of HEAD>",
                                      "counts": {"secret": n, "workflow_permissions": n,
                                                 "unpinned_action": n, "pull_request_target": n,
                                                 "new_secret_ref": n, "dependency": n}}}
                        exactly these six count keys (the stdout kind with `-` written `_`, so the
                        dotted metric path `security.counts.<key>` is one `retro collect` and
                        `retro actions` accept), each the number of FINDING lines of that kind in
                        the window, advisory-routed ones too, 0 when none. `not-judged` lines and
                        guard denials are not counted. A FILE that is not readable JSON or not a
                        JSON object: exit 2, FILE left as it was.
     --candidates FILE  write a JSON list that `retro actions --candidates` accepts: exactly one
                        object per finding kind that has at least one `route issue` finding,
                        whatever the count, in the order of the kinds above:
                        {"title", "priority" (p0|p1|p2), "verify_by", "body", "kind": "code"}.
                        `title` contains the kind as printed on stdout (`unpinned-action`) and is
                        the same whatever the count (the actions step dedupes by title);
                        `verify_by` is `security.counts.<key> <op> <n>` with <op> one of `<=`, `<`,
                        `==` and a condition that is NOT yet true for the counted value. A kind
                        whose findings all route to an advisory draft (public secret or
                        dependency) gets no candidate. No finding: `[]`. Neither file holds a
                        secret value, a path of a finding or a vulnerability id.
   The per-finding `FINDING` and `route` lines on stdout stay as #173 pins them.
3. Unscanned text. A gitlink (mode 160000, a submodule) whose PATH holds a token is a `secret`
   finding `secret redacted-path github-token`. An annotated tag whose target commit is inside the
   window and whose message holds a token is a `secret` finding `secret tag-message github-token`.
   Never the value.
4. Not judged. A workflow or composite action that changed in the window and does not parse as YAML,
   and a composite action (`action.yml|yaml` with `runs.using: composite`) outside
   `.github/actions/` that changed in the window, each give one line `not-judged <path>` on stdout
   (the path is one word; a token-shaped path is printed as `redacted-path`). It is no finding: no
   `route` line, exit 0. A file unchanged in the window gives no line.

Mutation check (each rule a wrong implementation must break): head line missing or not the checkout
HEAD (test_report_init_*), `--since <sha>` taking the date path (test_token_on_a_fast_forwarded_*),
one candidate per finding (test_ten_unpinned_*), counts missing or wrong (test_facts_*), candidates
for advisory kinds (test_public_secret_*), gitlink skipped (test_gitlink_*), tag messages not read
(test_annotated_tag_*), no not-judged line or one for a judged file (test_not_judged_*).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from helpers import ROOT, env
from test_issue_173_retro_security import Repo, Result, assert_no_value, ok, window_run

TOKEN_F = "gh" + "p_" + "U7p" * 12
TOKEN_G = "gh" + "p_" + "V8q" * 12
TOKEN_H = "gh" + "p_" + "W9r" * 12
TOKEN_I = "gh" + "p_" + "X1s" * 12
TOKEN_J = "gh" + "p_" + "Y2t" * 12
ALL = (TOKEN_F, TOKEN_G, TOKEN_H, TOKEN_I, TOKEN_J)
KINDS = (
    "secret",
    "workflow_permissions",
    "unpinned_action",
    "pull_request_target",
    "new_secret_ref",
    "dependency",
)
D1, D2, D3, D4 = (
    "2026-11-10T10:00:00+00:00",
    "2026-11-12T10:00:00+00:00",
    "2026-11-16T10:00:00+00:00",
    "2026-11-20T10:00:00+00:00",
)
SHA40 = re.compile(r"[0-9a-f]{40}")


def ten_unpinned() -> str:
    steps = "".join(f"      - uses: acme/tool{n}@v1\n" for n in range(10))
    return f"name: Ten\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n{steps}"


def run_cmd(repo: Repo, *argv: str) -> Result:
    return window_run(repo, *argv)


def leaks(*paths: Path) -> None:
    for p in paths:
        if p.exists():
            text = p.read_text(encoding="utf-8")
            for token in ALL:
                assert token not in text and token[-12:] not in text, p


def init_report(repo: Repo) -> tuple[subprocess.CompletedProcess[str], Path]:
    facts = repo.base / "retro-input.json"
    facts.write_text(
        json.dumps({"repo": "Acme/app", "since": "2026-11-01", "until": "2026-11-30"}),
        encoding="utf-8",
    )
    home = str(repo.home)
    e = env({"HOME": home, "USERPROFILE": home, "PYTHONDONTWRITEBYTECODE": "1"})
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "factory_tools",
            "retro",
            "report",
            "init",
            "--repo",
            "Acme/app",
            "--date",
            "2026-11-30",
            "--facts",
            str(facts),
        ],  # fmt: skip
        cwd=repo.cwd,
        env=e,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return p, repo.cwd / (p.stdout.strip() or "none")


def head_line(text: str) -> str | None:
    for line in text.splitlines()[:15]:
        m = re.fullmatch(r"head:\s*([0-9a-fA-F]+)\s*", line)
        if m:
            return m.group(1)
    return None


# ---- criterion 1: the sha window ------------------------------------------------------------


def fast_forward_history(base: Path) -> tuple[Repo, str]:
    """c0 is the previous retro's HEAD; a token lands by fast-forward with an old date."""
    repo = Repo(base)
    c0 = repo.commit({"README.md": "base\n"}, D1)
    repo.git("branch", "-M", "main")
    repo.git("checkout", "-q", "-b", "feat")
    repo.commit({"deploy/key.env": f"KEY={TOKEN_F}\n"}, "2026-11-05T10:00:00+00:00")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "--ff-only", "-q", "feat")
    repo.commit({"README.md": "later\n"}, D4)
    return repo, c0


def test_token_on_a_fast_forwarded_branch_is_reported_with_the_previous_head_sha(
    tmp_path: Path,
) -> None:
    repo, c0 = fast_forward_history(tmp_path)
    r = ok(run_cmd(repo, "--since", c0))
    found = [x for x in r.findings("secret") if x.startswith("secret deploy/key.env")]
    assert len(found) == 1 and found[0].endswith(" github-token"), r.lines
    assert_no_value(r, TOKEN_F)


def test_report_init_records_the_head_sha_of_the_checkout(tmp_path: Path) -> None:
    repo, c0 = fast_forward_history(tmp_path)
    head = repo.git("rev-parse", "HEAD")
    p, path = init_report(repo)
    assert p.returncode == 0, p.stderr
    text = path.read_text(encoding="utf-8")
    assert head_line(text) == head and SHA40.fullmatch(head), text[:400]
    assert "status: unfinished" in text.splitlines()[:15]
    check = subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "report", "check", str(path)],
        cwd=repo.cwd,
        env=env({"HOME": str(repo.home), "USERPROFILE": str(repo.home)}),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert check.returncode == 0, check.stderr


def test_the_recorded_head_sha_is_the_next_passes_since(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "base\n"}, D1)
    repo.git("branch", "-M", "main")
    p, path = init_report(repo)
    assert p.returncode == 0, p.stderr
    recorded = head_line(path.read_text(encoding="utf-8"))
    assert recorded and recorded == repo.git("rev-parse", "HEAD")
    # Later work arrives by a fast-forward of a branch whose commit has an old date.
    repo.git("checkout", "-q", "-b", "feat")
    repo.commit({"deploy/key.env": f"KEY={TOKEN_G}\n"}, "2026-11-02T10:00:00+00:00")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "--ff-only", "-q", "feat")
    repo.commit({"README.md": "later\n"}, D4)
    r = ok(run_cmd(repo, "--since", recorded))
    assert [x for x in r.findings("secret") if "deploy/key.env" in x], r.lines
    assert_no_value(r, TOKEN_G)


def test_report_init_outside_a_git_checkout_writes_no_head_line_and_succeeds(
    tmp_path: Path,
) -> None:
    from test_issue_170_retro_role import World, facts  # the older world has no git

    w = World(tmp_path)
    f = w.write_json("facts.json", facts())
    r = w.tool("report", "init", "--repo", "Acme/client-app", "--date", "2026-12-01",
               "--facts", str(f))  # fmt: skip
    assert r.returncode == 0, r.stderr
    assert w.reports() and head_line(w.reports()[0].read_text(encoding="utf-8")) is None


def test_a_date_stays_the_fallback(tmp_path: Path) -> None:
    repo, _ = fast_forward_history(tmp_path)
    r = run_cmd(repo, "--since", "2026-11-15")
    assert r.proc.returncode == 0, r.proc.stderr
    assert_no_value(r, TOKEN_F)


# ---- criterion 2: one candidate per kind, the counts in the facts ---------------------------


def ten_unpinned_run(base: Path, *extra: str) -> tuple[Repo, Result]:
    repo = Repo(base)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({".github/workflows/ten.yml": ten_unpinned()}, D4)
    return repo, run_cmd(repo, "--since", start, *extra)


def candidate_parser():
    sys.path.insert(0, str(ROOT / "src"))
    try:
        from factory_tools.retro_report import parse_candidates
    finally:
        sys.path.remove(str(ROOT / "src"))
    return parse_candidates


def unmet(verify_by: str, key: str, current: int) -> bool:
    m = re.fullmatch(rf"security\.counts\.{key} (<=|<|==) (\d+)", verify_by)
    assert m, verify_by
    n = int(m.group(2))
    return not {"<=": current <= n, "<": current < n, "==": current == n}[m.group(1)]


def test_ten_unpinned_actions_give_one_action_candidate(tmp_path: Path) -> None:
    cand = tmp_path / "candidates.json"
    repo, r = ten_unpinned_run(tmp_path, "--candidates", str(cand))
    ok(r)
    assert len(r.findings("unpinned-action")) == 10, r.lines
    items = json.loads(cand.read_text(encoding="utf-8"))
    assert isinstance(items, list) and len(items) == 1, items
    c = items[0]
    assert "unpinned-action" in c["title"] and c["kind"] == "code", c
    assert c["priority"] in ("p0", "p1", "p2") and isinstance(c["body"], str) and c["body"]
    assert unmet(c["verify_by"], "unpinned_action", 10), c["verify_by"]
    # The real candidates parser of `retro actions` accepts it.
    good, bad = candidate_parser()(items)
    assert len(good) == 1 and not bad, bad
    leaks(cand)
    assert "acme/tool" not in cand.read_text(encoding="utf-8")


def test_candidate_title_does_not_change_with_the_count(tmp_path: Path) -> None:
    titles = []
    for name, n in (("few", 3), ("many", 10)):
        base = tmp_path / name
        base.mkdir()
        repo = Repo(base)
        start = repo.commit({"README.md": "base\n"}, D1)
        steps = "".join(f"      - uses: acme/tool{k}@v1\n" for k in range(n))
        wf = f"name: T\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n{steps}"
        repo.commit({".github/workflows/t.yml": wf}, D4)
        cand = base / "candidates.json"
        ok(run_cmd(repo, "--since", start, "--candidates", str(cand)))
        items = json.loads(cand.read_text(encoding="utf-8"))
        assert len(items) == 1, items
        titles.append(items[0]["title"])
    assert titles[0] == titles[1], titles


def test_facts_hold_the_per_kind_count(tmp_path: Path) -> None:
    facts = tmp_path / "facts.json"
    facts.write_text(json.dumps({"issues": {"open": 3}, "since": "2026-11-01"}), encoding="utf-8")
    repo, r = ten_unpinned_run(tmp_path, "--facts", str(facts))
    ok(r)
    data = json.loads(facts.read_text(encoding="utf-8"))
    assert data["issues"] == {"open": 3} and data["since"] == "2026-11-01"
    sec = data["security"]
    assert sec["head"] == repo.git("rev-parse", "HEAD")
    assert set(sec) == {"head", "counts"} and set(sec["counts"]) == set(KINDS), sec
    assert sec["counts"]["unpinned_action"] == 10, sec
    assert all(sec["counts"][k] == 0 for k in KINDS if k != "unpinned_action"), sec
    text = facts.read_text(encoding="utf-8")
    assert text.endswith("\n") and list(data) == sorted(data)


def test_facts_file_is_created_when_missing(tmp_path: Path) -> None:
    facts = tmp_path / "new-facts.json"
    repo, r = ten_unpinned_run(tmp_path, "--facts", str(facts))
    ok(r)
    assert (
        json.loads(facts.read_text(encoding="utf-8"))["security"]["counts"]["unpinned_action"] == 10
    )


def test_without_a_finding_the_counts_are_zero_and_no_candidate_is_written(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "a\n"}, D1)
    repo.commit({"README.md": "b\n"}, D4)
    facts, cand = tmp_path / "facts.json", tmp_path / "candidates.json"
    ok(run_cmd(repo, "--since", start, "--facts", str(facts), "--candidates", str(cand)))
    assert json.loads(cand.read_text(encoding="utf-8")) == []
    counts = json.loads(facts.read_text(encoding="utf-8"))["security"]["counts"]
    assert counts == dict.fromkeys(KINDS, 0), counts


def test_one_candidate_per_kind_not_per_finding(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    wf = ten_unpinned().replace("on: push", "on:\n  push:\n  pull_request_target:")
    repo.commit({".github/workflows/ten.yml": wf}, D4)
    cand = tmp_path / "candidates.json"
    ok(run_cmd(repo, "--since", start, "--candidates", str(cand)))
    items = json.loads(cand.read_text(encoding="utf-8"))
    titles = [c["title"] for c in items]
    assert len(items) == 2, titles
    assert sum("unpinned-action" in t for t in titles) == 1
    assert sum("pull-request-target" in t for t in titles) == 1
    assert [c["verify_by"].split(" ")[0] for c in items] == [
        "security.counts.unpinned_action",
        "security.counts.pull_request_target",
    ]


def test_public_secret_gets_no_candidate_but_private_secret_does(tmp_path: Path) -> None:
    for name, visibility, expected in (("pub", "public", 0), ("priv", "private", 1)):
        base = tmp_path / name
        base.mkdir()
        repo = Repo(base)
        start = repo.commit({"README.md": "base\n"}, D1)
        repo.commit({"conf/a.env": f"K={TOKEN_H}\n", "conf/b.env": f"K={TOKEN_H}\n"}, D4)
        cand, facts = base / "candidates.json", base / "facts.json"
        r = ok(run_cmd(repo, "--since", start, "--visibility", visibility,
                       "--candidates", str(cand), "--facts", str(facts)))  # fmt: skip
        items = json.loads(cand.read_text(encoding="utf-8"))
        assert len([c for c in items if "secret" in c["title"]]) == expected, (visibility, items)
        assert json.loads(facts.read_text("utf-8"))["security"]["counts"]["secret"] == 2
        assert_no_value(r, TOKEN_H)
        leaks(cand, facts)


def test_unusable_facts_file_is_refused_and_left_alone(tmp_path: Path) -> None:
    repo, _ = ten_unpinned_run(tmp_path)
    good = tmp_path / "good.json"
    good.write_text("{}\n", encoding="utf-8")
    ok(run_cmd(repo, "--since", "HEAD~1", "--facts", str(good)))
    for name, content in (("list.json", "[1, 2]\n"), ("junk.json", "{not json")):
        facts = tmp_path / name
        facts.write_text(content, encoding="utf-8")
        r = run_cmd(repo, "--since", "HEAD~1", "--facts", str(facts))
        assert r.proc.returncode == 2, (name, r.proc.returncode, r.proc.stderr)
        assert facts.read_text(encoding="utf-8") == content


def test_dependency_candidate_follows_the_routing(tmp_path: Path) -> None:
    audit = tmp_path / "audit.json"
    audit.write_text(
        json.dumps(
            {"dependencies": [{"name": "requests", "version": "2.0.0", "vulns": [
                {"id": "PYSEC-2099-1", "fix_versions": ["2.1"], "description": "x"}]}]}
        ),
        encoding="utf-8",
    )  # fmt: skip
    for visibility, expected in (("public", 0), ("private", 1)):
        base = tmp_path / visibility
        base.mkdir()
        repo = Repo(base)
        start = repo.commit({"README.md": "base\n"}, D1)
        repo.commit({"README.md": "next\n"}, D4)
        cand, facts = base / "c.json", base / "f.json"
        ok(run_cmd(repo, "--since", start, "--visibility", visibility, "--audit", str(audit),
                   "--candidates", str(cand), "--facts", str(facts)))  # fmt: skip
        items = json.loads(cand.read_text(encoding="utf-8"))
        assert len(items) == expected, (visibility, items)
        assert json.loads(facts.read_text("utf-8"))["security"]["counts"]["dependency"] == 1
        assert "PYSEC-2099-1" not in cand.read_text(encoding="utf-8")


def test_the_flags_are_opt_in_and_the_command_writes_nothing_without_them(tmp_path: Path) -> None:
    repo, r = ten_unpinned_run(tmp_path)
    ok(r)
    assert not r.changed
    assert not (tmp_path / "candidates.json").exists()


# ---- criterion 3: gitlinks and annotated tags -----------------------------------------------


def commit_gitlink(repo: Repo, path: str, date: str) -> None:
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{'c' * 40},{path}")
    repo.git("commit", "-q", "-m", "add submodule", date=date)


def test_gitlink_path_holding_a_token_is_reported_without_the_value(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    commit_gitlink(repo, f"vendor/{TOKEN_I}", D4)
    r = ok(run_cmd(repo, "--since", start))
    assert r.findings("secret") == ["secret redacted-path github-token"], r.lines
    assert_no_value(r, TOKEN_I)
    routes = [x for x in r.routes() if x.split(" ")[2] == "secret"]
    assert routes and all(x.startswith("route advisory-draft ") for x in routes)


def test_gitlink_with_a_plain_path_is_no_finding(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    commit_gitlink(repo, "vendor/lib", D4)
    r = ok(run_cmd(repo, "--since", start))
    assert not r.findings("secret") and not r.routes() and not r.lines, r.lines


def test_annotated_tag_message_holding_a_token_is_reported_without_the_value(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({"README.md": "next\n"}, D4)
    repo.git("tag", "-a", "v1.0", "-m", f"release notes, key {TOKEN_J}", date=D4)
    r = ok(run_cmd(repo, "--since", start))
    assert r.findings("secret") == ["secret tag-message github-token"], r.lines
    assert_no_value(r, TOKEN_J)
    routes = [x for x in r.routes() if x.split(" ")[2] == "secret"]
    assert routes and all(x.startswith("route advisory-draft ") for x in routes)


def test_annotated_tag_with_a_clean_message_and_a_lightweight_tag_are_no_finding(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({"README.md": "next\n"}, D4)
    repo.git("tag", "-a", "v1.0", "-m", "release notes", date=D4)
    repo.git("tag", "light")
    r = ok(run_cmd(repo, "--since", start))
    assert not r.lines, r.lines


def test_tag_message_of_a_commit_before_the_window_is_not_reported(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.git("tag", "-a", "v0.1", "-m", f"old key {TOKEN_J}", date=D1)
    repo.commit({"README.md": "next\n"}, D4)
    r = ok(run_cmd(repo, "--since", start))
    assert not r.findings("secret"), r.lines
    assert_no_value(r, TOKEN_J)


# ---- criterion 4: not-judged lines ----------------------------------------------------------

BAD_YAML = "name: Broken\non: push\njobs:\n  t:\n    steps: [unclosed\n  - : :\n"
COMPOSITE = (
    "name: local\ndescription: d\nruns:\n  using: composite\n  steps:\n"
    "    - uses: acme/thing@v1\n    - run: echo hi\n      shell: bash\n"
)
NODE_ACTION = "name: node\ndescription: d\nruns:\n  using: node20\n  main: index.js\n"
GOOD_WF = "name: Good\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: echo hi\n"


def test_not_judged_line_for_an_unparsable_workflow(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({".github/workflows/bad.yml": BAD_YAML, ".github/workflows/good.yml": GOOD_WF}, D4)
    r = ok(run_cmd(repo, "--since", start))
    judged = [x for x in r.lines if x.startswith("not-judged ")]
    assert judged == ["not-judged .github/workflows/bad.yml"], r.lines
    assert not [x for x in r.routes() if "bad.yml" in x], r.lines
    assert not [x for x in r.lines if "good.yml" in x]


def test_not_judged_line_for_a_local_composite_action_outside_github_actions(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit(
        {
            "tools/local/action.yml": COMPOSITE,
            "tools/node/action.yml": NODE_ACTION,
            ".github/actions/inside/action.yml": COMPOSITE,
            "config/data.yml": "a: [unclosed\n",
        },
        D4,
    )
    r = ok(run_cmd(repo, "--since", start))
    judged = [x for x in r.lines if x.startswith("not-judged ")]
    assert judged == ["not-judged tools/local/action.yml"], r.lines
    # The composite inside .github/actions is judged as before: its unpinned action is a finding.
    assert [x for x in r.findings("unpinned-action") if ".github/actions/inside/action.yml" in x]
    assert not [x for x in r.lines if x.startswith("route") and "tools/local" in x]


def test_not_judged_lines_are_only_for_files_changed_in_the_window(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({".github/workflows/bad.yml": BAD_YAML, "tools/local/action.yml": COMPOSITE}, D1)
    start = repo.commit({"README.md": "base\n"}, D2)
    repo.commit({"README.md": "next\n"}, D4)
    r = ok(run_cmd(repo, "--since", start))
    assert not [x for x in r.lines if x.startswith("not-judged")], r.lines


def test_not_judged_line_is_printed_once_for_a_file_changed_in_several_commits(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({".github/workflows/bad.yml": BAD_YAML}, D3)
    repo.commit({".github/workflows/bad.yml": BAD_YAML + "# more\n"}, D4)
    r = ok(run_cmd(repo, "--since", start))
    assert [x for x in r.lines if x.startswith("not-judged")] == [
        "not-judged .github/workflows/bad.yml"
    ]


def test_not_judged_path_holding_a_token_is_never_printed(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({f".github/workflows/{TOKEN_F}.yml": BAD_YAML}, D4)
    r = ok(run_cmd(repo, "--since", start))
    assert [x for x in r.lines if x.startswith("not-judged ")] == ["not-judged redacted-path"], (
        r.lines
    )
    assert_no_value(r, TOKEN_F)


def test_a_clean_repository_prints_no_not_judged_line(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({".github/workflows/good.yml": GOOD_WF, "tools/node/action.yml": NODE_ACTION}, D4)
    r = ok(run_cmd(repo, "--since", start))
    assert not r.lines, r.lines


# ---- documentation --------------------------------------------------------------------------


def test_tools_doc_describes_the_new_flags_and_lines() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    i = text.index("### `factory-tools retro security`")
    j = text.find("\n## ", i)
    section = text[i : j if j > 0 else len(text)]
    for word in ("--facts", "--candidates", "not-judged", "tag-message", "security.counts"):
        assert word in section, word
    k = text.index("### `factory-tools retro report`")
    report = text[k : text.find("\n### ", k + 5)]
    assert "head:" in report


def test_the_exam_holds_no_secret_literal() -> None:
    text = Path(__file__).read_text(encoding="utf-8")
    assert not re.search(r"gh[pousr]_[A-Za-z0-9]{36}", text)
