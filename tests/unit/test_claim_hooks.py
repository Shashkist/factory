"""Unit tests of the claim hook helper (D165): templates, lenient reading, running."""

import sys
from pathlib import Path

from factory_tools import claim_hooks

EXE = Path(sys.executable).as_posix()


def test_template_problem_names_the_unknown_placeholder() -> None:
    assert claim_hooks.template_problem("python a.py {issue} '{step}'") is None
    assert "{nope}" in (claim_hooks.template_problem("python a.py {nope}") or "")


def test_template_problem_rejects_empty_and_unbalanced_quotes() -> None:
    assert claim_hooks.template_problem("  ") is not None
    assert claim_hooks.template_problem("python 'a.py") is not None


def test_read_keeps_only_valid_string_hooks(tmp_path: Path) -> None:
    path = tmp_path / ".factory" / "factory.yaml"
    path.parent.mkdir()
    path.write_text(
        "claim_hooks:\n  claim: python a.py {issue}\n  release: 7\n  bogus: x\n  status: ''\n",
        encoding="utf-8",
    )
    assert claim_hooks.read(path) == {"claim": "python a.py {issue}"}
    assert claim_hooks.root_of(path) == tmp_path.resolve()


def test_read_is_empty_for_a_missing_file(tmp_path: Path) -> None:
    assert claim_hooks.read(tmp_path / "none.yaml") == {}


def test_run_fills_each_argument_after_the_split(tmp_path: Path) -> None:
    out = tmp_path / "out.txt"
    script = tmp_path / "w.py"
    script.write_text(
        "import sys\nopen(sys.argv[1], 'w').write(repr(sys.argv[2:]))\n", encoding="utf-8"
    )
    template = f"'{EXE}' '{script.as_posix()}' '{out.as_posix()}' '{{step}}' {{reason}}"
    result = claim_hooks.run(template, {"step": "a b; c", "reason": ""}, tmp_path)
    assert result == 0
    assert out.read_text(encoding="utf-8") == repr(["a b; c", ""])


def test_run_reports_an_exit_code_and_a_start_failure(tmp_path: Path) -> None:
    script = tmp_path / "x.py"
    script.write_text("raise SystemExit(4)\n", encoding="utf-8")
    assert claim_hooks.run(f"'{EXE}' '{script.as_posix()}'", {}, tmp_path) == 4
    failed = claim_hooks.run("'" + (tmp_path / "missing").as_posix() + "'", {}, tmp_path)
    assert isinstance(failed, str) and failed.startswith("cannot start")
    assert claim_hooks.describe(4) == "exit 4"
