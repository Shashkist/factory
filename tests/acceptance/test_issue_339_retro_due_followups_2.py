"""Exam for #339: follow-ups 2 of `factory-tools retro due` (review round 2 of #337, issue #218).

Contract chosen here, from the issue and decision D142 (D112 amendment 1 keeps the older rules;
every older retro due exam stays as it is). The `gh` reply is faked as in the #218 exam (the same
sitecustomize hook and `fake_gh_raw.py`); exit 4 is no verdict with a reason on stderr and nothing
on stdout:

1. Item 1 (privacy). The reason of a README without a start date names the README relative to the
   repository root, `docs/factory/retros/README.md` (forward or back slashes), and no absolute path
   of the checkout, the temp folder or the home folder appears in stdout or stderr. The same holds
   for a README that cannot be read, and when the profile is given from inside `.factory/`.
2. Item 2. `gh` exiting 0 with empty stdout is no verdict (exit 4), never "0 issues closed".
3. Item 3. Deeply nested JSON from `gh` (100000 nested `[` or `{`) is no verdict (exit 4), with no
   traceback on stderr.
4. Item 4 (D142). `closedAt` is parsed whole as an ISO 8601 timestamp. `2026-12-01garbage`, the
   date-only `2026-12-01`, an empty string and a trailing-junk timestamp give no verdict; `Z`
   and offset timestamps are counted; a long bad value is never echoed into the reason.
5. Item 5 and D142 in docs/tools.md, section `factory-tools retro due`, compared lower case with
   whitespace folded to single spaces. The stable phrases are:
   - `a list entry without a string closedat is no verdict` (backticks around closedAt ignored);
   - `a symlinked .factory is followed` (backticks ignored);
   - `one readme per repository` (backticks ignored).
"""

import re
from pathlib import Path

import pytest
from helpers import ROOT
from test_issue_168_retro_due import RETROS, World, ago, iso
from test_issue_218_retro_due_followups import dateless, run_in, run_raw

TOOLS = ROOT / "docs" / "tools.md"
README_REL = "docs/factory/retros/README.md"


def uniform(text: str) -> str:
    return " ".join(text.replace("`", "").replace("\\", "/").split()).lower()


def absolute_leaks(w: World, text: str) -> list[str]:
    spots = {
        str(w.cwd), w.cwd.as_posix(), str(w.base), w.base.as_posix(),
        str(w.home), w.home.as_posix(),
    }  # fmt: skip
    found = [s for s in spots if s in text]
    user = Path.home().name
    if len(user) > 2 and user.lower() in text.lower():
        found.append(user)
    return found


# --- item 1: the README in the reason is relative ---


def test_item1_the_dateless_readme_reason_names_the_readme_relative_to_the_root(
    tmp_path: Path,
) -> None:
    w = dateless(tmp_path)
    r = w.due()
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert README_REL in r.stderr.replace("\\", "/"), r.stderr
    assert "date" in r.stderr.lower(), r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr


def test_item1_the_reason_stays_relative_with_the_profile_given_from_inside_dot_factory(
    tmp_path: Path,
) -> None:
    w = dateless(tmp_path)
    r = run_in(w, w.cwd / ".factory", "--profile", "factory.yaml")
    assert r.returncode == 4, r.stdout + r.stderr
    assert README_REL in r.stderr.replace("\\", "/"), r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr


def test_item1_an_unreadable_readme_reason_is_relative_too(tmp_path: Path) -> None:
    w = World(tmp_path)
    folder = w.cwd / RETROS
    folder.mkdir(parents=True)
    (folder / "README.md").write_bytes(b"\xff\xfe\xfa not utf-8 \x80\x81")
    w.close_issues(3, ago(0))
    r = w.due()
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert README_REL in r.stderr.replace("\\", "/"), r.stderr
    assert absolute_leaks(w, r.stdout + r.stderr) == [], r.stderr
    assert "Traceback" not in r.stderr


# --- items 2 and 3: an empty or deeply nested reply of gh ---


def test_item2_empty_stdout_with_exit_0_is_no_verdict_not_zero_issues(tmp_path: Path) -> None:
    r, calls = run_raw(tmp_path, "", ago(8))
    assert calls.is_file(), "gh was never asked"
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert r.stderr.strip(), "the reason must be on stderr"
    assert "Traceback" not in r.stderr, r.stderr
    assert "issues closed" not in (r.stdout + r.stderr).lower()


@pytest.mark.parametrize("piece", ["[", '{"a":'], ids=["arrays", "objects"])
def test_item3_deeply_nested_json_is_no_verdict_without_a_traceback(
    tmp_path: Path, piece: str
) -> None:
    r, calls = run_raw(tmp_path, piece * 100000, ago(8))
    assert calls.is_file(), "gh was never asked"
    assert r.returncode == 4, r.stdout + r.stderr[-500:]
    assert "Traceback" not in r.stderr, r.stderr[-500:]
    assert "RecursionError" not in r.stderr, r.stderr[-500:]
    assert r.stderr.strip() and not r.stdout.strip(), (r.stdout, r.stderr[-500:])


