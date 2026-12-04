"""Exam for #218: follow-ups of `factory-tools retro due` (review of #216, issue #168).

Contract chosen here, from the issue and docs/tools.md (`retro due` is read-only; the only `gh`
call is `issue list -R`; exit 0 due, 1 not due, 4 no verdict with the reason on stderr):

1. The start date is committed. The orient rule of the methodology skill (and its OpenCode copy)
   that runs `factory-tools retro due` says the retros `README.md` is committed and pushed with
   the pass's state update, so every clone shares one start date.
2. A README without a date. `retro due` stays a read-only check, so it must not write the date
   into the README (that would break the documented "writes nothing"). The alternative of the
   issue is pinned instead: exit 4, nothing on stdout, a reason line on stderr that names the
   README and the missing date, and the orient rule says the exit 4 reason goes into the orient
   progress detail, so the stop is never silent.
3. Root resolution. `--profile factory.yaml` given from inside `.factory/` takes the parent of
   `.factory` as the repository root, the same verdict as `--profile .factory/factory.yaml`
   from the root.
4. A reply of `gh` that is valid JSON but not a list (an object, `null`, a string, a number) is
   no verdict: exit 4, a reason on stderr, no traceback, nothing on stdout, never "not due".
"""

import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE
from test_issue_168_retro_due import RETROS, TODAY, World, ago, iso, rules

RAW_FAKE = Path(__file__).resolve().parent / "fake_gh_raw.py"
SKILLS = {
    "plugin": ROOT / "plugin" / "skills" / "factory" / "SKILL.md",
    "opencode": ROOT / "plugin" / "opencode" / ".opencode" / "skills" / "factory" / "SKILL.md",
}


def retro_rule(path: Path) -> str:
    assert path.is_file(), f"missing {path}"
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^## 0 -.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, f"no section '## 0 -' (orient) in {path}"
    found = [r for r in rules(m.group(0)) if "factory-tools retro due" in r]
    assert found, "the orient section has no rule that runs `factory-tools retro due`"
    return " ".join(found[0].split())


def commits_readme_with_state(rule: str) -> bool:
    """The rule says the retros README.md is committed and pushed with the state update."""
    return bool(
        re.search(r"README\.md.{0,200}\bcommit\w*", rule, re.I)
        and re.search(r"\bcommit\w*.{0,200}\bstate\b", rule, re.I)
        and re.search(r"\bpush\w*", rule, re.I)
    )


def carries_exit_4_reason_into_progress(rule: str) -> bool:
    """The rule says the reason of exit 4 (no verdict) goes into the orient progress detail."""
    return bool(
        re.search(r"\b4\b", rule)
        and re.search(r"\breason\b", rule, re.I)
        and re.search(r"progress[^.;]{0,80}detail|detail[^.;]{0,80}progress", rule, re.I)
    )


SAMPLE = (
    "- Run `factory-tools retro due --repo <repo>`; exit 4 is no verdict, its reason goes into "
    "the progress detail. Write the date into README.md, which is committed and pushed with the "
    "state update."
)


def test_the_rule_checks_accept_a_correct_rule_and_reject_mutations() -> None:
    flat = " ".join(SAMPLE.split())
    assert commits_readme_with_state(flat)
    assert carries_exit_4_reason_into_progress(flat)
    assert not commits_readme_with_state(flat.replace("committed", "kept"))
    assert not commits_readme_with_state(flat.replace("pushed", "left"))
    assert not commits_readme_with_state(flat.replace("README.md", "the file"))
    assert not carries_exit_4_reason_into_progress(flat.replace("progress detail", "log"))
    assert not carries_exit_4_reason_into_progress(flat.replace("reason", "word"))


@pytest.mark.parametrize("which", sorted(SKILLS))
def test_item1_skill_commits_and_pushes_the_retros_readme_with_the_state_update(
    which: str,
) -> None:
    rule = retro_rule(SKILLS[which])
    assert commits_readme_with_state(rule), (
        "the orient retro rule must say the retros README.md is committed and pushed with the "
        "pass's state update"
    )


@pytest.mark.parametrize("which", sorted(SKILLS))
def test_item2_skill_carries_the_exit_4_reason_into_the_progress_detail(which: str) -> None:
    rule = retro_rule(SKILLS[which])
    assert carries_exit_4_reason_into_progress(rule), (
        "the orient retro rule must say that the reason of exit 4 goes into the orient progress "
        "detail"
    )


def dateless(tmp_path: Path) -> World:
    w = World(tmp_path)
    folder = w.cwd / RETROS
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("# Retros\n\nNo date here yet.\n", encoding="utf-8")
    w.close_issues(20, ago(0))
    return w


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_item2_a_readme_without_a_date_is_no_verdict_naming_readme_and_the_missing_date(
    tmp_path: Path,
) -> None:
    w = dateless(tmp_path)
    r = w.due()
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    reason = r.stderr.lower()
    assert "readme" in reason and "date" in reason, r.stderr
    assert "traceback" not in reason


def test_item2_retro_due_stays_read_only_for_a_readme_without_a_date(tmp_path: Path) -> None:
    w = dateless(tmp_path)
    before = snapshot(w.cwd)
    w.due()
    assert snapshot(w.cwd) == before, "retro due must not write the date or anything else"


# --- item 3: root resolution ---


def with_report(tmp_path: Path) -> World:
    w = World(tmp_path)
    w.report(ago(1))  # complete retro yesterday, in <root>/docs/factory/retros
    w.close_issues(2, ago(0))
    return w


