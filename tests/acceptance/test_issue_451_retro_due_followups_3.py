"""Exam for #451: follow-ups 3 of `factory-tools retro due` (review round 1 of #448, issue #339).

Contract chosen here, from the issue and decision D160 (D142 stays in force):

1. D160 item 1. The profile refuses an `owner_files.decisions` that is absolute (POSIX `/x/...`,
   a drive path `C:/x/...`, a backslash root) or that climbs out of the repository root
   (`../x/...`, `docs/../../x/...`), with a problem on `owner_files.decisions` (the way `areas`
   globs outside the repository are refused, see the #2 exam), from `profile check` and from
   loading. `docs/factory/DECISIONS.md`, `.factory/DECISIONS.md` and `docs/../docs/factory/
   DECISIONS.md` stay accepted. `retro due` with a refused profile is no verdict (exit 4) and
   prints no absolute path.
2. D160 item 2. A profile problem line of `retro due` names the profile relative to the repository
   root when the file lies under it (`.factory/factory.yaml`), else by its file name only; the
   absolute `--profile` argument is never echoed.
3. D160 item 3. The orient rule of plugin/skills/factory/SKILL.md says the retros README is
   written and committed in that repository's own clone, on its default branch, one per
   repository, also for a second repository.
4. D160 item 4. The UTC date of a whole `closedAt` timestamp decides at the `since` boundary,
   through the command with the fake `gh`.
"""

import json
import re
from datetime import date
from pathlib import Path

import pytest
from helpers import ROOT
from test_issue_2_profile import MIN, both, check, profile_api, tree, write
from test_issue_168_retro_due import SKILL, World, ago, iso
from test_issue_218_retro_due_followups import retro_rule, run_in, run_raw
from test_issue_339_retro_due_followups_2 import absolute_leaks

PROFILE_REL = ".factory/factory.yaml"


def owner_files(decisions: str) -> str:
    return MIN + "owner_files:\n  decisions: " + json.dumps(decisions) + "\n"


def slashes(text: str) -> str:
    return text.replace("\\", "/")


# --- item 1: a decisions path outside the repository is refused by the profile ---

REFUSED = [
    "/x/DECISIONS.md",
    "C:/x/DECISIONS.md",
    "\\x\\DECISIONS.md",
    "../x/DECISIONS.md",
    "docs/../../x/DECISIONS.md",
]
REFUSED_IDS = ["posix-absolute", "drive", "backslash-root", "parent", "inner-parent"]
ACCEPTED = [
    "docs/factory/DECISIONS.md",
    ".factory/DECISIONS.md",
    "docs/../docs/factory/DECISIONS.md",
]


@pytest.mark.parametrize("decisions", REFUSED, ids=REFUSED_IDS)
def test_item1_the_profile_refuses_a_decisions_path_outside_the_repository(
    tmp_path: Path, decisions: str
) -> None:
    both(tmp_path, owner_files(decisions), "owner_files.decisions")


@pytest.mark.parametrize("decisions", ACCEPTED, ids=["default", "dot-factory", "inner-parent-back"])
def test_item1_control_a_decisions_path_inside_the_repository_is_accepted(
    tmp_path: Path, decisions: str
) -> None:
    f = write(tmp_path / "proj", owner_files(decisions))
    t = tree(tmp_path)
    for root in (None, t):
        _, problems = profile_api().load_profile(f, root=root)
        assert problems == [], (root, problems)
    r = check(f, cwd=t)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Traceback" not in r.stderr


@pytest.mark.parametrize("decisions", REFUSED, ids=REFUSED_IDS)
def test_item1_retro_due_with_such_a_profile_is_no_verdict_and_prints_no_absolute_path(
    tmp_path: Path, decisions: str
) -> None:
    w = World(tmp_path)
    w.set_profile("", decisions=decisions)
    w.close_issues(20, ago(0))
    r = w.due()
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert "owner_files.decisions" in r.stderr, r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr
    assert "Traceback" not in r.stderr


