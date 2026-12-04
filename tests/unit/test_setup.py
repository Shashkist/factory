"""Unit tests for the setup helpers the #131 exam does not reach one by one."""

from pathlib import Path

import pytest
import yaml

from factory_tools import setup


def test_quoted_uses_single_quotes_and_doubles_them() -> None:
    assert setup.quoted("main") == "'main'"
    assert setup.quoted("it's") == "'it''s'"


def test_the_incident_condition_has_no_double_quote_for_an_odd_branch() -> None:
    wf = setup.workflows("we'ird", ["tests/acceptance/**"], "x", "0" * 40, "v1")
    text = wf[".github/workflows/factory-incident.yml"]
    cond = yaml.safe_load(text)["jobs"]["incident"]["if"]
    assert "head_branch == 'we''ird'" in cond and '"' not in cond


def test_exam_command_by_files(tmp_path: Path) -> None:
    assert setup.exam_command(tmp_path) == setup.PY_EXAM
    (tmp_path / "package.json").write_text("{}", "utf-8")
    assert setup.exam_command(tmp_path) == setup.JS_EXAM
    (tmp_path / "package-lock.json").write_text("{}", "utf-8")
    assert setup.exam_command(tmp_path) == "npm ci && " + setup.JS_EXAM
    (tmp_path / "pyproject.toml").write_text("", "utf-8")
    assert setup.exam_command(tmp_path) == setup.PY_EXAM_NO_PROJECT
    (tmp_path / "pyproject.toml").write_text("[project]", "utf-8")
    assert setup.exam_command(tmp_path) == setup.PY_EXAM


def test_the_node_starter_uses_node_test_describe_and_it() -> None:
    path, text = setup.STARTER_JS
    assert path.endswith(".test.mjs") and "from 'node:test'" in text
    assert "describe(" in text and "it(" in text


def test_needs_starter_only_without_a_command_and_without_files(tmp_path: Path) -> None:
    assert setup.needs_starter(tmp_path, None)
    assert not setup.needs_starter(tmp_path, "make exam")
    (tmp_path / "tests" / "acceptance").mkdir(parents=True)
    assert setup.needs_starter(tmp_path, None)
    (tmp_path / "tests" / "acceptance" / "t.py").write_text("", "utf-8")
    assert not setup.needs_starter(tmp_path, None)


def test_a_non_utf8_claude_md_is_one_clear_stop(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("", "utf-8")
    (tmp_path / "CLAUDE.md").write_bytes(b"caf\xe9\n")
    with pytest.raises(setup.Stop, match="UTF-8"):
        setup.write_kit(tmp_path, "main", "0" * 40, "v1", None)


def test_labels_reuse_the_repos_list_and_add_the_phase() -> None:
    assert set(setup.LABELS) == {*setup.repos.LABELS, "phase:1"}
    assert {n.split(":")[0] for n in setup.LABELS} == set(setup.COLORS)


def test_the_body_names_the_expected_exam_integrity_failure_only_with_a_starter() -> None:
    starter = "tests/acceptance/test_factory_ready.py"
    with_starter = setup.body(
        [".github/workflows/factory.yml", starter],
        "a" * 40,
        "v0",
        [],
        starter,
    )
    with_profile = setup.body(
        [".factory/factory.yaml", ".github/workflows/factory.yml", starter],
        "a" * 40,
        "v0",
        [],
        starter,
    )
    assert "Expected once" not in with_profile
    assert "PR changes the exam together with the CI surface" in with_starter
    assert starter in with_starter.split("Expected once:")[1]
    assert "#161" in with_starter
    assert "Expected once" not in setup.body([".factory/factory.yaml"], "a" * 40, "v0", [])
    no_workflows = setup.body([".factory/factory.yaml", starter], "a" * 40, "v0", [], starter)
    assert "Expected once" not in no_workflows


def test_labels_are_listed_and_created_in_the_named_repository(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []

    class Done:
        stdout = "[]"

    def fake_run(root: Path, *argv: str, check: bool = True) -> Done:
        calls.append(argv)
        return Done()

    monkeypatch.setattr(setup, "run", fake_run)
    made = setup.create_labels(tmp_path, "someone/thing")
    assert made == list(setup.LABELS)
    assert calls and all(c[:2] == ("gh", "label") for c in calls)
    assert all(c[c.index("-R") + 1] == "someone/thing" for c in calls)


def test_exam_integrity_job_carries_the_permissions_its_workflow_declares() -> None:
    wf = setup.workflows("main", ["tests/acceptance/**"], "x", "0" * 40, "v1")
    text = wf[".github/workflows/factory.yml"]
    doc = yaml.safe_load(text)
    assert doc["permissions"] == {"contents": "read"}
    assert doc["jobs"]["exam-integrity"]["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
    }
    assert "permissions" not in doc["jobs"]["acceptance"]
    assert "write" not in text
