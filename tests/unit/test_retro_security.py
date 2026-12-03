"""Unit tests for the helpers of ``retro security``."""

import json
from datetime import date
from pathlib import Path

import pytest

from factory_tools import retro_security as rs

TOKEN = "gh" + "p_" + "A1" * 18
FINE = "github" + "_pat_" + "a" * 82
ANTHROPIC = "sk" + "-ant-" + "x" * 44


def test_added_lines_numbers_and_ignores_moved_lines():
    old = b"a\nb\nc"
    new = b"c\na\nnew\nb\nnew"
    assert rs.added_lines(old, new) == [(3, "new"), (5, "new")]
    assert rs.added_lines(b"", b"x") == [(1, "x")]


def test_secret_rule():
    assert rs.secret_rule(f"T={TOKEN}") == "github-token"
    assert rs.secret_rule("ghp_short") is None
    assert rs.secret_rule("-----BEGIN RSA PRIVATE KEY-----") == "private-key"
    assert rs.secret_rule(FINE) == "github-fine-grained-token"
    assert rs.secret_rule(ANTHROPIC) == "anthropic-api-key"
    assert rs.secret_rule("AIza" + "b" * 35) == "google-api-key"
    assert rs.secret_rule("sk" + "-proj-" + "c" * 30) == "openai-api-key"
    assert rs.secret_rule("sk" + "_live_" + "d" * 20) == "stripe-live-key"


def test_safe_replaces_secrets_and_white_space():
    assert rs._safe(TOKEN) == "redacted"
    assert rs._safe(f"a/{TOKEN}.yml", "redacted-path") == "redacted-path"
    assert rs._safe(" my\tfile name.yml ") == "my_file_name.yml"
    assert rs._safe("") == "_"


def test_action_rule():
    assert rs.action_rule("actions/checkout@v4") == "actions/checkout@v4"
    assert rs.action_rule("a/b/sub@main") == "a/b/sub@main"
    assert rs.action_rule("a/b@" + "0f" * 20) is None
    assert rs.action_rule("./.github/actions/x") is None
    assert rs.action_rule("docker://alpine:3.19") == "docker://alpine:3.19"
    assert rs.action_rule("docker://alpine@sha256:" + "ab" * 32) is None


def facts(text: str):
    doc = rs._load(text.encode())
    assert doc is not None
    return set(rs._facts(doc))


def test_facts_of_flow_quoted_and_expression_forms():
    got = facts(
        "on: [push, pull_request_target]\n'permissions': {contents: write}\njobs:\n  t:\n"
        "    permissions: write-all\n    secrets: inherit\n    steps:\n"
        "      - {uses: 'a/b@v1'}\n      - run: ${{ secrets.A || secrets['B'] }}\n"
    )
    assert got == {
        ("workflow-permissions", "contents-write"),
        ("workflow-permissions", "write-all"),
        ("pull-request-target", "pull_request_target"),
        ("new-secret-ref", "inherit"),
        ("unpinned-action", "a/b@v1"),
        ("new-secret-ref", "A"),
        ("new-secret-ref", "B"),
    }


def test_facts_ignore_read_and_pinned():
    assert not facts("on: push\npermissions: {contents: read, issues: none}\n")


def test_judge_reports_only_additions_and_a_removed_permissions_block():
    old = rs._load(b"on: push\npermissions: {contents: read}\njobs: {}\n")
    new = rs._load(b"on: push\njobs: {}\n")
    assert dict(rs._judge(old, new)) == {("workflow-permissions", "permissions-removed"): 1}
    assert not rs._judge(new, new)
    assert not rs._judge(old, None)


def test_whole_secrets_context_is_a_finding():
    old = rs._load(b"on: push\njobs:\n  a:\n    steps:\n      - run: echo ok\n")
    new = rs._load(
        b"on: push\njobs:\n  a:\n    steps:\n      - run: echo '${{ toJSON(secrets) }}'\n"
    )
    assert dict(rs._judge(old, new)) == {("new-secret-ref", "all-secrets"): 1}
    named = rs._load(b"on: push\njobs:\n  a:\n    steps:\n      - run: echo ${{ secrets.X }}\n")
    assert ("new-secret-ref", "all-secrets") not in rs._judge(old, named)


def test_job_losing_permissions_is_a_finding_only_without_top_level_ones():
    old = rs._load(b"on: push\njobs:\n  a:\n    permissions: {contents: read}\n    steps: []\n")
    dropped = rs._load(b"on: push\njobs:\n  a:\n    steps: []\n")
    assert dict(rs._judge(old, dropped)) == {("workflow-permissions", "permissions-removed"): 1}
    kept = rs._load(b"on: push\njobs:\n  a:\n    permissions: {issues: read}\n    steps: []\n")
    assert not rs._judge(old, kept)
    top = rs._load(b"on: push\npermissions: {contents: read}\njobs:\n  a:\n    steps: []\n")
    assert not rs._judge(old, top)


def test_unparseable_yaml_is_not_a_workflow():
    assert rs._load(b"a: [unclosed") is None
    assert rs._load(b"- a list") is None


def test_workflow_path_forms():
    good = (".github/workflows/a b.yml", ".github/workflows/x.yaml",
            ".github/actions/build/action.yml", ".github/actions/a/b/action.yaml")  # fmt: skip
    for path in good:
        assert rs._WORKFLOW.match(path), path
    for path in (".github/workflows/sub/x.yml", ".github/actions/build/other.yml", "x.yml"):
        assert not rs._WORKFLOW.match(path), path


def test_route_by_visibility():
    assert rs.route("secret a:1 github-token", "public").startswith("route advisory-draft ")
    assert rs.route("unpinned-action a:1 x/y@v1", "public").startswith("route issue ")
    assert rs.route("dependency p V-1", "private").startswith("route issue ")


def test_read_audit(tmp_path: Path):
    f = tmp_path / "a.json"
    f.write_text(json.dumps({"dependencies": [
        {"name": "p", "vulns": [{"id": "V-1", "description": "secret text"}]},
        {"name": "q", "vulns": []}, {"name": "r"}]}), encoding="utf-8")  # fmt: skip
    assert rs.read_audit(str(f)) == ["dependency p V-1"]
    f.write_text("nope", encoding="utf-8")
    with pytest.raises(rs.NoVerdict):
        rs.read_audit(str(f))


def test_read_guard_denials_window_and_junk(tmp_path: Path):
    f = tmp_path / "g.jsonl"
    rows = [
        {"at": "2026-11-01T00:00:00Z", "decision": "deny", "rule": "r1"},
        {"at": "2026-11-20T00:00:00Z", "decision": "deny", "rule": "r1"},
        {"at": "2026-11-20T00:00:00Z", "decision": "allow", "rule": "r1"},
        {"at": "2026-11-21T00:00:00Z", "decision": "deny"},
    ]
    f.write_text("\n".join([*map(json.dumps, rows), "junk"]), encoding="utf-8")
    assert rs.read_guard_denials(str(f), date(2026, 11, 15)) == {"r1": 1}
    with pytest.raises(rs.NoVerdict):
        rs.read_guard_denials(str(tmp_path / "missing"), date(2026, 11, 15))


def test_window_rejects_bad_date_unknown_ref_and_option_lookalike():
    for bad in ("2026-13-45", "no-such-ref-173", "--output=x", TOKEN):
        with pytest.raises(rs.NoVerdict) as exc:
            rs._window(bad)
        assert bad not in str(exc.value)
