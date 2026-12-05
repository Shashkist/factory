from pathlib import Path

import pytest

from factory_tools.pipeline.merge_gate import _decisions_path

WANT = "docs/factory/DECISIONS.md"


@pytest.mark.parametrize(
    "spelling",
    [WANT, "./" + WANT, r"docs\factory\DECISIONS.md", r".\docs\factory\DECISIONS.md"],
)
def test_relative_spellings_agree(spelling):
    assert _decisions_path(spelling) == WANT


def test_absolute_inside_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    absolute = Path(tmp_path).resolve() / "docs" / "factory" / "DECISIONS.md"
    assert _decisions_path(str(absolute)) == WANT


def test_outside_root_is_none(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _decisions_path("../DECISIONS.md") is None
    assert _decisions_path(str(tmp_path.resolve().parent / "x.md")) is None


def test_other_file_stays_other():
    assert _decisions_path("./docs/other.md") == "docs/other.md"
