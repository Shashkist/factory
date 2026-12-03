"""say() logs first (UTF-8) and its print never raises on an unencodable character (#311)."""

import io
import sys

from factory_tools import runner

TEXT = "a → b “q” ✓ שלום"


def _cp1252(monkeypatch):
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    return raw, out


def test_say_replaces_unencodable_and_logs_utf8(tmp_path, monkeypatch):
    raw, out = _cp1252(monkeypatch)
    log = tmp_path / "runner.log"
    runner.say(log, TEXT, stamp=False)
    out.flush()
    assert raw.getvalue().startswith(b"a ? b")
    assert raw.getvalue().endswith(b"\n")
    assert log.read_bytes() == (TEXT + "\n").encode("utf-8").replace(b"\n", b"\n")


def test_say_logs_before_printing(tmp_path, monkeypatch):
    log = tmp_path / "runner.log"
    seen = []

    class Boom:
        encoding = "cp1252"

        def write(self, s):
            seen.append(log.read_bytes() if log.exists() else b"")
            raise UnicodeEncodeError("charmap", s, 0, 1, "x")

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stdout", Boom())
    runner.say(log, TEXT, stamp=False)  # must not raise
    assert seen and TEXT.encode("utf-8") in seen[0]


def test_echo_plain_stream_without_buffer(monkeypatch):
    class Plain:
        encoding = "utf-8"

        def __init__(self):
            self.got = ""

        def write(self, s):
            self.got += s

        def flush(self):
            pass

    p = Plain()
    monkeypatch.setattr(sys, "stdout", p)
    runner.echo("hi", end="")
    assert p.got == "hi"
