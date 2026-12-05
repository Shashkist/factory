"""Unit tests for the round 2 fixes of factory_tools.sense (values built at run time)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from factory_tools import hook_io, sense

BS = "\\"

CONSOLE = "import sys; from factory_tools.cli import main; sys.exit(main(sys.argv[1:]))"


@pytest.mark.parametrize(
    "line",
    [
        BS * 2 + "wsl.localhost" + BS + "Ubuntu" + BS + "home" + BS + "bob" + BS + "x",
        BS * 2 + "wsl$" + BS + "Debian" + BS + "home" + BS + "alice",
        "//wsl.localhost/Ubuntu/" + "home/bob/x",
        "//WSL$/Ubuntu/" + "home/bob",
        "at " + BS + "home" + BS + "bob",
    ],
)
def test_wsl_home_as_windows_sees_it_is_flagged(line: str) -> None:
    assert sense._private_kind(line) == "user home path"


@pytest.mark.parametrize(
    "line",
    [
        BS * 2 + "wsl.localhost" + BS + "Ubuntu" + BS + "home" + BS + "<user>",
        "api" + BS + "home" + BS + "bob",
        "see docs/home/index.md",
    ],
)
def test_wsl_lookalikes_stay_clean(line: str) -> None:
    assert sense._private_kind(line) is None


def _console(
    args: list[str], cwd: Path, stdin: bytes | None = None
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-c", CONSOLE, *args],
        input=stdin,
        capture_output=True,
        cwd=cwd,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )


def test_console_entry_with_a_non_ascii_path_gives_the_finding(tmp_path: Path) -> None:
    d = tmp_path / "café-ש"
    d.mkdir()
    f = d / "a.txt"
    f.write_text("10.20.30.40\n", encoding="utf-8")
    r = _console(["sense", str(f)], tmp_path)
    assert r.returncode == 2, r.stderr
    assert b"UnicodeEncodeError" not in r.stderr + r.stdout
    assert b"private-text" in r.stdout + r.stderr


def test_console_entry_hook_with_a_non_ascii_path_does_not_crash(tmp_path: Path) -> None:
    d = tmp_path / "café-ש"
    d.mkdir()
    f = d / "a.txt"
    f.write_text("10.20.30.40\n", encoding="utf-8")
    event = json.dumps({"tool_input": {"file_path": str(f)}}, ensure_ascii=False)
    r = _console(["sense", "--hook"], tmp_path, event.encode("utf-8"))
    assert r.returncode == 2, r.stderr
    assert b"UnicodeEncodeError" not in r.stderr
    assert b"private-text" in r.stderr


def test_hook_stdin_with_a_bom_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    class Stdin:
        def __init__(self, data: bytes) -> None:
            self.buffer = __import__("io").BytesIO(data)

    payload = json.dumps({"tool_input": {"file_path": "x"}}).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", Stdin(b"\xef\xbb\xbf" + payload))
    text = hook_io.read_stdin(timeout=5, binary=True)
    assert text is not None
    assert json.loads(text) == {"tool_input": {"file_path": "x"}}
