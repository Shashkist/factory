"""Unit tests never touch the real user folder (#248).

`progress.render` and `claims.default_host` keep a random `host-label` in the local factory-tools
folder; every unit test gets a temporary one instead.
"""

import pytest


@pytest.fixture(autouse=True)
def _host_label_folder(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.mktemp("config")
    monkeypatch.setenv("LOCALAPPDATA", str(base / "localappdata"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base / "xdg"))
