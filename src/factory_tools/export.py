"""``factory-tools export --agent opencode``: the plugin's skills and roles in OpenCode's formats.

The plugin under ``plugin/`` (in the current directory) is the only source. ``build`` returns
``{relative path: text}`` deterministically (LF, no timestamps); ``write`` and ``check`` use it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from factory_tools.ci.exam_integrity import PYTEST_CONFIG, _norm_glob

AGENTS = ("opencode",)
ENTRY_SKILL = "factory"
# The judge's defaults (ci/exam_integrity.py): the exam, then what the implementer may still edit
# (tests/unit/), then the interpreter start hooks, which stay exam even under tests/unit/.
DEFAULT_EXAM = (
    "tests/*",
    "*/tests/*",
    "conftest.py",
    "*/conftest.py",
    "pytest.ini",
    "*/pytest.ini",
    ".pytest.ini",
    "*/.pytest.ini",
    "pytest.toml",
    "*/pytest.toml",
    ".pytest.toml",
    "*/.pytest.toml",
    "tox.ini",
    "*/tox.ini",
    "setup.cfg",
    "*/setup.cfg",
)
DEFAULT_UNIT = ("tests/unit/*", "*/tests/unit/*")
DEFAULT_HOOKS = (
    "*.pth",
    "sitecustomize*",
    "*/sitecustomize*",
    "usercustomize*",
    "*/usercustomize*",
)
# (denied first, unit allow, denied after the unit allow, hook denies)
Rules = tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]
GENERATED_TREES = (".opencode/agents", ".opencode/skills", ".opencode/commands")
# Every markdown file the export writes carries this text; a file without it is the client's.
MARKER = "<!-- generated from plugin"
QUALIFIERS = ("/usr/bin/", "/usr/local/bin/")


def _qualified(patterns: tuple[str, ...]) -> tuple[str, ...]:
    """Each pattern, and the same command spelled with a system path in front of it."""
    return tuple(p for pat in patterns for p in (pat, *(q + pat for q in QUALIFIERS)))


# One tool call is all OpenCode's permissions see; the last matching rule wins, `*` crosses `/`,
# and a pattern ending in " *" also matches the command without its tail.
BASH_DENY = (
    "gh auth switch*",
    "gh auth token*",
    "gh auth status *--show-token*",
    "gh auth status -t*",
    "gh auth status * -t*",
    "gh auth status -at*",
    "gh auth status * -at*",
    "gh auth git-credential*",
    "git credential*",
    "gh api*/secrets*",
    "gh api*/variables*",
    "gh secret*",
    "gh variable*",
    "gh repo delete*",
    "gh repo edit*",
    "gh repo archive*",
    "gh repo rename*",
    "git push *+*",
    "git push --force *",
    "git push * --force *",
    "git push -f *",
    "git push * -f *",
    "ssh *",
    "scp *",
    "sftp *",
    "rsync *",
    "plink *",
    "pscp *",
    "printenv *",
)
# shell reads of environment files; the `.env.example` allow comes after, so it wins
ENV_READERS = ("cat", "grep", "head", "tail")
ENV_DENY = tuple(f"{c} *.env*" for c in ENV_READERS)
ENV_ALLOW = tuple(f"{c} *.env.example" for c in ENV_READERS)
# an env file next to an example file: the allow above matches by its last argument
ENV_DENY_AFTER = tuple(f"{c} *.env* *.env.example" for c in ENV_READERS)
PUSH_MAIN_DENY = (
    "git push*:main",
    "git push*:main *",
    "git push* main",
    "git push* main *",
    "git push*refs/heads/main*",
)
READ_RULES = {"*": "allow", "*.env": "deny", "*.env.*": "deny", "*.env.example": "allow"}

GUARD = """\
<!-- generated from plugin by factory-tools export, do not edit -->

# Rules OpenCode cannot enforce

