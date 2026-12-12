"""Unit tests of the claim hook helper (D165): templates, profile reading, running."""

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


def _profile(clone: Path, hooks: str) -> Path:
    path = clone / ".factory" / "factory.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('methodology: "0.1"\nclaim_hooks:\n' + hooks, encoding="utf-8")
    return path


def test_hooks_of_reads_the_validated_profile(tmp_path: Path) -> None:
    path = _profile(tmp_path, "  claim: python a.py {issue}\n")
    assert claim_hooks.hooks_of(None, str(path)) == (
        {"claim": "python a.py {issue}"}, tmp_path.resolve()
    )


def test_hooks_of_is_empty_for_a_missing_or_invalid_profile(tmp_path: Path) -> None:
    assert claim_hooks.hooks_of(None, str(tmp_path / "none.yaml")) == ({}, None)
    path = _profile(tmp_path, "  bogus: x\n")
    assert claim_hooks.hooks_of(None, str(path)) == ({}, None)


def test_a_list_entry_decides_and_the_working_profile_is_not_borrowed(tmp_path: Path) -> None:
    cwd_profile = _profile(tmp_path / "cwd", "  claim: python a.py {issue}\n")
    clone = tmp_path / "clone"
    clone.mkdir()
    listing = tmp_path / "repos.yaml"
    listing.write_text(f"- repo: o/n\n  clone: {clone.as_posix()}\n", encoding="utf-8")
    assert claim_hooks.hooks_of("O/N", str(cwd_profile), str(listing)) == ({}, None)
    _profile(clone, "  claim: python b.py {issue}\n")
    hooks, root = claim_hooks.hooks_of("o/n", str(cwd_profile), str(listing))
    assert hooks == {"claim": "python b.py {issue}"} and root == clone.resolve()
    assert claim_hooks.hooks_of("o/other", str(cwd_profile), str(listing))[0] == {
        "claim": "python a.py {issue}"
    }
    assert claim_hooks.hooks_of("o/n", str(cwd_profile), str(listing), use_list=False)[0] == {
        "claim": "python a.py {issue}"
    }


def test_timeout_reads_the_environment(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    assert claim_hooks.timeout() == 60
    monkeypatch.setenv("LF_CLAIM_HOOK_TIMEOUT", "2.5")
    assert claim_hooks.timeout() == 2.5
    monkeypatch.setenv("LF_CLAIM_HOOK_TIMEOUT", "x")
    assert claim_hooks.timeout() == 60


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
