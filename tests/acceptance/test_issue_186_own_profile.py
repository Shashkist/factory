"""Exam for #186: the Factory's own profile before its exam-integrity pin moves past #161.

Spec: D69 amendment 1 (#161), D74 and its amendment 1. The reusable `exam-integrity.yml` passes
`--bootstrap` whenever the fetched base has no `.factory/factory.yaml`. This repository must carry
its own profile before its `ci.yml` pins a release that holds #161.

No case reads git history or needs any commit to exist: CI checks out with depth 1.

Criterion 1: `.factory/factory.yaml` exists, `factory-tools profile check` passes on it, and it
names what this repository runs:
- verify: `uv run ruff check .`, `uv run mypy src`, a unit-test run (`pytest tests/unit`) and one
  acceptance run of `tests/acceptance`; the acceptance exam must not run twice (a bare
  `uv run pytest -q` collects all of `tests/`);
- exam: globs (fnmatch on the repo-relative path, `*` and `**` cross `/`) that cover the acceptance
  tests, the fixtures, `pytest.ini` and the root `conftest.py`, and do not cover `tests/unit/`
  (including `tests/unit/conftest.py`), `src/` or `docs/`;
- limits: ci_rounds 5, review_rounds 2, parallel_issues 3.

Criterion 2, fail closed: `pin_problem(ci_text, profile_present)` returns a message when `ci.yml`
pins the reusable `exam-integrity.yml` of Shashkist/factory at a release that holds #161 while the
profile is absent. A pin is pre-#161 only when its SHA is a known pre-#161 release (v0.1.0, v0.2.0).
Any other SHA holds, unless its `# vX.Y.Z` comment names a version older than v0.3.0. A ref that is
not a SHA holds unless it is a tag older than v0.3.0.
"""

import re
import sys
from fnmatch import fnmatchcase
from typing import Any

from helpers import ROOT, run_module

PROFILE = ROOT / ".factory" / "factory.yaml"
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
RELEASE_WITH_161 = (0, 3, 0)
V010_SHA = "95753bb72e9c5d885376311efea91db7272f9d16"
V020_SHA = "29a613e65389cbee2dc646cec25e71863d00064c"
PRE_161_SHAS = {V010_SHA, V020_SHA}
FIX_161_SHA = "81c1e44c9a8a352b606d7ebca98a9e004405457a"
UNKNOWN_SHA = "0123456789abcdef0123456789abcdef01234567"
PIN_RE = re.compile(
    r"(?i:Shashkist/factory)/\.github/workflows/exam-integrity\.yml@(?P<ref>\S+)"
    r"(?:[ \t]+#[ \t]*(?P<tag>v\d+\.\d+\.\d+))?"
)
SHA_RE = re.compile(r"[0-9a-f]{40}")
TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def tag_holds_161(tag: str | None) -> bool | None:
    m = TAG_RE.fullmatch(tag or "")
    if not m:
        return None
    return tuple(int(x) for x in m.groups()) >= RELEASE_WITH_161


def pin_problem(ci_text: str, profile_present: bool) -> str | None:
    if profile_present:
        return None
    for m in PIN_RE.finditer(ci_text):
        ref = m.group("ref")
        if SHA_RE.fullmatch(ref):
            if ref in PRE_161_SHAS:
                holds = False
            else:
                tagged = tag_holds_161(m.group("tag"))
                holds = True if tagged is None else tagged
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


def root_commands(prof: Any) -> list[str]:
    return [
        cmd.strip()
        for group in prof.verify.values()
        if group.cwd in (".", "./")
        for cmd in group.run
    ]


def collects_acceptance(cmd: str) -> bool:
    """Whether a pytest command collects tests/acceptance."""
    if "pytest" not in cmd:
        return False
    if "tests/acceptance" in cmd:
        return True
    return "tests/unit" not in cmd


# --- criterion 1: the profile ---


def test_the_repository_carries_a_profile_at_the_root() -> None:
    assert PROFILE.is_file(), ".factory/factory.yaml is missing at the repository root"


