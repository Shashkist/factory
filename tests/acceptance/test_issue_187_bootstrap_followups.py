"""Exam for #187: follow-ups of the exam integrity bootstrap (#161, review of #185).

Spec: exam integrity and the setup kit (D58, D62, D69).

1. Base ref. The two steps of `exam-integrity.yml` that read the base (the bootstrap decision and
   the judge's range) must read `refs/remotes/origin/$BASE_REF` explicitly, so a TAG named
   `origin/<base>` can neither switch the bootstrap on nor empty the range, and `BASE_REF` must be
   a plain branch name (`git check-ref-format --branch`): `main~50` and the like are refused.
   Observed by running the workflow's steps as written (the #161 harness) against temporary
   repositories, plus a light textual check that the full ref form is used.
2. docs/ci.md. The exam-integrity section says that from this release the whole-PR rule is skipped
   when the base branch has no `.factory/factory.yaml`, and the re-pin note says a caller adds a
   profile before it re-pins. Checked per sentence inside that section.
3. Setup note. The setup PR body (`factory_tools.setup.body`, used as a library) carries the D62
   note only when `.factory/factory.yaml` is not among the PR's files (the base already has a
   profile, so the whole-PR rule applies); the wording fits that case. It is not dropped.
"""

import re
import sys
from pathlib import Path

import pytest
from helpers import ROOT, SRC
from test_issue_161_exam_integrity_bootstrap import (
    BASE_PROFILE,
    CI_SURFACE_MSG,
    PROFILE,
    STARTER,
    WORKFLOW,
    WORKFLOWS,
    Repo,
    g,
    workflow_parts,
)

# --- criterion 1: the base is read as refs/remotes/origin/<base> ---


def tagged(repo: Repo, tag: str, target: str) -> None:
    """A tag named `origin/<base>`: git resolves the short name `origin/main` to it first."""
    g(repo.clone, "tag", tag, target)
    assert g(repo.clone, "rev-parse", "origin/main") == g(repo.clone, "rev-parse", target)


OLD_EXAM = {"tests/acceptance/test_old.py": "def test_old():\n    assert True\n"}


@pytest.fixture
def profile_repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path / "wp", BASE_PROFILE)


def test_a_tag_named_origin_base_without_a_profile_does_not_turn_the_bootstrap_on(
    profile_repo: Repo,
) -> None:
    profile_repo.branch("bare", {PROFILE: None}, "a commit without a profile")
    profile_repo.commit(STARTER, "test: exam")
    profile_repo.commit(WORKFLOWS, "ci: workflows")
    tagged(profile_repo, "origin/main", "refs/remotes/origin/bare")
    code, out = profile_repo.judge()
    # the remote-tracking branch main has the profile: the whole-PR rule must still apply
    assert code != 0, out
    assert CI_SURFACE_MSG in out


def test_a_tag_named_origin_base_at_the_head_does_not_empty_the_judged_range(
    profile_repo: Repo,
) -> None:
    profile_repo.commit({**STARTER, "src/widget.py": "VALUE = 2\n"}, "test and code together")
    tagged(profile_repo, "origin/main", "HEAD")
    code, out = profile_repo.judge()
    assert code != 0, out
    assert "exam and code together" in out


def test_without_the_tag_the_same_pull_requests_are_judged_the_same_way(
    profile_repo: Repo,
) -> None:
    """Control: the explicit form changes nothing for a normal repository."""
    profile_repo.commit(STARTER, "test: exam")
    code, out = profile_repo.judge()
    assert code == 0, out


@pytest.mark.parametrize("base", ["release/1.0", "feature-x"])
def test_a_branch_name_with_a_slash_or_dash_still_works_as_the_base_ref(
    profile_repo: Repo, base: str
) -> None:
    profile_repo.branch(base, {"NOTES.md": "x\n"}, "base work")
    g(profile_repo.clone, "checkout", "-q", "-B", "pr", base)
    profile_repo.commit(STARTER, "test: exam")
    code, out = profile_repo.judge(base_ref="main", base_ref_input=base)
    assert code == 0, out


