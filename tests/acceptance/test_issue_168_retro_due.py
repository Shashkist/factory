"""Exam for #168: the retro trigger, the `retro` profile key and `factory-tools retro due`.

Spec: section 20 (Cadence). A retro is due per repository after 15 closed issues or 3 days since
the last retro, whichever comes first. The profile key `retro: {every_issues, every_days}` changes
both numbers; `retro: off` turns the trigger off.

Contract chosen here (the issue leaves the shapes open):

Profile key. `retro` is a mapping with the optional keys `every_issues` and `every_days`, each a
positive integer (not a bool, string or float), or the switch `off` (YAML reads an unquoted `off`
as false; the quoted string "off" is also accepted). Anything else (an unknown sub-key, a wrong
type, `on`, a list, a number) fails `profile check` with exit 1 and a line `retro...: <message>`
naming the key path, as the other keys do.

Command. `factory-tools retro due --repo owner/name [--profile PATH] [--today YYYY-MM-DD]`, run in
the checkout (the working directory). The profile defaults to `.factory/factory.yaml` there; a
missing profile means the defaults. `--today` replaces the clock so the cases are stable.
Exit 0 = due, 1 = not due; stdout is one or more lines saying why, with the counts as numbers
(closed issues since the last retro, whole days since it). Exit 4 = no verdict (gh failed), the
reason on stderr, nothing on stdout. The only `gh` call allowed is `issue list`, with -R.

"Since the last retro" is measured from FILES, never git history (CI checks out with depth 1):
- the retros folder is `<folder of the profile's owner_files.decisions>/retros/`, so
  `docs/factory/retros/` with this repository's decisions file and `.factory/retros/` when the
  profile names none (spec section 20, Outputs and D68 point 7);
- the last retro is the newest report whose header says `status: complete` (spec section 20,
  Cadence). Newest means the date in the file name (`<date>.md`, then `<date>-2.md`, `-3`);
  reports marked `status: unfinished` do not start the clock. Header = the first 15 lines;
- days since = `--today` minus the date in that file name, in whole days; closed issues since =
  issues of the repository closed on a later calendar day than that date (their `closedAt`);
- with no complete report, the clock starts at the start date held in `<retros folder>/README.md`
  (spec: the first pass writes it; the first YYYY-MM-DD in that file); with neither file, no retro
  has ever run and the retro is due at once (the issue, criterion 2);
- a newest report marked `status: unfinished` makes the retro due (the next pass resumes it before
  any new claim, spec section 20) and the reason says unfinished;
- the same day is not tested (the boundary is open on purpose).

Skill. Step 0 of `plugin/skills/factory/SKILL.md` has a rule that names `factory-tools retro due`
and `/factory:retro`, says in-flight work finishes first and that the retro takes the place of the
new claim.
"""

import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE

FAKE = Path(__file__).resolve().parent / "fake_gh_retro.py"
SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"
REPO = "Shashkist/factory"
TODAY = date(2026, 12, 1)
RETROS = Path("docs") / "factory" / "retros"


def iso(d: date) -> str:
    return d.isoformat()


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


