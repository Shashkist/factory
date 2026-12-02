"""Unit tests for the #162 setup follow-ups (profile and exam command inference)."""

import subprocess
from pathlib import Path

import pytest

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


def test_invalid_pyproject_stops_with_one_line(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project\n", "utf-8")
    with pytest.raises(setup.Stop) as bad:
        setup.exam_command(tmp_path)
    assert "\n" not in str(bad.value)
    (tmp_path / "pyproject.toml").write_bytes(b"\xff\xfe")
    with pytest.raises(setup.Stop):
        setup.exam_command(tmp_path)


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return r.stdout.strip()


def leftover(tmp_path: Path, *subjects: str) -> tuple[Path, str]:
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    git(tmp_path, "init", "-b", "main", str(work))
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.com")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "commit", "--allow-empty", "-m", "base")
    base = git(work, "rev-parse", "HEAD")
    git(work, "checkout", "-b", setup.HEAD)
    for s in subjects:
        git(work, "commit", "--allow-empty", "-m", s)
    if subjects:
        git(work, "push", "origin", setup.HEAD)
    return work, base


def test_no_leftover_branch_means_no_lease(tmp_path: Path) -> None:
    work, base = leftover(tmp_path)
    assert setup.leftover_tip(work, base) is None


def test_leftover_of_setups_own_commits_returns_its_tip(tmp_path: Path) -> None:
    own = "chore(factory): make the repository factory-ready"
    work, base = leftover(tmp_path, setup.STARTER_COMMIT, own)
    assert setup.leftover_tip(work, base) == git(work, "rev-parse", "HEAD")


def test_leftover_with_a_foreign_commit_stops(tmp_path: Path) -> None:
    own = "chore(factory): make the repository factory-ready"
    for subjects in (("mine",), (own, "mine")):
        sub = tmp_path / str(len(subjects))
        sub.mkdir()
        work, base = leftover(sub, *subjects)
        with pytest.raises(setup.Stop) as bad:
            setup.leftover_tip(work, base)
        msg = str(bad.value)
        assert "\n" not in msg and setup.HEAD in msg and "--delete" in msg


def test_kept_workflow_warnings_name_the_consequence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    for text, expect in (
        ("on: push\n", "has no `name:`"),
        (": : [\n", "cannot be read"),
        ("name: Team CI\non: push\n", "'Team CI'"),
    ):
        (wf / "factory.yml").write_text(text, "utf-8")
        capsys.readouterr()
        setup.write_kit(tmp_path, "main", "0" * 40, "v0", "true")
        err = capsys.readouterr().err
        assert expect in err and "factory-incident.yml" in err and "None" not in err