def test_item1_control_retro_due_with_a_decisions_path_in_dot_factory_still_works(
    tmp_path: Path,
) -> None:
    w = World(tmp_path)
    w.set_profile("", decisions=".factory/DECISIONS.md")
    w.close_issues(20, ago(0))
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "due: no retro has run yet" in r.stdout, r.stdout


# --- item 2: a profile problem line never echoes an absolute profile path ---


def bad_world(tmp_path: Path) -> World:
    w = World(tmp_path)
    (w.cwd / ".factory" / "factory.yaml").write_text(
        'methodology: "0.1"\nbogus_key: 1\n', encoding="utf-8"
    )
    return w


def test_item2_control_the_relative_profile_is_named_as_given(tmp_path: Path) -> None:
    w = bad_world(tmp_path)
    r = run_in(w, w.cwd, "--profile", PROFILE_REL)
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert PROFILE_REL in slashes(r.stderr), r.stderr
    assert "bogus_key" in r.stderr, r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr


def test_item2_an_absolute_profile_argument_is_named_relative_to_the_root(tmp_path: Path) -> None:
    w = bad_world(tmp_path)
    given = str(w.cwd / ".factory" / "factory.yaml")
    r = run_in(w, w.cwd, "--profile", given)
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert PROFILE_REL in slashes(r.stderr), r.stderr
    assert "bogus_key" in r.stderr, r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr
    assert given not in r.stderr and slashes(given) not in slashes(r.stderr), r.stderr


def test_item2_a_profile_given_from_inside_dot_factory_is_named_from_the_root(
    tmp_path: Path,
) -> None:
    w = bad_world(tmp_path)
    r = run_in(w, w.cwd / ".factory", "--profile", "factory.yaml")
    assert r.returncode == 4, r.stdout + r.stderr
    assert PROFILE_REL in slashes(r.stderr), r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr


def test_item2_an_absolute_profile_in_a_folder_of_the_root_is_named_relative(
    tmp_path: Path,
) -> None:
    w = bad_world(tmp_path)
    (w.cwd / "sub").mkdir()
    (w.cwd / "sub" / "p.yaml").write_text('methodology: "0.1"\nbogus_key: 1\n', encoding="utf-8")
    r = run_in(w, w.cwd, "--profile", str(w.cwd / "sub" / "p.yaml"))
    assert r.returncode == 4, r.stdout + r.stderr
    assert "sub/p.yaml" in slashes(r.stderr), r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr


@pytest.mark.parametrize("how", ["absolute", "relative-climbing"])
def test_item2_a_profile_outside_the_root_is_named_by_its_file_name_only(
    tmp_path: Path, how: str
) -> None:
    w = bad_world(tmp_path)
    elsewhere = w.base / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "other.yaml").write_text('methodology: "0.1"\nbogus_key: 1\n', encoding="utf-8")
    given = str(elsewhere / "other.yaml") if how == "absolute" else "../elsewhere/other.yaml"
    r = run_in(w, w.cwd, "--profile", given)
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert "other.yaml" in r.stderr, r.stderr
    assert "bogus_key" in r.stderr, r.stderr
    assert "elsewhere" not in r.stderr, r.stderr
    assert ".." not in slashes(r.stderr).replace("...", ""), r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr


# --- item 3: the skill says the README is committed in that repository's own clone ---


def says_readme_is_committed_in_the_own_clone(rule: str) -> bool:
    """From the first README.md on, the rule names the repository's own clone, the default
    branch, and that it is one per repository (also a second one)."""
    m = re.search(r"README\.md(.*)", rule, re.S)
    if not m:
        return False
    tail = m.group(0)
    return bool(
        re.search(r"\bcommit\w*", tail, re.I)
        and re.search(r"\bown\s+clone\b", tail, re.I)
        and re.search(r"\bdefault\s+branch\b", tail, re.I)
        and re.search(
            r"\b(second|other|each|every|per|one\s+per)\s+(other\s+)?repositor", tail, re.I
        )
    )


