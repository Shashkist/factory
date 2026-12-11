"""Unit tests for the Hub address and publishable key the build writes (#438)."""

from __future__ import annotations

import pytest

from factory_tools.dashboard import snapshot
from factory_tools.dashboard.snapshot import hub_config, hub_page

KEY = "sb_publishable_unitkey_1"
HTML = '<meta http-equiv="Content-Security-Policy" content="default-src \'self\'">'


def test_a_hub_origin_and_publishable_key_give_the_config():
    want = {"url": "https://abc.supabase.co", "publishable_key": KEY}
    assert hub_config(" https://abc.supabase.co/ ", KEY) == want


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("", KEY),
        ("https://abc.supabase.co", ""),
        ("http://abc.supabase.co", KEY),
        ("https://abc.supabase.co/path", KEY),
        ("https://user@abc.supabase.co", KEY),
        ("https://abc.supabase.co;x", KEY),
        ("https://abc.supabase.co", "sb_secret_abc"),
        ("https://abc.supabase.co", "eyJhbGciOi.eyJyb2xlIjoi.sig"),
    ],
)
def test_unsafe_or_missing_values_mean_no_hub(url, key):
    assert hub_config(url, key) is None


def test_csp_gains_the_hub_origin_only_with_a_hub():
    assert hub_page(HTML, None) == HTML
    page = hub_page(HTML, {"url": "https://abc.supabase.co", "publishable_key": KEY})
    assert "default-src 'self'; connect-src 'self' https://abc.supabase.co" in page
    assert "unsafe" not in page


def test_page_carries_the_two_meta_tags_with_the_hub():
    hub = {"url": "https://abc.supabase.co", "publishable_key": KEY}
    page = hub_page(HTML, hub)
    assert '<meta name="factory-hub-url" content="https://abc.supabase.co">' in page
    assert f'<meta name="factory-hub-key" content="{KEY}">' in page
    assert "<meta" not in hub_page(HTML, None).replace(HTML, "")


def test_build_writes_the_tags_only_when_configured_and_no_hub_json(tmp_path, monkeypatch):
    repos = tmp_path / "repos.yaml"
    repos.write_text("[]\n", encoding="utf-8")
    for var in ("FACTORY_HUB_URL", "FACTORY_HUB_PUBLISHABLE_KEY"):
        monkeypatch.delenv(var, raising=False)
    args = ["build", "--repos", str(repos), "--fixtures", str(tmp_path), "--out"]
    snapshot.main([*args, str(tmp_path / "a")])
    assert "factory-hub" not in (tmp_path / "a" / "index.html").read_text(encoding="utf-8")
    monkeypatch.setenv("FACTORY_HUB_URL", "https://abc.supabase.co")
    monkeypatch.setenv("FACTORY_HUB_PUBLISHABLE_KEY", KEY)
    snapshot.main([*args, str(tmp_path / "b")])
    assert not (tmp_path / "b" / "hub.json").exists()
    built = (tmp_path / "b" / "index.html").read_text(encoding="utf-8")
    assert "connect-src 'self' https://abc.supabase.co" in built
    assert 'name="factory-hub-key"' in built
