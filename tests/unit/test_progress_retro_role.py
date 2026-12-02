"""The retro role reports progress like the other workers (#170)."""

from pathlib import Path

import pytest

from factory_tools import progress


def test_add_with_the_retro_role_writes_an_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ev = tmp_path / "e.jsonl"
    monkeypatch.setenv("LF_PROGRESS_FILE", str(ev))
    args = ["add", "--issue", "3", "--agent", "retro-3", "--role", "retro", "--station", "plan"]
    assert progress.main([*args, "--substep", "retro", "--status", "start"]) == 0
    assert '"role": "retro"' in ev.read_text(encoding="utf-8")


def test_the_hook_maps_a_retro_subagent_to_retro() -> None:
    payload = {
        "hook_event_name": "PreToolUse",
        "agent_type": "retro",
        "agent_id": "abc123",
        "tool_name": "Read",
        "tool_input": {},
    }
    ev = progress.hook_event(payload)
    assert ev is not None and ev["role"] == "retro"