# --- item 4: closedAt is parsed whole ---


def issue(n: int, closed: str) -> str:
    return f'{{"number": {n}, "closedAt": "{closed}"}}'


GOOD_Z = iso(ago(9)) + "T10:00:00Z"
GOOD_OFFSET = iso(ago(9)) + "T10:00:00+02:00"
LONG_BAD = iso(ago(9)) + "T10:00:00Z" + "x" * 200


@pytest.mark.parametrize(
    "bad",
    [
        "2026-12-01garbage",
        "2026-12-01",
        iso(ago(9)) + "garbage",
        iso(ago(9)),
        iso(ago(9)) + "T10:00:00Zgarbage",
        iso(ago(9)) + "T25:00:00Z",
        "",
        "garbage",
        LONG_BAD,
        "x" * 300,
    ],
    ids=["issue-example", "date-only", "date-garbage", "date-only-relative", "junk-after-time",
         "bad-hour", "empty", "garbage", "long-junk-after-time", "long-junk"],
)  # fmt: skip
def test_item4_a_closedat_that_is_not_a_whole_timestamp_is_no_verdict(
    tmp_path: Path, bad: str
) -> None:
    r, calls = run_raw(tmp_path, "[" + issue(1, bad) + "]", ago(8))
    assert calls.is_file(), "gh was never asked"
    assert r.returncode == 4, r.stdout + r.stderr
    assert "Traceback" not in r.stderr, r.stderr
    assert r.stderr.strip() and not r.stdout.strip(), (r.stdout, r.stderr)
    assert "not due" not in (r.stdout + r.stderr).lower()
    if len(bad) > 25:
        assert bad not in r.stderr, "a long bad value must not be echoed"
        assert "x" * 50 not in r.stderr, "a long bad value must not be echoed"


def test_item4_one_bad_entry_among_good_ones_is_no_verdict(tmp_path: Path) -> None:
    entries = [issue(1, GOOD_Z), issue(2, "2026-12-01garbage"), issue(3, GOOD_Z)]
    reply = "[" + ",".join(entries) + "]"
    r, _ = run_raw(tmp_path, reply, ago(8))
    assert r.returncode == 4, r.stdout + r.stderr
    assert not r.stdout.strip(), r.stdout
    assert r.stderr.strip() and "Traceback" not in r.stderr


@pytest.mark.parametrize(
    "closed",
    [GOOD_Z, GOOD_OFFSET, iso(ago(9)) + "T10:00:00.123Z", iso(ago(9)) + "T10:00:00-05:00"],
    ids=["z", "plus-offset", "fraction", "minus-offset"],
)
def test_item4_a_whole_timestamp_is_counted(tmp_path: Path, closed: str) -> None:
    # retro 10 days ago (the report of raw_world); the issue closed 9 days ago; today 8 days ago
    r, _ = run_raw(tmp_path, "[" + issue(1, closed) + "]", ago(8))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "Traceback" not in r.stderr
    assert re.search(r"\b1 issues closed\b", r.stdout), r.stdout


def test_item4_z_and_offset_timestamps_are_counted_together(tmp_path: Path) -> None:
    reply = "[" + issue(1, GOOD_Z) + "," + issue(2, GOOD_OFFSET) + "]"
    r, _ = run_raw(tmp_path, reply, ago(8))
    assert r.returncode == 1, r.stdout + r.stderr
    assert re.search(r"\b2 issues closed\b", r.stdout), r.stdout


def test_item4_an_issue_closed_before_the_last_retro_is_not_counted(tmp_path: Path) -> None:
    before = iso(ago(12)) + "T10:00:00+02:00"
    reply = "[" + issue(1, before) + "," + issue(2, GOOD_Z) + "]"
    r, _ = run_raw(tmp_path, reply, ago(8))
    assert r.returncode == 1, r.stdout + r.stderr
    assert re.search(r"\b1 issues closed\b", r.stdout), r.stdout


# --- item 5 and D142: docs/tools.md ---


def retro_due_section() -> str:
    text = TOOLS.read_text(encoding="utf-8")
    m = re.search(r"^### `factory-tools retro due`\n(.*?)(?=^### |\Z)", text, re.M | re.S)
    assert m, "docs/tools.md has no section '### `factory-tools retro due`'"
    return uniform(m.group(1))


def test_item5_docs_say_an_entry_without_a_string_closedat_is_no_verdict() -> None:
    assert "a list entry without a string closedat is no verdict" in retro_due_section()


def test_d142_docs_say_a_symlinked_dot_factory_is_followed() -> None:
    assert "a symlinked .factory is followed" in retro_due_section()


def test_d142_docs_state_one_readme_per_repository() -> None:
    assert "one readme per repository" in retro_due_section()
