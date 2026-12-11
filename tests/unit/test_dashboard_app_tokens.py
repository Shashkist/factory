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
        returncode, stdout, stderr = 0, b"", b""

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


def test_page_gives_the_link_an_id_the_connect_form_reads_only_with_a_slug():
    # app.js takes the button label from #authorize-app for the connect body (#445, D162)
    html = ">Connect repository</button>|Runner: waiting for the first live update...</p>"
    out = page(html, "my-app-1")
    assert out.count('id="authorize-app"') == 1
    assert '<a id="authorize-app" class="btn"' in out and ">Authorize repository</a>" in out
    assert "authorize-app" not in page(html, "")


def test_deeply_nested_map_warns_instead_of_crashing(monkeypatch, capsys):
    monkeypatch.setenv(snapshot.MAP_VAR, "[" * 20000)  # under the 32767 limit of a Windows variable
    assert app_tokens() == {}
    assert "not a JSON object" in capsys.readouterr().err


def test_malformed_map_warns_once_per_build(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv(snapshot.MAP_VAR, "{bad")
    tokens = app_tokens()
    for repo in ("a/one", "b/two", "c/three"):
        Source(tmp_path, repo, True, tokens)
    assert capsys.readouterr().err.count("is not a JSON object") == 1


def test_visibility_gh_child_drops_every_secret(monkeypatch):
    from factory_tools import visibility

    seen = {}

    class P:
        returncode = 0

        def communicate(self, timeout=None):
            return "{}", ""

    def fake(cmd, **kw):
        seen.update(kw["env"])
        return P()

    assert set(visibility.SECRET_VARS) == {
        "FACTORY_APP_TOKENS", "FACTORY_PRIVATE_READ_TOKEN", "FACTORY_APP_PRIVATE_KEY"}
    assert snapshot.SECRET_VARS == visibility.SECRET_VARS
    for k in visibility.SECRET_VARS:
        monkeypatch.setenv(k, "x")
    monkeypatch.setattr(visibility.subprocess, "Popen", fake)
    visibility.gh_json(["repo", "view", "o/n"])
    assert seen and not set(visibility.SECRET_VARS) & set(seen)
