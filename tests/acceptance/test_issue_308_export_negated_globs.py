"""Exam for #308: the OpenCode export takes Learning_factory's negated-class exam globs.

Spec: the OpenCode export section; D103 (matcher model), D175 of Learning_factory (the globs).

  accepted  the five globs that together say "everything under labs/<lab>/tests/ except
            tests/unit/" (`[!u]*`, `u[!n]*`, `un[!i]*`, `uni[!t]*`, `unit[!/]*`) export with
            exit 0. The written permissions, evaluated as OpenCode does (defaults, global config,
            the agent's rules, the last matching rule wins, `*` crosses `/`), keep the
            implementer out of every exam path the globs name and let it edit `tests/unit/` and
            ordinary code; the exam-writer is the mirror image; the reviewer and researcher
            cannot edit; the manager can. Translating the five globs to `labs/*/tests/**` would
            wrongly deny `tests/unit/`; dropping them would wrongly allow `tests/e2e/`.
  refused   any other character class is still refused: exit non-zero (2 today), the glob named
            on stderr, and nothing written (the output folder is the same before and after).
            Also with the five globs in the same profile.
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
ROLES = ["exam-writer", "implementer", "researcher", "retro", "reviewer"]

FIVE = [
    "labs/*/tests/[!u]*",
    "labs/*/tests/u[!n]*",
    "labs/*/tests/un[!i]*",
    "labs/*/tests/uni[!t]*",
    "labs/*/tests/unit[!/]*",
]
ORDINARY = ["labs/**/tests/acceptance/**", "labs/*/tests/test_*.py", "docs/exam/**"]

# exam paths: implementer denied, exam-writer allowed
EXAM = [
    "labs/manager/tests/acceptance/x.py",
    "labs/web/tests/e2e/y.ts",
    "labs/manager/tests/conftest.py",
    "labs/manager/tests/u.py",
    "labs/manager/tests/units/a.py",
    "labs/manager/tests/uni.py",
    "labs/manager/tests/unity/c.py",
    "labs/manager/tests/integration/e.py",
    "labs/manager/tests/unit.py",
]
# implementer allowed, exam-writer denied
UNIT = [
    "labs/manager/tests/unit/z.py",
    "labs/web/tests/unit/z.test.ts",
    "labs/manager/tests/unit/sub/deep/w.py",
]
CODE = ["labs/manager/app/main.py", "labs/web/src/App.tsx", "docs/readme.md", "src/x.py"]


def export(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode", *args],
        cwd=cwd,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def said(r: subprocess.CompletedProcess[str]) -> str:
    return r.stdout + r.stderr


def profile(tmp: Path, exam: list[str]) -> tuple[Path, Path]:
    """(checkout with the plugin, output root holding a profile with these exam globs)."""
    repo = tmp / "repo"
    shutil.copytree(PLUGIN, repo / "plugin")
    dest = tmp / "out"
    (dest / ".factory").mkdir(parents=True)
    (dest / ".factory" / "factory.yaml").write_text(
        yaml.safe_dump({"methodology": "v0.3.0", "exam": exam}), encoding="utf-8"
    )
    return repo, dest


# ---- the matcher model of the older exams (D103) ---------------------------------------------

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


def verdict(chain: list[tuple[str, str, str]], tool: str, subject: str) -> str:
    result = "ask"
    for ptool, pattern, action in chain:
        if glob_match(ptool, tool) and glob_match(pattern, subject):
            result = action
    return result


def chain_of(cfg: dict, agent_permission: object) -> list[tuple[str, str, str]]:
    return list(DEFAULTS) + rules(cfg.get("permission")) + rules(agent_permission)


def agent_permission(out: Path, agent: str) -> object:
    text = (out / ".opencode" / "agents" / f"{agent}.md").read_text(encoding="utf-8")
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?", text, re.DOTALL)
    assert m, "no frontmatter"
    return (yaml.safe_load(m.group(1)) or {}).get("permission")


def effective(out: Path, agent: str, path: str) -> str:
    cfg = json.loads((out / "opencode.json").read_text(encoding="utf-8"))
    return verdict(chain_of(cfg, agent_permission(out, agent)), "edit", path)


def exported(tmp: Path, exam: list[str]) -> Path:
    repo, dest = profile(tmp, exam)
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode == 0, said(r)
    return dest


# ---- accepted -------------------------------------------------------------------------------


def test_a_profile_with_the_five_negated_globs_exports_with_exit_0(tmp_path: Path) -> None:
    repo, dest = profile(tmp_path, [*FIVE, *ORDINARY])
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode == 0, said(r)
    assert (dest / "opencode.json").is_file()
    assert (dest / ".opencode" / "agents" / "implementer.md").is_file()


def test_check_agrees_with_a_write_of_the_five_globs(tmp_path: Path) -> None:
    repo, dest = profile(tmp_path, [*FIVE, *ORDINARY])
    assert export("--out", str(dest), cwd=repo).returncode == 0
    r = export("--check", "--out", str(dest), cwd=repo)
    assert r.returncode == 0, said(r)


def test_check_alone_accepts_the_five_globs_rather_than_refusing(tmp_path: Path) -> None:
    repo, dest = profile(tmp_path, [*FIVE, *ORDINARY])
    r = export("--check", "--out", str(dest), cwd=repo)
    # nothing written yet, so stale files are listed (exit 1); a refusal would be exit 2
    assert r.returncode == 1, said(r)
    assert "character class" not in said(r), said(r)


@pytest.mark.parametrize("path", EXAM)
def test_the_implementer_cannot_edit_an_exam_path_named_by_the_five_globs(
    tmp_path: Path, path: str
) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    assert effective(out, "implementer", path) == "deny"


@pytest.mark.parametrize("path", UNIT)
def test_the_implementer_can_edit_tests_unit(tmp_path: Path, path: str) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    assert effective(out, "implementer", path) == "allow"


@pytest.mark.parametrize("path", CODE)
def test_the_implementer_can_edit_ordinary_code(tmp_path: Path, path: str) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    assert effective(out, "implementer", path) == "allow"


@pytest.mark.parametrize("path", EXAM)
def test_the_exam_writer_can_edit_the_exam_paths(tmp_path: Path, path: str) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    assert effective(out, "exam-writer", path) == "allow"


@pytest.mark.parametrize("path", [*UNIT, *CODE])
def test_the_exam_writer_cannot_edit_unit_tests_or_code(tmp_path: Path, path: str) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    assert effective(out, "exam-writer", path) == "deny"


@pytest.mark.parametrize("role", ["reviewer", "researcher"])
def test_the_read_only_roles_cannot_edit_with_the_five_globs(tmp_path: Path, role: str) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    for path in (EXAM[0], UNIT[0], CODE[0]):
        assert effective(out, role, path) == "deny"


def test_the_manager_can_edit_everything_with_the_five_globs(tmp_path: Path) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    for path in (*EXAM, *UNIT, *CODE):
        assert effective(out, "manager", path) == "allow"


def test_the_ordinary_globs_beside_the_five_still_apply(tmp_path: Path) -> None:
    out = exported(tmp_path, [*FIVE, *ORDINARY])
    for path in ("labs/a/b/tests/acceptance/q.py", "docs/exam/p.md", "labs/a/tests/test_m.py"):
        assert effective(out, "implementer", path) == "deny"
        assert effective(out, "exam-writer", path) == "allow"


def test_the_five_globs_alone_work_without_the_ordinary_ones(tmp_path: Path) -> None:
    out = exported(tmp_path, FIVE)
    assert effective(out, "implementer", "labs/manager/tests/acceptance/x.py") == "deny"
    assert effective(out, "implementer", "labs/manager/tests/unit/z.py") == "allow"


def test_a_profile_without_negated_globs_is_unchanged(tmp_path: Path) -> None:
    out = exported(tmp_path, ["labs/*/tests/acceptance/**"])
    assert effective(out, "implementer", "labs/manager/tests/acceptance/x.py") == "deny"
    assert effective(out, "implementer", "labs/manager/tests/unit/z.py") == "allow"


# ---- mutation check (L3): the expectations above reject the wrong translations -----------------


def implementer_chain(edit: dict[str, str]) -> list[tuple[str, str, str]]:
    return list(DEFAULTS) + [("*", "*", "allow"), *[("edit", p, a) for p, a in edit.items()]]


def implementer_ok(edit: dict[str, str]) -> bool:
    chain = implementer_chain(edit)
    denied = all(verdict(chain, "edit", p) == "deny" for p in EXAM)
    allowed = all(verdict(chain, "edit", p) == "allow" for p in [*UNIT, *CODE])
    return denied and allowed


GOOD = {
    "labs/*/tests/*": "deny",
    "labs/*/tests/unit/*": "allow",
}
MUTANTS = {
    "five globs dropped": {"labs/**/tests/acceptance/**": "deny"},
    "translated to everything under tests (denies tests/unit)": {"labs/*/tests/*": "deny"},
    "the class written through literally": {g: "deny" for g in FIVE},
    "unit allow placed before the deny": {
        "labs/*/tests/unit/*": "allow",
        "labs/*/tests/*": "deny",
    },
    "unit exemption too wide (units/ allowed)": {
        "labs/*/tests/*": "deny",
        "labs/*/tests/unit*": "allow",
    },
    "unit exemption only one level deep": {
        "labs/*/tests/*": "deny",
        "labs/*/tests/unit/*.py": "allow",
    },
}


def test_the_checker_accepts_a_correct_translation() -> None:
    assert implementer_ok(GOOD)


@pytest.mark.parametrize("name", list(MUTANTS))
def test_the_checker_rejects_a_wrong_translation(name: str) -> None:
    assert not implementer_ok(MUTANTS[name]), name


# ---- refused --------------------------------------------------------------------------------

REFUSED = [
    pytest.param("tests/[abc]*.py", id="plain-class"),
    pytest.param("tests/[!x]y/*", id="negated-class-in-the-middle"),
    pytest.param("labs/*/tests/[a-z]*", id="range"),
    pytest.param("labs/*/tests/[!u-z]*", id="negated-range"),
    pytest.param("labs/*/tests/[!/]*", id="negated-slash-only"),
    pytest.param("labs/*/tests/[!un]*", id="negated-class-of-two"),
    pytest.param("labs/*/tests/test_[!x].py", id="negated-class-not-a-prefix-chain"),
    pytest.param("labs/*/tests/[[]x*", id="bracket-in-class"),
    pytest.param("labs/*/tests/[]x", id="unclosed-class"),
]


def snapshot(root: Path) -> dict[str, bytes | None]:
    return {
        p.relative_to(root).as_posix(): (p.read_bytes() if p.is_file() else None)
        for p in sorted(root.rglob("*"))
    }


def refused(tmp: Path, exam: list[str], glob: str, *extra: str) -> None:
    repo, dest = profile(tmp, exam)
    before = snapshot(dest)
    r = export(*extra, "--out", str(dest), cwd=repo)
    assert r.returncode != 0, said(r)
    assert glob in r.stderr, said(r)
    assert snapshot(dest) == before, "a refused export must write nothing"
    assert not (dest / "opencode.json").exists()
    assert not (dest / ".opencode").exists()
    assert not (dest / "AGENTS.md").exists()


@pytest.mark.parametrize("glob", REFUSED)
def test_any_other_character_class_is_refused_naming_the_glob_and_writes_nothing(
    tmp_path: Path, glob: str
) -> None:
    refused(tmp_path, ["labs/**/tests/acceptance/**", glob], glob)


@pytest.mark.parametrize("glob", REFUSED)
def test_the_other_class_is_refused_even_beside_the_five_globs(tmp_path: Path, glob: str) -> None:
    refused(tmp_path, [*FIVE, *ORDINARY, glob], glob)


@pytest.mark.parametrize("glob", REFUSED[:3])
def test_check_refuses_the_other_class_too(tmp_path: Path, glob: str) -> None:
    refused(tmp_path, [glob], glob, "--check")


def test_a_refusal_does_not_overwrite_an_earlier_export(tmp_path: Path) -> None:
    repo, dest = profile(tmp_path, ["labs/**/tests/acceptance/**"])
    assert export("--out", str(dest), cwd=repo).returncode == 0
    (dest / ".factory" / "factory.yaml").write_text(
        yaml.safe_dump({"methodology": "v0.3.0", "exam": ["tests/[abc]*.py"]}), encoding="utf-8"
    )
    before = snapshot(dest)
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode != 0, said(r)
    assert "tests/[abc]*.py" in r.stderr, said(r)
    assert snapshot(dest) == before
