"""``factory-tools export --agent opencode``: the plugin's skills and roles in OpenCode's formats.

The plugin under ``plugin/`` (in the current directory) is the only source. ``build`` returns
``{relative path: text}`` deterministically (LF, no timestamps); ``write`` and ``check`` use it.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

AGENTS = ("opencode",)
ENTRY_SKILL = "factory"
EXAM_GLOBS = ("tests/acceptance/*", "*/tests/acceptance/*")

# One tool call is all OpenCode's permissions see; the last matching rule wins.
BASH_DENY = (
    "gh auth switch*",
    "gh secret*",
    "gh variable*",
    "gh repo delete*",
    "gh repo edit*",
    "gh repo archive*",
    "gh repo rename*",
    "git push --force",
    "git push --force *",
    "git push -f",
    "git push -f *",
    "git push * --force",
    "git push * -f",
    "ssh *",
    "scp *",
    "sftp *",
    "rsync *",
)
PUSH_MAIN_DENY = (
    "git push*:main",
    "git push*:main *",
    "git push* main",
    "git push* main *",
    "git push*refs/heads/main*",
)

GUARD = """\
<!-- generated from plugin by factory-tools export, do not edit -->

# Rules OpenCode cannot enforce

`opencode.json` and the agent files deny what a permission rule can see: one tool call, matched
by glob. These rules of the factory guard stay outside that reach. CI exam integrity, the merge
gate and the reviewer hold them.

- Secret values in output: a permission rule does not read content. Never print, commit or
  test with a secret; verify by behaviour.
- Exam and code in one commit: a rule sees one call, not the whole commit. Exam integrity
  refuses such a commit in CI.
- A force push through `git -C` or inside a compound command: the glob rules match the leading
  words of a command only.
- Shell writes to protected paths: the edit rules cover the edit tool, not `sed -i`, redirects
  or `tee` in the shell.
- The config itself: the pass can edit `opencode.json` and the agent files. Review the diff of
  these files.
"""


def _split(text: str) -> tuple[dict[str, Any], str]:
    m = re.match(r"\A---\n(.*?)\n---\n?(.*)\Z", text, re.DOTALL)
    if not m:
        raise ValueError("no frontmatter")
    meta = yaml.safe_load(m.group(1)) or {}
    return meta, m.group(2).strip("\n")


def _md(meta: dict[str, Any], source: str, body: str) -> str:
    front = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=10**6).rstrip("\n")
    note = f"<!-- generated from plugin/{source} by factory-tools export, do not edit -->"
    return f"---\n{front}\n---\n{note}\n\n{body}\n"


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _role_permission(role: str) -> dict[str, Any]:
    bash = {p: "deny" for p in PUSH_MAIN_DENY}
    if role == "implementer":
        edit: Any = {g: "deny" for g in EXAM_GLOBS}
    elif role == "exam-writer":
        edit = {"*": "deny", **{g: "allow" for g in EXAM_GLOBS}}
    else:
        edit = "deny"
    return {"bash": bash, "edit": edit}


def _config() -> dict[str, Any]:
    return {
        "$schema": "https://opencode.ai/config.json",
        "instructions": ["CLAUDE.md"],
        "permission": {
            "*": "allow",
            "bash": {"*": "allow", **{p: "deny" for p in BASH_DENY}},
            "edit": "allow",
            "external_directory": "deny",
            "doom_loop": "deny",
        },
    }


def build(plugin: Path) -> dict[str, str]:
    """Every file an export writes, from ``plugin`` (the plugin directory)."""
    out: dict[str, str] = {}
    roles: list[str] = []
    for src in sorted((plugin / "agents").glob("*.md")):
        meta, body = _split(_read(src))
        role = src.stem
        roles.append(role)
        agent = {"description": meta["description"], "mode": "subagent"}
        agent["permission"] = _role_permission(role)
        out[f".opencode/agents/{role}.md"] = _md(agent, f"agents/{src.name}", body)
    for src in sorted((plugin / "skills").glob("*/SKILL.md")):
        name = src.parent.name
        meta, body = _split(_read(src))
        skill = {"name": name, "description": meta["description"]}
        out[f".opencode/skills/{name}/SKILL.md"] = _md(skill, f"skills/{name}/SKILL.md", body)
        if name != ENTRY_SKILL:
            cmd = {"description": meta["description"], "agent": "manager"}
            text = f"Load the `{name}` skill and follow it. Arguments: $ARGUMENTS"
            out[f".opencode/commands/factory-{name}.md"] = _md(cmd, f"skills/{name}/SKILL.md", text)
    team = ", ".join(f"`{r}`" for r in roles)
    manager = {
        "description": "Runs one factory pass: picks, delegates, ships. Start here.",
        "mode": "primary",
    }
    text = (
        f"You are the factory manager. Load the `{ENTRY_SKILL}` skill and follow it from the "
        f"state file. Dispatch the subagents ({team}) for the exam, the build, the review "
        "and the research."
    )
    out[".opencode/agents/manager.md"] = _md(manager, f"skills/{ENTRY_SKILL}/SKILL.md", text)
    out["AGENTS.md"] = (
        "<!-- generated from plugin by factory-tools export, do not edit -->\n\n"
        "# Factory\n\n"
        "This repository is worked by the factory. Read the project's `CLAUDE.md` first: its rules "
        f"are yours. Start as the `manager` agent: load the `{ENTRY_SKILL}` skill.\n\n"
        "What OpenCode cannot enforce is listed in `.opencode/FACTORY-GUARD.md`.\n"
    )
    out[".opencode/FACTORY-GUARD.md"] = GUARD
    out["opencode.json"] = json.dumps(_config(), indent=2) + "\n"
    return dict(sorted(out.items()))


def write(files: dict[str, str], out: Path) -> None:
    for rel, text in files.items():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def check(files: dict[str, str], out: Path) -> list[str]:
    """Relative paths that are missing or differ in ``out``."""
    stale = []
    for rel, text in files.items():
        path = out / rel
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            stale.append(rel)
    return stale


def run(args: argparse.Namespace) -> int:
    plugin = Path("plugin")
    if not plugin.is_dir():
        print("export: no plugin/ directory in the current directory", file=sys.stderr)
        return 2
    files = build(plugin)
    out = Path(args.out)
    if args.check:
        stale = check(files, out)
        for rel in stale:
            print(f"stale or missing: {rel}")
        return 1 if stale else 0
    write(files, out)
    print(f"wrote {len(files)} files to {out}")
    return 0


def add_commands(groups: Any) -> None:
    p = groups.add_parser("export", help="write the methodology in another agent's formats")
    p.add_argument("--agent", required=True, choices=AGENTS, help="the target agent")
    p.add_argument("--out", default=".", help="the output root (default: here)")
    p.add_argument(
        "--check", action="store_true", help="write nothing; list stale or missing files"
    )
    p.set_defaults(func=run)
