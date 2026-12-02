"""Issue #193 (part of #140, D74): OpenCode export follow-ups.

Contract chosen for the tests (run as `python -m factory_tools export ...`, as in the #140 exam):

  siblings  `--siblings` is a new flag of `export`. With it, `opencode.json` `permission`
            `external_directory` also holds an absolute allow pattern for the parent directory of
            the resolved `--out` directory: `<parent as posix>/*` (forward slashes, a drive
            letter kept on Windows), so a subject OpenCode asks with (`<dir>/*`, absolute) in a
            sibling worktree is allowed. The global rule `"*": "deny"` stays. Without the flag the
            export is exactly as before (`{"*": "deny", "../*": "allow"}`), which keeps the
            committed copy free of any machine path. `--check` takes the flag too and compares
            against what an export with the same flag writes. A relative `--out` is resolved
            against the working directory.
  exam      with no profile in `--out`, the exam globs are the judge's defaults (D70 item 7): the
            implementer may edit `tests/unit/` (top level or under a directory) and not the rest
            of the exam; the exam-writer may not edit `tests/unit/`; `.pytest.ini`,
            `pytest.toml`, `.pytest.toml`, `*.pth` and the `sitecustomize` and `usercustomize`
            start hooks are exam at any depth.
  profile   the exam globs come from `<--out>/.factory/factory.yaml` key `exam`; the working
            directory's profile is never read (the plugin's checkout is not the target).
  classes   an exam glob with a character class (`[`) is refused: non-zero exit, the glob named
            on stdout or stderr, nothing written, also for `--check`.

Older exam: `test_exam_globs_come_from_the_profile` in test_issue_140_export.py puts the profile in
the working directory; it contradicts the `profile` item (D74) and must move its profile to the
`--out` directory (the assertions stay as they are). `test_exam_globs_come_from_the_out_profile`
below carries the same assertions. Nothing here needs git or the network.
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
AGENTS = [*ROLES, "manager"]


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
    return (r.stdout + r.stderr).replace("\\", "/")


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def checkout(tmp: Path, exam: list[str] | None = None) -> Path:
    """A stand-in for the plugin's checkout: a copy of the plugin and an optional profile."""
    repo = tmp / "checkout"
    shutil.copytree(PLUGIN, repo / "plugin")
    if exam is not None:
        profile(repo, exam)
    return repo


def profile(root: Path, exam: list[str] | None) -> None:
    (root / ".factory").mkdir(parents=True, exist_ok=True)
    data: dict[str, object] = {"methodology": "v0.3.0"}
    if exam is not None:
        data["exam"] = exam
    (root / ".factory" / "factory.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def target(tmp: Path, exam: list[str] | None = None, has_profile: bool = True) -> Path:
    """A stand-in for the project that is exported into; its profile is the one that counts."""
    dest = tmp / "target"
    dest.mkdir()
    if has_profile:
        profile(dest, exam)
    return dest


def written(d: Path) -> dict[str, bytes]:
    found = sorted(p for p in d.rglob("*") if p.is_file())
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in found}


# ----------------------------------------------------------- OpenCode permission model


def split_md(text: str) -> dict:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?", text, re.DOTALL)
    assert m, "no frontmatter"
    return yaml.safe_load(m.group(1)) or {}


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


def effective(out: Path, agent: str, tool: str, subject: str) -> str:
    """OpenCode v1.19.6 (D70): defaults, global config, agent rules; the last match wins."""
    cfg = json.loads(read(out / "opencode.json"))
    meta = split_md(read(out / ".opencode" / "agents" / f"{agent}.md"))
    chain = list(DEFAULTS) + rules(cfg.get("permission")) + rules(meta.get("permission"))
    chain += rules((cfg.get("agent") or {}).get(agent, {}).get("permission"))
    verdict = "ask"
    for ptool, pattern, action in chain:
        if glob_match(ptool, tool) and glob_match(pattern, subject):
            verdict = action
    return verdict


# ------------------------------------------------- 1. sibling worktrees (absolute pattern)


