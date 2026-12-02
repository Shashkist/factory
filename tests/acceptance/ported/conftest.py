"""Support for the ported LF tests: the package source is importable, also in child processes."""

import os
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
os.environ["PYTHONPATH"] = str(SRC) + os.pathsep + os.environ.get("PYTHONPATH", "")


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _claims_host_label_stays_out_of_the_user_folder(request, tmp_path, monkeypatch):
    """The claims code keeps a host label in the user's config folder (#198): never the real one."""
    if not request.module.__name__.rsplit(".", 1)[-1].startswith("test_issue_lock"):
        return
    folder = tmp_path / "local-config"
    folder.mkdir()
    for name in ("LOCALAPPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(folder))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
