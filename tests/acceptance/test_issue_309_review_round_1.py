"""Exam for #309, review round 1: the runner also sets OPENCODE_DISABLE_EXTERNAL_SKILLS.

OpenCode 1.19.6 skips the `.claude` skill folders when either OPENCODE_DISABLE_EXTERNAL_SKILLS
or OPENCODE_DISABLE_CLAUDE_CODE_SKILLS is set, and the `.agents` skill folders only when
OPENCODE_DISABLE_EXTERNAL_SKILLS is set. So `runner once --agent opencode` must set both, a
broken SKILL.md under the home's `.agents/skills` must not stop the pass, the claude agent
is not given the variable, and docs/tools.md names it and no longer says `.agents` has no
switch.

The harness is the one of test_issue_309_opencode_no_home_skills.py; only the fake opencode
differs: it models the rule above.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest
from test_issue_309_opencode_no_home_skills import (
    BROKEN_SKILL,
    ROOT,
    SWITCH,
    WHOLE,
    SWorld,
)

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

EXTERNAL = "OPENCODE_DISABLE_EXTERNAL_SKILLS"

FAKE_OPENCODE = '''\
import json
import os
import sys

d = os.environ["FAKE_DIR"]
seen = {k: v for k, v in os.environ.items() if k.startswith("OPENCODE_")}
with open(os.path.join(d, "opencode-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "opencode_env": seen})
            + "\\n")
home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or ""
external_off = os.environ.get("OPENCODE_DISABLE_EXTERNAL_SKILLS") == "1"
claude_off = external_off or os.environ.get("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS") == "1"
folders = []
if not claude_off:
    folders.append(os.path.join(home, ".claude", "skills"))
if not external_off:
    folders.append(os.path.join(home, ".agents", "skills"))
broken = []
for skills in folders:
    if not os.path.isdir(skills):
        continue
    for name in sorted(os.listdir(skills)):
        p = os.path.join(skills, name, "SKILL.md")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as g:
                head = g.read().split("---")[1]
            if any("[" in ln.split(":", 1)[1] for ln in head.splitlines() if ":" in ln):
                broken.append(p)
if broken:
    sys.stderr.write("Failed to parse frontmatter in " + broken[0] + "\\n")
    sys.exit(1)
print("pass done", flush=True)
'''


class EWorld(SWorld):
    def __init__(self, base: Path) -> None:
        super().__init__(base)
        (self.fake / "opencode.py").write_text(FAKE_OPENCODE, encoding="utf-8")

    def env(self, mode: str = "ok", **extra: str) -> dict[str, str]:
        e = super().env(mode, **extra)
        if EXTERNAL not in extra:
            e.pop(EXTERNAL, None)
        return e

    def agents_skill(self) -> Path:
        p = self.home / ".agents" / "skills" / "messaging-helper" / "SKILL.md"
        p.parent.mkdir(parents=True)
        p.write_text(BROKEN_SKILL, encoding="utf-8")
        return p

    def run_fake_directly(self) -> int:
        e = self.env()
        e.pop(SWITCH, None)
        e.pop(EXTERNAL, None)
        r = subprocess.run([sys.executable, str(self.fake / "opencode.py")], env=e,
                           capture_output=True, text=True, cwd=self.base, timeout=60)
        return r.returncode


# --- the harness works (these pass before the change too) ---


def test_the_fake_fails_on_a_broken_agents_skill_without_the_external_switch(
    tmp_path: Path,
) -> None:
    w = EWorld(tmp_path)
    assert w.run_fake_directly() == 0, "no personal skill: the fake is fine"
    w.agents_skill()
    assert w.run_fake_directly() == 1, "the broken .agents skill must fail the fake"
    e = w.env()
    e[SWITCH] = "1"
    r = subprocess.run([sys.executable, str(w.fake / "opencode.py")], env=e,
                       capture_output=True, text=True, cwd=w.base, timeout=60)
    assert r.returncode == 1, "the claude-skills switch alone does not skip .agents"
    e[EXTERNAL] = "1"
    r = subprocess.run([sys.executable, str(w.fake / "opencode.py")], env=e,
                       capture_output=True, text=True, cwd=w.base, timeout=60)
    assert r.returncode == 0, "the external-skills switch skips .agents"


# --- case 1: the variable reaches the pass ---


def test_opencode_pass_gets_disable_external_skills_set_to_1(tmp_path: Path) -> None:
    w = EWorld(tmp_path)
    rc, text = w.oncex()
    assert rc == 0, text
    env = w.pass_env(w.opencode_calls())
    assert env.get(EXTERNAL) == "1", f"{EXTERNAL} must be 1 in the pass, saw {env}"
    assert env.get(SWITCH) == "1", env
    assert WHOLE not in env, env


# --- case 2: a broken .agents skill does not reach the pass ---


def test_a_broken_agents_skill_does_not_fail_the_opencode_pass(tmp_path: Path) -> None:
    w = EWorld(tmp_path)
    w.agents_skill()
    rc, text = w.oncex()
    assert "pass failed" not in text, text
    assert rc == 0, text
    assert len(w.opencode_calls()) == 1
    assert w.pass_env(w.opencode_calls()).get(EXTERNAL) == "1"
    assert not w.lock.exists()


# --- case 3: the claude agent is not given the variable ---


def test_the_claude_pass_is_not_given_the_external_skills_switch(tmp_path: Path) -> None:
    w = EWorld(tmp_path)
    rc, text = w.once("--agent", "claude")
    assert rc == 0, text
    calls = w.claude_calls()
    assert len(calls) == 1, calls
    assert EXTERNAL not in calls[0]["opencode_env"], calls[0]
    assert w.opencode_calls() == []


# --- case 4: the docs ---


def test_tools_doc_names_the_external_skills_switch_in_its_opencode_section() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    holders = [s for s in re.split(r"(?m)^#{1,6} ", text) if EXTERNAL in s]
    assert holders, f"docs/tools.md must name {EXTERNAL}"
    assert any("opencode" in s.lower() and "runner" in s.lower() for s in holders)
    assert any(SWITCH in s for s in holders), "both variables are named together"


def test_tools_doc_no_longer_says_agents_skills_have_no_switch() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    sentences = re.split(r"(?<=[.;:])\s+", text)  # a paragraph is one line: go by sentence
    bad = [
        t for t in sentences
        if ".agents" in t and re.search(r"no\s+switch", t, re.IGNORECASE)
    ]
    assert not bad, "docs/tools.md still says there is no switch for .agents"
