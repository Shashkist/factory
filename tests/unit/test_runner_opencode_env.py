from pathlib import Path
from typing import Any

import pytest

from factory_tools import runner

SWITCH = "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS"
EXTERNAL = "OPENCODE_DISABLE_EXTERNAL_SKILLS"


class Stop(Exception):
    pass


def captured_env(monkeypatch: pytest.MonkeyPatch, agent: str, tmp_path: Path) -> dict[str, str]:
    seen: dict[str, Any] = {}

    def popen(*_a: Any, **kw: Any) -> None:
        seen.update(kw["env"])
        raise Stop

    monkeypatch.setattr(runner.shutil, "which", lambda n: n)
    monkeypatch.setattr(runner.subprocess, "Popen", popen)
    with pytest.raises(Stop):
        runner.run_pass(tmp_path, 1, agent)
    return seen


def test_opencode_pass_env_has_the_skills_switch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("OPENCODE_DISABLE_CLAUDE_CODE", raising=False)
    env = captured_env(monkeypatch, "opencode", tmp_path)
    assert env[SWITCH] == "1"
    assert env[EXTERNAL] == "1"
    assert "OPENCODE_DISABLE_CLAUDE_CODE" not in env


def test_claude_pass_env_has_no_skills_switch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    monkeypatch.delenv(EXTERNAL, raising=False)
    env = captured_env(monkeypatch, "claude", tmp_path)
    assert SWITCH not in env
    assert EXTERNAL not in env
