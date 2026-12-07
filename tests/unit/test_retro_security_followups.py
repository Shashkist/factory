"""Unit tests for the #304 helpers of ``retro security`` and the report head line."""

import json
from pathlib import Path

import pytest

from factory_tools import retro_report
from factory_tools import retro_security as rs

FINDINGS = [
    "unpinned-action w.yml acme/a@v1",
    "unpinned-action w.yml acme/b@v1",
    "secret redacted-path github-token",
    "dependency requests PYSEC-1",
]


def test_count_kinds_has_the_six_underscore_keys():
    counts = rs.count_kinds(FINDINGS)
    assert counts == {
        "secret": 1,
        "workflow_permissions": 0,
        "unpinned_action": 2,
        "pull_request_target": 0,
        "new_secret_ref": 0,
        "dependency": 1,
    }


def test_candidates_one_per_routed_kind():
    private = rs.candidates(FINDINGS, "private")
    assert [c["verify_by"] for c in private] == [
        "security.counts.secret == 0",
        "security.counts.unpinned_action == 0",
        "security.counts.dependency == 0",
    ]
    public = rs.candidates(FINDINGS, "public")
    assert [c["verify_by"] for c in public] == ["security.counts.unpinned_action == 0"]
    assert "acme" not in json.dumps(public) and "PYSEC" not in json.dumps(private)
    good, bad = retro_report.parse_candidates(private)
    assert len(good) == 3 and not bad
    assert rs.candidates([], "public") == []


def test_merge_facts_keeps_keys_and_sorts():
    text = rs.merge_facts({"z": 1, "a": {"b": 2}}, "f" * 40, FINDINGS)
    data = json.loads(text)
    assert text.endswith("\n") and list(data) == ["a", "security", "z"]
    assert data["security"]["head"] == "f" * 40
    assert data["security"]["counts"]["unpinned_action"] == 2


def test_read_facts_missing_ok_and_bad_refused(tmp_path: Path):
    assert rs._read_facts(str(tmp_path / "none.json")) == {}
    for name, content in (("l.json", "[1]"), ("j.json", "{x")):
        f = tmp_path / name
        f.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            rs._read_facts(str(f))


def test_is_composite():
    assert rs._is_composite({"runs": {"using": "composite"}})
    assert not rs._is_composite({"runs": {"using": "node20"}})
    assert not rs._is_composite(None) and not rs._is_composite({"runs": "x"})


def test_head_lines_is_a_sha_or_nothing():
    lines = retro_report._head_lines()
    assert lines == [] or (len(lines) == 1 and lines[0].startswith("head: "))