def run_in(w: World, cwd: Path, *argv: str) -> subprocess.CompletedProcess[str]:
    e = env({"FAKE_GH_STATE": str(w.state_path), "HOME": str(w.home), "USERPROFILE": str(w.home)})
    e["PYTHONPATH"] = str(w.site) + os.pathsep + e["PYTHONPATH"]
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "due", "--repo", "Shashkist/factory",
         "--today", iso(TODAY), *argv],
        cwd=cwd, env=e, capture_output=True, text=True, timeout=120,
    )  # fmt: skip


def test_item3_a_relative_profile_from_inside_dot_factory_takes_the_repository_root(
    tmp_path: Path,
) -> None:
    w = with_report(tmp_path)
    from_root = run_in(w, w.cwd, "--profile", ".factory/factory.yaml")
    assert from_root.returncode == 1, from_root.stdout + from_root.stderr
    inside = run_in(w, w.cwd / ".factory", "--profile", "factory.yaml")
    assert inside.returncode == from_root.returncode, inside.stdout + inside.stderr
    assert inside.stdout == from_root.stdout, inside.stdout
    assert "no retro has run yet" not in inside.stdout


# --- item 4: a reply of gh that is not a list ---


def raw_world(tmp_path: Path, reply: str) -> tuple[World, Path, Path]:
    w = World(tmp_path)
    w.report(ago(10))  # complete report: the clock needs gh
    raw = tmp_path / "raw.txt"
    raw.write_text(reply, encoding="utf-8")
    calls = tmp_path / "calls.txt"
    (w.site / "sitecustomize.py").write_text(
        SITECUSTOMIZE.format(fake=str(RAW_FAKE)), encoding="utf-8"
    )
    return w, raw, calls


@pytest.mark.parametrize(
    "reply",
    ['{"message": "API rate limit exceeded"}', "{}", "null", '"oops"', "42", "true"],
    ids=["object", "empty-object", "null", "string", "number", "bool"],
)
def test_item4_a_non_list_reply_of_gh_is_no_verdict(tmp_path: Path, reply: str) -> None:
    w, raw, calls = raw_world(tmp_path, reply)
    e = env(
        {
            "FAKE_GH_RAW": str(raw),
            "FAKE_GH_CALLS": str(calls),
            "HOME": str(w.home),
            "USERPROFILE": str(w.home),
        }
    )
    e["PYTHONPATH"] = str(w.site) + os.pathsep + e["PYTHONPATH"]
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "due", "--repo", "Shashkist/factory",
         "--today", iso(TODAY)],
        cwd=w.cwd, env=e, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert calls.is_file(), "gh was never asked"
    assert r.returncode == 4, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert r.stderr.strip() and not r.stdout.strip(), (r.stdout, r.stderr)
    assert "not due" not in (r.stdout + r.stderr).lower()


def test_item4_an_empty_list_is_still_a_verdict(tmp_path: Path) -> None:
    w, raw, calls = raw_world(tmp_path, "[]")
    e = env(
        {
            "FAKE_GH_RAW": str(raw),
            "FAKE_GH_CALLS": str(calls),
            "HOME": str(w.home),
            "USERPROFILE": str(w.home),
        }
    )
    e["PYTHONPATH"] = str(w.site) + os.pathsep + e["PYTHONPATH"]
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "due", "--repo", "Shashkist/factory",
         "--today", iso(ago(8))],
        cwd=w.cwd, env=e, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 1, r.stdout + r.stderr
    assert "not due" in r.stdout.lower()


# --- review round 1 of #337: a list whose entries are not issues ---


def run_raw(
    tmp_path: Path, reply: str, today: date
) -> tuple[subprocess.CompletedProcess[str], Path]:
    w, raw, calls = raw_world(tmp_path, reply)
    e = env(
        {
            "FAKE_GH_RAW": str(raw),
            "FAKE_GH_CALLS": str(calls),
            "HOME": str(w.home),
            "USERPROFILE": str(w.home),
        }
    )
    e["PYTHONPATH"] = str(w.site) + os.pathsep + e["PYTHONPATH"]
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "due", "--repo", "Shashkist/factory",
         "--today", iso(today)],
        cwd=w.cwd, env=e, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    return r, calls


GOOD = '{"number": 1, "closedAt": "' + iso(ago(9)) + 'T10:00:00Z"}'


@pytest.mark.parametrize(
    "reply",
    [
        "[1, 2, 3]",
        '[{"number": 1}, {"number": 2}]',
        '[{"number": 1, "closedAt": null}]',
        '[{"number": 1, "closedAt": 5}]',
        "[" + GOOD + ', {"number": 2}]',
    ],
    ids=["ints", "no-closedAt", "null-closedAt", "int-closedAt", "one-good-one-bad"],
)
def test_item4_a_list_of_entries_that_are_not_issues_is_no_verdict(
    tmp_path: Path, reply: str
) -> None:
    r, calls = run_raw(tmp_path, reply, TODAY)
    assert calls.is_file(), "gh was never asked"
    assert r.returncode == 4, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert r.stderr.strip(), "the reason must be on stderr"
    out = r.stdout.lower()
    assert "due" not in out, r.stdout
    assert not r.stdout.strip(), r.stdout


def test_item4_a_list_of_valid_issues_still_gives_its_verdict(tmp_path: Path) -> None:
    # retro 10 days ago, the only issue closed before it, today 8 days ago: not due
    r, _ = run_raw(tmp_path, "[" + GOOD + "]", ago(8))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "not due" in r.stdout.lower()
    assert "Traceback" not in r.stderr
