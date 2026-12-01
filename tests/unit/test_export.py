from pathlib import Path

import pytest

from factory_tools import export


def make_plugin(root: Path) -> Path:
    plugin = root / "plugin"
    (plugin / "agents").mkdir(parents=True)
    (plugin / "skills" / "factory").mkdir(parents=True)
    (plugin / "skills" / "run").mkdir(parents=True)
    (plugin / "agents" / "reviewer.md").write_bytes(
        b"---\r\nname: reviewer\r\ndescription: 'Reviews: a PR'\r\n---\r\nBody line.\r\n"
    )
    (plugin / "skills" / "factory" / "SKILL.md").write_text(
        "---\nname: factory\ndescription: d\n---\n# Factory\nstep\n", encoding="utf-8"
    )
    (plugin / "skills" / "run" / "SKILL.md").write_text(
        "---\nname: run\ndescription: r\n---\n# Run\n", encoding="utf-8"
    )
    return plugin


def test_build_is_sorted_lf_and_deterministic(tmp_path: Path) -> None:
    plugin = make_plugin(tmp_path)
    first = export.build(plugin)
    assert list(first) == sorted(first)
    assert first == export.build(plugin)
    assert all("\r" not in text for text in first.values())


def test_commands_exist_for_every_skill_except_the_entry_skill(tmp_path: Path) -> None:
    files = export.build(make_plugin(tmp_path))
    assert ".opencode/commands/factory-run.md" in files
    assert ".opencode/commands/factory-factory.md" not in files
    assert "agent: manager" in files[".opencode/commands/factory-run.md"]


def test_description_with_colon_survives_and_body_is_kept(tmp_path: Path) -> None:
    text = export.build(make_plugin(tmp_path))[".opencode/agents/reviewer.md"]
    meta, body = export._split(text)
    assert meta["description"] == "Reviews: a PR"
    assert "Body line." in body


def test_check_names_missing_and_changed_files_and_write_fixes_them(tmp_path: Path) -> None:
    files = export.build(make_plugin(tmp_path))
    out = tmp_path / "out"
    assert sorted(export.check(files, out)) == sorted(files)
    export.write(files, out)
    assert export.check(files, out) == []
    (out / "AGENTS.md").write_text("changed", encoding="utf-8")
    (out / "opencode.json").unlink()
    assert export.check(files, out) == ["AGENTS.md", "opencode.json"]


def test_split_refuses_a_file_without_frontmatter() -> None:
    with pytest.raises(ValueError):
        export._split("no frontmatter")


def test_edit_rights_follow_tools_and_disallowed_tools() -> None:
    exam = ("tests/*",)
    ro = {"tools": "Read, Grep", "disallowedTools": "Write, Edit"}
    rw = {"tools": "Read, Edit"}
    assert export._role_permission("reviewer", ro, exam)["edit"] == "deny"
    assert export._role_permission("other", rw, exam)["edit"] == "allow"
    assert export._role_permission("implementer", rw, exam)["edit"] == {"tests/*": "deny"}
    assert export._role_permission("exam-writer", rw, exam)["edit"] == {
        "*": "deny",
        "tests/*": "allow",
    }


def test_exam_globs_come_from_the_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert export._exam_globs() == export.DEFAULT_EXAM
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text("exam: [a/**]\n", encoding="utf-8")
    assert export._exam_globs() == ("a/**",)


def test_check_reports_extra_files_and_write_removes_them(tmp_path: Path) -> None:
    files = export.build(make_plugin(tmp_path))
    out = tmp_path / "out"
    export.write(files, out)
    extra = out / ".opencode" / "skills" / "gone" / "SKILL.md"
    extra.parent.mkdir(parents=True)
    extra.write_text("x", encoding="utf-8")
    assert export.check(files, out) == [".opencode/skills/gone/SKILL.md"]
    export.write(files, out)
    assert not extra.parent.exists()
    assert export.check(files, out) == []
