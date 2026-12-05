"""Unit tests for the kept ci.yml job detection and the old factory.yml note (#375)."""

from pathlib import Path

from factory_tools import setup

BOTH = {"exam-integrity": "exam-integrity.yml", "acceptance": "junit-gate.yml"}


def _ci(called: dict[str, str]) -> str:
    jobs = "".join(f"  {k}:\n    uses: {setup.USES}/{v}@{'a' * 40}\n" for k, v in called.items())
    return "name: CI\non: push\njobs:\n  test:\n    runs-on: x\n" + jobs


def test_missing_exam_jobs_detection() -> None:
    assert not setup.missing_exam_jobs(_ci(BOTH))
    assert setup.missing_exam_jobs(_ci({"acceptance": "junit-gate.yml"}))
    assert setup.missing_exam_jobs(_ci({"exam-integrity": "exam-integrity.yml"}))
    assert setup.missing_exam_jobs(_ci({}))
    assert setup.missing_exam_jobs("jobs: [")
    assert setup.missing_exam_jobs("- just a list")


def test_kit_notes_for_kept_ci_and_old_factory_yml(tmp_path: Path) -> None:
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    assert setup.kit_notes(tmp_path) == []
    (wf / "ci.yml").write_text(_ci(BOTH), "utf-8")
    assert setup.kit_notes(tmp_path) == []
    (wf / "ci.yml").write_text(_ci({}), "utf-8")
    (wf / "factory.yml").write_text("name: Factory\n", "utf-8")
    notes = setup.kit_notes(tmp_path)
    assert len(notes) == 2
    assert "exam-integrity" in notes[0] and "acceptance" in notes[0]
    assert "factory.yml" in notes[1] and "ci.yml" in notes[1] and "CI" in notes[1]
