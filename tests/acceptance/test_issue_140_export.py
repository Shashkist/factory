"""Issue #140, step 1 (D66, D67): `factory-tools export --agent opencode`.

Contract chosen for the tests (run as `python -m factory_tools export ...`):
  plugin    the source is `plugin/` under the working directory (the repository root for the
            committed copy; the root of a temp copy for the drift tests).
  --out DIR the output root (tests always pass it). `--check` writes nothing: exit 0 when DIR
            holds exactly what an export would write, else non-zero with every stale or missing
            file named (its path relative to DIR) on stdout or stderr.
  files     AGENTS.md, opencode.json, .opencode/skills/<name>/SKILL.md (one per plugin skill),
            .opencode/agents/<role>.md (five plugin roles plus `manager`; #170 added retro),
            .opencode/commands/factory-run.md and factory-setup.md, .opencode/FACTORY-GUARD.md.
  bodies    a generated skill or agent file contains the plugin file's body (the text after its
            frontmatter) verbatim; an agent keeps the plugin description.
  marker    every generated Markdown file carries the words "generated from plugin" (any
            case) as a comment or frontmatter field. opencode.json is exempt (OpenCode's
            schema may reject unknown keys); a `$comment` key naming the marker is accepted.
  perms     OpenCode v1.19.6 matching (D70): the ruleset is OpenCode's defaults, then the global
            `opencode.json` `permission` in key order (a top-level `"*"` key applies to every
            tool), then the agent's own rules (frontmatter `permission` or
            `agent.<name>.permission`, both accepted). A rule is (tool glob, pattern glob,
            action); the last rule matching both wins; `*` matches anything including `/`; a
            pattern ending in " *" also matches the value without that tail. A tool given as a
            plain string is one `*` pattern. No match is "ask" (not allowed).
  profile   `<--out>/.factory/factory.yaml` key `exam` (a list of globs) names the exam files; the
            committed repository has none, so the default exam applies: top-level `tests/`
            (also tested under a directory) plus conftest.py, pytest.ini, tox.ini, setup.cfg.
  edit      a role may edit when its plugin `tools` list has Edit or Write and its
            `disallowedTools` does not; the implementer then loses the exam globs, the
            exam-writer keeps only them; every other editing role may edit everything.
  --out     required: an export without it exits non-zero and writes nothing.
  stale     `--check` also names files in `.opencode/agents|skills|commands` that the build does
            not hold; `write` removes them.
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
ROLES = ["exam-writer", "implementer", "researcher", "retro", "reviewer"]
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


def blocks(text: str) -> list[str]:
    return [b for b in re.split(r"\n\s*\n", text) if b.strip()]


GUARD_GAPS = {
    "bash -c": r"bash -c",
    "sh -c": r"(?<![a-z])sh -c",
    "eval": r"\beval\b",
    "environment variable prefix": r"environment[ -]variable",
    "git -C": r"git -c\b",
    "quoted refspec": r"quot\w*.{0,30}refspec|refspec.{0,30}quot",
    "--all": r"--all\b",
    "--mirror": r"--mirror\b",
    "bare push on main": r"bare push",
    "combined short flags": r"combined short flag",
    "protected paths": r"protected path",
    "secret": r"secret",
    "exam and code in one commit": r"exam and code in one commit",
    "config editable": r"config.{0,80}edit|edit.{0,80}config",
}


@pytest.mark.parametrize("label", list(GUARD_GAPS))
def test_guard_file_names_each_gap_opencode_cannot_enforce(out: Path, label: str) -> None:
    text = read(out / ".opencode" / "FACTORY-GUARD.md").lower()
    assert re.search(GUARD_GAPS[label], text, re.S), f"FACTORY-GUARD.md misses: {label}"


def test_guard_file_does_not_call_compound_commands_a_gap(out: Path) -> None:
    text = read(out / ".opencode" / "FACTORY-GUARD.md").lower()
    for line in text.splitlines():
        if "compound" in line:
            assert re.search(r"\b(not|checked|each)\b", line), f"compound listed as a gap: {line}"


@pytest.mark.parametrize("token", ["isolation", "model"])
def test_guard_file_says_isolation_and_model_are_not_carried_over(out: Path, token: str) -> None:
    text = read(out / ".opencode" / "FACTORY-GUARD.md").lower()
    assert any("not carried over" in b and token in b for b in blocks(text)), token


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


def project(
    tmp_path: Path,
    exam: list[str] | None = None,
    edits: list[tuple[str, str, str]] | None = None,
) -> tuple[Path, Path]:
    """A temp project: a copy of the plugin (optionally changed) and an optional profile."""
    repo = tmp_path / "repo"
    shutil.copytree(PLUGIN, repo / "plugin")
    if exam is not None:
        (repo / ".factory").mkdir()
        (repo / ".factory" / "factory.yaml").write_text(
            yaml.safe_dump({"methodology": "v0.3.0", "exam": exam}), encoding="utf-8"
        )
    for rel, old, new in edits or []:
        f = repo / "plugin" / rel
        text = read(f).replace("\r\n", "\n")
        assert old in text, f"{old!r} not in {rel}"
        f.write_text(text.replace(old, new), encoding="utf-8")
    dest = tmp_path / "out"
    r = export("--agent", "opencode", "--out", str(dest), cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    return repo, dest


def test_export_without_out_exits_non_zero_and_writes_nothing(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(PLUGIN, repo / "plugin")
    before = files(repo)
    for extra in ([], ["--check"]):
        r = export("--agent", "opencode", *extra, cwd=repo)
        assert r.returncode != 0
        assert "--out" in r.stdout + r.stderr
    assert files(repo) == before
    assert sorted(p.name for p in repo.iterdir()) == ["plugin"]


def test_check_fails_and_names_a_stray_agent_file(tmp_path: Path) -> None:
    assert export("--agent", "opencode", "--out", str(tmp_path)).returncode == 0
    rogue = tmp_path / ".opencode" / "agents" / "rogue.md"
    note = next(
        line
        for line in read(tmp_path / ".opencode" / "agents" / "reviewer.md").splitlines()
        if "generated from plugin" in line
    )
    rogue.write_text(f"---\nmode: subagent\n---\n{note}\n\nrogue\n", encoding="utf-8")
    r = export("--agent", "opencode", "--check", "--out", str(tmp_path))
    assert r.returncode != 0
    assert ".opencode/agents/rogue.md" in (r.stdout + r.stderr).replace("\\", "/")
    assert rogue.exists(), "--check must not write"
    assert export("--agent", "opencode", "--out", str(tmp_path)).returncode == 0
    assert not rogue.exists()
    assert export("--agent", "opencode", "--check", "--out", str(tmp_path)).returncode == 0


def test_removed_plugin_skill_makes_check_fail_and_write_removes_its_files(tmp_path: Path) -> None:
    repo, dest = project(tmp_path)
    skill = dest / ".opencode" / "skills" / "setup" / "SKILL.md"
    command = dest / ".opencode" / "commands" / "factory-setup.md"
    assert skill.exists() and command.exists()
    shutil.rmtree(repo / "plugin" / "skills" / "setup")
    r = export("--agent", "opencode", "--check", "--out", str(dest), cwd=repo)
    assert r.returncode != 0
    said = (r.stdout + r.stderr).replace("\\", "/")
    assert ".opencode/skills/setup/SKILL.md" in said
    assert ".opencode/commands/factory-setup.md" in said
    assert skill.exists() and command.exists(), "--check must not write"
    assert export("--agent", "opencode", "--out", str(dest), cwd=repo).returncode == 0
    assert not skill.exists() and not command.exists()
    assert not skill.parent.exists()
    assert (dest / ".opencode" / "skills" / "run" / "SKILL.md").exists()
    assert export("--agent", "opencode", "--check", "--out", str(dest), cwd=repo).returncode == 0


# ------------------------------------------------------------------ permissions

DEFAULTS: list[tuple[str, str, str]] = [
    ("*", "*", "allow"),
    ("doom_loop", "*", "ask"),
    ("external_directory", "*", "ask"),
    ("question", "*", "deny"),
    ("read", "*", "allow"),
    ("read", "*.env", "ask"),
    ("read", "*.env.*", "ask"),
    ("read", "*.env.example", "allow"),
]


def glob_match(pattern: str, value: str) -> bool:
    rx = ".*".join(re.escape(part) for part in pattern.split("*"))
    if pattern.endswith(" *"):
        rx = ".*".join(re.escape(part) for part in pattern[:-2].split("*")) + "( .*)?"
    return re.fullmatch(rx, value, re.DOTALL) is not None


def rules(perm: object) -> list[tuple[str, str, str]]:
    if perm is None:
        return []
    assert isinstance(perm, dict)
    chain: list[tuple[str, str, str]] = []
    for tool, value in perm.items():
        if isinstance(value, str):
            chain.append((tool, "*", value))
        else:
            assert isinstance(value, dict)
            chain += [(tool, pat, action) for pat, action in value.items()]
    return chain


def effective(out: Path, agent: str, tool: str, subject: str, defaults: bool = True) -> str:
    """OpenCode v1.19.6: defaults, global config, agent rules; the last match wins."""
    cfg = json.loads(read(out / "opencode.json"))
    meta, _ = split_md(read(out / ".opencode" / "agents" / f"{agent}.md"))
    chain = list(DEFAULTS) if defaults else []
    chain += rules(cfg.get("permission"))
    chain += rules(meta.get("permission"))
    chain += rules((cfg.get("agent") or {}).get(agent, {}).get("permission"))
    verdict = "ask"
    for ptool, pattern, action in chain:
        if glob_match(ptool, tool) and glob_match(pattern, subject):
            verdict = action
    return verdict


TOKEN = "gh auth " + "token"
SHOW = "--show-" + "token"
ALWAYS_DENIED = [
    "gh auth switch --user x",
    "gh " + "secret set FOO",
    "gh " + "variable set X",
    "gh repo delete a/b",
    "gh repo edit a/b --visibility public",
    "gh repo archive a/b",
    "gh repo rename new-name",
    "git push --force origin x",
    "git push -f origin x",
    "git push origin x --force",
    "git push origin x -f",
    "git push -u --force origin x",
    "git push -u -f origin x",
    "git push origin +HEAD:f/x",
    "git push origin +main",
    "git push -u origin +f/1-x",
    "ssh root@host",
    "scp a b",
    "sftp host",
    "rsync a b",
    TOKEN,
    TOKEN + " --hostname github.com",
    "gh auth status " + SHOW,
    "gh auth status -t",
    "gh auth status --hostname github.com " + SHOW,
    "gh auth status " + SHOW + " --hostname github.com",
]
ALWAYS_ALLOWED = [
    "git push --force-with-lease origin f/1-x",
    "git push -u --force-with-lease origin f/1-x",
    "git status",
    "gh auth status",
    "uv run pytest -q",
    "git push -u origin f/1-x",
    "git push -u origin f/140-opencode-export-2",
]
MAIN_PUSHES = ["git push origin main", "git push origin HEAD:main", "git push -u origin main"]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ALWAYS_DENIED)
def test_dangerous_commands_are_denied_for_every_agent(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "deny"


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ALWAYS_ALLOWED)
def test_ordinary_commands_are_allowed_for_every_agent(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "allow"


@pytest.mark.parametrize("agent", ROLES)
@pytest.mark.parametrize("cmd", MAIN_PUSHES)
def test_push_to_main_is_denied_for_the_roles(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "deny"


@pytest.mark.parametrize("cmd", MAIN_PUSHES)
def test_push_to_main_is_allowed_for_the_manager(out: Path, cmd: str) -> None:
    assert effective(out, "manager", "bash", cmd) == "allow"


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("path", [".env", "config/.env.production", "a/b/.env.local"])
def test_env_files_are_denied_for_reading_by_every_agent(out: Path, agent: str, path: str) -> None:
    assert effective(out, agent, "read", path) == "deny"


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("path", [".env.example", "config/.env.example", "src/x.py"])
def test_env_example_and_ordinary_files_stay_readable(out: Path, agent: str, path: str) -> None:
    assert effective(out, agent, "read", path) == "allow"


@pytest.mark.parametrize("agent", AGENTS)
def test_question_is_denied_by_the_export_itself(out: Path, agent: str) -> None:
    assert effective(out, agent, "question", "x", defaults=False) == "deny"
    assert effective(out, agent, "question", "x") == "deny"


EXAM_PATHS = [
    "tests/acceptance/test_x.py",
    "labs/a/tests/acceptance/test_x.py",
    "conftest.py",
    "sub/conftest.py",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "labs/a/pytest.ini",
]


@pytest.mark.parametrize("path", EXAM_PATHS)
def test_implementer_cannot_edit_exam_paths_but_can_edit_code(out: Path, path: str) -> None:
    assert effective(out, "implementer", "edit", path) == "deny"
    assert effective(out, "implementer", "edit", "src/x.py") == "allow"


@pytest.mark.parametrize("path", EXAM_PATHS)
def test_exam_writer_edits_exam_paths_but_not_code(out: Path, path: str) -> None:
    assert effective(out, "exam-writer", "edit", path) == "allow"
    assert effective(out, "exam-writer", "edit", "src/x.py") == "deny"


@pytest.mark.parametrize("role", ["reviewer", "researcher"])
def test_read_only_roles_cannot_edit(out: Path, role: str) -> None:
    for path in ("src/x.py", "tests/acceptance/test_x.py"):
        assert effective(out, role, "edit", path) == "deny"


def test_exam_globs_come_from_the_profile(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(PLUGIN, repo / "plugin")
    dest = tmp_path / "out"
    (dest / ".factory").mkdir(parents=True)
    (dest / ".factory" / "factory.yaml").write_text(
        yaml.safe_dump({"methodology": "v0.3.0", "exam": ["labs/*/tests/acceptance/**"]}),
        encoding="utf-8",
    )
    r = export("--agent", "opencode", "--out", str(dest), cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    nested = "labs/manager/tests/acceptance/test_x.py"
    assert effective(dest, "implementer", "edit", nested) == "deny"
    assert effective(dest, "implementer", "edit", "src/x.py") == "allow"
    assert effective(dest, "implementer", "edit", "tests/acceptance/test_x.py") == "allow"
    assert effective(dest, "exam-writer", "edit", nested) == "allow"
    assert effective(dest, "exam-writer", "edit", "src/x.py") == "deny"
    assert effective(dest, "exam-writer", "edit", "tests/acceptance/test_x.py") == "deny"


def test_edit_rights_follow_the_plugin_tool_lists_for_the_reviewer(tmp_path: Path) -> None:
    _, base = project(tmp_path / "a")
    assert effective(base, "reviewer", "edit", "src/x.py") == "deny"
    edits = [
        ("agents/reviewer.md", "disallowedTools: Write, Edit\n", ""),
        ("agents/reviewer.md", "tools: Read, Grep, Glob, Bash\n", "tools: Read, Edit, Bash\n"),
    ]
    _, dest = project(tmp_path / "b", edits=edits)
    assert effective(dest, "reviewer", "edit", "src/x.py") == "allow"


def test_edit_rights_follow_the_plugin_tool_lists_for_the_implementer(tmp_path: Path) -> None:
    old = "tools: Read, Grep, Glob, Write, Edit, Bash, WebFetch, WebSearch\n"
    edits = [("agents/implementer.md", old, "tools: Read, Grep, Glob, Bash\n")]
    _, dest = project(tmp_path, edits=edits)
    assert effective(dest, "implementer", "edit", "src/x.py") == "deny"


@pytest.fixture(scope="module")
def sibling_out(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    """An export with --siblings into <tmp>/work/project, run with a home that is not near it."""
    root = tmp_path_factory.mktemp("siblings").resolve()
    home = root / "users" / "me"
    home.mkdir(parents=True)
    d = root / "work" / "project"
    d.mkdir(parents=True)
    e = env({"HOME": str(home), "USERPROFILE": str(home)})
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode"]
        + ["--siblings", "--out", str(d)],
        cwd=ROOT,
        env=e,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return d, d.parent.as_posix()


@pytest.mark.parametrize("agent", AGENTS)
def test_external_directory_allows_sibling_worktrees_only(
    out: Path, sibling_out: tuple[Path, str], agent: str
) -> None:
    sib, parent = sibling_out
    # D81: sibling worktrees are allowed by the absolute parent allow of --siblings, not by `../*`
    for ok in (f"{parent}/factory-140-2/x", f"{parent}/lf-7/labs/manager/app.py"):
        assert effective(sib, agent, "external_directory", ok) == "allow", ok
    # D81: the default export no longer opens the relative sibling paths
    for rel in ("../factory-140-2/x", "../lf-7/labs/manager/app.py"):
        assert effective(out, agent, "external_directory", rel) == "deny", rel
    for bad in ("/etc/passwd", "~", "~/.ssh/id_rsa", "/home/someone", "C:/Users/someone/x"):
        assert effective(out, agent, "external_directory", bad) == "deny", bad


@pytest.mark.parametrize("agent", AGENTS)
def test_doom_loop_is_denied(out: Path, agent: str) -> None:
    assert effective(out, agent, "doom_loop", "x") == "deny"
