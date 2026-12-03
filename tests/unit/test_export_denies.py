"""Unit tests for the OpenCode export denies and the safe write (#194)."""

import json
from pathlib import Path

from factory_tools import export

FILES = {"AGENTS.md": "x", ".opencode/FACTORY-GUARD.md": "y", "opencode.json": "{}"}
CONFIG = '{"$schema": "s", "instructions": ["CLAUDE.md"], "permission": {}}'


def test_qualified_adds_system_paths() -> None:
    assert export._qualified(("git push*",)) == (
        "git push*",
        "/usr/bin/git push*",
        "/usr/local/bin/git push*",
    )


def test_config_denies_are_qualified_and_env_rules_are_ordered() -> None:
    bash = json.loads(export.build(Path("plugin"))["opencode.json"])["permission"]["bash"]
    keys = list(bash)
    assert bash["/usr/bin/ssh *"] == "deny"
    assert bash["cat *.env*"] == "deny"
    assert bash["cat *.env.example"] == "allow"
    assert bash["/usr/local/bin/head *.env* *.env.example"] == "deny"
    assert keys.index("cat *.env*") < keys.index("cat *.env.example")
    assert keys.index("cat *.env.example") < keys.index("cat *.env* *.env.example")


def test_write_keeps_unmarked_files_and_removes_marked_ones(tmp_path: Path) -> None:
    agents = tmp_path / ".opencode" / "agents"
    agents.mkdir(parents=True)
    (agents / "own.md").write_text("mine\n", encoding="utf-8")
    (agents / "old.md").write_text(f"{export.MARKER} by x -->\n", encoding="utf-8")
    export.write({"AGENTS.md": "x"}, tmp_path)
    assert (agents / "own.md").exists()
    assert not (agents / "old.md").exists()


def test_unowned_names_every_client_file(tmp_path: Path) -> None:
    (tmp_path / ".opencode").mkdir()
    (tmp_path / "AGENTS.md").write_text("client\n", encoding="utf-8")
    (tmp_path / ".opencode" / "FACTORY-GUARD.md").write_text("mine\n", encoding="utf-8")
    (tmp_path / "opencode.json").write_text('{"model": "x"}', encoding="utf-8")
    assert export._unowned(FILES, tmp_path) == [
        "AGENTS.md",
        ".opencode/FACTORY-GUARD.md",
        "opencode.json",
    ]


def test_unowned_accepts_marked_files_and_an_exact_config(tmp_path: Path) -> None:
    (tmp_path / ".opencode").mkdir()
    for rel in ("AGENTS.md", ".opencode/FACTORY-GUARD.md"):
        (tmp_path / rel).write_text(f"{export.MARKER} by x -->\n", encoding="utf-8")
    (tmp_path / "opencode.json").write_text(CONFIG, encoding="utf-8")
    assert export._unowned(FILES, tmp_path) == []


def test_a_config_with_an_extra_key_is_not_ours(tmp_path: Path) -> None:
    path = tmp_path / "opencode.json"
    path.write_text(json.dumps({**json.loads(CONFIG), "model": "m"}), encoding="utf-8")
    assert not export._our_config(path)


def test_a_quoted_marker_phrase_is_not_the_marker(tmp_path: Path) -> None:
    path = tmp_path / "AGENTS.md"
    path.write_text("nothing generated from plugin here\n", encoding="utf-8")
    assert not export._ours(path)


def test_default_rules_deny_nested_unit_config_after_the_unit_allow() -> None:
    perm = export._role_permission("implementer", {}, *export._exam_rules(None)[:2], (), ())
    first, unit, after, hooks = export._exam_rules(None)
    edit = export._role_permission("implementer", {}, first, unit, hooks, after)["edit"]
    keys = list(edit)
    for name in ("conftest.py", "tox.ini"):
        for g in (f"*/tests/unit/{name}", f"*/tests/unit/*/{name}"):
            assert edit[g] == "deny"
            assert keys.index(g) > keys.index("*/tests/unit/*")
    assert "tests/unit/conftest.py" not in edit
    assert perm