SAMPLE = (
    "Run `factory-tools retro due --repo <repo>` from that repository's own clone. When the "
    "retros folder holds nothing, write today's date into `README.md` there first; that README.md "
    "is written and committed in that repository's own clone, on its default branch, one per "
    "repository, also for a second repository, and pushed together with the pass's state update."
)


def test_item3_the_check_accepts_a_correct_rule_and_rejects_each_mutation() -> None:
    assert says_readme_is_committed_in_the_own_clone(SAMPLE)
    for cut in ["own clone", "default branch", "one per repository, also for a second repository"]:
        assert not says_readme_is_committed_in_the_own_clone(SAMPLE.replace(cut, "x")), cut
    assert not says_readme_is_committed_in_the_own_clone(SAMPLE.replace("committed", "kept"))


def test_item3_skill_says_the_readme_is_committed_in_the_repositorys_own_clone() -> None:
    rule = retro_rule(SKILL)
    assert says_readme_is_committed_in_the_own_clone(rule), (
        "the orient retro rule must say that the retros README.md is written and committed in "
        "that repository's own clone, on its default branch, one per repository, also for a "
        "second repository (D142 (3), D160 item 3)"
    )


# --- item 4: the UTC date of a whole closedAt timestamp decides at the since boundary ---
# run_raw: the complete report is dated ago(10), so `since` is ago(10); today is ago(8).

SINCE = ago(10)


def issue(n: int, closed: str) -> str:
    return f'{{"number": {n}, "closedAt": "{closed}"}}'


def run_closed(tmp_path: Path, *closed: str) -> tuple[int, str, str]:
    entries = [issue(i, c) for i, c in enumerate(closed, 1)]
    r, _ = run_raw(tmp_path, "[" + ",".join(entries) + "]", ago(8))
    assert "Traceback" not in r.stderr, r.stderr
    return r.returncode, r.stdout, r.stderr


def counted(stdout: str) -> int:
    m = re.search(r"\b(\d+) issues closed\b", stdout)
    assert m, stdout
    return int(m.group(1))


def test_item4_a_timestamp_whose_utc_date_is_since_is_counted(tmp_path: Path) -> None:
    code, out, err = run_closed(tmp_path, iso(SINCE) + "T00:00:00Z")
    assert code == 1, out + err
    assert counted(out) == 1, out


def test_item4_a_timestamp_with_a_local_date_on_since_but_a_utc_date_before_is_not_counted(
    tmp_path: Path,
) -> None:
    code, out, err = run_closed(tmp_path, iso(SINCE) + "T00:30:00+02:00")
    assert code == 1, out + err
    assert counted(out) == 0, out


def test_item4_a_timestamp_with_a_local_date_before_since_but_a_utc_date_on_since_is_counted(
    tmp_path: Path,
) -> None:
    before = date.fromordinal(SINCE.toordinal() - 1)
    code, out, err = run_closed(tmp_path, iso(before) + "T23:30:00-05:00")
    assert code == 1, out + err
    assert counted(out) == 1, out


def test_item4_the_boundary_cases_together_count_only_the_utc_dates_on_or_after_since(
    tmp_path: Path,
) -> None:
    before = date.fromordinal(SINCE.toordinal() - 1)
    code, out, err = run_closed(
        tmp_path,
        iso(SINCE) + "T00:00:00Z",  # counted
        iso(SINCE) + "T00:30:00+02:00",  # UTC date is the day before: not counted
        iso(before) + "T23:59:59Z",  # not counted
        iso(before) + "T23:30:00-05:00",  # UTC date is since: counted
    )
    assert code == 1, out + err
    assert counted(out) == 2, out


def test_exam_paths_exist() -> None:
    assert (ROOT / "src" / "factory_tools" / "retro.py").is_file()
