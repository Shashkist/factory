from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from factory_tools.dashboard import snapshot
from factory_tools.dashboard.health import health, values
from factory_tools.dashboard.snapshot import Source, facts_order


def test_same_day_numbers_order_as_integers_and_other_names_are_ignored():
    names = ["2026-12-01-10.facts.json", "2026-12-01-2.facts.json", "2026-12-01.facts.json",
             "2026-11-30.facts.json", "2026-12-02.md", "notes.facts.json", "x2026-12-03.facts.json"]
    assert facts_order(names) == ["2026-11-30.facts.json", "2026-12-01.facts.json",
                                  "2026-12-01-2.facts.json", "2026-12-01-10.facts.json"]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), 1e999])
def test_non_finite_numbers_are_missing(bad):
    f: dict[str, Any] = {"passes": {"timeouts": bad}, "ci": {"runs": 2, "red_runs_on_main": bad}}
    v = values(f)
    assert v["timeouts"] is None and v["red"] is None
    assert json.dumps(health([f]), allow_nan=False)


def _fake_gh(monkeypatch, files: dict[str, str]):
    calls: list[str] = []

    def gh_run(args, token=None, text=True):
        path = args[1]
        calls.append(path)
        if path in files:
            return files[path]
        raise RuntimeError("not found")

    def gh_json(args, token=None):
        path = args[1]
        calls.append(path)
        names = sorted({p.rsplit("/", 1)[1] for p in files if p.rsplit("/", 1)[0] == path})
        if not names:
            raise RuntimeError("not found")
        return [{"name": n} for n in names]

    monkeypatch.setattr(snapshot, "gh_run", gh_run)
    monkeypatch.setattr(snapshot, "gh_json", gh_json)
    return calls


def test_live_folder_is_beside_the_profile_decisions_file(monkeypatch):
    base = "repos/o/a/contents"
    _fake_gh(monkeypatch, {
        f"{base}/.factory/factory.yaml": "owner_files:\n  decisions: notes/DECISIONS.md\n",
        f"{base}/notes/retros/2026-12-01.facts.json": '{"a": 1}',
        f"{base}/docs/factory/retros/2026-12-01.facts.json": '{"a": 2}',
    })
    assert Source(None, "o/a").retro_facts() == [{"a": 1}]


@pytest.mark.parametrize("profile", [None, "ship: {}\n"])
def test_without_profile_docs_then_dot_factory_and_with_one_without_key_dot_factory_first(
        monkeypatch, profile):
    base = "repos/o/a/contents"
    files = {f"{base}/.factory/retros/2026-12-01.facts.json": '{"a": 3}'}
    if profile:
        files[f"{base}/.factory/factory.yaml"] = profile
    calls = _fake_gh(monkeypatch, files)
    assert Source(None, "o/a").retro_facts() == [{"a": 3}]
    assert (f"{base}/docs/factory/retros" in calls) is (profile is None)


def test_an_unreadable_facts_file_is_skipped_with_one_line(tmp_path: Path, capsys):
    folder = tmp_path / "o__a" / "retros"
    folder.mkdir(parents=True)
    (folder / "2026-12-01.facts.json").write_text("{not json", encoding="utf-8")
    (folder / "2026-12-02.facts.json").write_text('{"a": 1}', encoding="utf-8")
    assert Source(tmp_path, "o/a").retro_facts() == [{"a": 1}]
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "2026-12-01.facts.json" in err[0] and "JSONDecodeError" in err[0]
