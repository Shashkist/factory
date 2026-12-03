"""Issue #194, review round 1: three findings that need exam cases (exam first).

Uses the helpers and the OpenCode matching model (last matching rule wins) of
test_issue_194_opencode_denies.py; those cases stay as they are.

  1. env reads   `<reader> .env .env.example` and `<reader> .env*` are denied: a later
                 `*.env.example` allow must not let a command through whose last argument happens
                 to be an example file. `cat .env.example` and `cat config/.env.example` stay
                 allowed.
  2. own files   a client's own UNMARKED file at any path the export writes itself (an agent,
                 `.opencode/FACTORY-GUARD.md`, a skill) is refused like `AGENTS.md`: exit 2, the
                 file named, nothing written or deleted. A file that carries the generated marker
                 at such a path is still overwritten. The marker is the comment prefix
                 `<!-- generated from plugin`; a client file that only quotes the phrase in its
                 text is not ours.
  3. config      a client `opencode.json` is ours only when it has exactly the keys an export
                 writes (`$schema`, `instructions`, `permission`). One with
                 `instructions == ["CLAUDE.md"]` and a `permission` object plus other keys
                 (`model`, `mcp`) is refused. An earlier export's config is still overwritten.
"""

import json
from pathlib import Path

import pytest
from test_issue_194_opencode_denies import (
    AGENTS,
    CLIENT_AGENTS,
    MARKER,
    checkout,
    client_repo,
    effective,
    export,
    fresh,
    read,
    said,
    tree,
)


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("export194r1")
    r = export("--out", str(dest))
    assert r.returncode == 0, said(r)
    return dest


# ------------------------------------------------------------------ 1. env reads

ENV_DENIED = [
    "cat .env .env.example",
    "grep KEY .env .env.example",
    "grep -r KEY .env .env.example",
    "head -n 50 .env .env.example",
    "cat .env*",
    "/usr/bin/cat .env /usr/bin/x.env.example",
]
ENV_ALLOWED = ["cat .env.example", "cat config/.env.example"]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ENV_DENIED)
def test_env_read_next_to_an_example_file_is_denied(exported: Path, agent: str, cmd: str) -> None:
    assert effective(exported, agent, "bash", cmd) == "deny", cmd


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("cmd", ENV_ALLOWED)
def test_env_example_alone_is_still_allowed(exported: Path, agent: str, cmd: str) -> None:
    assert effective(exported, agent, "bash", cmd) == "allow", cmd


# ------------------------------------------------------------------ 2. a client's own files

CLIENT_REVIEWER = "---\nmode: subagent\n---\nOur own code reviewer\n"
CLIENT_SKILL = "---\nname: setup\ndescription: ours\n---\nOur own setup skill\n"
CLIENT_GUARD = "# Our guard notes\n\nDo not push to main.\n"


@pytest.mark.parametrize(
    ("rel", "text"),
    [
        (".opencode/agents/reviewer.md", CLIENT_REVIEWER),
        (".opencode/agents/manager.md", CLIENT_REVIEWER),
        (".opencode/FACTORY-GUARD.md", CLIENT_GUARD),
        (".opencode/skills/setup/SKILL.md", CLIENT_SKILL),
    ],
)
def test_write_refuses_a_clients_unmarked_file_at_an_exported_path(
    tmp_path: Path, rel: str, text: str
) -> None:
    assert rel in fresh(tmp_path), f"{rel} is not a path the export writes"
    repo = client_repo(tmp_path, None, None)
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text, encoding="utf-8")
    before = tree(repo)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 2, said(r)
    assert rel in said(r), f"{rel} not named: {said(r)}"
    assert tree(repo) == before, "a refused export must write and delete nothing"


def test_a_refusal_for_own_files_names_every_blocking_file(tmp_path: Path) -> None:
    repo = client_repo(tmp_path, CLIENT_AGENTS, None)
    for rel, text in {
        ".opencode/agents/reviewer.md": CLIENT_REVIEWER,
        ".opencode/FACTORY-GUARD.md": CLIENT_GUARD,
    }.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8")
    before = tree(repo)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 2, said(r)
    for name in ("AGENTS.md", ".opencode/agents/reviewer.md", ".opencode/FACTORY-GUARD.md"):
        assert name in said(r), f"{name} not named: {said(r)}"
    assert tree(repo) == before


@pytest.mark.parametrize(
    "rel",
    [
        ".opencode/agents/reviewer.md",
        ".opencode/FACTORY-GUARD.md",
        ".opencode/skills/setup/SKILL.md",
    ],
)
def test_a_marked_file_at_an_exported_path_is_still_overwritten(tmp_path: Path, rel: str) -> None:
    made = fresh(tmp_path)
    assert MARKER in made[rel], f"{rel} should carry the generated marker"
    repo = client_repo(tmp_path, None, None)
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(made[rel] + "\nolder text\n", encoding="utf-8")
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    assert read(repo / rel) == made[rel]


def test_a_client_file_that_only_quotes_the_marker_phrase_is_not_ours(tmp_path: Path) -> None:
    """The marker is the comment prefix, not the phrase anywhere in the text."""
    repo = client_repo(tmp_path, f"# Our agents\n\nNothing here is {MARKER} anything.\n", None)
    before = tree(repo)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 2, said(r)
    assert "AGENTS.md" in said(r)
    assert tree(repo) == before


# ------------------------------------------------------------------ 3. a client's opencode.json

CLIENT_LOOKALIKE = {
    "$schema": "https://opencode.ai/config.json",
    "instructions": ["CLAUDE.md"],
    "permission": {"bash": "ask"},
    "model": "client/own",
    "mcp": {"docs": {"type": "remote", "url": "https://example.invalid/mcp"}},
}
CLIENT_LOOKALIKE_NO_SCHEMA = {
    "instructions": ["CLAUDE.md"],
    "permission": {"bash": "ask"},
    "model": "client/own",
}


@pytest.mark.parametrize(
    "config", [CLIENT_LOOKALIKE, CLIENT_LOOKALIKE_NO_SCHEMA], ids=["model-and-mcp", "model-only"]
)
def test_write_refuses_a_client_config_with_extra_keys(
    tmp_path: Path, config: dict[str, object]
) -> None:
    repo = client_repo(tmp_path, None, json.dumps(config, indent=2) + "\n")
    before = tree(repo)
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 2, said(r)
    assert "opencode.json" in said(r), said(r)
    assert tree(repo) == before, "the client's model and mcp keys must survive"


def test_an_earlier_exports_config_has_exactly_three_keys_and_is_overwritten(
    tmp_path: Path,
) -> None:
    made = fresh(tmp_path)
    old = json.loads(made["opencode.json"])
    assert sorted(old) == ["$schema", "instructions", "permission"], sorted(old)
    older = dict(old)
    older["permission"] = {"bash": {"*": "allow"}}
    repo = client_repo(tmp_path, None, json.dumps(older, indent=2) + "\n")
    r = export("--out", str(repo), cwd=checkout(tmp_path))
    assert r.returncode == 0, said(r)
    assert read(repo / "opencode.json") == made["opencode.json"]