@pytest.mark.parametrize(
    "bad",
    ["main~1", "main^", "main@{0}", "main..pr", "main:README.md", "ma in", "main~1^2", "-x"],
)
def test_a_base_ref_input_that_is_not_a_plain_branch_name_is_refused(
    profile_repo: Repo, bad: str
) -> None:
    g(profile_repo.clone, "checkout", "-q", "main")
    profile_repo.commit(OLD_EXAM, "second base commit, an exam file")
    g(profile_repo.clone, "push", "-q", "origin", "main")
    g(profile_repo.clone, "checkout", "-q", "-B", "pr", "main")
    profile_repo.commit(STARTER, "test: exam")  # a PR that passes when the base is accepted
    code, out = profile_repo.judge(base_ref="main", base_ref_input=bad)
    assert code != 0, out


def test_a_base_ref_from_github_base_ref_is_refused_the_same_way(profile_repo: Repo) -> None:
    g(profile_repo.clone, "checkout", "-q", "main")
    profile_repo.commit(OLD_EXAM, "second base commit, an exam file")
    g(profile_repo.clone, "push", "-q", "origin", "main")
    g(profile_repo.clone, "checkout", "-q", "-B", "pr", "main")
    profile_repo.commit(STARTER, "test: exam")
    code, out = profile_repo.judge(base_ref="main~1")
    assert code != 0, out


def read_base_steps() -> list[tuple[str, str]]:
    """(name, run text) of the steps that read the base."""
    steps = [(str(s.get("name")), str(s["run"])) for s in workflow_parts()[2]]
    return [(n, r) for n, r in steps if "BASE_REF" in r and "git " in r or "exam_integrity.py" in r]


def test_both_base_reading_steps_name_the_full_remote_ref() -> None:
    steps = read_base_steps()
    assert len(steps) >= 2, [n for n, _ in steps]
    for name, run in steps:
        code = [ln for ln in run.splitlines() if not ln.lstrip().startswith(("#", "echo"))]
        uses = [ln for ln in code if "origin/$BASE_REF" in ln or "origin/${BASE_REF}" in ln]
        assert uses, f"step {name!r} does not read the base"
        for ln in uses:
            assert re.search(r"refs/remotes/origin/\$\{?BASE_REF", ln), (name, ln)
            stripped = re.sub(r"refs/remotes/origin/\$\{?BASE_REF\}?", "", ln)
            assert "origin/$BASE_REF" not in stripped, (name, ln)
            assert "origin/${BASE_REF}" not in stripped, (name, ln)


def test_the_base_ref_is_checked_as_a_branch_name_before_it_is_used() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "check-ref-format --branch" in text
    first_use = (
        text.index("refs/remotes/origin/$BASE_REF")
        if ("refs/remotes/origin/$BASE_REF" in text)
        else len(text)
    )
    assert text.index("check-ref-format --branch") < first_use


# --- criterion 2: docs/ci.md ---


def ci_section() -> str:
    text = (ROOT / "docs" / "ci.md").read_text(encoding="utf-8")
    m = re.search(r"^## `exam-integrity\.yml`\n(.*?)(?=^## )", text, re.S | re.M)
    assert m, "docs/ci.md has no exam-integrity section"
    return m.group(1)


def sentences(text: str) -> list[str]:
    flat = text.replace("`", "")
    flat = re.sub(r"\.factory/factory\.yaml", "PROFILE", flat)
    flat = re.sub(r"\s+", " ", flat)
    return [s.strip() for s in re.split(r"(?<=[.;:!?])\s+(?=[A-Z(])|\n", flat) if s.strip()]


def skip_rule_stated(section: str) -> bool:
    for s in sentences(section):
        low = s.lower()
        if not (re.search(r"whole[- ]pr", low) or "as a whole" in low):
            continue
        if "skip" not in low or "base" not in low:
            continue
        if re.search(r"\b(not|never|isn't|is not) (be )?skipped", low):
            continue
        if re.search(r"(has|have|holds|contains) no PROFILE|without a? ?PROFILE|lacks PROFILE", s):
            return True
    return False


def repin_note_stated(section: str) -> bool:
    for s in sentences(section):
        low = s.lower()
        if re.search(
            r"\badds? (a |the )?(PROFILE|profile)\b.*\bbefore\b.*\b(re-?pin\w*|pin|moves?)", s
        ):
            return "caller" in low
    return False


