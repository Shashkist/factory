"""Exam for #499, review round 2 of PR #513 (decision D168).

1. `progress.scrub` replaces a whole path, with spaces inside folder names, for every path form:
   Git Bash (`/c/...`), macOS (`/Users/...`), `/mnt/...`, UNC, `\\\\?\\` long paths and a drive
   path whose folder names hold an apostrophe, `&` or `,`. The private words are gone and the
   text before the path is kept.
2. Text with no path stays unchanged. (A space in the LAST segment is a stated limit of D168 and
   is not pinned either way.)
3. `retro collect` scrubs the text of an `OSError` (`gh ... failed: <exc>`, `git ... failed:
   <exc>`) like it scrubs stderr.
4. `owner_files.decisions` whose last name is only dots and spaces is one problem.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import env
from test_issue_2_profile import check, problem_paths, profile_api, tree, write
from test_issue_499_retro_due_followups_4 import profile_text, progress_api

# --- case 1: a whole path with spaces in folder names, every path form ---

# (text before, path, private fragments that must be gone)
SPACE_PATHS = [
    (
        "failed to read ",
        "/c/Users/First Last/AppData/gh/hosts.yml",
        ["First", "Last", "AppData", "hosts.yml"],
    ),
    (
        "failed to read ",
        "/Users/First Last/Library/gh/hosts.yml",
        ["First", "Last", "Library", "hosts.yml"],
    ),
    ("cannot stat ", "/mnt/data/First Last/f.db", ["First", "Last", "data", "f.db"]),
    (
        "failed to read ",
        "\\\\server\\share\\First Last\\AppData\\hosts.yml",
        ["server", "share", "First", "Last", "AppData", "hosts.yml"],
    ),
    (
        "failed to read ",
        "\\\\?\\C:\\Users\\First Last\\AppData\\hosts.yml",
        ["Users", "First", "Last", "AppData", "hosts.yml"],
    ),
    (
        "failed to read ",
        "C:\\Users\\Jo O'Neil Smith\\AppData\\hosts.yml",
        ["Users", "Jo", "O'Neil", "Neil", "Smith", "AppData", "hosts.yml"],
    ),
    (
        "failed to read ",
        "C:\\Users\\Smith & Sons, Ltd\\AppData\\hosts.yml",
        ["Users", "Smith", "Sons", "Ltd", "AppData", "hosts.yml"],
    ),
]
SPACE_IDS = [
    "gitbash-c-root",
    "macos-users",
    "posix-mnt",
    "unc",
    "long-path",
    "apostrophe",
    "ampersand-comma",
]


@pytest.mark.parametrize(("before", "path", "gone"), SPACE_PATHS, ids=SPACE_IDS)
def test_r2_c1_scrub_replaces_the_whole_path_with_spaces_in_folder_names(
    before: str, path: str, gone: list[str]
) -> None:
    out = progress_api().scrub(before + path)
    assert "<path>" in out, out
    for fragment in gone:
        assert fragment not in out, (fragment, out)
    assert out.startswith(before.strip()), out


@pytest.mark.parametrize(("before", "path", "gone"), SPACE_PATHS, ids=SPACE_IDS)
def test_r2_c1_clean_replaces_the_whole_path_with_spaces_too(
    before: str, path: str, gone: list[str]
) -> None:
    out = progress_api().clean(before + path)
    for fragment in gone:
        assert fragment not in out, (fragment, out)


# --- case 2: text with no path is unchanged ---

NO_PATH = [
    "time 10:30",
    "see https://github.com/Shashkist/factory/pull/513 for details",
    "see c: drive",
    "ratio 3:4 and a/b are fine",
]


@pytest.mark.parametrize("text", NO_PATH)
def test_r2_c2_text_without_a_path_is_unchanged(text: str) -> None:
    assert progress_api().scrub(text) == text


# --- case 3: retro collect scrubs the text of an OSError ---

FAKE_TOOL = """\
import sys

sys.stdout.write("[]\\n")
"""

SITE = """\
import os
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which
_TOOLS = ("gh", "git")


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in _TOOLS:
        if os.environ.get("FAKE_OSERROR") == str(args[0]):
            raise OSError(os.environ["FAKE_OSERROR_TEXT"])
        args = [sys.executable, _FAKE, str(args[0]), *args[1:]]
    _init(self, args, *a, **k)


def _which_fake(cmd, *a, **k):
    found = _which(cmd, *a, **k)
    return found or (str(cmd) if str(cmd) in _TOOLS else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_fake
"""

OS_TEXTS = [
    "[WinError 267] bad directory: 'C:\\Users\\First Last\\x'",
    "[Errno 2] No such file or directory: '/home/first last/x'",
    "cannot run in /Users/First Last/work/x",
]
OS_IDS = ["windows-space", "posix-home-space", "macos-space"]
OS_LEAKS = ["First", "Last", "first last", "Users", "work"]


def collect_oserror(base: Path, tool: str, text: str) -> subprocess.CompletedProcess[str]:
    cwd = base / "work"
    (cwd / ".factory").mkdir(parents=True)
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
            "FAKE_OSERROR": tool,
            "FAKE_OSERROR_TEXT": text,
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
@pytest.mark.parametrize("text", OS_TEXTS, ids=OS_IDS)
def test_r2_c3_retro_collect_scrubs_the_text_of_an_oserror(
    tmp_path: Path, tool: str, text: str
) -> None:
    r = collect_oserror(tmp_path, tool, text)
    out = r.stdout + r.stderr
    # the injected failure was reached: a no-verdict that names the tool
    assert r.returncode == 4, out
    assert f"{tool} " in r.stderr and "failed" in r.stderr, out
    for fragment in OS_LEAKS:
        assert fragment not in out, (fragment, out)
    assert "Traceback" not in r.stderr


# --- case 4: decisions whose last name is only dots and spaces ---

DOTS_AND_SPACES = ["docs/...", "docs/ ", "...", "   ", "docs/. .", "docs/factory/.. "]
DOTS_IDS = [
    "docs-three-dots",
    "docs-space",
    "three-dots",
    "whitespace-only",
    "dot-space-dot",
    "dotdot-space",
]


@pytest.mark.parametrize("decisions", DOTS_AND_SPACES, ids=DOTS_IDS)
def test_r2_c4_decisions_with_a_last_name_of_dots_and_spaces_is_one_problem(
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


@pytest.mark.parametrize("decisions", ["docs/profile.md", "docs/v1.0/D.md", "docs/a b/D.md"])
def test_r2_c4_control_a_normal_file_value_passes(tmp_path: Path, decisions: str) -> None:
    f = write(tmp_path / "proj", profile_text(decisions))
    t = tree(tmp_path)
    for root in (None, t):
        _, problems = profile_api().load_profile(f, root=root)
        assert problems == [], (root, problems)
    r = check(f, cwd=t)
    assert r.returncode == 0, r.stdout + r.stderr
