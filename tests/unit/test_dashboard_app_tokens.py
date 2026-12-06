"""Unit tests for the GitHub App token selection and the Authorize repository link (#434)."""

from __future__ import annotations

import json

import pytest

from factory_tools.dashboard import snapshot
from factory_tools.dashboard.snapshot import Source, app_tokens, page, private_token


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in (snapshot.TOKEN_VAR, snapshot.MAP_VAR):
        monkeypatch.delenv(k, raising=False)


def test_owner_token_wins_and_owners_match_in_any_case(monkeypatch):
    monkeypatch.setenv(snapshot.MAP_VAR, json.dumps({"ACME": "t-acme"}))
    monkeypatch.setenv(snapshot.TOKEN_VAR, "legacy")
    assert private_token("acme/x") == "t-acme"
    assert private_token("other/x") == "legacy"


@pytest.mark.parametrize("raw", ["", "  ", "[1]", '"s"', "{bad", '{"a": 5}', '{"a": " "}'])
def test_bad_maps_give_no_token(monkeypatch, capsys, raw):
    monkeypatch.setenv(snapshot.MAP_VAR, raw)
    assert app_tokens() == {}
    assert raw.strip() not in capsys.readouterr().err or not raw.strip()


def test_missing_token_warns_naming_the_repository(capsys):
    src = Source(None, "gone/ghost", True)
    assert src.counts() is None
    err = capsys.readouterr().err
    assert "warning" in err and "gone/ghost" in err and "installation" in err


def test_gh_child_environment_drops_the_secrets(monkeypatch):
    seen = {}

    class P:
        returncode, stdout, stderr = 0, "", ""

    def fake(cmd, **kw):
        seen.update(kw["env"])
        return P()

    for k in snapshot.SECRET_VARS:
        monkeypatch.setenv(k, "x")
    monkeypatch.setattr(snapshot.subprocess, "run", fake)
    snapshot.gh_run(["issue", "list"], "tok")
    assert not set(snapshot.SECRET_VARS) & set(seen) and seen["GH_TOKEN"] == "tok"


def test_page_writes_the_link_only_for_a_safe_slug():
    html = ">Connect repository</button>|Runner: waiting for the first live update...</p>"
    out = page(html, " my-app-1\n")
    assert "apps/my-app-1/installations/new" in out and "only for private repositories" in out
    for bad in ("", " ", "a.b", 'x"y', "a/b"):
        assert page(html, bad) == html