DOC_GOOD = (
    "From this release the whole-PR rule (exam and CI surface changed together) is skipped when "
    "the base branch has no `.factory/factory.yaml`.\n\n"
    "A caller therefore adds a `.factory/factory.yaml` before it re-pins to this release.\n"
)


def test_the_checks_accept_the_intended_statements() -> None:
    assert skip_rule_stated(DOC_GOOD)
    assert repin_note_stated(DOC_GOOD)


@pytest.mark.parametrize(
    "bad",
    [
        DOC_GOOD.replace("is skipped when", "is enforced when"),
        DOC_GOOD.replace("is skipped when", "is not skipped when"),
        DOC_GOOD.replace("base branch has no", "base branch has a"),
        DOC_GOOD.replace(
            "is skipped when the base branch has no", "is skipped when the base branch has a"
        ),
        "Nothing about the profile here.\n",
    ],
    ids=["enforced", "not-skipped", "has-a-profile", "skipped-with-a-profile", "missing"],
)
def test_the_skip_check_fails_on_a_reversed_or_missing_statement(bad: str) -> None:
    assert not skip_rule_stated(bad)


@pytest.mark.parametrize(
    "bad",
    [
        "A caller therefore re-pins to this release before it adds a `.factory/factory.yaml`.\n",
        "A caller therefore adds a `.factory/factory.yaml` after it re-pins.\n",
        "A caller needs no profile before it re-pins.\n",
        "Nothing about the profile here.\n",
    ],
    ids=["reversed", "after", "no-profile", "missing"],
)
def test_the_repin_check_fails_on_a_reversed_or_missing_statement(bad: str) -> None:
    assert not repin_note_stated(bad)


def test_the_exam_integrity_section_says_the_whole_pr_rule_is_skipped_without_a_profile() -> None:
    assert skip_rule_stated(ci_section())


def test_the_exam_integrity_section_tells_a_caller_to_add_a_profile_before_it_re_pins() -> None:
    assert repin_note_stated(ci_section())


def test_the_whole_pr_bullet_of_the_failure_list_is_still_there() -> None:
    assert "the PR as a whole changes the exam and the CI surface" in ci_section()


# --- criterion 3: the setup PR body keeps the D62 note when the base already has a profile ---


def setup_body(files: list[str], starter: str = ".factory/starter.py") -> str:
    sys.path.insert(0, str(SRC))
    try:
        from factory_tools import setup as setup_mod
    finally:
        sys.path.remove(str(SRC))
    return str(setup_mod.body(files, "a" * 40, "v0.0.0", ["factory:x"], starter))


KIT_NO_PROFILE = [
    ".factory/DECISIONS.md",
    ".github/workflows/factory.yml",
    "CLAUDE.md",
    "tests/acceptance/test_factory_ready.py",
]
STARTER_PATH = "tests/acceptance/test_factory_ready.py"


def test_no_d62_note_when_the_profile_is_among_the_prs_files() -> None:
    body = setup_body([PROFILE, *KIT_NO_PROFILE], STARTER_PATH)
    assert CI_SURFACE_MSG not in body
    assert "#161" not in body and "D62" not in body
    assert "Expected once" not in body


def test_the_d62_note_is_kept_when_the_profile_is_not_among_the_prs_files() -> None:
    body = setup_body(KIT_NO_PROFILE, STARTER_PATH)
    assert CI_SURFACE_MSG in body, body


def test_the_kept_note_says_the_base_already_has_a_profile_and_the_whole_pr_rule_applies() -> None:
    body = setup_body(KIT_NO_PROFILE, STARTER_PATH)
    note = " ".join(p for p in body.split("\n\n") if CI_SURFACE_MSG in p)
    assert note, body
    flat = note.replace("`", "")
    assert re.search(
        r"already (has|holds|have|contains)[^.]*(factory\.yaml|profile)", flat, re.I
    ), note
    assert re.search(r"whole[- ]pr", flat, re.I), note
    assert "has no Factory yet" not in flat, note
    assert "cannot tell a first setup apart" not in flat, note


def test_the_kept_note_is_not_shown_without_the_starter_or_the_workflows() -> None:
    no_starter = setup_body(KIT_NO_PROFILE, starter="")
    assert CI_SURFACE_MSG not in no_starter
    no_workflows = setup_body(["CLAUDE.md", STARTER_PATH], STARTER_PATH)
    assert CI_SURFACE_MSG not in no_workflows
