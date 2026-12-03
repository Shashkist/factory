"""Exam for #204 item 1: pytest configuration under a nested `*/tests/unit/` is exam.

The judge (`ci/exam_integrity.py`) with no profile exempts only the top-level `tests/unit/`:
`labs/a/tests/unit/conftest.py` is exam there, while `labs/a/tests/unit/test_x.py` is code. The
default export (no `exam` key in the `--out` profile) must say the same to the implementer, or a
commit the OpenCode implementer was allowed to make is refused by CI.

Contract pinned for the default export:
- the implementer is denied edits to `conftest.py`, `pytest.ini`, `.pytest.ini`, `pytest.toml`,
  `.pytest.toml`, `tox.ini` and `setup.cfg` anywhere under a nested `*/tests/unit/` (any depth
  below it), and the exam-writer may edit them;
- ordinary nested unit files stay editable by the implementer and closed to the exam-writer;
- the top-level `tests/unit/` is unchanged (config files there stay the implementer's);
- near-miss names (`my_conftest.py`, `conftest.pyi`, a folder called `conftest`) stay code.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from helpers import ROOT, env

PLUGIN = ROOT / "plugin"
NAMES = [
    "conftest.py",
    "pytest.ini",
    ".pytest.ini",
    "pytest.toml",
    ".pytest.toml",
    "tox.ini",
    "setup.cfg",
]
FOLDERS = ["labs/a/tests/unit", "labs/a/b/tests/unit", "labs/a/tests/unit/sub/deep"]

DEFAULTS: list[tuple[str, str, str]] = [
    ("*", "*", "allow"),
    ("doom_loop", "*", "ask"),
    ("external_directory", "*", "ask"),
    ("question", "*", "deny"),
    ("read", "*", "allow"),
    ("read", "*.env", "ask"),
    ("read", "*.env.*", "ask"),
    ("read", "*.env.example", "allow"),
]


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def glob_match(pattern: str, value: str) -> bool:
    rx = ".*".join(re.escape(part) for part in pattern.split("*"))
    if pattern.endswith(" *"):
        rx = ".*".join(re.escape(part) for part in pattern[:-2].split("*")) + "( .*)?"
    return re.fullmatch(rx, value, re.DOTALL) is not None


def rules(perm: object) -> list[tuple[str, str, str]]:
    if perm is None:
        return []
    assert isinstance(perm, dict)
    chain: list[tuple[str, str, str]] = []
    for tool, value in perm.items():
        if isinstance(value, str):
            chain.append((tool, "*", value))
        else:
            assert isinstance(value, dict)
            chain += [(tool, pat, action) for pat, action in value.items()]
    return chain


def frontmatter(text: str) -> dict:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?", text, re.DOTALL)
    assert m, "no frontmatter"
    return yaml.safe_load(m.group(1)) or {}


def effective(out: Path, agent: str, path: str) -> str:
    """OpenCode v1.19.6 (D70): defaults, global config, agent rules; the last match wins."""
    cfg = json.loads(read(out / "opencode.json"))
    meta = frontmatter(read(out / ".opencode" / "agents" / f"{agent}.md"))
    chain = list(DEFAULTS) + rules(cfg.get("permission")) + rules(meta.get("permission"))
    chain += rules((cfg.get("agent") or {}).get(agent, {}).get("permission"))
    verdict = "ask"
    for ptool, pattern, action in chain:
        if glob_match(ptool, "edit") and glob_match(pattern, path):
            verdict = action
    return verdict


@pytest.fixture(scope="module")
def defaults(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An export with no profile anywhere (the judge's defaults)."""
    tmp = tmp_path_factory.mktemp("defaults")
    repo = tmp / "checkout"
    shutil.copytree(PLUGIN, repo / "plugin")
    out = tmp / "target"
    out.mkdir()
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode", "--out", str(out)],
        cwd=repo,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return out


NESTED_CONFIG = [f"{d}/{n}" for d in FOLDERS for n in NAMES]


@pytest.mark.parametrize("path", NESTED_CONFIG)
def test_implementer_cannot_edit_pytest_config_under_a_nested_tests_unit(
    defaults: Path, path: str
) -> None:
    assert effective(defaults, "implementer", path) == "deny"


@pytest.mark.parametrize("path", NESTED_CONFIG)
def test_exam_writer_can_edit_pytest_config_under_a_nested_tests_unit(
    defaults: Path, path: str
) -> None:
    assert effective(defaults, "exam-writer", path) == "allow"


NESTED_ORDINARY = [
    f"{d}/{n}"
    for d in FOLDERS
    for n in ("test_x.py", "helpers.py", "my_conftest.py", "conftest.pyi", "conftest/test_y.py")
]


@pytest.mark.parametrize("path", NESTED_ORDINARY)
def test_ordinary_nested_unit_files_stay_editable_by_the_implementer(
    defaults: Path, path: str
) -> None:
    assert effective(defaults, "implementer", path) == "allow"


@pytest.mark.parametrize("path", NESTED_ORDINARY)
def test_ordinary_nested_unit_files_stay_closed_to_the_exam_writer(
    defaults: Path, path: str
) -> None:
    assert effective(defaults, "exam-writer", path) == "deny"


TOP_LEVEL = [f"tests/unit/{n}" for n in NAMES] + [f"tests/unit/sub/{n}" for n in NAMES]


@pytest.mark.parametrize("path", TOP_LEVEL)
def test_the_top_level_tests_unit_is_still_the_implementers_whatever_the_file(
    defaults: Path, path: str
) -> None:
    assert effective(defaults, "implementer", path) == "allow"
    assert effective(defaults, "exam-writer", path) == "deny"


@pytest.mark.parametrize("name", NAMES)
def test_pytest_config_outside_tests_unit_stays_exam(defaults: Path, name: str) -> None:
    for path in (name, f"labs/a/{name}", f"labs/a/tests/{name}"):
        assert effective(defaults, "implementer", path) == "deny", path
        assert effective(defaults, "exam-writer", path) == "allow", path