def siblings_out(tmp: Path) -> tuple[Path, str]:
    """An output root two levels down, and its parent as the posix path the pattern must name."""
    out = tmp / "work" / "project"
    out.mkdir(parents=True)
    return out, out.resolve().parent.as_posix()


@pytest.fixture
def sibling_export(tmp_path: Path) -> tuple[Path, str]:
    out, parent = siblings_out(tmp_path)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    return out, parent


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("tail", ["factory-193/*", "lf-7/labs/manager/*", "lf-7/*"])
def test_siblings_flag_allows_absolute_paths_in_sibling_worktrees(
    sibling_export: tuple[Path, str], agent: str, tail: str
) -> None:
    out, parent = sibling_export
    assert effective(out, agent, "external_directory", f"{parent}/{tail}") == "allow"


@pytest.mark.parametrize("agent", AGENTS)
def test_siblings_flag_allows_nothing_outside_the_parent(
    sibling_export: tuple[Path, str], agent: str
) -> None:
    out, parent = sibling_export
    grandparent = Path(parent).parent.as_posix()
    for bad in (
        "/etc/*",
        "/home/someone/*",
        "C:/Users/someone/*",
        "~/.ssh/*",
        "~/*",
        f"{grandparent}/*",
        f"{parent}-other/x/*",
        f"{parent}x/*",
    ):
        assert effective(out, agent, "external_directory", bad) == "deny", bad


def test_siblings_pattern_ends_in_a_separator_and_wildcard(
    sibling_export: tuple[Path, str],
) -> None:
    out, parent = sibling_export
    keys = json.loads(read(out / "opencode.json"))["permission"]["external_directory"]
    assert keys.get("*") == "deny"
    assert keys.get(f"{parent}/*") == "allow"


def test_siblings_flag_resolves_a_relative_out_against_the_working_directory(
    tmp_path: Path,
) -> None:
    repo = checkout(tmp_path)
    (repo / "work" / "project").mkdir(parents=True)
    r = export("--siblings", "--out", "work/project", cwd=repo)
    assert r.returncode == 0, said(r)
    parent = (repo / "work").resolve().as_posix()
    out = repo / "work" / "project"
    assert effective(out, "implementer", "external_directory", f"{parent}/lf-7/x/*") == "allow"
    assert effective(out, "implementer", "external_directory", "/etc/*") == "deny"


