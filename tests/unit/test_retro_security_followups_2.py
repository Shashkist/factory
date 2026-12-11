"""Unit tests for the #452 follow-ups (retro security: merge refusal, write failures, tags)."""

from __future__ import annotations

import json
import os
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest

from factory_tools import retro_collect as rc
from factory_tools import retro_report as rr
from factory_tools import retro_security as rs

METRIC = "security.counts.unpinned_action"


def _facts(verify: dict) -> dict:
    return {"previous_retro": {"actions": [{"issue": 1, "verify_by": verify}]}}


@pytest.mark.parametrize(
    "verify",
    [
        {"metric": METRIC, "value": 0},
        {"metric": METRIC, "op": "=="},
        {"metric": METRIC, "op": "==", "value": True},
        {"metric": METRIC, "op": "==", "value": "0"},
        {"metric": METRIC, "op": "=~", "value": 0},
    ],
)
def test_merge_facts_refuses_a_broken_security_action(verify: dict) -> None:
    with pytest.raises(ValueError):
        rs.merge_facts(_facts(verify), "h", [])


def test_merge_facts_judges_with_the_collect_operators_and_skips_other_metrics() -> None:
    cur = _facts({"metric": METRIC, "op": "<=", "value": 1})
    cur["previous_retro"]["actions"].append({"verify_by": {"metric": "ci.runs"}})
    data = json.loads(rs.merge_facts(cur, "h", ["unpinned-action a b"]))
    v = data["previous_retro"]["actions"][0]["verify_by"]
    assert v["current"] == 1 and v["met"] is True
    assert data["previous_retro"]["actions"][1]["verify_by"] == {"metric": "ci.runs"}


def _args(facts: Path) -> Namespace:
    return Namespace(
        since="x", facts=str(facts), candidates=None, audit=None, guard_log=None,
        visibility="public",
    )  # fmt: skip


def _stub_scan(monkeypatch: pytest.MonkeyPatch, findings: list[str]) -> None:
    monkeypatch.setattr(rs, "_window", lambda s: (None, None, 0))
    monkeypatch.setattr(rs, "scan_window", lambda b, s: (findings, []))
    monkeypatch.setattr(rs, "_git", lambda *a, **k: b"h\n")


def test_run_command_write_failure_is_one_fixed_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_scan(monkeypatch, [])
    assert rs.run_command(_args(tmp_path / "gone" / "f.json")) == 2
    assert capsys.readouterr().err == "error: cannot write the output file\n"
    assert not (tmp_path / "gone").exists()


def test_run_command_refreshes_the_markdown_table_beside_the_facts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_scan(monkeypatch, ["unpinned-action f r"])
    (tmp_path / "retro-facts.json").write_text("{}", encoding="utf-8")
    (tmp_path / "retro-facts.md").write_text("old\n", encoding="utf-8")
    assert rs.run_command(_args(tmp_path / "retro-facts.json")) == 0
    md = (tmp_path / "retro-facts.md").read_text(encoding="utf-8")
    assert "| security.counts.unpinned_action | 1 |" in md


def _git(cwd: Path, *args: str, date: str | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e.x",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e.x"}  # fmt: skip
    if date:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = date
    r = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)
    return r.stdout.strip()


def test_tag_findings_by_tagger_date_and_peeled_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "gh" + "p_" + "A1b" * 12
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "c", date="2026-11-20T10:00:00+00:00")
    _git(tmp_path, "tag", "-a", "inner", "-m", f"n {token}", date="2026-11-10T10:00:00+00:00")
    _git(tmp_path, "tag", "-a", "outer", "-m", "clean", "inner", date="2026-11-10T10:00:00+00:00")
    _git(tmp_path, "tag", "-d", "inner")
    monkeypatch.chdir(tmp_path)
    assert rs._tag_findings(1_700_000_000) == ["secret tag-message github-token"]  # tags newer
    assert rs._tag_findings(1_900_000_000) == []  # tags older than the window


def test_a_tag_dated_at_the_window_start_is_outside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "gh" + "p_" + "A1b" * 12
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "c", date="2026-11-20T10:00:00+00:00")
    _git(tmp_path, "tag", "-a", "t", "-m", f"n {token}", date="2026-11-10T10:00:00+00:00")
    monkeypatch.chdir(tmp_path)
    start = int(_git(tmp_path, "for-each-ref", "--format=%(taggerdate:unix)", "refs/tags/t"))
    assert rs._tag_findings(start) == []  # dated exactly at the start: not scanned
    assert rs._tag_findings(start - 1) == ["secret tag-message github-token"]  # one second later


def test_changes_carries_the_old_mode_and_a_removed_gitlink_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},v/l")
    _git(tmp_path, "commit", "-q", "-m", "a")
    first = _git(tmp_path, "rev-parse", "HEAD")
    _git(tmp_path, "rm", "--cached", "-q", "v/l")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "b")
    monkeypatch.chdir(tmp_path)
    removed = rs._changes(_git(tmp_path, "rev-parse", "HEAD"), first)["v/l"]
    assert removed[2] == "D" and removed[4] == "160000"
    assert rs.scan_window(first) == ([], [])


def test_collect_report_head_reads_the_header_line(tmp_path: Path) -> None:
    sha = "ab" * 20
    (tmp_path / "a.md").write_text(f"# R\n\nstatus: complete\nhead: {sha}\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# R\n\nstatus: complete\n", encoding="utf-8")
    assert rc._report_head(tmp_path, "a.md") == sha
    assert rc._report_head(tmp_path, "b.md") is None
    assert rc._report_head(tmp_path, None) is None


def test_report_head_comes_from_the_given_root(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "c")
    sha = _git(tmp_path, "rev-parse", "HEAD")
    assert rr._head_lines(tmp_path) == [f"head: {sha}"]
    assert rr._head_lines(tmp_path / "missing") == []


def test_a_tag_after_head_is_outside_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "gh" + "p_" + "A1b" * 12
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "c", date="2026-11-01T10:00:00+00:00")
    _git(tmp_path, "tag", "-a", "late", "-m", f"n {token}", date="2026-11-10T10:00:00+00:00")
    monkeypatch.chdir(tmp_path)
    assert rs._tag_findings(0) == []


def test_run_command_checks_every_target_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_scan(monkeypatch, ["unpinned-action f r"])
    facts = tmp_path / "f.json"
    facts.write_text("{}", encoding="utf-8")
    args = _args(facts)
    args.candidates = str(tmp_path / "gone" / "c.json")
    assert rs.run_command(args) == 2
    assert facts.read_text(encoding="utf-8") == "{}"
    args.candidates = str(tmp_path)  # a directory
    assert rs.run_command(args) == 2
    assert facts.read_text(encoding="utf-8") == "{}"
