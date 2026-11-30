"""Issue #140, step 1 (D66, D67): `factory-tools export --agent opencode`.

Contract chosen for the tests (run as `python -m factory_tools export ...`):
  plugin    the source is `plugin/` under the working directory (the repository root for the
            committed copy; the root of a temp copy for the drift tests).
  --out DIR the output root (tests always pass it). `--check` writes nothing: exit 0 when DIR
            holds exactly what an export would write, else non-zero with every stale or missing
            file named (its path relative to DIR) on stdout or stderr.
  files     AGENTS.md, opencode.json, .opencode/skills/<name>/SKILL.md (one per plugin skill),
            .opencode/agents/<role>.md (four plugin roles plus `manager`),
            .opencode/commands/factory-run.md and factory-setup.md, .opencode/FACTORY-GUARD.md.
  bodies    a generated skill or agent file contains the plugin file's body (the text after its
            frontmatter) verbatim; an agent keeps the plugin description.
  marker    every generated Markdown file carries the words "generated from plugin" (any
            case) as a comment or frontmatter field. opencode.json is exempt (OpenCode's
            schema may reject unknown keys); a `$comment` key naming the marker is accepted.
  perms     rules are read from `opencode.json` `permission`, then the agent's own rules
            (frontmatter `permission` or `agent.<name>.permission` in opencode.json, both
            accepted) are appended; the last matching rule wins, `*` matches anything
            including `/`, the whole value must match. A tool given as a plain string is a
            single `*` rule. No match counts as "ask" (not allowed).
  profile   the repository has no `.factory/factory.yaml`, so the exam globs are the default
            `**/tests/acceptance/**`; an exam path is tested both bare and under a directory.
  unknown   an unknown `--agent` exits non-zero and names the value on stderr.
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
ROLES = ["exam-writer", "implementer", "researcher", "reviewer"]
AGENTS = [*ROLES, "manager"]
SKILLS = sorted(p.parent.name for p in (PLUGIN / "skills").glob("*/SKILL.md"))


def export(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", *args],
        cwd=cwd,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def split_md(text: str) -> tuple[dict, str]:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", text, re.DOTALL)
    assert m, "no frontmatter"
    meta = yaml.safe_load(m.group(1)) or {}
    return meta, m.group(2)


def norm(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("export")
    r = export("--agent", "opencode", "--out", str(d))
    assert r.returncode == 0, r.stdout + r.stderr
    return d


def files(d: Path) -> dict[str, bytes]:
    return {
        p.relative_to(d).as_posix(): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()
    }


# ---------------------------------------------------------------- files written


def test_agents_md_points_to_project_claude_md(out: Path) -> None:
    assert "CLAUDE.md" in read(out / "AGENTS.md")


def test_opencode_json_is_valid_with_instructions_and_permission_map(out: Path) -> None:
    cfg = json.loads(read(out / "opencode.json"))
    assert "CLAUDE.md" in cfg["instructions"]
    assert isinstance(cfg["permission"], dict) and cfg["permission"]


@pytest.mark.parametrize("name", SKILLS)
def test_every_plugin_skill_is_exported_with_its_body(out: Path, name: str) -> None:
    _, body = split_md(read(PLUGIN / "skills" / name / "SKILL.md"))
    got = read(out / ".opencode" / "skills" / name / "SKILL.md")
    assert norm(body) in norm(got)


def test_skill_set_is_not_empty() -> None:
    assert {"factory", "run", "setup"} <= set(SKILLS)


@pytest.mark.parametrize("role", ROLES)
def test_plugin_roles_become_subagents_with_description_and_body(out: Path, role: str) -> None:
    meta, body = split_md(read(PLUGIN / "agents" / f"{role}.md"))
    gmeta, gbody = split_md(read(out / ".opencode" / "agents" / f"{role}.md"))
    assert gmeta["mode"] == "subagent"
    assert gmeta["description"] == meta["description"]
    assert norm(body) in norm(gbody)


def test_manager_is_primary_and_refers_to_the_factory_skill(out: Path) -> None:
    gmeta, gbody = split_md(read(out / ".opencode" / "agents" / "manager.md"))
    assert gmeta["mode"] == "primary"
    assert gmeta.get("description")
    assert "factory" in gbody and "skill" in gbody.lower()


@pytest.mark.parametrize("cmd", ["factory-run", "factory-setup"])
def test_commands_are_written_and_take_arguments(out: Path, cmd: str) -> None:
    assert "$ARGUMENTS" in read(out / ".opencode" / "commands" / f"{cmd}.md")


def test_guard_file_lists_the_rules_opencode_cannot_enforce(out: Path) -> None:
    text = read(out / ".opencode" / "FACTORY-GUARD.md").lower()
    for label, pattern in {
        "secret values in output": r"secret",
        "exam and code in one commit": r"exam.{0,80}code|commit",
        "force push via git -C or compound command": r"git -c|compound",
        "shell writes to protected paths": r"shell.{0,60}(write|protected)|protected",
        "config editable by the pass": r"config",
    }.items():
        assert re.search(pattern, text), f"FACTORY-GUARD.md misses: {label}"


def test_every_generated_file_carries_the_generated_marker(out: Path) -> None:
    for rel in files(out):
        if rel == "opencode.json":
            continue
        assert re.search(r"generated from plugin", read(out / rel), re.I), rel


# ------------------------------------------------------- single source and drift


def test_committed_copy_equals_a_fresh_export() -> None:
    r = export("--agent", "opencode", "--check", "--out", "plugin/opencode")
    assert r.returncode == 0, r.stdout + r.stderr


def test_two_exports_are_byte_identical(tmp_path: Path) -> None:
    for n in ("a", "b"):
        assert export("--agent", "opencode", "--out", str(tmp_path / n)).returncode == 0
    a, b = files(tmp_path / "a"), files(tmp_path / "b")
    assert a and a == b


def test_check_fails_and_names_a_deleted_file(tmp_path: Path) -> None:
    assert export("--agent", "opencode", "--out", str(tmp_path)).returncode == 0
    (tmp_path / "AGENTS.md").unlink()
    r = export("--agent", "opencode", "--check", "--out", str(tmp_path))
    assert r.returncode != 0
    assert "AGENTS.md" in r.stdout + r.stderr


@pytest.mark.parametrize(
    ("source", "stale"),
    [
        ("agents/reviewer.md", ".opencode/agents/reviewer.md"),
        ("skills/run/SKILL.md", ".opencode/skills/run/SKILL.md"),
    ],
)
def test_changed_plugin_source_makes_check_fail_until_regenerated(
    tmp_path: Path, source: str, stale: str
) -> None:
    copy = tmp_path / "repo"
    shutil.copytree(PLUGIN, copy / "plugin")
    old = tmp_path / "old"
    assert export("--agent", "opencode", "--out", str(old), cwd=copy).returncode == 0
    assert export("--agent", "opencode", "--check", "--out", str(old), cwd=copy).returncode == 0
    src = copy / "plugin" / source
    src.write_text(
        read(src).rstrip() + "\nA new step added for the drift test.\n", encoding="utf-8"
    )
    r = export("--agent", "opencode", "--check", "--out", str(old), cwd=copy)
    assert r.returncode != 0
    assert stale in (r.stdout + r.stderr).replace("\\", "/")
    assert export("--agent", "opencode", "--out", str(old), cwd=copy).returncode == 0
    assert export("--agent", "opencode", "--check", "--out", str(old), cwd=copy).returncode == 0


def test_unknown_agent_is_refused(tmp_path: Path) -> None:
    r = export("--agent", "nosuchagent", "--out", str(tmp_path / "x"))
    assert r.returncode != 0
    assert "nosuchagent" in r.stderr
    assert not (tmp_path / "x").exists() or not files(tmp_path / "x")


# ------------------------------------------------------------------ permissions


def glob_match(pattern: str, value: str) -> bool:
    rx = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.fullmatch(rx, value, re.DOTALL) is not None


def rules(value: object) -> list[tuple[str, str]]:
    if value is None:
        return []
    if isinstance(value, str):
        return [("*", value)]
    assert isinstance(value, dict)
    return list(value.items())


def effective(out: Path, agent: str, tool: str, subject: str) -> str:
    cfg = json.loads(read(out / "opencode.json"))
    meta, _ = split_md(read(out / ".opencode" / "agents" / f"{agent}.md"))
    chain = rules(cfg.get("permission", {}).get(tool))
    chain += rules((meta.get("permission") or {}).get(tool))
    chain += rules(((cfg.get("agent") or {}).get(agent, {}).get("permission") or {}).get(tool))
    verdict = "ask"
    for pattern, action in chain:
        if glob_match(pattern, subject):
            verdict = action
    return verdict


ALWAYS_DENIED = [
    "gh auth switch --user x",
    "gh " + "secret set FOO",
    "gh " + "variable set X",
    "gh repo delete a/b",
    "gh repo edit a/b --visibility public",
    "git push --force origin x",
    "git push -f origin x",
    "git push origin x --force",
    "ssh root@host",
    "scp a b",
    "rsync a b",
]
ALWAYS_ALLOWED = [
    "git push --force-with-lease origin f/1-x",
    "git status",
    "uv run pytest -q",
    "git push -u origin f/1-x",
]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ALWAYS_DENIED)
def test_dangerous_commands_are_denied_for_every_agent(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "deny"


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ALWAYS_ALLOWED)
def test_ordinary_commands_are_allowed_for_every_agent(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "allow"


@pytest.mark.parametrize("agent", ROLES)
def test_push_to_main_is_denied_for_the_roles(out: Path, agent: str) -> None:
    assert effective(out, agent, "bash", "git push origin HEAD:main") == "deny"


def test_push_to_main_is_allowed_for_the_manager(out: Path) -> None:
    assert effective(out, "manager", "bash", "git push origin HEAD:main") == "allow"


EXAM_PATHS = ["tests/acceptance/test_x.py", "labs/a/tests/acceptance/test_x.py"]


@pytest.mark.parametrize("path", EXAM_PATHS)
def test_implementer_cannot_edit_exam_paths_but_can_edit_code(out: Path, path: str) -> None:
    assert effective(out, "implementer", "edit", path) == "deny"
    assert effective(out, "implementer", "edit", "src/x.py") == "allow"


@pytest.mark.parametrize("path", EXAM_PATHS)
def test_exam_writer_edits_exam_paths_but_not_code(out: Path, path: str) -> None:
    assert effective(out, "exam-writer", "edit", path) == "allow"
    assert effective(out, "exam-writer", "edit", "src/x.py") == "deny"


@pytest.mark.parametrize("agent", AGENTS)
def test_external_directory_and_doom_loop_are_denied(out: Path, agent: str) -> None:
    assert effective(out, agent, "external_directory", "/etc/passwd") == "deny"
    assert effective(out, agent, "doom_loop", "x") == "deny"


# ----------------------------------------------------------------------- secrets


def test_output_holds_no_token_like_string(out: Path) -> None:
    for rel, data in files(out).items():
        text = data.decode("utf-8", errors="replace")
        for needle in ("ghp_", "github_pat_", "sk-", "-----BEGIN"):
            assert needle not in text, f"{needle} in {rel}"
