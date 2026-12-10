"""Retro folder path check (#405 round 1)."""
from __future__ import annotations

import pytest

from factory_tools.dashboard import snapshot as snap


def folders(monkeypatch: pytest.MonkeyPatch, decisions: str) -> list[str]:
    yml = "owner_files:\n  decisions: " + repr(decisions) + "\n"
    monkeypatch.setattr(snap, "gh_run", lambda *a, **k: yml)
    return snap.Source(None, "o/n")._retro_folders()


@pytest.mark.parametrize("bad", ["/etc/DEC.md", r"C:\x\DEC.md", "../x/DEC.md", "a/../b/DEC.md",
                                 "a?b/DEC.md", "a#b/DEC.md", r"..\x\DEC.md",
                                 "%2e%2e/DEC.md", ".%2e/DEC.md", "%2E%2E/DEC.md", "..;/DEC.md",
                                 "..;x/DEC.md", "a%/DEC.md", "a;b/DEC.md", r"a\b/DEC.md",
                                 "a//DEC.md", "", "/", "a/", "a/./DEC.md", "C:/DEC.md"])
def test_unsafe_decisions_paths_fall_back(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    assert folders(monkeypatch, bad) == [".factory/retros", "docs/factory/retros"]


def test_safe_path_with_dots_in_names(monkeypatch: pytest.MonkeyPatch) -> None:
    assert folders(monkeypatch, "docs/a..b/DEC.md") == ["docs/a..b/retros"]