`opencode.json` and the agent files deny what a permission rule can see: one tool call, matched
by glob, the last matching rule winning. Compound commands are not a gap: each parsed command is
checked on its own. These rules of the factory guard stay outside that reach. CI exam integrity,
the merge gate and the reviewer hold them.

- `bash -c`, `sh -c` and `eval`: the glob sees the wrapper, not the command inside it.
- An environment variable in front of the command (`FOO=1 git push ...`) hides the command from
  the glob.
- `git -C <dir> push ...`: the rules match `git push` only.
- A quoted refspec that names main (`git push origin 'HEAD:main'`, `git push origin "main"`):
  the rules match the raw text with its quotes, so these pushes are not denied. (A quoted
  force refspec is denied: the `+` rule sees it.)
- Whitespace variants (a double space or a tab between the words, `gh  auth token`) and a
  command spelled with a path other than `/usr/bin/` or `/usr/local/bin/`: the globs match
  one spelling.
- Reads of environment files by other tools (`sed`, `awk`, `less`, `python -c`, `source .env`,
  `env`, `set`): only `cat`, `grep`, `head`, `tail` and `printenv` are denied.
- An environment file or the environment reached without spelling `.env` (`grep -r KEY .`,
  `cat .e*`, `cat .*`, `cat /proc/self/environ`): the denies match the file name as written,
  so even `cat`, `grep`, `head` and `tail` read it this way.
- `gh api` calls that reach secrets or variables through a variable path or a hidden
  endpoint, and `gh auth` flags in a spelling the globs do not list.
- `git push --all`, `git push --mirror`, and a bare push while on main: the branch is not in
  the command.
- Combined short flags such as `-fu` are not matched by the force-flag rules.
- Shell writes to protected paths: the edit rules cover the edit tool, not `sed -i`, redirects
  or `tee` in the shell.
- Secret values in output: a permission rule does not read content. Never print, commit or
  test with a secret; verify by behaviour.
- Exam and code in one commit: a rule sees one call, not the whole commit. Exam integrity
  refuses such a commit in CI.
- The config itself: the pass can edit `opencode.json` and the agent files. Review the diff of
  these files.

Not carried over from the plugin:

- `isolation: worktree` is not carried over: OpenCode has no such field. The manager creates
  the worktree itself before it dispatches an agent.

- `model` is not carried over: every agent runs on the model OpenCode is configured with. The
  manager picks it when it starts the pass.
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


_LINK = re.compile(r"(.*/)([^\[\]*?/]*)\[!([^\]])\]\*")


def chain_words(globs: tuple[str, ...]) -> dict[tuple[str, str], set[str]]:
    """The complete negated-prefix chains among ``globs``, as {(dir, word): the chain's globs}.

    The chain of ``word`` ``c1..ck`` in ``dir/`` is ``dir/[!c1]*``, ``dir/c1[!c2]*``, ...,
    ``dir/c1..ck[!/]*``: together, everything in ``dir/`` except ``dir/word/``. A chain with a
    glob missing is not returned.
    """
    found = {}
    for g in globs:
        m = _LINK.fullmatch(g)
        if m and m[3] == "/" and m[2] and "[" not in m[1]:
            d, w = m[1], m[2]
            want = {f"{d}{w[:i]}[!{w[i]}]*" for i in range(len(w))} | {g}
            if want <= set(globs):
                found[(d, w)] = want
    return found


