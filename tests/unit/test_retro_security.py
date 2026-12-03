"""Unit tests for the parsing helpers of ``retro security``."""

import json
from datetime import date
from pathlib import Path

import pytest

from factory_tools import retro_security as rs

TOKEN = "gh" + "p_" + "A1" * 18
DIFF = """diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -3,0 +4,2 @@ ctx
+one
++++ two
@@ -9 +11 @@
-old
+new
diff --git a/gone.txt b/gone.txt
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-x
"""


def test_added_lines_numbers_and_ignores_removed():
    assert list(rs.added_lines(DIFF)) == [
        ("a.txt", 4, "one"),
        ("a.txt", 5, "+++ two"),
        ("a.txt", 11, "new"),
    ]


def test_secret_rule():
    assert rs.secret_rule(f"T={TOKEN}") == "github-token"
    assert rs.secret_rule("ghp_short") is None
    assert rs.secret_rule("-----BEGIN RSA PRIVATE KEY-----") == "private-key"


def test_action_rule():
    assert rs.action_rule("      - uses: actions/checkout@v4") == "actions/checkout@v4"
    assert rs.action_rule("  uses: a/b/sub@main # c") == "a/b/sub@main"
    assert rs.action_rule("- uses: a/b@" + "0f" * 20) is None
    assert rs.action_rule("- uses: ./.github/actions/x") is None


def test_permission_rule():
    assert rs.permission_rule("permissions: write-all", []) == "write-all"
    ctx = ["jobs:", "  t:", "    permissions:"]
    assert rs.permission_rule("      contents: write", ctx) == "contents-write"
    assert rs.permission_rule("      contents: read", ctx) is None
    assert rs.permission_rule("      contents: write", ["with:"]) is None
    assert rs.permission_rule("      contents: write", None) is None


def test_new_secret_refs_skip_known_and_builtin():
    text = "${{ secrets.OLD }} ${{ secrets.NEW }} ${{ secrets.GITHUB_TOKEN }}"
    assert rs.new_secret_refs(text, {"OLD"}) == ["NEW"]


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


def test_window_rejects_bad_date_and_unknown_ref():
    with pytest.raises(rs.NoVerdict):
        rs._window("2026-13-45")
    with pytest.raises(rs.NoVerdict):
        rs._window("no-such-ref-173")
