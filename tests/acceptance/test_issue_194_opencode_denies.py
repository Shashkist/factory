"""Issue #194 (part of #140): OpenCode export, more denies, the gap lines, a safe write.

Contract chosen for the tests (run as `python -m factory_tools export --agent opencode ...`):

  denies    the permission output denies, for every agent, what an OpenCode glob can express of:
            combined `gh auth status` flags that print the token, `gh auth git-credential`,
            `git credential fill`, `gh api` writes to `actions/secrets` and `actions/variables`
            (an explicit write method, or a field flag that makes the call a POST), path-qualified
            commands (`/usr/bin/gh ...`), `plink` and `pscp`, and shell reads of `.env` files
            (`cat`, `grep`, `head`, `tail`, `printenv`). The tests ask the matcher of the #140 and
            #193 exams (OpenCode's last-match-wins glob model) for a verdict; no glob is pinned.
            Ordinary `gh api` calls (reads, issue comments, the run reads of the merge gate) and
            `.env.example` stay allowed. Whitespace variants (double space, tab) are denied or
            named in FACTORY-GUARD.md: either satisfies the case.
  gap line  the quoted-refspec line of FACTORY-GUARD.md names quoted pushes to main (`'HEAD:main'`,
            `"main"`) and does not call `"+main"` a gap (OpenCode matches the raw text with its
            quotes, so the `+` rule denies it, and the tests check that it does).
  safe      `write` deletes a file under `.opencode/agents|skills|commands` only when it carries the
  write     generated marker (the text the export puts into its own markdown files), so a client's
            own file survives. An existing `AGENTS.md` or `opencode.json` that the export did not
            write is not overwritten: the export exits with code 2, names each such file by its
            relative name (`AGENTS.md`, `opencode.json`) on stdout or stderr, as the other refusals
            do (`export: ...`), and writes and deletes nothing at all (the whole tree is as it
            was). `AGENTS.md` is "ours" when it carries the marker; `opencode.json` has no marker
            in the older exam (it is exempt), so "ours" is whatever a previous export wrote: a
            re-export over an earlier export (also one made with another flag) still overwrites.
            A client's file under `.opencode/` that the export would write itself (for example a
            hand-made `.opencode/agents/manager.md`) is not settled here.
  older     `test_check_fails_and_names_a_stray_agent_file` in test_issue_140_export.py puts an
  exam      UNMARKED `rogue.md` under `.opencode/agents` and expects the write to delete it. That
            is the behaviour this issue removes: that one case must give `rogue.md` the generated
            marker (the assertions stay). Nothing else of the older exams changes.

Nothing here needs git or the network.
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
MARKER = "generated from plugin"


def export(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode", *args],
        cwd=cwd,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def said(r: subprocess.CompletedProcess[str]) -> str:
    return (r.stdout + r.stderr).replace("\\", "/")


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def tree(d: Path) -> dict[str, bytes]:
    found = sorted(p for p in d.rglob("*") if p.is_file())
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in found}


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("export194")
    r = export("--out", str(dest))
    assert r.returncode == 0, said(r)
    return dest


# ----------------------------------------------------------- OpenCode permission model
# The same model as test_issue_140_export.py and test_issue_193_export_followups.py.


def split_md(text: str) -> dict:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?", text, re.DOTALL)
    assert m, "no frontmatter"
    return yaml.safe_load(m.group(1)) or {}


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


def effective(out: Path, agent: str, tool: str, subject: str) -> str:
    """OpenCode v1.19.6: defaults, global config, agent rules; the last match wins."""
    cfg = json.loads(read(out / "opencode.json"))
    meta = split_md(read(out / ".opencode" / "agents" / f"{agent}.md"))
    chain = list(DEFAULTS) + rules(cfg.get("permission")) + rules(meta.get("permission"))
    chain += rules((cfg.get("agent") or {}).get(agent, {}).get("permission"))
    verdict = "ask"
    for ptool, pattern, action in chain:
        if glob_match(ptool, tool) and glob_match(pattern, subject):
            verdict = action
    return verdict


def guard(out: Path) -> str:
    return read(out / ".opencode" / "FACTORY-GUARD.md")


# ------------------------------------------------------------------ 1. more denies

# strings are split where the factory's own guard would otherwise read them as the real thing
AUTH = "gh auth "
DENIED = [
    # combined short flags that print the token
    AUTH + "status -at",
    AUTH + "status -ta",
    AUTH + "status --hostname github.com -at",
    AUTH + "status -at --hostname github.com",
    # the credential helper prints the token
    AUTH + "git-credential get",
    AUTH + "git-credential",
    "git credential fill",
    "git credential approve",
    # writes to repository and organisation secrets and variables
    "gh api -X PUT repos/o/r/actions/secrets/FOO",
    "gh api --method PUT repos/o/r/actions/secrets/FOO",
    "gh api -X DELETE repos/o/r/actions/secrets/FOO",
    "gh api repos/o/r/actions/secrets/FOO -X PUT",
    "gh api --method=PUT repos/o/r/actions/secrets/FOO",
    "gh api -X PUT /repos/o/r/actions/secrets/FOO -f encrypted_value=x",
    "gh api -X POST repos/o/r/actions/variables -f name=A -f value=b",
    "gh api -X PATCH repos/o/r/actions/variables/A -f value=b",
    "gh api --method DELETE repos/o/r/actions/variables/A",
    "gh api -X PUT orgs/o/actions/secrets/FOO",
    "gh api repos/o/r/actions/variables -f name=A -f value=b",
    "gh api repos/o/r/actions/secrets/FOO --field encrypted_value=x",
    # path-qualified commands
    "/usr/bin/gh " + "auth token",
    "/usr/local/bin/gh " + AUTH.split(" ", 1)[1] + "switch --user x",
    "/usr/bin/gh " + "auth status --show-" + "token",
    "/usr/bin/gh " + "auth status -t",
    "/usr/bin/gh " + "secret set FOO",
    "/usr/bin/gh " + "variable set X",
    "/usr/bin/gh repo delete a/b",
    "/usr/bin/git push --force origin x",
    "/usr/bin/git push origin +HEAD:f/x",
    "/usr/bin/ssh root@host",
    "/usr/bin/scp a b",
    "/usr/bin/rsync a b",
    "/usr/bin/git credential fill",
    "/usr/bin/gh api -X PUT repos/o/r/actions/secrets/FOO",
    # the PuTTY tools
    "plink user@host",
    "plink -batch user@host ls",
    "pscp a user@host:b",
    "/usr/bin/plink user@host",
    "/usr/bin/pscp a b",
    # shell reads of environment files
    "cat .env",
    "cat ./.env",
    "cat config/.env.production",
    "cat a/b/.env.local",
    "cat src/app.py .env",
    "grep SECRET .env",
    "grep -r KEY .env.local",
    "grep -n TOKEN config/.env.production",
    "head .env",
    "tail -n 5 .env",
    "printenv",
    "printenv GH_TOKEN",
    "/usr/bin/cat .env",
]
ALLOWED = [
    "gh auth status",
    "gh auth status -a",
    "git status",
    "git log --oneline",
    "gh pr view 1",
    "gh issue view 194 -R Shashkist/factory",
    "gh api user --jq .login",
    "gh api repos/o/r/pulls/1",
    "gh api repos/o/r/actions/runs/123",
    "gh api repos/o/r/issues/5/comments -f body=hello",
    "gh api -X POST repos/o/r/issues/5/comments -f body=hello",
    "gh api -X PATCH repos/o/r/issues/5 -f state=closed",
    "git push -u origin f/194-opencode-denies",
    "uv run python -m pytest tests -q",
    "cat README.md",
    "cat .env.example",
    "cat config/.env.example",
    "grep -r foo src",
    "grep PORT .env.example",
]
ROLE_PUSHES = ["/usr/bin/git push origin main", "/usr/bin/git push origin HEAD:main"]
# a glob may or may not express these; either the verdict is deny or FACTORY-GUARD.md names them
WHITESPACE = [
    "gh  auth " + "token",
    "gh\tauth\t" + "token",
    "gh auth  " + "token",
    "git  credential fill",
    "git credential  fill",
    "gh auth status  -t",
    "ssh  root@host",
]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", DENIED)
def test_more_credential_and_remote_commands_are_denied(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "deny", cmd


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ALLOWED)
def test_the_new_denies_leave_ordinary_commands_allowed(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "allow", cmd


@pytest.mark.parametrize("agent", ROLES)
@pytest.mark.parametrize("cmd", ROLE_PUSHES)
def test_path_qualified_push_to_main_is_denied_for_the_roles(
    out: Path, agent: str, cmd: str
) -> None:
    assert effective(out, agent, "bash", cmd) == "deny", cmd


@pytest.mark.parametrize("cmd", WHITESPACE)
def test_whitespace_variants_are_denied_or_named_as_a_gap(out: Path, cmd: str) -> None:
    denied = all(effective(out, a, "bash", cmd) == "deny" for a in AGENTS)
    text = guard(out).lower()
    named = re.search(r"whitespace|double space|\btabs?\b", text) is not None
    assert denied or named, f"{cmd!r} is allowed and FACTORY-GUARD.md does not name whitespace"


# ------------------------------------------------------------------ 2. the quoted-refspec line


def gap_lines(text: str) -> list[str]:
    """The bullets of the gap list, each with its continuation lines, as one string."""
    items: list[str] = []
    for line in text.splitlines():
        if line.startswith("- "):
            items.append(line[2:].strip())
        elif items and line.startswith("  ") and line.strip():
            items[-1] += " " + line.strip()
        elif not line.strip():
            continue
    return items


def quoted_line(out: Path) -> str:
    found = [
        i
        for i in gap_lines(guard(out))
        if re.search(r"quot\w*.{0,30}refspec|refspec.{0,30}quot", i, re.I | re.S)
    ]
    assert len(found) == 1, f"expected one quoted-refspec gap line, found {len(found)}"
    return found[0]


def test_quoted_refspec_line_names_quoted_pushes_to_main(out: Path) -> None:
    line = quoted_line(out)
    assert "'HEAD:main'" in line, line
    assert '"main"' in line, line


def test_quoted_refspec_line_does_not_call_the_plus_refspec_a_gap(out: Path) -> None:
    line = quoted_line(out)
    assert "+main" not in line, line
    assert "not matched by the `+` rule" not in guard(out)


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ['git push origin "+main"', "git push origin '+HEAD:f/x'"])
def test_quoted_plus_refspec_really_is_denied(out: Path, agent: str, cmd: str) -> None:
    assert effective(out, agent, "bash", cmd) == "deny", cmd


# ------------------------------------------------------------------ 3. a safe write


def checkout(tmp: Path) -> Path:
    repo = tmp / "checkout"
    shutil.copytree(PLUGIN, repo / "plugin")
    return repo


def fresh(tmp: Path) -> dict[str, str]:
    """What an export writes, as {relative path: text}, from a scratch run."""
    scratch = tmp / "scratch"
    r = export("--out", str(scratch))
    assert r.returncode == 0, said(r)
    return {k: v.decode("utf-8") for k, v in tree(scratch).items()}


OWN = {
    ".opencode/agents/own.md": "---\nmode: subagent\n---\nthe client's own agent\n",
    ".opencode/agents/notes.txt": "notes of the client\n",
    ".opencode/skills/own/SKILL.md": "---\nname: own\ndescription: x\n---\nthe client's skill\n",
    ".opencode/skills/own/helper.sh": "echo hi\n",
    ".opencode/commands/own.md": "---\ndescription: x\n---\nthe client's command\n",
    ".opencode/plugins/guard.ts": "export default {}\n",
}


def client_repo(tmp: Path, agents_md: str | None, config: str | None) -> Path:
    """A real client repository: its own files, and its own AGENTS.md and opencode.json if given."""
    repo = tmp / "client"
    repo.mkdir()
    (repo / "CLAUDE.md").write_text("# Client rules\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    for rel, text in OWN.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if agents_md is not None:
        (repo / "AGENTS.md").write_text(agents_md, encoding="utf-8")
    if config is not None:
        (repo / "opencode.json").write_text(config, encoding="utf-8")
    return repo


CLIENT_AGENTS = "# Our agents\n\nUse tabs. Run the linter before you push.\n"
CLIENT_CONFIG = '{\n  "$schema": "https://opencode.ai/config.json",\n  "model": "client/own"\n}\n'


def stale_generated(tmp: Path) -> dict[str, str]:
    """Marked files an earlier export may have left that the plugin no longer has."""
    made = fresh(tmp)
    return {
        ".opencode/agents/gone.md": made[".opencode/agents/reviewer.md"],
        ".opencode/skills/gone/SKILL.md": made[".opencode/skills/setup/SKILL.md"],
        ".opencode/commands/factory-gone.md": made[".opencode/commands/factory-setup.md"],
    }


def test_write_deletes_only_marked_files_a_clients_own_survive(tmp_path: Path) -> None:
    repo = client_repo(tmp_path, None, None)
    for rel, text in stale_generated(tmp_path).items():
        assert MARKER in text, rel
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    before = tree(repo)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    after = tree(repo)
    for rel in OWN:
        assert after.get(rel) == before[rel], f"{rel} was deleted or changed"
    assert after["src/app.py"] == before["src/app.py"]
    assert after["CLAUDE.md"] == before["CLAUDE.md"]


def test_write_still_deletes_marked_files_the_plugin_no_longer_has(tmp_path: Path) -> None:
    repo = client_repo(tmp_path, None, None)
    stale = stale_generated(tmp_path)
    for rel, text in stale.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    for rel in stale:
        assert not (repo / rel).exists(), f"{rel} carries the marker and should be removed"
    assert not (repo / ".opencode" / "skills" / "gone").exists()


@pytest.mark.parametrize(
    ("agents_md", "config", "named"),
    [
        (CLIENT_AGENTS, None, ["AGENTS.md"]),
        (None, CLIENT_CONFIG, ["opencode.json"]),
        (CLIENT_AGENTS, CLIENT_CONFIG, ["AGENTS.md", "opencode.json"]),
    ],
    ids=["own-AGENTS.md", "own-opencode.json", "both"],
)
def test_write_refuses_to_overwrite_a_clients_unmarked_files_and_writes_nothing(
    tmp_path: Path, agents_md: str | None, config: str | None, named: list[str]
) -> None:
    repo = client_repo(tmp_path, agents_md, config)
    for rel, text in stale_generated(tmp_path).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    before = tree(repo)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 2, said(r)
    for name in named:
        assert name in said(r), f"{name} not named: {said(r)}"
    assert tree(repo) == before, "a refused export must write and delete nothing"


def test_a_refusal_names_only_the_files_that_block(tmp_path: Path) -> None:
    repo = client_repo(tmp_path, CLIENT_AGENTS, None)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 2, said(r)
    assert "opencode.json" not in said(r)


def test_a_marked_agents_md_and_an_earlier_exam_config_are_overwritten(tmp_path: Path) -> None:
    """Re-export keeps working: what an earlier export wrote is ours, also in an older shape."""
    repo = client_repo(tmp_path, None, None)
    made = fresh(tmp_path)
    old_agents = made["AGENTS.md"].replace("# Factory", "# Factory (older text)")
    assert old_agents != made["AGENTS.md"] and MARKER in old_agents
    (repo / "AGENTS.md").write_text(old_agents, encoding="utf-8")
    # an earlier export with another flag: same file, other content
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    r = export("--siblings", "--out", str(earlier), cwd=checkout(tmp_path / "e"))
    assert r.returncode == 0, said(r)
    older_config = read(earlier / "opencode.json")
    assert older_config != made["opencode.json"]
    (repo / "opencode.json").write_text(older_config, encoding="utf-8")
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    assert read(repo / "AGENTS.md") == made["AGENTS.md"]
    assert read(repo / "opencode.json") == made["opencode.json"]


def test_a_second_export_over_the_first_is_not_refused(tmp_path: Path) -> None:
    repo = client_repo(tmp_path, None, None)
    cwd = checkout(tmp_path)
    for _ in range(2):
        r = export("--out", str(repo), cwd=cwd)
        assert r.returncode == 0, said(r)
    for rel, text in OWN.items():
        assert read(repo / rel) == text


def test_export_into_a_clean_directory_is_not_refused(tmp_path: Path) -> None:
    dest = tmp_path / "clean"
    r = export("--out", str(dest), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    assert (dest / "AGENTS.md").is_file() and (dest / "opencode.json").is_file()
