"""Unit tests for the round 1 fixes of factory_tools.sense (values built at run time)."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from factory_tools import profile as profile_mod
from factory_tools import sense

BS = "\\"


@pytest.mark.parametrize(
    "line",
    [
        "/c/" + "Users/bob/x",
        "/mnt/c/" + "Users/alice/x",
        "'/d/" + "Users/bob'",
        "C:" + BS * 2 + "Users" + BS * 2 + "bob" + BS * 2 + "x",
        "c:" + BS + "users" + BS + "bob",
        "C:" + BS + "USERS" + BS + "bob",
        "/mnt/C/" + "USERS/bob",
        "C:/" + "users/bob",
    ],
)
def test_home_spellings_are_flagged(line: str) -> None:
    assert sense._private_kind(line) == "user home path"


@pytest.mark.parametrize(
    "line",
    ["/c/" + "Users/<user>/x", "/api/c/" + "users/bob", "C:" + BS + "Users" + BS + "<name>"],
)
def test_home_placeholders_and_lookalikes_are_clean(line: str) -> None:
    assert sense._private_kind(line) is None


@pytest.mark.parametrize(
    "line",
    ["sk-" + "ant-" + "a1" * 12, "xo" + "xb-" + "1234567890-abc", "xo" + "xp-" + "a" * 12],
)
def test_more_secret_shapes(line: str) -> None:
    assert sense._private_kind(line) == "secret token or key"


@pytest.mark.parametrize("line", ["sk-" + "ant-short", "xo" + "xb-1", "task-ant-" + "a" * 30])
def test_more_secret_near_misses(line: str) -> None:
    assert sense._private_kind(line) is None


@pytest.mark.parametrize("name", ["localhost", "Ubuntu", "runner"])
def test_generic_host_names_are_not_machine_ids(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr("socket.gethostname", lambda: name)
    sense._host_pattern.cache_clear()
    try:
        assert sense._private_kind("runs-on: ubuntu-latest, localhost, runner") is None
    finally:
        sense._host_pattern.cache_clear()


def test_a_specific_host_name_is_still_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("socket.gethostname", lambda: "bobs-box")
    sense._host_pattern.cache_clear()
    try:
        assert sense._private_kind("on bobs-box now") == "local machine id"
    finally:
        sense._host_pattern.cache_clear()


def test_status_line_does_not_satisfy_decision_revert(tmp_path: Path) -> None:
    f = tmp_path / "DECISIONS.md"
    f.write_text(
        "## D1 · a\nin force · factory · 2026-12-05 · revertible\n\n**Context.**\n**Decision.**\n",
        encoding="utf-8",
    )
    got = sense.sense_file(f)
    assert [x.sensor for x in got] == ["decision-revert"]


@pytest.mark.parametrize("revert", ["**Revert.** undo it", "Revert: undo", "to revert, undo"])
def test_whole_word_revert_satisfies_decision_revert(tmp_path: Path, revert: str) -> None:
    f = tmp_path / "DECISIONS.md"
    f.write_text(f"## D1 · a\nin force · revertible\n{revert}\n", encoding="utf-8")
    assert sense.sense_file(f) == []


def test_duplicate_sensor_ids_are_a_profile_problem() -> None:
    text = (
        "sensors:\n"
        "  - {id: a-one, pattern: '*.x', mode: advisory, forbid: 'x'}\n"
        "  - {id: a-one, pattern: '*.y', mode: advisory, forbid: 'y'}\n"
    )
    _, problems = profile_mod.load_profile_text(text)
    assert "sensors[1].id" in [p.path for p in problems]


def test_unreadable_file_is_a_clean_exit_4(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")

    def boom(self: Path) -> bytes:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_bytes", boom)
    monkeypatch.chdir(tmp_path)
    assert sense.run([str(f)]) == 4
    assert "cannot read" in capsys.readouterr().out


def test_unreadable_file_in_the_hook_exits_0(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")

    def boom(self: Path) -> bytes:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_bytes", boom)
    monkeypatch.chdir(tmp_path)
    event = json.dumps({"tool_input": {"file_path": str(f)}})
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(event.encode("utf-8"))))
    assert sense.run(["--hook"]) == 0


def test_hook_with_a_non_ascii_path_still_finds_and_does_not_crash(tmp_path: Path) -> None:
    d = tmp_path / "caf\u00e9-\u05e9"
    d.mkdir()
    f = d / "a.txt"
    f.write_text("10.20.30.40\n", encoding="utf-8")
    event = json.dumps({"tool_input": {"file_path": str(f)}}, ensure_ascii=False)
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "sense", "--hook"],
        input=event.encode("utf-8"),
        capture_output=True,
        cwd=tmp_path,
        env={**__import__("os").environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    assert r.returncode == 2, r.stderr
    assert b"UnicodeEncodeError" not in r.stderr
    assert b"private-text" in r.stderr
