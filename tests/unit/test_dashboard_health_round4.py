"""Round 2 fixes of #405 (D128 amendment 4): bytes facts, gh error text, runs_on_main."""
from __future__ import annotations

import json
from typing import Any

import pytest

from factory_tools.dashboard import health, snapshot
from factory_tools.dashboard.snapshot import GhError, Source


def _red(ci: dict[str, Any]) -> float | None:
    return health.values({"ci": ci})["red"]


def test_runs_on_main_present_but_not_a_number_is_missing():
    for bad in (float("nan"), "5", True, None, [1]):
        assert _red({"red_runs_on_main": 1, "runs_on_main": bad, "runs": 10}) is None


def test_runs_on_main_absent_falls_back_to_runs():
    assert _red({"red_runs_on_main": 1, "runs": 10}) == 10.0
    assert _red({"red_runs_on_main": 1, "runs_on_main": 4, "runs": 10}) == 25.0


def _live(monkeypatch, files: dict[str, bytes]):
    def gh_json(args, token=None):
        if args[-1].endswith("factory.yaml"):
            raise RuntimeError("404")
        return [{"name": n} for n in files]

    def gh_run(args, token=None, text=True):
        if args[1].endswith("factory.yaml"):
            raise RuntimeError("404")
        assert text is False
        return files[args[1].rsplit("/", 1)[1]]
    monkeypatch.setattr(snapshot, "gh_json", gh_json)
    monkeypatch.setattr(snapshot, "gh_run", gh_run)


def test_live_latin1_newest_file_is_skipped_and_older_used(monkeypatch, capsys):
    _live(monkeypatch, {
        "2026-12-01.facts.json": b'{"passes":{"timeouts":1}}',
        "2026-12-02.facts.json": b'{"passes":{"timeouts":9},"note":"caf\xe9"}',
    })
    assert Source(None, "o/a").retro_facts() == [{"passes": {"timeouts": 1}}]
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "2026-12-02.facts.json" in err[0]


def _listing_error(monkeypatch, exc: Exception):
    def gh_json(args, token=None):
        if args[-1].endswith("factory.yaml"):
            raise RuntimeError("404")
        raise exc
    monkeypatch.setattr(snapshot, "gh_json", gh_json)


def test_only_gh_stderr_decides_404(monkeypatch, capsys):
    msg = "gh api repos/o/docs/failed: HTTP 404/DEC.md failed: "
    text = "gh: rate limit (HTTP 403)"
    _listing_error(monkeypatch, GhError(msg + text, text))
    assert Source(None, "o/a").retro_facts() == []
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    _listing_error(monkeypatch, RuntimeError(msg + text))
    assert Source(None, "o/a").retro_facts() == []
    assert len(capsys.readouterr().err.strip().splitlines()) == 1
    _listing_error(monkeypatch, GhError(msg + "Not Found (HTTP 404)", "Not Found (HTTP 404)"))
    assert Source(None, "o/a").retro_facts() == []
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("bad", ["%2e%2e/D.md", ".%2e/D.md", "..;/D.md", "a%/D.md", "a\\b/D.md"])
def test_encoded_decisions_paths_use_the_default_order(monkeypatch, bad):
    def gh_run(args, token=None, text=True):
        return "owner_files:\n  decisions: " + json.dumps(bad) + "\n"
    monkeypatch.setattr(snapshot, "gh_run", gh_run)
    assert Source(None, "o/a")._retro_folders() == [".factory/retros", "docs/factory/retros"]