def _chains(globs: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """(first denies, unit globs, denies after the unit globs) for the exam globs.

    Each negated-prefix chain becomes ``dir/*`` (first) and ``dir/word/*`` (unit). The unit glob
    would reopen exam paths below it, so ``dir/*/<last>/*`` and ``dir/<last>/*`` (``<last>`` is the
    last literal segment of ``dir``) and every other exam glob come after it: equivalent or
    stricter than the profile. Any other glob with a character class, and a second chain in the
    same folder (the profile denies both folders), is refused.
    """
    chains = chain_words(globs)
    used = set().union(*chains.values())
    for g in globs:
        if "[" in g and g not in used:
            raise ValueError(f"exam glob with a character class is not supported: {g}")
    folders: dict[str, str] = {}
    for d, w in chains:
        if d in folders:
            raise ValueError(
                f"two negated-prefix chains in {d}: {d}{folders[d]}[!/]* and {d}{w}[!/]*"
            )
        folders[d] = w
    expanded = set()
    for d, w in chains:
        last = d.rstrip("/").rsplit("/", 1)[-1]
        if "*" in last or "?" in last:
            raise ValueError(f"negated-prefix chain in a folder with a wildcard name: {d}{w}[!/]*")
        for o, v in chains:
            if o != d and o.startswith(d):
                raise ValueError(
                    f"negated-prefix chain {o}{v}[!/]* lies inside the folder of {d}{w}[!/]*"
                )
        expanded |= {d + "*", f"{d}{w}/*", f"{d}*/{last}/*", f"{d}{last}/*"}
    for g in globs:
        if g in expanded and g not in used:
            raise ValueError(f"exam glob equal to one a negated-prefix chain expands to: {g}")
    first = [d + "*" for d, _ in chains]
    after = []
    for d, _ in chains:
        last = d.rstrip("/").rsplit("/", 1)[-1]
        after += [f"{d}*/{last}/*", f"{d}{last}/*"]
    after += [g for g in globs if g not in used]
    return (
        tuple(dict.fromkeys(first)),
        tuple(f"{d}{w}/*" for d, w in chains),
        tuple(dict.fromkeys(after)),
    )


def _exam_rules(target: Path | None) -> Rules:
    """(first, unit, after, hooks) globs: the ``exam`` key of ``target``'s profile, else defaults.

    A negated-prefix chain of globs is translated (see ``_chains``); any other character class is
    refused: OpenCode's escaping would not keep it.
    """
    path = target / ".factory" / "factory.yaml" if target else None
    if path and path.is_file():
        data = yaml.safe_load(_read(path))
        if data is not None and not isinstance(data, dict):
            raise ValueError(f"{path}: the profile top level is not a mapping")
        exam = (data or {}).get("exam")
        if isinstance(exam, list) and exam:
            first, unit, after = _chains(tuple(_norm_glob(str(g)) for g in exam))
            # as the judge: pytest config and the start hooks are exam whatever the profile says
            config = tuple(g for g in DEFAULT_EXAM if g.rsplit("/", 1)[-1] in PYTEST_CONFIG)
            return first, unit, tuple(dict.fromkeys(after + config)), DEFAULT_HOOKS
    # as the judge: only the top-level tests/unit/ is exempt, so nested pytest config stays exam
    nested = tuple(
        f"*/tests/unit/{d}{name}" for name in sorted(PYTEST_CONFIG) for d in ("", "*/")
    )
    return DEFAULT_EXAM, DEFAULT_UNIT, nested, DEFAULT_HOOKS


def _tools(value: Any) -> set[str]:
    if isinstance(value, str):
        value = value.split(",")
    return {str(t).strip() for t in value or []}


def _can_edit(meta: dict[str, Any]) -> bool:
    allowed = _tools(meta["tools"]) & {"Edit", "Write"} if "tools" in meta else {"Edit", "Write"}
    return bool(allowed - _tools(meta.get("disallowedTools")))


def _role_permission(
    role: str,
    meta: dict[str, Any],
    exam: tuple[str, ...],
    unit: tuple[str, ...] = (),
    hooks: tuple[str, ...] = (),
    after: tuple[str, ...] = (),
) -> dict[str, Any]:
    bash = {p: "deny" for p in _qualified(PUSH_MAIN_DENY)}
    if not _can_edit(meta):
        edit: Any = "deny"
    elif role == "implementer":
        edit = {
            **{g: "deny" for g in exam},
            **{g: "allow" for g in unit},
        }
        for g in (*after, *hooks):  # a repeated glob must not keep its place before the allow
            edit.pop(g, None)
            edit[g] = "deny"
    elif role == "exam-writer":
        edit = {
            "*": "deny",
            **{g: "allow" for g in exam},
            **{g: "deny" for g in unit},
            **{g: "allow" for g in (*after, *hooks)},
        }
    else:
        edit = "allow"
    return {"bash": bash, "edit": edit}


def _config(siblings: str | None = None) -> dict[str, Any]:
    external = {"*": "deny"}
    if siblings:
        external[siblings] = "allow"
        # last match wins: no sibling worktree is a dot entry (.ssh, .aws, .claude, ...)
        external[siblings[:-1] + ".*"] = "deny"
    return {
        "$schema": "https://opencode.ai/config.json",
        "instructions": ["CLAUDE.md"],
        "permission": {
            "*": "allow",
            "read": dict(READ_RULES),
            "bash": {
                "*": "allow",
                **{p: "deny" for p in _qualified(BASH_DENY + ENV_DENY)},
                **{p: "allow" for p in _qualified(ENV_ALLOW)},
                **{p: "deny" for p in _qualified(ENV_DENY_AFTER)},
            },
            "edit": "allow",
            "external_directory": external,
            "doom_loop": "deny",
            "question": "deny",
        },
    }


HOME_FOLDERS = ("/home", "/users", "c:/users")


def _text(path: Path) -> str:
    """Path text for comparison: forward slashes, lower case, no extended-length prefix, and an
    administrative share (`//host/C$/...`) as the drive path it is."""
    text = path.as_posix().lower().rstrip("/")
    if text.startswith("//?/unc/"):
        text = "//" + text[len("//?/unc/") :]
    text = text.removeprefix("//?/")
    return re.sub(r"\A//[^/]+/([a-z])\$(?=/|\Z)", r"\1:", text)


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _reaches_home(up: Path) -> bool:
    """True when ``up`` is a root, or is, holds or sits directly in a folder of homes.

    The home folder is checked both as written (agents use `$HOME` and `~` as they find them, and
    OpenCode matches path text without resolving links) and resolved, so a home that is itself a
    junction or symlink does not leave the folder holding it unchecked. A folder of homes is
    `/home`, `/Users`, `C:/Users` (any spelling) or the parent of the runner's home. The checks on
    path text need nothing to exist. A link to the home inside ``up`` counts as the home.
    """
    try:
        raw = Path.home()
        homes = {raw.absolute(), raw.resolve()}
    except (RuntimeError, OSError):
        homes = set()
    if not homes or not raw.is_absolute() or any(h == h.parent for h in homes):
        raise ValueError("--siblings is refused: the runner's home folder cannot be determined")
    if up == up.parent or any(h.is_relative_to(up) for h in homes):
        return True
    parents = {h.parent for h in homes if h.parent != h.parent.parent}
    folders = set(HOME_FOLDERS) | {_text(p) for p in parents}
    here = _text(up)
    if any(here == f or f.startswith(here + "/") or here.rpartition("/")[0] == f for f in folders):
        return True
    # the same folders by identity: UNC, address and link spellings of the text above
    existing = [Path(f) for f in HOME_FOLDERS] + list(parents)
    if any(_same(x, f) for x in (up, up.parent) for f in existing):
        return True
    try:
        if not up.exists():
            return False
    except OSError:  # a parent that cannot be read is refused, not a traceback
        return True
    if any(_same(up, a) for a in {a for h in homes for a in (h, *h.parents)}):
        return True
    # a link inside the parent to the home, or to a folder of homes, counts as that folder
    targets = [*homes, *existing]
    try:
        return any(_same(child, t) for child in up.iterdir() for t in targets)
    except OSError:
        return True


def build(plugin: Path, target: Path | None = None, siblings: bool = False) -> dict[str, str]:
    """Every file an export writes, from ``plugin`` (the plugin directory) into ``target``.

    ``target`` supplies the profile; ``siblings`` also allows its parent directory (absolute).
    """
    out: dict[str, str] = {}
    roles: list[str] = []
    exam, unit, after, hooks = _exam_rules(target)
    parent = None
    if target and siblings:
        up = target.resolve().parent
        if _reaches_home(up):
            raise ValueError(
                f"--siblings is refused: {up.as_posix()} is a root, a folder of homes, or holds "
                "or sits directly in one, so the sibling allow would reach a home folder"
            )
        parent = f"{up.as_posix().rstrip('/')}/*"
    for src in sorted((plugin / "agents").glob("*.md")):
        meta, body = _split(_read(src))
        role = src.stem
        roles.append(role)
        agent = {"description": meta["description"], "mode": "subagent"}
        agent["permission"] = _role_permission(role, meta, exam, unit, hooks, after)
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
    out["opencode.json"] = json.dumps(_config(parent), indent=2) + "\n"
    return dict(sorted(out.items()))


def _ours(path: Path) -> bool:
    try:
        return MARKER in path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return False


def _our_config(path: Path) -> bool:
    """An opencode.json an export wrote: it has no marker, so look for its shape."""
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(data, dict)
        and set(data) == {"$schema", "instructions", "permission"}
        and data.get("instructions") == ["CLAUDE.md"]
        and isinstance(data.get("permission"), dict)
    )


