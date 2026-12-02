"""Unit tests for the #162 setup follow-ups (profile and exam command inference)."""

from pathlib import Path

from factory_tools import setup


def test_no_project_table_gets_no_project_commands(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n", "utf-8")
    run = setup.infer_profile(tmp_path)["verify"]["python"]["run"]
    assert run == ["uv run --no-project --with pytest pytest", "uvx ruff check ."]
    assert "--no-project" in setup.exam_command(tmp_path)


def test_project_table_keeps_uv_run_pytest(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n", "utf-8")
    assert setup.infer_profile(tmp_path)["verify"]["python"]["run"] == ["uv run pytest"]
    assert setup.exam_command(tmp_path) == setup.PY_EXAM


def test_node_exam_globs_the_extensions_found(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{}", "utf-8")
    folder = tmp_path / "tests" / "acceptance"
    folder.mkdir(parents=True)
    assert setup.exam_command(tmp_path).endswith("tests/acceptance/*.test.mjs")
    (folder / "a.test.js").write_text("", "utf-8")
    assert setup.exam_command(tmp_path).endswith("tests/acceptance/*.test.js")
    (folder / "b.test.mjs").write_text("", "utf-8")
    assert setup.exam_command(tmp_path).endswith(
        "tests/acceptance/*.test.mjs tests/acceptance/*.test.js"
    )
