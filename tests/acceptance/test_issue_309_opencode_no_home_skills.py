"""Exam for #309: an OpenCode pass does not load the user's personal Claude skills.

Spec: docs/spec/2026-11-20-factory-product-design.md (the runner); docs/tools.md.

`runner once --agent opencode` sets OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1 in the pass
environment, and does not set OPENCODE_DISABLE_CLAUDE_CODE (project instructions still
load). A broken SKILL.md under the home's .claude/skills must not stop the pass. The docs
name the variable in the OpenCode section. The claude agent is not given the variable.

The harness is the one of the #140 exam (fake gh, claude and opencode on a sitecustomize
PATH shim, a fake HOME and USERPROFILE); only the fake opencode and claude differ: they
record their environment, and the fake opencode fails like real OpenCode on a broken
personal skill when the switch is missing.
"""

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_issue_133_runner import READY, REPO, issue
from test_issue_140_runner import OWorld

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

SWITCH = "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS"
WHOLE = "OPENCODE_DISABLE_CLAUDE_CODE"
ROOT = Path(__file__).resolve().parents[2]

BROKEN_SKILL = """\
---
name: messaging-helper
description: Send messages [slack, email] to people
---
Personal skill, unrelated to the factory.
"""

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
skills = os.path.join(home, ".claude", "skills")
broken = []
if os.path.isdir(skills) and os.environ.get("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS") != "1":
    for name in sorted(os.listdir(skills)):
        p = os.path.join(skills, name, "SKILL.md")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as g:
                head = g.read().split("---")[1]
            if any(ln.split(":", 1)[1].strip().startswith("[") or "[" in ln.split(":", 1)[1]
                   for ln in head.splitlines() if ":" in ln):
                broken.append(p)
if broken:
    sys.stderr.write("Failed to parse frontmatter in " + broken[0] + "\\n")
    sys.exit(1)
print("pass done", flush=True)
'''

FAKE_CLAUDE = '''\
import json
import os
import sys

d = os.environ["FAKE_DIR"]
seen = {k: v for k, v in os.environ.items() if k.startswith("OPENCODE_")}
with open(os.path.join(d, "claude-calls.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "opencode_env": seen})
            + "\\n")
print("pass done", flush=True)
'''


class SWorld(OWorld):
    def __init__(self, base: Path) -> None:
        super().__init__(base, {"5": issue("Ready five", [READY])})
        (self.fake / "opencode.py").write_text(FAKE_OPENCODE, encoding="utf-8")
        (self.fake / "claude.py").write_text(FAKE_CLAUDE, encoding="utf-8")

    def env(self, mode: str = "ok", **extra: str) -> dict[str, str]:
        e = super().env(mode, **extra)
        for k in (SWITCH, WHOLE):
            if k not in extra:
                e.pop(k, None)  # the caller's own setting must not leak into the cases
        return e

    def broken_skill(self) -> Path:
        p = self.home / ".claude" / "skills" / "messaging-helper" / "SKILL.md"
        p.parent.mkdir(parents=True)
        p.write_text(BROKEN_SKILL, encoding="utf-8")
        return p

    def pass_env(self, calls: list[dict[str, Any]]) -> dict[str, str]:
        assert len(calls) == 1, calls
        env: dict[str, str] = calls[0]["opencode_env"]
        return env

    def run_fake_directly(self) -> int:
        """The fake opencode alone, with no runner and no switch: the harness control."""
        e = self.env()
        e.pop(SWITCH, None)
        r = subprocess.run([sys.executable, str(self.fake / "opencode.py")], env=e,
                           capture_output=True, text=True, cwd=self.base, timeout=60)
        return r.returncode


# --- the harness works (these pass before the change too) ---


def test_the_fake_opencode_receives_the_pass_and_records_its_environment(
    tmp_path: Path,
) -> None:
    w = SWorld(tmp_path)
    rc, text = w.oncex()
    assert rc == 0, text
    calls = w.opencode_calls()
    assert len(calls) == 1 and calls[0]["argv"][0] == "run", calls
    assert "opencode_env" in calls[0]


def test_the_fake_fails_on_a_broken_personal_skill_without_the_switch(
    tmp_path: Path,
) -> None:
    w = SWorld(tmp_path)
    assert w.run_fake_directly() == 0, "no personal skill: the fake is fine"
    w.broken_skill()
    assert w.run_fake_directly() == 1, "the broken skill must fail the fake without the switch"


# --- criterion 1: the switch reaches the pass ---


def test_opencode_pass_gets_disable_claude_code_skills_set_to_1(tmp_path: Path) -> None:
    w = SWorld(tmp_path)
    rc, text = w.oncex()
    assert rc == 0, text
    env = w.pass_env(w.opencode_calls())
    assert env.get(SWITCH) == "1", f"{SWITCH} must be 1 in the pass, saw {env}"


# --- criterion 2: a broken personal skill does not reach the pass ---


def test_a_broken_personal_skill_does_not_fail_the_opencode_pass(tmp_path: Path) -> None:
    w = SWorld(tmp_path)
    w.broken_skill()
    rc, text = w.oncex()
    assert "pass failed" not in text, text
    assert rc == 0, text
    assert len(w.opencode_calls()) == 1
    assert w.pass_env(w.opencode_calls()).get(SWITCH) == "1"
    assert not w.lock.exists()


# --- criterion 3: project instructions still load ---


def test_the_runner_does_not_disable_claude_code_as_a_whole(tmp_path: Path) -> None:
    w = SWorld(tmp_path)
    rc, text = w.oncex()
    assert rc == 0, text
    env = w.pass_env(w.opencode_calls())
    assert env.get(SWITCH) == "1", env  # the pass really ran with the runner's setting
    assert WHOLE not in env, f"{WHOLE} must not be set by the runner: {env}"


def test_a_callers_own_disable_claude_code_is_left_alone(tmp_path: Path) -> None:
    w = SWorld(tmp_path)
    rc, text = w.run("runner", "once", "--repo", REPO,
                     "--repo-dir", str(w.repo_dir), "--lock", str(w.lock),
                     "--max-minutes", "5", "--agent", "opencode", extra={WHOLE: "1"})
    assert rc == 0, text
    env = w.pass_env(w.opencode_calls())
    assert env.get(WHOLE) == "1", "the caller's own setting is passed through"
    assert env.get(SWITCH) == "1", env


# --- the claude agent is not given the variable ---


def test_the_claude_pass_is_not_given_the_opencode_switch(tmp_path: Path) -> None:
    w = SWorld(tmp_path)
    rc, text = w.once("--agent", "claude")
    assert rc == 0, text
    calls = w.claude_calls()
    assert len(calls) == 1, calls
    assert SWITCH not in calls[0]["opencode_env"], calls[0]
    assert w.opencode_calls() == []


# --- criterion 4: the docs name the variable ---


def test_tools_doc_names_the_switch_in_its_opencode_section() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert SWITCH in text, f"docs/tools.md must name {SWITCH}"
    sections = re.split(r"(?m)^#{1,6} ", text)
    holders = [s for s in sections if SWITCH in s]
    assert any("opencode" in s.lower() for s in holders), "in a section about OpenCode"
    assert any("runner" in s.lower() for s in holders), "in the runner part of the docs"
