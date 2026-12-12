"""Exam for #499: follow-ups 4 of `factory-tools retro due` (review of #498, issue #451).

Contract chosen here, from the issue:

1. `progress.scrub` replaces a whole absolute path with the placeholder `<path>`: a Windows path
   with a space in a folder name, forward-slash drive paths, lower-case drives, POSIX roots
   (`/mnt/...`, `/home/...`). No fragment of such a path is left. Text without a path is kept.
   (URLs are not pinned here.)
2. `retro collect` never echoes raw `gh` or `git` stderr: a failing call is a no-verdict (exit 4)
   whose message holds no part of an absolute path that the tool wrote to stderr.
3. `progress.clean` drops a BOM (U+FEFF) and the bidi override and isolate characters
   (U+202A-U+202E, U+2066-U+2069); other text is kept.
4. The profile refuses an `owner_files.decisions` that names a directory (the repository root
   itself, or a value ending in `.` or `..`, or in a slash), with exactly one problem on
   `owner_files.decisions`, from the API and from `profile check`. A file path is accepted.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_2_profile import MIN, check, problem_paths, profile_api, tree, write


def progress_api() -> Any:
    sys.path.insert(0, str(ROOT / "src"))
    try:
        import factory_tools.progress as mod  # noqa: PLC0415
    finally:
        sys.path.remove(str(ROOT / "src"))
    return mod


# --- criterion 1: scrub replaces a whole path ---

# (text before, path, fragments that must be gone)
PATHS = [
    (
        "failed to read ",
        "C:\\Users\\First Last\\AppData\\gh\\hosts.yml",
        ["Last", "AppData", "hosts.yml"],
    ),
    (
        "failed to read ",
        "C:/Users/First Last/AppData/gh/hosts.yml",
        ["Last", "AppData", "hosts.yml"],
    ),
    ("open ", "D:/profiles/x.yaml", ["profiles", "x.yaml"]),
    ("open ", "c:/users/dev/secret/token.txt", ["users", "secret", "token.txt"]),
    ("open ", "c:\\users\\dev\\secret\\token.txt", ["users", "secret", "token.txt"]),
    ("cannot stat ", "/mnt/data/private/file.db", ["mnt", "private", "file.db"]),
    ("cannot stat ", "/home/x/work/notes.txt", ["work", "notes.txt"]),
]
PATH_IDS = [
    "windows-space",
    "forward-slash-space",
    "forward-slash-drive",
    "lower-drive-forward",
    "lower-drive-backslash",
    "posix-mnt",
    "posix-home",
]


@pytest.mark.parametrize(("before", "path", "gone"), PATHS, ids=PATH_IDS)
def test_c1_scrub_replaces_a_whole_path(before: str, path: str, gone: list[str]) -> None:
    out = progress_api().scrub(before + path)
    assert "<path>" in out, out
    for fragment in gone:
        assert fragment not in out, (fragment, out)
    assert out.startswith(before.strip()), out


@pytest.mark.parametrize(("before", "path", "gone"), PATHS, ids=PATH_IDS)
def test_c1_clean_replaces_a_whole_path_too(before: str, path: str, gone: list[str]) -> None:
    out = progress_api().clean(before + path)
    for fragment in gone:
        assert fragment not in out, (fragment, out)


def test_c1_a_path_in_the_middle_of_a_line_leaves_no_drive_or_folder_head() -> None:
    out = progress_api().scrub("error: C:\\Users\\First Last\\AppData\\gh\\hosts.yml")
    assert "First" not in out and "Users" not in out, out


def test_c1_control_text_without_a_path_is_unchanged() -> None:
    text = "Review round 2: 12 tests passed, 3 skipped (flaky) in 4.5 s"
    assert progress_api().scrub(text) == text


# --- criterion 2: retro collect never echoes raw gh or git stderr ---

FAKE_TOOL = """\
import os
import sys

tool, args = sys.argv[1], sys.argv[2:]
if os.environ.get("FAKE_FAIL") == tool:
    sys.stderr.write(os.environ["FAKE_STDERR"] + "\\n")
    sys.exit(1)
sys.stdout.write("[]\\n" if tool == "gh" else "")
"""

SITE = """\
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which
_TOOLS = ("gh", "git")


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in _TOOLS:
        args = [sys.executable, _FAKE, str(args[0]), *args[1:]]
    _init(self, args, *a, **k)