def test_profile_check_passes_on_the_repository_profile() -> None:
    assert PROFILE.is_file(), ".factory/factory.yaml is missing at the repository root"
    r = run_module("factory_tools", "profile", "check", cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "ok"


def test_profile_verify_runs_lint_types_unit_and_acceptance_once() -> None:
    cmds = root_commands(load())
    for cmd in ("uv run ruff check .", "uv run mypy src"):
        assert cmd in cmds, f"verify does not run {cmd!r} from the repository root: {cmds}"
    unit = [c for c in cmds if "pytest" in c and "tests/unit" in c]
    assert unit, f"verify has no unit-test run (pytest tests/unit): {cmds}"
    acceptance = [c for c in cmds if "pytest" in c and "tests/acceptance" in c]
    assert acceptance, f"verify has no acceptance run of tests/acceptance: {cmds}"
    runs = [c for c in cmds if collects_acceptance(c)]
    assert len(runs) == 1, f"the acceptance exam runs {len(runs)} times: {runs}"


def test_profile_exam_globs_cover_the_exam_and_spare_the_unit_tests() -> None:
    globs = list(load().exam)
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
    for path in (
        "tests/unit/test_x.py",
        "tests/unit/conftest.py",
        "src/factory_tools/cli.py",
        "docs/ci.md",
    ):
        assert not covers(globs, path), f"exam globs {globs} wrongly cover {path}"


def test_profile_limits_are_the_loop_bounds_this_repository_runs_with() -> None:
    limits = load().limits
    assert (limits.ci_rounds, limits.review_rounds, limits.parallel_issues) == (5, 2, 3)


# --- criterion 2: no pin past #161 without the profile (no git lookups) ---


def test_synthetic_pre_161_release_shas_without_a_profile_pass() -> None:
    assert pin_problem(ci_with_pin(V020_SHA, "v0.2.0"), profile_present=False) is None
    assert pin_problem(ci_with_pin(V010_SHA, "v0.1.0"), profile_present=False) is None


def test_synthetic_unknown_sha_without_comment_or_profile_fails_closed() -> None:
    assert pin_problem(ci_with_pin(UNKNOWN_SHA), profile_present=False)


def test_synthetic_unknown_sha_follows_its_tag_comment() -> None:
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.3.0"), profile_present=False)
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.4.1"), profile_present=False)
    assert pin_problem(ci_with_pin(UNKNOWN_SHA, "v0.2.0"), profile_present=False) is None


def test_synthetic_pin_at_the_161_merge_commit_without_a_profile_fails() -> None:
    msg = pin_problem(ci_with_pin(FIX_161_SHA), profile_present=False)
    assert msg and "#161" in msg
    assert pin_problem(ci_with_pin(FIX_161_SHA, "v0.3.0"), profile_present=False)


def test_synthetic_ref_pins_follow_the_tag_rule() -> None:
    assert pin_problem(ci_with_pin("v0.3.0"), profile_present=False)
    assert pin_problem(ci_with_pin("v0.2.0"), profile_present=False) is None
    assert pin_problem(ci_with_pin("main"), profile_present=False)


def test_synthetic_a_differently_cased_second_pin_past_161_fails() -> None:
    good = ci_with_pin(V020_SHA, "v0.2.0")
    base = "    uses: {}/.github/workflows/exam-integrity.yml@{}\n"
    for owner_repo, ref in (
        ("shashkist/factory", FIX_161_SHA),
        ("SHASHKIST/Factory", UNKNOWN_SHA),
        ("shashkist/factory", "v0.3.0"),
        ("SHASHKIST/FACTORY", "main"),
    ):
        stale = base.format(owner_repo, ref)
        assert pin_problem(good + stale, profile_present=False), stale
        assert pin_problem(stale + good, profile_present=False), stale
        assert pin_problem(good + stale, profile_present=True) is None


def test_synthetic_a_differently_cased_pre_161_pin_still_passes() -> None:
    text = (
        "    uses: shashkist/factory/.github/workflows/exam-integrity.yml"
        f"@{V020_SHA} # v0.2.0\n"
    )
    assert pin_problem(text, profile_present=False) is None


def test_synthetic_a_present_profile_always_passes() -> None:
    for ref, comment in (
        (FIX_161_SHA, "v0.3.0"),
        (UNKNOWN_SHA, ""),
        ("v0.3.0", ""),
        ("main", ""),
    ):
        assert pin_problem(ci_with_pin(ref, comment), profile_present=True) is None


def test_synthetic_ci_without_an_exam_integrity_pin_passes() -> None:
    assert pin_problem("jobs: {}\n", profile_present=False) is None


def test_ci_yml_does_not_pin_past_161_while_the_profile_is_absent() -> None:
    text = CI_YML.read_text(encoding="utf-8")
    assert PIN_RE.search(text), "ci.yml no longer pins the reusable exam-integrity.yml"
    msg = pin_problem(text, PROFILE.is_file())
    assert msg is None, msg