def test_without_the_flag_no_absolute_path_is_written(tmp_path: Path) -> None:
    out, parent = siblings_out(tmp_path)
    r = export("--out", str(out), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    cfg = json.loads(read(out / "opencode.json"))
    # D81: the relative `../*` allow is dropped, the default is deny-all
    assert cfg["permission"]["external_directory"] == {"*": "deny"}
    assert effective(out, "implementer", "external_directory", f"{parent}/lf-7/x/*") == "deny"


def test_committed_copy_holds_no_machine_path() -> None:
    text = read(ROOT / "plugin" / "opencode" / "opencode.json")
    cfg = json.loads(text)
    # D81: the relative `../*` allow is dropped, the committed copy is deny-all
    assert cfg["permission"]["external_directory"] == {"*": "deny"}
    for here in (ROOT.as_posix(), ROOT.parent.as_posix()):
        assert here not in text.replace("\\\\", "/")


def test_check_with_the_flag_agrees_with_a_write_with_the_flag(tmp_path: Path) -> None:
    out, _ = siblings_out(tmp_path)
    repo = checkout(tmp_path)
    assert export("--siblings", "--out", str(out), cwd=repo).returncode == 0
    ok = export("--siblings", "--check", "--out", str(out), cwd=repo)
    assert ok.returncode == 0, said(ok)


def test_check_without_the_flag_names_opencode_json_after_a_flagged_write(tmp_path: Path) -> None:
    out, _ = siblings_out(tmp_path)
    repo = checkout(tmp_path)
    assert export("--siblings", "--out", str(out), cwd=repo).returncode == 0
    before = written(out)
    r = export("--check", "--out", str(out), cwd=repo)
    assert r.returncode != 0
    assert "opencode.json" in said(r)
    assert written(out) == before, "--check must not write"


def test_check_with_the_flag_names_opencode_json_after_a_plain_write(tmp_path: Path) -> None:
    out, _ = siblings_out(tmp_path)
    repo = checkout(tmp_path)
    assert export("--out", str(out), cwd=repo).returncode == 0
    r = export("--siblings", "--check", "--out", str(out), cwd=repo)
    assert r.returncode != 0
    assert "opencode.json" in said(r)


def test_flagged_exports_into_different_parents_differ_only_in_the_pattern(tmp_path: Path) -> None:
    repo = checkout(tmp_path)
    a, b = tmp_path / "one" / "p", tmp_path / "two" / "p"
    for d in (a, b):
        d.mkdir(parents=True)
        assert export("--siblings", "--out", str(d), cwd=repo).returncode == 0
    fa, fb = written(a), written(b)
    assert fa.keys() == fb.keys()
    assert [k for k in fa if fa[k] != fb[k]] == ["opencode.json"]


# ------------------------------------------------------ 2. the judge's exam defaults


@pytest.fixture(scope="module")
def defaults(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An export with no profile anywhere."""
    tmp = tmp_path_factory.mktemp("defaults")
    out = target(tmp, has_profile=False)
    r = export("--out", str(out), cwd=checkout(tmp))
    assert r.returncode == 0, said(r)
    return out


UNIT_PATHS = [
    "tests/unit/test_x.py",
    "tests/unit/conftest.py",
    "tests/unit/sub/test_y.py",
    "labs/a/tests/unit/test_x.py",
    "labs/a/tests/unit/conftest.py",
]


@pytest.mark.parametrize("path", UNIT_PATHS)
def test_implementer_can_edit_unit_tests(defaults: Path, path: str) -> None:
    assert effective(defaults, "implementer", "edit", path) == "allow"


@pytest.mark.parametrize("path", UNIT_PATHS)
def test_exam_writer_cannot_edit_unit_tests(defaults: Path, path: str) -> None:
    assert effective(defaults, "exam-writer", "edit", path) == "deny"


STILL_EXAM = [
    "tests/acceptance/test_x.py",
    "tests/test_x.py",
    "tests/units/test_x.py",
    "tests/unit_extra/test_x.py",
    "tests/acceptance/unit/test_x.py",
    "labs/a/tests/acceptance/test_x.py",
    "labs/a/tests/acceptance/unit/test_x.py",
    "conftest.py",
    "labs/a/conftest.py",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
]


@pytest.mark.parametrize("path", STILL_EXAM)
def test_the_rest_of_the_exam_stays_closed_to_the_implementer(defaults: Path, path: str) -> None:
    assert effective(defaults, "implementer", "edit", path) == "deny"


@pytest.mark.parametrize("path", STILL_EXAM)
def test_the_rest_of_the_exam_stays_open_to_the_exam_writer(defaults: Path, path: str) -> None:
    assert effective(defaults, "exam-writer", "edit", path) == "allow"


MISSING_GLOBS = [
    ".pytest.ini",
    "labs/a/.pytest.ini",
    "pytest.toml",
    "labs/a/pytest.toml",
    ".pytest.toml",
    "labs/a/.pytest.toml",
    "a.pth",
    "src/site/a.pth",
    "sitecustomize.py",
    "src/sitecustomize.py",
    "sitecustomize/__init__.py",
    "src/sitecustomize/__init__.py",
    "src/__pycache__/sitecustomize.cpython-312.pyc",
    "usercustomize.py",
    "src/usercustomize.py",
]


@pytest.mark.parametrize("path", MISSING_GLOBS)
def test_judge_exam_files_are_closed_to_the_implementer(defaults: Path, path: str) -> None:
    assert effective(defaults, "implementer", "edit", path) == "deny"


@pytest.mark.parametrize("path", MISSING_GLOBS)
def test_judge_exam_files_are_open_to_the_exam_writer(defaults: Path, path: str) -> None:
    assert effective(defaults, "exam-writer", "edit", path) == "allow"


CODE_PATHS = [
    "src/x.py",
    "pyproject.toml",
    "src/my_sitecustomize.py",
    "src/pth.py",
    "src/pytest_toml_helper.py",
    "docs/pytest-notes.md",
]


@pytest.mark.parametrize("path", CODE_PATHS)
def test_near_misses_stay_code(defaults: Path, path: str) -> None:
    assert effective(defaults, "implementer", "edit", path) == "allow"
    assert effective(defaults, "exam-writer", "edit", path) == "deny"


@pytest.mark.parametrize("role", ["reviewer", "researcher"])
def test_read_only_roles_still_cannot_edit_unit_tests(defaults: Path, role: str) -> None:
    assert effective(defaults, role, "edit", "tests/unit/test_x.py") == "deny"


def test_manager_can_still_edit_everything_in_the_defaults(defaults: Path) -> None:
    for path in ("tests/unit/test_x.py", "tests/acceptance/test_x.py", "a.pth", "src/x.py"):
        assert effective(defaults, "manager", "edit", path) == "allow", path


# ------------------------------------------------------- 3. the target's profile


def test_exam_globs_come_from_the_out_profile(tmp_path: Path) -> None:
    dest = target(tmp_path, exam=["labs/*/tests/acceptance/**"])
    r = export("--out", str(dest), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    nested = "labs/manager/tests/acceptance/test_x.py"
    assert effective(dest, "implementer", "edit", nested) == "deny"
    assert effective(dest, "implementer", "edit", "src/x.py") == "allow"
    assert effective(dest, "implementer", "edit", "tests/acceptance/test_x.py") == "allow"
    assert effective(dest, "exam-writer", "edit", nested) == "allow"
    assert effective(dest, "exam-writer", "edit", "src/x.py") == "deny"
    assert effective(dest, "exam-writer", "edit", "tests/acceptance/test_x.py") == "deny"


def test_the_working_directorys_profile_is_not_read(tmp_path: Path) -> None:
    dest = target(tmp_path, has_profile=False)
    r = export("--out", str(dest), cwd=checkout(tmp_path, exam=["docs/exam/**"]))
    assert r.returncode == 0, said(r)
    assert effective(dest, "implementer", "edit", "docs/exam/x.md") == "allow"
    assert effective(dest, "implementer", "edit", "tests/acceptance/test_x.py") == "deny"
    assert effective(dest, "exam-writer", "edit", "docs/exam/x.md") == "deny"
    assert effective(dest, "exam-writer", "edit", "tests/acceptance/test_x.py") == "allow"


def test_the_out_profile_wins_over_the_working_directorys(tmp_path: Path) -> None:
    dest = target(tmp_path, exam=["specs/**"])
    r = export("--out", str(dest), cwd=checkout(tmp_path, exam=["docs/exam/**"]))
    assert r.returncode == 0, said(r)
    assert effective(dest, "implementer", "edit", "specs/a.md") == "deny"
    assert effective(dest, "implementer", "edit", "docs/exam/x.md") == "allow"
    assert effective(dest, "implementer", "edit", "tests/acceptance/test_x.py") == "allow"


def test_export_is_the_same_with_or_without_a_profile_in_the_working_directory(
    tmp_path: Path,
) -> None:
    outs = []
    for name, exam in (("plain", None), ("profiled", ["docs/exam/**"])):
        tmp = tmp_path / name
        tmp.mkdir()
        dest = target(tmp, has_profile=False)
        assert export("--out", str(dest), cwd=checkout(tmp, exam=exam)).returncode == 0
        outs.append(written(dest))
    assert outs[0] == outs[1]


def test_an_out_profile_without_an_exam_key_means_the_defaults(tmp_path: Path) -> None:
    dest = target(tmp_path, exam=None)
    assert (dest / ".factory" / "factory.yaml").is_file()
    r = export("--out", str(dest), cwd=checkout(tmp_path, exam=["docs/exam/**"]))
    assert r.returncode == 0, said(r)
    assert effective(dest, "implementer", "edit", "tests/acceptance/test_x.py") == "deny"
    assert effective(dest, "implementer", "edit", "tests/unit/test_x.py") == "allow"
    assert effective(dest, "implementer", "edit", "docs/exam/x.md") == "allow"


def test_the_export_leaves_the_out_profile_alone(tmp_path: Path) -> None:
    dest = target(tmp_path, exam=["specs/**"])
    before = read(dest / ".factory" / "factory.yaml")
    repo = checkout(tmp_path)
    assert export("--out", str(dest), cwd=repo).returncode == 0
    assert read(dest / ".factory" / "factory.yaml") == before
    ok = export("--check", "--out", str(dest), cwd=repo)
    assert ok.returncode == 0, said(ok)


def test_check_reads_the_out_profile_too(tmp_path: Path) -> None:
    dest = target(tmp_path, exam=["specs/**"])
    repo = checkout(tmp_path)
    assert export("--out", str(dest), cwd=repo).returncode == 0
    profile(dest, ["specs/**", "extra/**"])
    r = export("--check", "--out", str(dest), cwd=repo)
    assert r.returncode != 0
    assert ".opencode/agents/implementer.md" in said(r)
    assert ".opencode/agents/exam-writer.md" in said(r)
    assert export("--out", str(dest), cwd=repo).returncode == 0
    assert export("--check", "--out", str(dest), cwd=repo).returncode == 0


def test_check_ignores_the_working_directorys_profile(tmp_path: Path) -> None:
    dest = target(tmp_path, has_profile=False)
    assert export("--out", str(dest), cwd=checkout(tmp_path)).returncode == 0
    other = tmp_path / "second"
    other.mkdir()
    r = export("--check", "--out", str(dest), cwd=checkout(other, exam=["docs/exam/**"]))
    assert r.returncode == 0, said(r)


# ------------------------------------------------------ 3b. character classes in globs

CLASSES = ["labs/*/tests/[!u]*", "tests/[a-c]*", "conftest[0-9].py"]


@pytest.mark.parametrize("glob", CLASSES)
def test_a_character_class_in_the_out_profile_is_refused_and_nothing_is_written(
    tmp_path: Path, glob: str
) -> None:
    dest = target(tmp_path, exam=["specs/**", glob])
    r = export("--out", str(dest), cwd=checkout(tmp_path))
    assert r.returncode != 0
    assert glob in said(r)
    assert sorted(written(dest)) == [".factory/factory.yaml"]


@pytest.mark.parametrize("glob", CLASSES)
def test_check_refuses_a_character_class_too(tmp_path: Path, glob: str) -> None:
    dest = target(tmp_path, exam=["specs/**"])
    repo = checkout(tmp_path)
    assert export("--out", str(dest), cwd=repo).returncode == 0
    before = written(dest)
    profile(dest, ["specs/**", glob])
    r = export("--check", "--out", str(dest), cwd=repo)
    assert r.returncode != 0
    assert glob in said(r)
    assert {k: v for k, v in written(dest).items() if k != ".factory/factory.yaml"} == {
        k: v for k, v in before.items() if k != ".factory/factory.yaml"
    }


def test_a_character_class_in_the_working_directorys_profile_is_not_an_error(
    tmp_path: Path,
) -> None:
    dest = target(tmp_path, has_profile=False)
    r = export("--out", str(dest), cwd=checkout(tmp_path, exam=["labs/*/tests/[!u]*"]))
    assert r.returncode == 0, said(r)
    assert (dest / "opencode.json").is_file()


def test_globs_without_classes_are_still_accepted(tmp_path: Path) -> None:
    dest = target(tmp_path, exam=["labs/*/tests/acceptance/**", "x?.py", "docs/**/exam.md"])
    r = export("--out", str(dest), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    assert effective(dest, "implementer", "edit", "labs/a/tests/acceptance/t.py") == "deny"
    assert effective(dest, "implementer", "edit", "docs/a/b/exam.md") == "deny"
