"""The public `source` of the live view: the claims identity, safe values only."""

from __future__ import annotations

import pytest

from factory_tools import claims, progress


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("FACTORY_RUNNER_AGENT", raising=False)
    monkeypatch.delenv("FACTORY_RUNNER_HOST", raising=False)
    monkeypatch.delenv("FACTORY_RUNNER_REPO", raising=False)


@pytest.fixture(autouse=True)
def _host_label_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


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


def test_repo_is_added_only_when_valid(monkeypatch):
    monkeypatch.setenv("FACTORY_RUNNER_AGENT", "opencode")
    monkeypatch.setenv("FACTORY_RUNNER_HOST", "box")
    monkeypatch.setenv("FACTORY_RUNNER_REPO", "Shashkist/factory")
    want = {"agent": "opencode", "host": "box", "repo": "Shashkist/factory"}
    assert progress.render_source() == want
    for bad in ("", "factory", "a/b/c", "a b/c", "/x", "x/", "https://x/y",
                "a/" + "b" * 101, "a" * 40 + "/b"):
        monkeypatch.setenv("FACTORY_RUNNER_REPO", bad)
        assert set(progress.render_source()) == {"agent", "host"}


def test_repo_allows_github_lengths(monkeypatch):
    monkeypatch.setenv("FACTORY_RUNNER_REPO", "a" * 39 + "/" + "b" * 100)
    assert progress.render_source()["repo"] == "a" * 39 + "/" + "b" * 100


def test_the_longest_value_is_kept():
    assert progress._source_value("a" * 32) == "a" * 32
