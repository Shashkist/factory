"""Unit tests for the OpenCode export denies and the safe write (#194)."""

import json
from pathlib import Path

from factory_tools import export


def test_qualified_adds_system_paths() -> None:
    assert export._qualified(("git push*",)) == (
        "git push*",
        "/usr/bin/git push*",
        "/usr/local/bin/git push*",
    )


def test_config_denies_are_qualified_and_env_example_allow_comes_last() -> None:
    bash = json.loads(export.build(Path("plugin"))["opencode.json"])["permission"]["bash"]
    keys = list(bash)
    assert bash["/usr/bin/ssh *"] == "deny"
    assert bash["cat *.env.example"] == "allow"
    assert keys.index("cat *.env.example") > keys.index("cat *.env.*")


def test_write_keeps_unmarked_files_and_removes_marked_ones(tmp_path: Path) -> None:
    agents = tmp_path / ".opencode" / "agents"
    agents.mkdir(parents=True)
    (agents / "own.md").write_text("mine\n", encoding="utf-8")
    (agents / "old.md").write_text(f"<!-- {export.MARKER} -->\n", encoding="utf-8")
    export.write({"AGENTS.md": "x"}, tmp_path)
    assert (agents / "own.md").exists()
    assert not (agents / "old.md").exists()


def test_unowned_names_client_files_only(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("client\n", encoding="utf-8")
    (tmp_path / "opencode.json").write_text('{"model": "x"}', encoding="utf-8")
    assert export._unowned(tmp_path) == ["AGENTS.md", "opencode.json"]
    (tmp_path / "AGENTS.md").write_text(f"<!-- {export.MARKER} -->\n", encoding="utf-8")
    (tmp_path / "opencode.json").write_text(
        '{"instructions": ["CLAUDE.md"], "permission": {}}', encoding="utf-8"
    )
    assert export._unowned(tmp_path) == []