def _which_fake(cmd, *a, **k):
    found = _which(cmd, *a, **k)
    return found or (str(cmd) if str(cmd) in _TOOLS else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_fake
"""

STDERR_PATHS = [
    "C:\\Users\\First Last\\AppData\\gh\\hosts.yml",
    "/home/someuser/private/config",
    "D:/profiles/someuser/x.yaml",
]
STDERR_IDS = ["windows-space", "posix-home", "forward-drive"]
LEAK_FRAGMENTS = ["Last", "AppData", "hosts.yml", "someuser", "private", "profiles", "x.yaml"]


def collect(base: Path, tool: str, stderr: str) -> subprocess.CompletedProcess[str]:
    cwd = base / "work"
    (cwd / ".factory").mkdir(parents=True)
    # git is asked for a baseline only of a decisions file that exists (default path)
    (cwd / ".factory" / "DECISIONS.md").write_text("# Decisions\n", encoding="utf-8")
    home = base / "home"
    home.mkdir()
    site = base / "site"
    site.mkdir()
    fake = base / "fake_tool.py"
    fake.write_text(FAKE_TOOL, encoding="utf-8")
    (site / "sitecustomize.py").write_text(SITE.format(fake=str(fake)), encoding="utf-8")
    e = env(
        {
            "FAKE_FAIL": tool,
            "FAKE_STDERR": "fatal: could not read " + stderr,
            "HOME": str(home),
            "USERPROFILE": str(home),
            "LF_PROGRESS_FILE": str(base / "progress.jsonl"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    e["PYTHONPATH"] = str(site) + os.pathsep + e["PYTHONPATH"]
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "factory_tools",
            "retro",
            "collect",
            "--repo",
            "Shashkist/factory",
            "--since",
            "2026-11-01",
            "--today",
            "2026-12-01",
            "--out",
            str(base / "out"),
        ],  # fmt: skip
        cwd=cwd,
        env=e,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize("tool", ["gh", "git"])
@pytest.mark.parametrize("stderr", STDERR_PATHS, ids=STDERR_IDS)
def test_c2_retro_collect_never_echoes_raw_stderr_of_a_failing_call(
    tmp_path: Path, tool: str, stderr: str
) -> None:
    r = collect(tmp_path, tool, stderr)
    text = r.stdout + r.stderr
    # the fake must have been reached: the failure is a no-verdict that names the tool
    assert r.returncode == 4, text
    assert f"{tool} " in r.stderr, text
    for fragment in LEAK_FRAGMENTS:
        assert fragment not in text, (fragment, text)
    assert "Traceback" not in r.stderr


# --- criterion 3: clean drops a BOM and bidi characters ---

BIDI = [chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))]


def test_c3_clean_drops_a_bom() -> None:
    clean = progress_api().clean
    for text in ("\ufeffab cd", "ab\ufeffcd", "ab cd\ufeff"):
        out = clean(text)
        assert "\ufeff" not in out, repr(out)
        assert "ab" in out and "cd" in out, repr(out)


@pytest.mark.parametrize("ch", BIDI, ids=[f"U+{ord(c):04X}" for c in BIDI])
def test_c3_clean_drops_each_bidi_override_and_isolate(ch: str) -> None:
    out = progress_api().clean("pass" + ch + "ed ok" + ch)
    assert ch not in out, repr(out)
    assert "pass" in out and "ok" in out, repr(out)


def test_c3_control_other_text_is_kept() -> None:
    text = "build \u05e9\u05dc\u05d5\u05dd passed \u2014 caf\u00e9 (ok)"
    assert progress_api().clean(text) == text


# --- criterion 4: a decisions value that names a directory is refused ---

DIRECTORIES = [
    ".",
    "./",
    "..",
    "docs/..",
    "docs/factory/",
    "docs/factory/.",
    "docs/factory/..",
    "docs/factory\\",
    "docs/../",
    "docs/factory/../..",
    "docs/./.",
]
DIRECTORY_IDS = [
    "dot",
    "dot-slash",
    "dotdot",
    "docs-dotdot",
    "trailing-slash",
    "ends-dot",
    "ends-dotdot",
    "trailing-backslash",
    "normalises-to-root-slash",
    "climbs-to-root-then-out",
    "dots-only",
]
FILES = [
    "docs/factory/DECISIONS.md",
    ".factory/DECISIONS.md",
    "docs/v1.0/DECISIONS.md",
    "docs/../docs/factory/DECISIONS.md",
]


def profile_text(decisions: str) -> str:
    return MIN + "owner_files:\n  decisions: '" + decisions.replace("'", "''") + "'\n"


@pytest.mark.parametrize("decisions", DIRECTORIES, ids=DIRECTORY_IDS)
def test_c4_the_profile_refuses_a_decisions_value_that_names_a_directory(
    tmp_path: Path, decisions: str
) -> None:
    f = write(tmp_path / "proj", profile_text(decisions))
    t = tree(tmp_path)
    api = profile_api()
    for root in (None, t):
        _, problems = api.load_profile(f, root=root)
        assert problem_paths(problems).count("owner_files.decisions") == 1, (
            root,
            problem_paths(problems),
        )
    r = check(f, cwd=t)
    assert r.returncode == 1, r.stdout + r.stderr
    lines = [ln for ln in r.stdout.splitlines() if "owner_files.decisions" in ln]
    assert len(lines) == 1, r.stdout
    assert "Traceback" not in r.stderr


@pytest.mark.parametrize("decisions", FILES)
def test_c4_control_a_decisions_file_path_is_accepted(tmp_path: Path, decisions: str) -> None:
    f = write(tmp_path / "proj", profile_text(decisions))
    t = tree(tmp_path)
    for root in (None, t):
        _, problems = profile_api().load_profile(f, root=root)
        assert problems == [], (root, problems)
    r = check(f, cwd=t)
    assert r.returncode == 0, r.stdout + r.stderr