class World:
    def __init__(self, base: Path, profile: str | None = "owner") -> None:
        self.base = base
        self.cwd = base / "work"
        (self.cwd / ".factory").mkdir(parents=True)
        self.home = base / "home"
        self.home.mkdir()
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        self.state_path = base / "state.json"
        self.issues: list[dict[str, Any]] = []
        self.write_state()
        if profile == "owner":
            self.set_profile("")
        elif profile is not None:
            self.set_profile(profile)

    def set_profile(self, extra: str, decisions: str | None = "docs/factory/DECISIONS.md") -> None:
        text = 'methodology: "0.1"\n'
        if decisions:
            text += f"owner_files:\n  decisions: {decisions}\n  owner: docs/factory/OWNER.md\n"
        (self.cwd / ".factory" / "factory.yaml").write_text(text + extra, encoding="utf-8")

    def write_state(self, repos: dict[str, Any] | None = None) -> None:
        data = {"calls": [], "repos": repos or {REPO: {"issues": self.issues}}}
        self.state_path.write_text(json.dumps(data), encoding="utf-8")

    def close_issues(self, count: int, on: date) -> None:
        start = len(self.issues) + 1
        for n in range(start, start + count):
            self.issues.append({"number": n, "state": "closed", "closedAt": iso(on) + "T10:00:00Z"})
        self.write_state()

    def open_issue(self) -> None:
        self.issues.append({"number": len(self.issues) + 1, "state": "open", "closedAt": None})
        self.write_state()

    def report(self, on: date, status: str = "complete", suffix: str = "") -> None:
        folder = self.cwd / RETROS
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{iso(on)}{suffix}.md").write_text(
            f"# Retro {iso(on)}\n\nstatus: {status}\n\n## 1. Previous retro actions\n",
            encoding="utf-8",
        )

    def calls(self) -> list[list[str]]:
        calls: list[list[str]] = json.loads(self.state_path.read_text(encoding="utf-8"))["calls"]
        return calls

    def run(self, *argv: str, repo: str | None = REPO) -> subprocess.CompletedProcess[str]:
        e = env(
            {
                "FAKE_GH_STATE": str(self.state_path),
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        cmd = [sys.executable, "-m", "factory_tools", *argv]
        return subprocess.run(
            cmd + (["--repo", repo] if repo else []),
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def due(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return self.run("retro", "due", "--today", iso(TODAY), *extra)


def numbers(text: str) -> list[int]:
    return [int(x) for x in re.findall(r"(?<![\w.-])\d+(?![\w-])", text)]


# --- criterion 1: the profile check ---


def check(tmp_path: Path, retro_yaml: str) -> subprocess.CompletedProcess[str]:
    w = World(tmp_path, profile="")
    w.set_profile(retro_yaml)
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check"],
        cwd=w.cwd,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize(
    "retro_yaml",
    [
        "retro:\n  every_issues: 15\n  every_days: 3\n",
        "retro:\n  every_issues: 4\n",
        "retro:\n  every_days: 10\n",
        "retro: {}\n",
        "retro: off\n",
        'retro: "off"\n',
        "",
    ],
    ids=["both", "issues-only", "days-only", "empty-mapping", "off", "off-quoted", "no-key"],
)
def test_profile_check_accepts_the_retro_key(tmp_path: Path, retro_yaml: str) -> None:
    r = check(tmp_path, retro_yaml)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "ok"


def test_profile_check_refuses_an_unknown_retro_sub_key(tmp_path: Path) -> None:
    r = check(tmp_path, "retro:\n  every_issues: 15\n  every_hours: 3\n")
    assert r.returncode == 1, r.stdout + r.stderr
    assert [
        ln for ln in r.stdout.splitlines() if "retro.every_hours" in ln and "unknown key" in ln
    ], r.stdout
    assert "ok" not in r.stdout.splitlines()


@pytest.mark.parametrize(
    "retro_yaml,path",
    [
        ('retro:\n  every_issues: "15"\n', "retro.every_issues"),
        ("retro:\n  every_days: 2.5\n", "retro.every_days"),
        ("retro:\n  every_issues: 0\n", "retro.every_issues"),
        ("retro:\n  every_days: -3\n", "retro.every_days"),
        ("retro:\n  every_issues: true\n", "retro.every_issues"),
        ("retro:\n  every_days: [3]\n", "retro.every_days"),
        ("retro: on\n", "retro"),
        ('retro: "weekly"\n', "retro"),
        ("retro: 15\n", "retro"),
        ("retro:\n  - every_issues\n", "retro"),
    ],
    ids=[
        "string-number",
        "float",
        "zero",
        "negative",
        "bool",
        "list-value",
        "on",
        "other-string",
        "number",
        "list",
    ],
)
def test_profile_check_refuses_a_wrong_type_in_the_retro_key(
    tmp_path: Path, retro_yaml: str, path: str
) -> None:
    r = check(tmp_path, retro_yaml)
    assert r.returncode == 1, r.stdout + r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith(path + ":")]
    assert lines, r.stdout
    assert not any("unknown key" in ln for ln in lines), "the key is known; its value is wrong"
    assert "ok" not in r.stdout.splitlines()


# --- criterion 2: `factory-tools retro due` ---


def test_retro_due_is_a_factory_tools_command_with_repo(tmp_path: Path) -> None:
    w = World(tmp_path)
    r = w.run("retro", "due", "--help", repo=None)
    assert r.returncode == 0, r.stderr
    assert "--repo" in r.stdout
    top = subprocess.run(
        [sys.executable, "-m", "factory_tools", "--help"],
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "retro" in top.stdout


def test_due_after_the_default_15_closed_issues(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(1))
    w.close_issues(15, ago(0))
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert 15 in numbers(r.stdout), r.stdout


def test_not_due_with_14_closed_issues_one_day_after_the_retro(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(1))
    w.close_issues(14, ago(0))
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stdout.strip(), "the reason must be printed also when not due"
    assert 14 in numbers(r.stdout) and 1 in numbers(r.stdout), r.stdout


def test_due_after_the_default_3_days_with_few_closed_issues(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(3))
    w.close_issues(2, ago(1))
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert 3 in numbers(r.stdout) and 2 in numbers(r.stdout), r.stdout


def test_not_due_with_2_days_and_6_closed_issues(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(2))
    w.close_issues(6, ago(1))
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr
    assert 6 in numbers(r.stdout) and 2 in numbers(r.stdout), r.stdout


def test_whichever_comes_first_issues_win_before_the_days(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(2))
    w.close_issues(20, ago(1))
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert 20 in numbers(r.stdout), r.stdout


def test_only_issues_closed_after_the_retro_count(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(2))
    w.close_issues(30, ago(9))  # closed before the retro: they belong to the last period
    w.close_issues(3, ago(1))
    w.open_issue()  # an open issue is not a close
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr
    assert 3 in numbers(r.stdout) and 30 not in numbers(r.stdout), r.stdout


def test_the_newest_complete_report_sets_the_clock(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(20))
    w.report(ago(1))
    w.report(ago(10), suffix="-2")
    w.close_issues(5, ago(0))
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr
    assert 1 in numbers(r.stdout), r.stdout


def test_a_second_report_on_the_same_day_is_newer_than_the_first(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(5))
    w.report(ago(1), suffix="-2")
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr


def test_an_unfinished_newest_report_makes_the_retro_due_to_resume(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(2))
    w.report(ago(1), status="unfinished")
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "unfinished" in r.stdout.lower(), r.stdout


def test_due_when_no_retro_exists_yet(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.close_issues(1, ago(1))
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip()


def test_due_when_the_retros_folder_has_no_report_yet_only_other_files(tmp_path: Path) -> None:
    w = World(tmp_path)
    folder = w.cwd / RETROS
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("not a report", encoding="utf-8")
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr


def test_without_a_complete_report_the_readme_start_date_starts_the_clock(tmp_path: Path) -> None:
    w = World(tmp_path)
    folder = w.cwd / RETROS
    folder.mkdir(parents=True)
    (folder / "README.md").write_text(f"# Retros\n\nStarted: {iso(ago(1))}\n", encoding="utf-8")
    w.close_issues(5, ago(0))
    quiet = w.due()
    assert quiet.returncode == 1, quiet.stdout + quiet.stderr
    w.close_issues(10, ago(0))
    busy = w.due()
    assert busy.returncode == 0, busy.stdout + busy.stderr
    assert 15 in numbers(busy.stdout), busy.stdout
    (folder / "README.md").write_text(f"# Retros\n\nStarted: {iso(ago(4))}\n", encoding="utf-8")
    w.issues.clear()
    w.write_state()
    old = w.due()
    assert old.returncode == 0, old.stdout + old.stderr
    assert 4 in numbers(old.stdout), old.stdout


def test_a_profile_can_lower_both_numbers(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_profile("retro:\n  every_issues: 4\n  every_days: 10\n")
    w.report(ago(2))
    w.close_issues(3, ago(1))
    assert w.due().returncode == 1
    w.close_issues(1, ago(1))
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert 4 in numbers(r.stdout), r.stdout


def test_a_profile_can_raise_both_numbers(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_profile("retro:\n  every_issues: 40\n  every_days: 10\n")
    w.report(ago(9))
    w.close_issues(20, ago(1))
    assert w.due().returncode == 1
    w.report(ago(10), suffix="-2")  # older than the newest report: changes nothing
    assert w.due().returncode == 1
    w2 = World(tmp_path / "second")
    w2.set_profile("retro:\n  every_issues: 40\n  every_days: 10\n")
    w2.report(ago(10))
    r = w2.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert 10 in numbers(r.stdout), r.stdout


def test_each_sub_key_is_optional_and_the_other_keeps_its_default(tmp_path: Path) -> None:
    only_issues = World(tmp_path / "a")
    only_issues.set_profile("retro:\n  every_issues: 40\n")
    only_issues.report(ago(3))  # the default 3 days still apply
    assert only_issues.due().returncode == 0
    only_days = World(tmp_path / "b")
    only_days.set_profile("retro:\n  every_days: 30\n")
    only_days.report(ago(1))
    only_days.close_issues(15, ago(0))  # the default 15 closes still apply
    assert only_days.due().returncode == 0
    quiet = World(tmp_path / "c")
    quiet.set_profile("retro: {}\n")
    quiet.report(ago(2))
    quiet.close_issues(14, ago(1))
    assert quiet.due().returncode == 1


def test_retro_off_is_never_due(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_profile("retro: off\n")
    w.report(ago(40))
    w.close_issues(100, ago(1))
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr
    assert "off" in r.stdout.lower(), r.stdout
    bare = World(tmp_path / "bare")
    bare.set_profile("retro: off\n")
    assert bare.due().returncode == 1, "off is never due, not even with no retro yet"


def test_a_missing_profile_means_the_defaults(tmp_path: Path) -> None:
    w = World(tmp_path, profile=None)
    w.close_issues(15, ago(0))
    # no profile: the reports sit beside .factory/DECISIONS.md, the documented default
    folder = w.cwd / ".factory" / "retros"
    folder.mkdir(parents=True)
    (folder / f"{iso(ago(1))}.md").write_text("status: complete\n", encoding="utf-8")
    r = w.due()
    assert r.returncode == 0, r.stdout + r.stderr
    assert 15 in numbers(r.stdout), r.stdout


def test_the_retros_folder_sits_beside_the_decisions_file(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.set_profile("", decisions=".factory/DECISIONS.md")
    folder = w.cwd / ".factory" / "retros"
    folder.mkdir(parents=True)
    (folder / f"{iso(ago(1))}.md").write_text("status: complete\n", encoding="utf-8")
    w.close_issues(2, ago(0))
    r = w.due()
    assert r.returncode == 1, "a report in docs/factory/retros is not where this profile looks"
    other = World(tmp_path / "other")  # decisions file in docs/factory
    (other.cwd / ".factory" / "retros").mkdir(parents=True)
    ((other.cwd / ".factory" / "retros") / f"{iso(ago(1))}.md").write_text(
        "status: complete\n", encoding="utf-8"
    )
    assert other.due().returncode == 0, "no report in docs/factory/retros: due at once"


def test_the_reason_names_both_counts(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(2))
    w.close_issues(9, ago(1))
    r = w.due()
    assert r.returncode == 1
    n = numbers(r.stdout)
    assert 9 in n and 2 in n, r.stdout
    assert re.search(r"closed", r.stdout, re.IGNORECASE) and re.search(
        r"day", r.stdout, re.IGNORECASE
    ), r.stdout


def test_due_asks_gh_only_for_the_issue_list_of_the_named_repository(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(1))
    w.close_issues(2, ago(0))
    r = w.due()
    assert r.returncode == 1, r.stdout + r.stderr
    calls = w.calls()
    assert calls, "the closed issues must come from gh"
    for call in calls:
        assert call[:2] == ["issue", "list"], call
        assert "-R" in call or "--repo" in call, call
        assert REPO in call, call


def test_gh_failing_gives_no_verdict_exit_4_not_due(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.report(ago(1))
    r = w.run("retro", "due", "--today", iso(TODAY), repo="Nobody/nothing")
    assert r.returncode == 4, r.stdout + r.stderr
    assert r.stderr.strip() and not r.stdout.strip()


def test_the_command_writes_nothing(tmp_path: Path) -> None:
    w = World(tmp_path)
    w.close_issues(20, ago(0))
    before = sorted(p.relative_to(w.cwd).as_posix() for p in w.cwd.rglob("*"))
    assert w.due().returncode == 0
    after = sorted(p.relative_to(w.cwd).as_posix() for p in w.cwd.rglob("*"))
    assert before == after


# --- criterion 3: the skill text ---


def orient() -> str:
    assert SKILL.is_file(), "missing plugin/skills/factory/SKILL.md"
    text = SKILL.read_text(encoding="utf-8")
    m = re.search(r"^## 0 -.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, "no section '## 0 -' (orient) in the skill"
    return m.group(0)


def rules(section: str) -> list[str]:
    """The rules of a section: a bullet with its continuation lines, or a paragraph."""
    return [p for p in re.split(r"\n\s*\n|\n(?=[-*] )", section) if p.strip()]


def says_retro_replaces_the_claim(rule: str) -> bool:
    """One rule that: names `factory-tools retro due` and `/factory:retro`; says the in-flight
    work finishes before the retro runs; and says the retro takes the place of a new claim."""
    flat = " ".join(rule.split())
    if "factory-tools retro due" not in flat:
        return False
    run = re.search(r"/factory:retro", flat)
    finish = re.search(
        r"\bfinish\w*\b[^.;]{0,60}in[- ]flight|in[- ]flight[^.;]{0,60}\bfinish", flat, re.I
    )
    if not run or not finish or finish.start() > run.start():
        return False
    return bool(
        re.search(
            r"instead of[^.;]{0,40}\bnew claim|\breplaces?\b[^.;]{0,40}\bnew claim", flat, re.I
        )
    ) and bool(re.search(r"\bdue\b", flat, re.I))


def holds(section: str) -> bool:
    return any(says_retro_replaces_the_claim(r) for r in rules(section))


SAMPLE = (
    "- Run `factory-tools retro due --repo <repo>` at every pass. When a retro is due, finish the "
    "in-flight work first, then run `/factory:retro` instead of a new claim."
)


def mutations(rule: str) -> dict[str, str]:
    flat = " ".join(rule.split())
    return {
        "not instead of the claim": re.sub(r"instead of", "in addition to", flat, flags=re.I),
        "abandons the in-flight work": re.sub(r"\bfinish\w*", "abandon", flat, count=1, flags=re.I),
        "another command": flat.replace("/factory:retro", "/factory:lessons"),
        "no due check": flat.replace("factory-tools retro due", "factory-tools status"),
        "retro before the finish": "/factory:retro first. "
        + flat.replace("/factory:retro", "the retro"),
    }


def test_the_skill_check_accepts_a_correct_rule_and_rejects_every_mutation_of_it() -> None:
    assert says_retro_replaces_the_claim(SAMPLE)
    for name, bad in mutations(SAMPLE).items():
        assert bad != " ".join(SAMPLE.split()), name
        assert not says_retro_replaces_the_claim(bad), name


def test_skill_orient_runs_retro_due_and_runs_the_retro_instead_of_a_new_claim() -> None:
    s = orient()
    assert holds(s), (
        "step 0 must say: run `factory-tools retro due`; when due, finish the in-flight work, "
        "then run `/factory:retro` instead of a new claim"
    )
    assert "factory-tools retro due --repo" in s, "orient does not show the command with --repo"


def test_mutation_deleting_the_retro_rule_from_the_skill_fails_the_check() -> None:
    s = orient()
    kept = [r for r in rules(s) if not says_retro_replaces_the_claim(r)]
    assert len(kept) < len(rules(s)), "the skill has no retro rule to delete"
    assert not holds("\n\n".join(kept))


def test_mutation_reversing_the_retro_rule_of_the_skill_fails_the_check() -> None:
    s = orient()
    rule = next((r for r in rules(s) if says_retro_replaces_the_claim(r)), None)
    assert rule is not None, "the skill has no retro rule to reverse"
    for name, bad in mutations(rule).items():
        assert not says_retro_replaces_the_claim(bad), name
