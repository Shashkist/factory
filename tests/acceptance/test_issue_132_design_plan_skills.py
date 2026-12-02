"""Exam for #132: the `design` and `plan` plugin skills (v0.5 self-serve kit).

Files: `plugin/skills/design/SKILL.md` and `plugin/skills/plan/SKILL.md`, shaped like
`plugin/skills/factory/SKILL.md`: YAML frontmatter with `name` (the folder name) and a
`description` holding a "Use when" trigger, then one `# ` title and at least three `## ` sections.
`docs/methodology.md` has a heading naming each skill. `factory-tools export --agent opencode`
carries both (`.opencode/skills/<name>/SKILL.md`, `.opencode/commands/factory-<name>.md`); the
export globs the skills, so this holds once the files exist, and is checked here end to end.

Contracts the plan skill must meet (the exam reads them from the skill, never from prose):
  template  the FIRST fenced code block of `plan/SKILL.md` whose info string contains the word
            `issue-template` (for example ```` ```markdown issue-template ````) is the issue body
            template. It has a goal part and a testable acceptance criteria part (the words
            "goal" and "acceptance criteria", case-insensitive) whose criteria are a checkbox
            list (`- [ ] ...` lines, anywhere in the template, at least one of them after the
            line naming "acceptance criteria" and before the dependency line) and exactly one
            dependency line that starts (after optional list or
            bold marks) with `Depends on`, followed by a placeholder. The exam replaces that
            whole line with `Depends on #n, #m` or `Depends on none`, and fills nothing else.
  labels    the skill's `gh issue create` example shows `--label` options. Together they name
            `status:ready`, one `priority:p<k>` label (the exam swaps the priority per issue)
            and a `type:...` label.
  size      the skill states the one-PR limit of about 400 lines (the number 400 and "one PR").
  creation  issues are created with `gh issue create`; the skill reads `docs/design.md`.
The design skill writes `docs/design.md` and names the parts intent, goals, non-goals,
constraints and the main pieces; it asks the user only what changes what gets built. Both skills
record assumptions in `.factory/DECISIONS.md`.

The pick step is the real `factory-tools pick` against `fake_gh_pick.py` (the fake of #141).
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE

PLUGIN = ROOT / "plugin"
FAKE = Path(__file__).resolve().parent / "fake_gh_pick.py"
F = "Shashkist/factory"
SKILLS = ["design", "plan"]


def skill_text(name: str) -> str:
    p = PLUGIN / "skills" / name / "SKILL.md"
    assert p.is_file(), f"missing {p.relative_to(ROOT).as_posix()}"
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def split_md(text: str) -> tuple[dict[str, Any], str]:
    m = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", text, re.DOTALL)
    assert m, "no frontmatter"
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def has(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


# --- criterion 1: both skills, shaped like the factory skill; methodology doc; export ---


@pytest.mark.parametrize("name", SKILLS)
def test_skill_has_frontmatter_name_and_a_use_when_description(name: str) -> None:
    meta, _ = split_md(skill_text(name))
    assert meta.get("name") == name
    assert has(str(meta.get("description", "")), r"\buse when\b")


@pytest.mark.parametrize("name", SKILLS)
def test_skill_has_the_structure_of_the_factory_skill(name: str) -> None:
    _, body = split_md(skill_text(name))
    assert len(re.findall(r"^# \S", body, re.MULTILINE)) == 1
    assert len(re.findall(r"^## \S", body, re.MULTILINE)) >= 3


@pytest.mark.parametrize("name", SKILLS)
def test_methodology_doc_describes_the_skill(name: str) -> None:
    text = (ROOT / "docs" / "methodology.md").read_text(encoding="utf-8")
    parts = re.split(r"^(?=#{2,3} )", text, flags=re.MULTILINE)
    mine = [p for p in parts if has(p.split("\n", 1)[0], rf"\b{name}\b")]
    assert mine, f"no heading names the {name} skill"
    assert len(mine[0].split("\n", 1)[1].strip()) > 80


def test_opencode_export_carries_both_skills(tmp_path: Path) -> None:
    for name in SKILLS:
        skill_text(name)
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode",
         "--out", str(tmp_path)],
        cwd=ROOT, env=env(), capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    for name in SKILLS:
        _, src = split_md(skill_text(name))
        out = tmp_path / ".opencode" / "skills" / name / "SKILL.md"
        assert out.is_file()
        assert src.strip() in out.read_text(encoding="utf-8").replace("\r\n", "\n")
        assert (tmp_path / ".opencode" / "commands" / f"factory-{name}.md").is_file()


# --- criterion 3: assumptions are recorded; the design skill's contract ---


@pytest.mark.parametrize("name", SKILLS)
def test_skill_records_assumptions_in_the_decisions_file(name: str) -> None:
    text = skill_text(name)
    assert ".factory/DECISIONS.md" in text
    assert has(text, r"assumption")


def test_design_skill_writes_docs_design_md_with_the_named_parts() -> None:
    text = skill_text("design")
    assert "docs/design.md" in text
    for part in (r"intent", r"goals", r"non-goals", r"constraints", r"pieces|components"):
        assert has(text, part), f"the design skill does not name: {part}"


def test_design_skill_asks_only_what_changes_what_gets_built() -> None:
    text = skill_text("design")
    assert has(text, r"\bonly\b") and has(text, r"\bquestions?\b|\bask\b")
    assert has(text, r"chang\w+[^.\n]{0,40}\bbuil[dt]\b|\bbuil[dt]\b[^.\n]{0,40}chang")


def test_plan_skill_reads_the_design_and_creates_issues_through_gh() -> None:
    text = skill_text("plan")
    assert "docs/design.md" in text
    assert "gh issue create" in text


def test_plan_skill_states_the_one_pr_size_limit() -> None:
    text = skill_text("plan")
    assert re.search(r"\b400\b", text)
    assert has(text, r"\b(one|single|1) (PR|pull request)\b")


# --- criterion 2: the plan skill's issue template passes the factory's own pick ---


def template() -> str:
    text = skill_text("plan")
    for m in re.finditer(r"^```([^\n]*)\n(.*?)^```", text, re.MULTILINE | re.DOTALL):
        if "issue-template" in m.group(1):
            return m.group(2)
    pytest.fail("plan/SKILL.md has no fenced block with `issue-template` in its info string")


DEPENDS_LINE = re.compile(r"^[ \t]*(?:[-*+][ \t]+)?\**[ \t]*depends on\b.*$", re.I | re.M)


def labels_of_the_skill() -> list[str]:
    found = re.findall(r"--label[ =]+[\"']?([^\s\"'\\]+)", skill_text("plan"))
    assert found, "the plan skill's gh issue create shows no --label"
    return found


CHECKBOX = re.compile(r"^[ \t]*[-*+][ \t]+\[[ x]\]", re.I)


def criteria_are_checkboxes(t: str) -> bool:
    lines = t.splitlines()
    crit = [i for i, ln in enumerate(lines) if has(ln, r"acceptance criteria")]
    dep = [i for i, ln in enumerate(lines) if DEPENDS_LINE.match(ln)]
    if not crit or not dep:
        return False
    return any(CHECKBOX.match(lines[i]) for i in range(crit[0] + 1, dep[0]))


def test_template_has_goal_testable_criteria_and_one_dependency_line() -> None:
    t = template()
    assert has(t, r"\bgoal\b")
    assert has(t, r"acceptance criteria")
    assert criteria_are_checkboxes(t)  # criteria: checkbox lines under Acceptance criteria
    assert len(DEPENDS_LINE.findall(t)) == 1


def test_plan_skill_labels_name_ready_priority_and_type() -> None:
    labels = labels_of_the_skill()
    assert "status:ready" in labels
    assert any(re.fullmatch(r"priority:p[0-3]", x) for x in labels)
    assert any(x.startswith("type:") for x in labels)


class World:
    def __init__(self, base: Path, issues: dict[str, dict[str, Any]]) -> None:
        self.state = base / "state.json"
        self.cwd = base / "work"
        (self.cwd / "docs" / "factory").mkdir(parents=True)
        (self.cwd / "docs" / "factory" / "repos.yaml").write_text(f"- repo: {F}\n")
        self.site = base / "site"
        self.site.mkdir()
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.home = base / "home"
        self.home.mkdir()
        self.state.write_text(
            json.dumps({"calls": [], "repos": {F: {"issues": issues}}}), encoding="utf-8"
        )

    def close(self, n: str) -> None:
        s = json.loads(self.state.read_text(encoding="utf-8"))
        s["repos"][F]["issues"][n]["state"] = "closed"
        self.state.write_text(json.dumps(s), encoding="utf-8")

    def pick(self) -> list[str]:
        e = env(
            {"FAKE_GH_STATE": str(self.state), "HOME": str(self.home),
             "USERPROFILE": str(self.home)}
        )  # fmt: skip
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e.pop("LF_REPOS_FILE", None)
        r = subprocess.run(
            [sys.executable, "-m", "factory_tools", "pick"],
            cwd=self.cwd, env=e, capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        assert r.returncode == 0, r.stderr
        return [ln.split("\t")[0].split("#")[1] for ln in r.stdout.splitlines()]


# The fixture plan: slice number -> (title, priority, depends on slice numbers).
PLAN = {
    "1": ("Storage layer", "p1", []),
    "2": ("API on top of storage", "p1", ["1"]),
    "3": ("UI on top of the API", "p1", ["1", "2"]),
    "4": ("Docs page", "p3", []),
}


def issues_from_the_plan() -> dict[str, dict[str, Any]]:
    """Each slice becomes an issue whose body is the template and whose labels are the skill's."""
    t = template()
    labels = labels_of_the_skill()
    out: dict[str, dict[str, Any]] = {}
    for n, (title, prio, deps) in PLAN.items():
        dep = "Depends on " + (", ".join(f"#{d}" for d in deps) if deps else "none")
        body = DEPENDS_LINE.sub(lambda _m, d=dep: d, t)
        got = [re.sub(r"^priority:p\d$", f"priority:{prio}", x) for x in labels]
        out[n] = {
            "title": title,
            "labels": sorted(set(got)),
            "state": "open",
            "created": f"2026-12-01T00:0{n}:00Z",
            "body": body,
        }
    return out


def test_plan_issues_are_picked_in_dependency_order(tmp_path: Path) -> None:
    w = World(tmp_path, issues_from_the_plan())
    # Only the slices without an open dependency are offered, best priority first.
    assert w.pick() == ["1", "4"]
    w.close("1")
    assert w.pick() == ["2", "4"]  # 3 still waits for 2
    w.close("2")
    assert w.pick() == ["3", "4"]
    w.close("3")
    assert w.pick() == ["4"]
