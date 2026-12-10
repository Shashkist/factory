from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from factory_tools.dashboard import snapshot
from factory_tools.dashboard.health import health, values
from factory_tools.dashboard.snapshot import Source


def test_a_ratio_that_overflows_is_missing_not_infinite():
    f: dict[str, Any] = {"ci": {"red_runs_on_main": 1e308, "runs": 0.5}}
    assert values(f)["red"] is None
    row = health([f, f])
    assert row is not None
    assert row["tiles"]["red"] == {"value": None, "trend": None}
    assert json.dumps(row, allow_nan=False)


def test_a_sum_that_overflows_is_missing_not_infinite():
    f: dict[str, Any] = {"prs": {"items": [{"review_rounds": 1e308}, {"review_rounds": 1e308}]}}
    assert values(f)["rounds"] is None
    assert json.dumps(health([f]), allow_nan=False)


def test_an_integer_too_big_for_a_float_is_missing():
    big = 10 ** 400
    f: dict[str, Any] = {"ci": {"red_runs_on_main": big, "runs": 3}, "passes": {"timeouts": big}}
    v = values(f)
    assert v["red"] is None and v["timeouts"] is None
    assert json.dumps(health([f]), allow_nan=False)


def test_a_too_deeply_nested_file_is_skipped_with_one_line(tmp_path: Path, capsys):
    folder = tmp_path / "o__a" / "retros"
    folder.mkdir(parents=True)
    (folder / "2026-12-01.facts.json").write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
    (folder / "2026-12-02.facts.json").write_text('{"a": 1}', encoding="utf-8")
    assert Source(tmp_path, "o/a").retro_facts() == [{"a": 1}]
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "2026-12-01.facts.json" in err[0] and "RecursionError" in err[0]


def test_a_facts_file_that_is_not_an_object_is_skipped_with_one_line(tmp_path: Path, capsys):
    folder = tmp_path / "o__a" / "retros"
    folder.mkdir(parents=True)
    (folder / "2026-12-01.facts.json").write_text("[]", encoding="utf-8")
    (folder / "2026-12-02.facts.json").write_text('{"a": 1}', encoding="utf-8")
    assert Source(tmp_path, "o/a").retro_facts() == [{"a": 1}]
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "2026-12-01.facts.json" in err[0] and "not an object" in err[0]


def _failing_listing(monkeypatch, exc: Exception):
    def gh_json(args, token=None):
        if args[-1].endswith("factory.yaml"):
            raise RuntimeError("404")
        raise exc
    monkeypatch.setattr(snapshot, "gh_json", gh_json)


def test_an_unparseable_listing_body_is_silent(monkeypatch, capsys):
    _failing_listing(monkeypatch, ValueError("Expecting value"))
    assert Source(None, "o/a").retro_facts() == []
    assert capsys.readouterr().err == ""


def test_a_non_404_listing_failure_warns_once_and_a_404_is_silent(monkeypatch, capsys):
    _failing_listing(monkeypatch, RuntimeError("gh api repos failed: gh: rate limit (HTTP 403)"))
    assert Source(None, "o/a").retro_facts() == []
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    _failing_listing(monkeypatch, RuntimeError("gh api repos failed: gh: Not Found (HTTP 404)"))
    assert Source(None, "o/a").retro_facts() == []
    assert capsys.readouterr().err == ""
