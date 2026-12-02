"""Exam for #209: the profile's exam globs are as wide as the judge's pytest-config rules.

Criterion 1: every root-level path that `exam_integrity._is_exam` calls exam with the default
settings (no `exam-paths`) is named by some exam glob of `.factory/factory.yaml`, matched with the
tools' own glob semantics (`exam_integrity._matches`). That is `tests/conftest.py` and each root
pytest config file (`pytest.ini`, `conftest.py`, `tox.ini`, `setup.cfg`, `.pytest.ini`,
`pytest.toml`, `.pytest.toml`). The profile must still spare `tests/unit/`.

`docs/factory/DECISIONS.md` carries an entry (a `## D<n>` section) that mentions `#209` and
`tests/unit` and says new top-level `tests/` folders stay exam "through the judge only" (a glob
cannot express "tests/** except tests/unit/"). The phrase is matched case-insensitively.
"""

import re
import sys
from typing import Any

from helpers import ROOT

PROFILE = ROOT / ".factory" / "factory.yaml"
DECISIONS = ROOT / "docs" / "factory" / "DECISIONS.md"
ROOT_CONFIG = (
    "pytest.ini",
    "conftest.py",
    "tox.ini",
    "setup.cfg",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
)


def judge() -> Any:
    sys.path.insert(0, str(ROOT / "src"))
    try:
        import factory_tools.ci.exam_integrity as mod  # noqa: PLC0415
    finally:
        sys.path.remove(str(ROOT / "src"))
    return mod


def profile_globs() -> list[str]:
    sys.path.insert(0, str(ROOT / "src"))
    try:
        import factory_tools.profile as mod  # noqa: PLC0415
    finally:
        sys.path.remove(str(ROOT / "src"))
    assert PROFILE.is_file(), ".factory/factory.yaml is missing"
    prof, problems = mod.load_profile(PROFILE, root=ROOT)
    assert not problems, [f"{p.path}: {p.message}" for p in problems]
    return list(prof.exam)


def covered(path: str) -> bool:
    return bool(judge()._matches(path, profile_globs()))


def test_the_judge_treats_these_paths_as_exam_by_default() -> None:
    # guards the premise: the profile is compared with what the judge really does
    for path in ("tests/conftest.py", *ROOT_CONFIG):
        assert judge()._is_exam(path), f"the judge no longer treats {path} as exam"


def test_profile_exam_globs_name_tests_conftest() -> None:
    assert covered("tests/conftest.py"), f"no exam glob covers tests/conftest.py: {profile_globs()}"


def test_profile_exam_globs_name_each_root_pytest_config_file() -> None:
    missing = [p for p in ROOT_CONFIG if not covered(p)]
    assert not missing, f"exam globs {profile_globs()} do not cover {missing}"


def test_profile_exam_globs_still_spare_the_unit_tests_and_code() -> None:
    for path in (
        "tests/unit/test_x.py",
        "tests/unit/conftest.py",
        "src/factory_tools/cli.py",
        "docs/ci.md",
    ):
        assert not covered(path), f"exam globs wrongly cover {path}"


def test_decisions_records_new_tests_folders_stay_exam_through_the_judge_only() -> None:
    text = DECISIONS.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^(?=## D\d+\b)", text)
    hits = [
        s
        for s in sections
        if s.startswith("## D")
        and "#209" in s
        and "tests/unit" in s
        and re.search(r"through\s+the\s+judge\s+only", s, re.IGNORECASE)
    ]
    assert hits, (
        "DECISIONS.md has no '## D<n>' entry that mentions #209 and tests/unit and says new "
        "top-level tests/ folders stay exam 'through the judge only'"
    )
