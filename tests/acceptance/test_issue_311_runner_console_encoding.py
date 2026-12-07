"""Issue #311: the runner never loses a pass's output and never fails a finished pass because of
the console's encoding.

The owner's trial: `runner once --agent opencode` on a Windows laptop whose console code page is
cp1252 ran a pass to the end, then crashed in `say()` (`print(text)` raised UnicodeEncodeError
on an arrow), exited 1, and `runner.log` never got the pass output (the print came first).

What the exam pins (acceptance criteria 1 to 3; observable behaviour only):
  - The child `runner once` has a strict cp1252 stdout/stderr (`PYTHONIOENCODING=cp1252:strict`),
    so the characters below cannot be shown and a plain `print` raises.
  - The fake pass writes UTF-8 bytes (an arrow, curly quotes, a check mark and Hebrew) and exits
    0 or 3. The fake does not use its own text stdout: it would die on the same console.
  - The runner exits exactly as it does on a UTF-8 console: 0 for a finished pass, 1 for a pass
    that failed (the runner maps the pass code to its own: "pass failed with exit code 3"). It
    prints no traceback and no UnicodeEncodeError.
  - `runner.log` (next to the lock) holds the exact UTF-8 text of the pass output, read as bytes,
    and the closing line ("pass done" or "pass failed with exit code 3") after it.
  - The same for `--agent opencode` and `--agent claude`.
Contract for the implementer: the log is written first, as UTF-8; what the console cannot show
is replaced (or stdout is reconfigured), never raised. A fix that writes the log in the console
encoding, or that swallows the error around the log, fails the byte checks below.
"""

from pathlib import Path

import pytest
from test_issue_133_runner import READY, issue
from test_issue_140_runner import OWorld

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

ARROW = "→"
QUOTES = "“" + "quoted" + "”"
CHECK = "✓"
HEBREW = "שלום עולם"
LINES = [
    f"step 1 {ARROW} step 2",
    f"he said {QUOTES}",
    f"{CHECK} tests passed",
    f"{HEBREW} (hebrew)",
]
PASS_TEXT = "\n".join(LINES)

FAKE_UTF8_PASS = '''\
import os
import sys

lines = [
    "step 1 \\u2192 step 2",
    "he said \\u201cquoted\\u201d",
    "\\u2713 tests passed",
    "\\u05e9\\u05dc\\u05d5\\u05dd \\u05e2\\u05d5\\u05dc\\u05dd (hebrew)",
]
data = ("\\n".join(lines) + "\\n").encode("utf-8")
sys.stdout.buffer.write(data)
sys.stdout.buffer.flush()
sys.exit(int(os.environ.get("FAKE_PASS_EXIT", "0")))
'''

CONSOLES = ["cp1252:strict", "cp1252"]


def world(tmp_path: Path) -> OWorld:
    w = OWorld(tmp_path, {"5": issue("Ready five", [READY])})
    for name in ("opencode", "claude"):
        (w.fake / (name + ".py")).write_text(FAKE_UTF8_PASS, encoding="utf-8")
    return w


def run_once(w: OWorld, agent: str, console: str, pass_exit: int) -> tuple[int, str, bytes]:
    extra: dict[str, str] = {"PYTHONIOENCODING": console, "FAKE_PASS_EXIT": str(pass_exit)}
    argv = ["runner", "once", "--agent", agent, "--repo", "o/n", "--repo-dir", str(w.repo_dir),
            "--lock", str(w.lock), "--max-minutes", "5"]
    rc, text = w.run(*argv, extra=extra)
    path = w.base / "runner.log"
    raw = path.read_bytes() if path.exists() else b""
    # Windows text mode writes CRLF; the text itself is what is pinned.
    return rc, text.replace("\r\n", "\n"), raw.replace(b"\r\n", b"\n")


def check_log(log: bytes, text: str, closing: str) -> None:
    assert log, f"runner.log is missing or empty\n{text}"
    for piece in (ARROW, QUOTES, CHECK, HEBREW):
        assert piece.encode("utf-8") in log, f"{piece!r} not in runner.log as UTF-8\n{text}"
    block = PASS_TEXT.encode("utf-8")
    assert block in log, f"the exact pass output is not in runner.log\n{text}"
    assert closing in log.decode("utf-8"), f"closing line {closing!r} missing\n{text}"
    end = log.rindex(closing.encode("utf-8"))
    assert log.index(block) < end, "the output comes before the end line"


def check_quiet(text: str) -> None:
    assert "UnicodeEncodeError" not in text, text
    assert "Traceback" not in text, text
    assert "charmap" not in text, text


@pytest.mark.parametrize("console", CONSOLES)
@pytest.mark.parametrize("agent", ["opencode", "claude"])
def test_a_finished_pass_survives_a_cp1252_console(
    tmp_path: Path, agent: str, console: str
) -> None:
    w = world(tmp_path)
    rc, text, log = run_once(w, agent, console, 0)
    check_quiet(text)
    assert rc == 0, text
    check_log(log, text, "pass done")
    assert not w.lock.exists()


@pytest.mark.parametrize("console", CONSOLES)
@pytest.mark.parametrize("agent", ["opencode", "claude"])
def test_a_failed_pass_keeps_its_own_exit_code_on_a_cp1252_console(
    tmp_path: Path, agent: str, console: str
) -> None:
    w = world(tmp_path)
    rc, text, log = run_once(w, agent, console, 3)
    check_quiet(text)
    assert rc == 1, text  # the runner's code for a failed pass, not a crash
    check_log(log, text, "pass failed with exit code 3")
    assert not w.lock.exists()


@pytest.mark.parametrize("agent", ["opencode", "claude"])
def test_the_console_still_shows_the_run_with_replacement_characters(
    tmp_path: Path, agent: str
) -> None:
    """The console is not silenced: what it can show (ASCII text, the end line) is printed."""
    w = world(tmp_path)
    rc, text, _ = run_once(w, agent, "cp1252:strict", 0)
    assert rc == 0, text
    assert "step 1" in text and "tests passed" in text and "pass done" in text, text


@pytest.mark.parametrize("agent", ["opencode", "claude"])
@pytest.mark.parametrize("pass_exit", [0, 3])
def test_a_utf8_console_is_unchanged(tmp_path: Path, agent: str, pass_exit: int) -> None:
    """Control: the same pass on a UTF-8 console gives the same exit code and the same log."""
    w = world(tmp_path)
    rc, text, log = run_once(w, agent, "utf-8", pass_exit)
    check_quiet(text)
    assert rc == (0 if pass_exit == 0 else 1), text
    check_log(log, text, "pass done" if pass_exit == 0 else "pass failed with exit code 3")
    assert PASS_TEXT in text, "a UTF-8 console shows the text itself"


def test_the_log_is_not_in_the_console_encoding(tmp_path: Path) -> None:
    """A log written in cp1252 would hold `?` or fail; the Hebrew bytes must be UTF-8 exactly."""
    w = world(tmp_path)
    rc, text, log = run_once(w, "opencode", "cp1252", 0)
    assert rc == 0, text
    assert log.decode("utf-8")  # strict decode: valid UTF-8 as a whole
    assert HEBREW in log.decode("utf-8")
    assert b"???" not in log
