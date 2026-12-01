"""Exam for #186: the Factory's own profile before its exam-integrity pin moves past #161.

Spec: D69 amendment 1 (#161). The reusable `exam-integrity.yml` passes `--bootstrap` whenever the
fetched base has no `.factory/factory.yaml`. This repository must therefore carry its own profile
before its `ci.yml` pins a release that holds #161; otherwise every PR here skips the whole-PR rule
("PR changes the exam together with the CI surface").

Criterion 1: `.factory/factory.yaml` exists at the repository root, `factory-tools profile check`
passes on it, and it names what this repository already uses, as given in CLAUDE.md and docs/ci.md:
- verify: `uv run ruff check .`, `uv run mypy src` and `uv run pytest -q`, run from the repository
  root (the area name is free);
- exam: globs, matched the way the judge matches them (fnmatch on the repo-relative path, `*` and
  `**` both cross `/`), that cover the acceptance tests, the fixtures they read, `pytest.ini` and
  `conftest.py`, and do not cover `tests/unit/`;
- limits: the loop bounds this repository already runs with (ci_rounds 5, review_rounds 2,
  parallel_issues 3); absent keys resolve to these defaults, so absent counts as right.
The profile's default exam glob (`**/tests/acceptance/**`) does not match a root-level `tests/`,
so the profile must say its globs.

Criterion 2: a guard. `pin_problem(ci_text, holding, profile_present)` is the rule. It returns a
message when `ci.yml` pins the reusable `exam-integrity.yml` of Shashkist/factory at a release that
holds #161 while the profile is absent, and None otherwise. "Holds #161" means:
- a pin that is a 40-hex SHA the local clone knows: the #161 merge commit (81c1e44...) is an
  ancestor of it or is it (`git merge-base --is-ancestor`); `holding` is that set of commits;
- a pin the local clone does not know: it holds #161 only when the release tag in the comment after
  the pin (`# vX.Y.Z`) is v0.3.0 or later;
- a pin that is a ref rather than a SHA: a `vX.Y.Z` tag by the same version rule, any other ref
  (a branch) counts as holding.
The helper is tested on synthetic inputs and on the real repository.

Criterion 3 (the profile lands on main before or with the pin move) follows from criterion 2: this
guard stays red on any change that moves the pin without the profile, and it runs in the exam.
"""

import re
import subprocess
import sys
from fnmatch import fnmatchcase
from typing import Any

import pytest
from helpers import ROOT, run_module

PROFILE = ROOT / ".factory" / "factory.yaml"
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
FIX_161_PREFIX = "81c1e44"
RELEASE_WITH_161 = (0, 3, 0)
V020_PIN = "29a613e65389cbee2dc646cec25e71863d00064c"
UNKNOWN_SHA = "0123456789abcdef0123456789abcdef01234567"
PIN_RE = re.compile(
    r"Shashkist/factory/\.github/workflows/exam-integrity\.yml@(?P<ref>\S+)"
    r"(?:[ \t]+#[ \t]*(?P<tag>v\d+\.\d+\.\d+))?"
)
SHA_RE = re.compile(r"[0-9a-f]{40}")
TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60, check=False
    )


def fix_161_commit() -> str:
    r = git("rev-parse", "--verify", "-q", f"{FIX_161_PREFIX}^{{commit}}")
    assert r.returncode == 0, f"the #161 merge commit {FIX_161_PREFIX} is not in this clone"
    return r.stdout.strip()


def commits_holding_161() -> set[str]:
    """The #161 merge commit and every commit of this clone that has it as an ancestor."""
    fix = fix_161_commit()
    r = git("rev-list", "--ancestry-path", "--all", f"^{fix}")
    assert r.returncode == 0, r.stderr
    return {fix, *r.stdout.split()}


def known_commit(sha: str) -> bool:
    return git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0


def tag_holds_161(tag: str | None) -> bool | None:
    m = TAG_RE.fullmatch(tag or "")
    if not m:
        return None
    return tuple(int(x) for x in m.groups()) >= RELEASE_WITH_161


def pin_problem(ci_text: str, holding: set[str], profile_present: bool) -> str | None:
    if profile_present:
        return None
    for m in PIN_RE.finditer(ci_text):
        ref = m.group("ref")
        if SHA_RE.fullmatch(ref):
            if ref in holding:
                holds = True
            elif known_commit(ref):
                holds = False
            else:
                holds = bool(tag_holds_161(m.group("tag")))
        else:
            tagged = tag_holds_161(ref)
            holds = True if tagged is None else tagged
        if holds:
            return (
                f"ci.yml pins exam-integrity.yml at {ref}, a release that holds #161, "
                "while .factory/factory.yaml is absent"
            )
    return None


def ci_with_pin(ref: str, comment: str = "") -> str:
    suffix = f" # {comment}" if comment else ""
    return (
        "jobs:\n"
        "  exam-integrity:\n"
        "    uses: Shashkist/factory/.github/workflows/exam-integrity.yml"
        f"@{ref}{suffix}\n"
    )