def _unowned(files: dict[str, str], out: Path) -> list[str]:
    """Files the export would write that exist and are not its own."""
    found = []
    for rel in files:
        path = out / rel
        if not path.is_file():
            continue
        ours = _our_config(path) if rel == "opencode.json" else _ours(path)
        if not ours:
            found.append(rel)
    return found


def _extra(files: dict[str, str], out: Path) -> list[str]:
    """Generated files (with the marker) under the trees of ``out`` that the build does not hold."""
    found = []
    for tree in GENERATED_TREES:
        for path in sorted((out / tree).rglob("*")):
            rel = path.relative_to(out).as_posix()
            if path.is_file() and rel not in files and _ours(path):
                found.append(rel)
    return found


def write(files: dict[str, str], out: Path) -> None:
    for rel in _extra(files, out):
        (out / rel).unlink()
    for tree in GENERATED_TREES:
        for path in sorted((out / tree).rglob("*"), reverse=True):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    for rel, text in files.items():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def check(files: dict[str, str], out: Path) -> list[str]:
    """Relative paths that are missing, differ or are extra in ``out``."""
    stale = []
    for rel, text in files.items():
        path = out / rel
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            stale.append(rel)
    return sorted(stale + _extra(files, out))


def run(args: argparse.Namespace) -> int:
    plugin = Path("plugin")
    if not plugin.is_dir():
        print("export: no plugin/ directory in the current directory", file=sys.stderr)
        return 2
    out = Path(args.out)
    try:
        files = build(plugin, out, args.siblings)
    except ValueError as e:
        print(f"export: {e}", file=sys.stderr)
        return 2
    if args.check:
        stale = check(files, out)
        for rel in stale:
            print(f"stale or missing: {rel}")
        return 1 if stale else 0
    blocked = _unowned(files, out)
    if blocked:
        names = ", ".join(blocked)
        print(
            f"export: {names} exists and was not written by an export; "
            "not overwritten, nothing written",
            file=sys.stderr,
        )
        return 2
    write(files, out)
    print(f"wrote {len(files)} files to {out}")
    return 0


def add_commands(groups: Any) -> None:
    p = groups.add_parser("export", help="write the methodology in another agent's formats")
    p.add_argument("--agent", required=True, choices=AGENTS, help="the target agent")
    p.add_argument("--out", required=True, help="the output root")
    p.add_argument(
        "--check", action="store_true", help="write nothing; list stale or missing files"
    )
    p.add_argument(
        "--siblings", action="store_true", help="also allow the parent directory of --out"
    )
    p.set_defaults(func=run)
