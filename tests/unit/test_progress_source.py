"""The public `source` of the live view: the claims identity, safe values only."""

from __future__ import annotations

import pytest

from factory_tools import claims, progress


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("FACTORY_RUNNER_AGENT", raising=False)
    monkeypatch.delenv("FACTORY_RUNNER_HOST", raising=False)


def test_defaults_are_the_claims_identity():
    assert progress.render_source() == {"agent": "claude", "host": claims.default_host()}


def test_empty_values_count_as_unset(monkeypatch):
    monkeypatch.setenv("FACTORY_RUNNER_AGENT", "")
    monkeypatch.setenv("FACTORY_RUNNER_HOST", "")
    assert progress.render_source() == {"agent": "claude", "host": claims.default_host()}


def test_environment_values_are_used(monkeypatch):
    monkeypatch.setenv("FACTORY_RUNNER_AGENT", "opencode")
    monkeypatch.setenv("FACTORY_RUNNER_HOST", "vps-1")
    assert progress.render_source() == {"agent": "opencode", "host": "vps-1"}


@pytest.mark.parametrize("bad", ["two words", "x" * 33, "<b>", "a/b", "a\nb", "café"])
def test_a_value_of_the_wrong_shape_is_unknown(monkeypatch, bad):
    monkeypatch.setenv("FACTORY_RUNNER_AGENT", bad)
    monkeypatch.setenv("FACTORY_RUNNER_HOST", "ok.host_1-x")
    assert progress.render_source() == {"agent": "unknown", "host": "ok.host_1-x"}


def test_the_longest_value_is_kept():
    assert progress._source_value("a" * 32) == "a" * 32