def profile_api() -> Any:
    sys.path.insert(0, str(ROOT / "src"))
    try:
        import factory_tools.profile as mod  # noqa: PLC0415
    finally:
        sys.path.remove(str(ROOT / "src"))
    return mod


def load() -> Any:
    assert PROFILE.is_file(), ".factory/factory.yaml is missing at the repository root"
    prof, problems = profile_api().load_profile(PROFILE, root=ROOT)
    assert not problems, [f"{p.path}: {p.message}" for p in problems]
    assert prof is not None
    return prof


def covers(globs: Any, path: str) -> bool:
    return any(fnmatchcase(path, g.removeprefix("./")) for g in globs)


# --- criterion 1: the profile ---


def test_the_repository_carries_a_profile_at_the_root() -> None:
    assert PROFILE.is_file(), ".factory/factory.yaml is missing at the repository root"


def test_profile_check_passes_on_the_repository_profile() -> None:
    assert PROFILE.is_file(), ".factory/factory.yaml is missing at the repository root"
    r = run_module("factory_tools", "profile", "check", cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "ok"


def test_profile_verify_holds_the_commands_this_repository_runs() -> None:
    prof = load()
    runs = {
        cmd.strip()
        for group in prof.verify.values()
        if group.cwd in (".", "./")
        for cmd in group.run
    }
    for cmd in ("uv run ruff check .", "uv run mypy src", "uv run pytest -q"):
        assert cmd in runs, f"verify does not run {cmd!r} from the repository root: {sorted(runs)}"


def test_profile_exam_globs_cover_the_exam_and_spare_the_unit_tests() -> None:
    prof = load()
    globs = list(prof.exam)
    assert globs, "the profile names no exam globs"
    for path in (
        "tests/acceptance/test_issue_186_own_profile.py",
        "tests/acceptance/helpers.py",
        "tests/acceptance/ported/test_x.py",
        "tests/fixtures/learning_factory.yaml",
        "pytest.ini",
        "conftest.py",
    ):
        assert covers(globs, path), f"exam globs {globs} do not cover {path}"
    for path in ("tests/unit/test_x.py", "src/factory_tools/cli.py", "docs/ci.md"):
        assert not covers(globs, path), f"exam globs {globs} wrongly cover {path}"


def test_profile_limits_are_the_loop_bounds_this_repository_runs_with() -> None:
    limits = load().limits
    assert (limits.ci_rounds, limits.review_rounds, limits.parallel_issues) == (5, 2, 3)


# --- criterion 2: no pin past #161 without the profile ---


def test_synthetic_pin_at_the_161_merge_commit_without_a_profile_fails() -> None:
    fix = fix_161_commit()
    msg = pin_problem(ci_with_pin(fix, "v0.3.0"), commits_holding_161(), profile_present=False)
    assert msg and "#161" in msg


def test_synthetic_pin_at_the_161_merge_commit_without_a_comment_fails() -> None:
    fix = fix_161_commit()
    assert pin_problem(ci_with_pin(fix), commits_holding_161(), profile_present=False)


def test_synthetic_pin_at_a_descendant_of_161_without_a_profile_fails() -> None:
    holding = commits_holding_161() - {fix_161_commit()}
    if not holding:
        pytest.skip("this clone has no commit after the #161 merge")
    sha = sorted(holding)[0]
    assert pin_problem(ci_with_pin(sha), holding, profile_present=False)


def test_synthetic_current_v020_pin_without_a_profile_passes() -> None:
    assert known_commit(V020_PIN)
    assert V020_PIN not in commits_holding_161()
    assert (
        pin_problem(ci_with_pin(V020_PIN, "v0.2.0"), commits_holding_161(), profile_present=False)
        is None
    )


def test_synthetic_pin_at_the_161_merge_commit_with_a_profile_passes() -> None:
    fix = fix_161_commit()
    assert pin_problem(ci_with_pin(fix, "v0.3.0"), commits_holding_161(), True) is None


def test_synthetic_unknown_pin_counts_as_holding_only_from_v030() -> None:
    holding = commits_holding_161()
    assert not known_commit(UNKNOWN_SHA)
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.3.0"), holding, False)
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.4.1"), holding, False)
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.2.0"), holding, False) is None
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.3.0"), holding, True) is None


def test_synthetic_ci_without_an_exam_integrity_pin_passes() -> None:
    assert pin_problem("jobs: {}\n", commits_holding_161(), profile_present=False) is None


def test_ci_yml_does_not_pin_past_161_while_the_profile_is_absent() -> None:
    text = CI_YML.read_text(encoding="utf-8")
    assert PIN_RE.search(text), "ci.yml no longer pins the reusable exam-integrity.yml"
    msg = pin_problem(text, commits_holding_161(), PROFILE.is_file())
    assert msg is None, msg
