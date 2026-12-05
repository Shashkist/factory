"""Exam for #268: write-time sensors (`factory-tools sense`), decisions D127.

Everything runs through the real CLI (`python -m factory_tools sense ...`), except the speed and
no-network case, which times `factory_tools.sense.sense_file(path, profile=None, kind=None)` in
process (interpreter start on Windows costs seconds, D42).

Output line of one finding: `<path>:<line>: <sensor id> <advisory|blocking>: <message>`, line 0
for a whole-file finding. Exit 0: no findings or only advisory ones; 2: any blocking finding;
4: a missing file or a bad profile.

Fixtures that look like a secret, an address or a home path are built at run time (this
repository's own scanners must not flag the exam). `PROFILE` is looked up as
`.factory/factory.yaml` in the directory the command runs in.
"""

import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env

SRC = ROOT / "src"

# ---- fixtures built at run time ------------------------------------------------------------

GH = "gh" + "p_"
IP = ".".join(["10", "20", "30", "40"])
SECRET36 = GH + "A1" * 18
SECRET35 = GH + "A" * 35
PAT22 = "github" + "_pat_" + "a1B2" * 5 + "cd"
PAT21 = "github" + "_pat_" + "a1B2" * 5 + "c"
AWS16 = "AK" + "IA" + "ABCDEFGH01234567"
AWS15 = "AK" + "IA" + "ABCDEFGH0123456"
KEY_HEADER = "-----" + "BEGIN RSA PRIVATE" + " KEY-----"
WIN_BACK = "C:" + "\\" + "Users" + "\\" + "alice" + "\\" + "work"
WIN_FWD = "C:" + "/" + "Users" + "/" + "alice" + "/" + "work"
WIN_PUBLIC = "C:" + "\\" + "Users" + "\\" + "Public" + "\\" + "Documents"
LINUX_HOME = "/" + "home" + "/" + "alice" + "/" + "work"
MAC_HOME = "/" + "Users" + "/" + "alice" + "/" + "work"
HOSTNAME = socket.gethostname()

LINE = re.compile(
    r"^(?P<path>.+?):(?P<line>\d+): (?P<sensor>[a-z0-9-]+) (?P<mode>advisory|blocking): "
)

ISSUE_OK = (
    "**Goal.** Catch mistakes early.\n\n**Acceptance criteria**\n1. It works.\n\nDepends on: none\n"
)
PR_OK = "Adds the thing.\n\nCloses #12\n"
MIN = 'methodology: "1"\n'


# ---- helpers -------------------------------------------------------------------------------


def run(*args: str, cwd: Path, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "sense", *args],
        cwd=cwd,
        env=env(),
        input=stdin if stdin is not None else "",
        capture_output=True,
        text=True,
        timeout=120,
    )
    if "invalid choice" in r.stderr and "sense" in r.stderr:
        pytest.fail("`factory-tools sense` does not exist: " + r.stderr.strip()[-200:])
    return r


def findings(r: subprocess.CompletedProcess[str]) -> list[tuple[str, int, str, str]]:
    out = []
    for text in (r.stdout, r.stderr):
        for ln in text.splitlines():
            m = LINE.match(ln)
            if m:
                out.append((m["path"], int(m["line"]), m["sensor"], m["mode"]))
    return out


def of(r: subprocess.CompletedProcess[str], sensor: str) -> list[tuple[str, int, str, str]]:
    return [f for f in findings(r) if f[2] == sensor]


def write(base: Path, name: str, text: str) -> str:
    p = base / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")
    return name


def profile(base: Path, extra: str) -> None:
    write(base, ".factory/factory.yaml", MIN + extra)


def sensors_yaml(*entries: str) -> str:
    return "sensors:\n" + "".join(f"  - {e}\n" for e in entries)


def git(base: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=base, check=True, capture_output=True, text=True)


def repo(base: Path, extra_profile: str | None = None) -> Path:
    git(base, "init", "-q")
    git(base, "config", "user.email", "t@example.invalid")
    git(base, "config", "user.name", "t")
    if extra_profile is not None:
        profile(base, extra_profile)
    return base


def sense_api() -> Any:
    sys.path.insert(0, str(SRC))
    try:
        import factory_tools.sense as mod  # noqa: PLC0415
    finally:
        sys.path.remove(str(SRC))
    return mod


# ---- criterion 1 + 2: exit codes, line format, missing file --------------------------------


def test_clean_file_has_no_findings_and_exit_0(tmp_path: Path) -> None:
    name = write(tmp_path, "notes.txt", "hello\nworld\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert findings(r) == []


def test_missing_file_is_exit_4_one_line_no_traceback(tmp_path: Path) -> None:
    r = run("nope.txt", cwd=tmp_path)
    assert r.returncode == 4, r.stdout + r.stderr
    assert "Traceback" not in r.stdout + r.stderr
    lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
    assert len(lines) == 1, lines
    assert findings(r) == []


def test_several_paths_each_get_their_own_findings(tmp_path: Path) -> None:
    a = write(tmp_path, "a.txt", f"x\nip {IP}\n")
    b = write(tmp_path, "b.txt", f"ip {IP}\n\nok\n")
    c = write(tmp_path, "c.txt", "nothing\n")
    r = run(a, b, c, cwd=tmp_path)
    assert r.returncode == 2
    assert sorted(of(r, "private-text")) == [
        ("a.txt", 2, "private-text", "blocking"),
        ("b.txt", 1, "private-text", "blocking"),
    ]


def test_blocking_wins_over_advisory_and_both_are_printed(tmp_path: Path) -> None:
    name = write(tmp_path, "issue-1.md", f"no sections here\n{IP}\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert of(r, "issue-body") and all(f[3] == "advisory" for f in of(r, "issue-body"))
    assert ("issue-1.md", 2, "private-text", "blocking") in of(r, "private-text")


# ---- issue-body (advisory) -----------------------------------------------------------------


def test_issue_body_valid_passes(tmp_path: Path) -> None:
    name = write(tmp_path, "issue-5.md", ISSUE_OK)
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "issue-body") == []


@pytest.mark.parametrize(
    "name", ["issue-77.md", "issue-x-y.md", "write-tests.issue.md"], ids=lambda n: n
)
def test_issue_body_applies_to_both_file_name_forms(tmp_path: Path, name: str) -> None:
    write(tmp_path, name, "just words\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0, "advisory findings never fail the command"
    assert len(of(r, "issue-body")) == 3
    assert all(f[0] == name and f[1] == 0 and f[3] == "advisory" for f in of(r, "issue-body"))


@pytest.mark.parametrize(
    ("missing", "text"),
    [
        ("goal", "**Acceptance criteria**\n1. a\n\nDepends on: none\n"),
        ("acceptance", "**Goal.** do it\n\nDepends on: #3\n"),
        ("depends", "**Goal.** do it\n\n## Acceptance criteria\n1. a\n"),
    ],
)
def test_issue_body_one_finding_per_missing_part(tmp_path: Path, missing: str, text: str) -> None:
    name = write(tmp_path, "issue-9.md", text)
    r = run(name, cwd=tmp_path)
    got = of(r, "issue-body")
    assert len(got) == 1, (missing, r.stdout)
    assert r.returncode == 0
    msg = [ln for ln in r.stdout.splitlines() if "issue-body" in ln][0].lower()
    key = {"goal": "goal", "acceptance": "acceptance", "depends": "depends"}[missing]
    assert key in msg, msg


def test_issue_body_accepts_heading_goal_and_lowercase_bold_label(tmp_path: Path) -> None:
    text = "## Goal\nDo it.\n\n**acceptance criteria**\n1. a\n\nDepends on: #4\n"
    name = write(tmp_path, "issue-6.md", text)
    assert of(run(name, cwd=tmp_path), "issue-body") == []


def test_issue_body_near_miss_goal_word_inside_a_sentence_is_not_a_goal(
    tmp_path: Path,
) -> None:
    text = "The goal is vague.\n\n## Acceptance criteria\n1. a\n\nDepends on: none\n"
    name = write(tmp_path, "issue-8.md", text)
    got = of(run(name, cwd=tmp_path), "issue-body")
    assert len(got) == 1


def test_issue_body_does_not_run_on_other_names(tmp_path: Path) -> None:
    name = write(tmp_path, "notes.md", "just words\n")
    r = run(name, cwd=tmp_path)
    assert of(r, "issue-body") == []
    assert of(r, "pr-body") == []


def test_kind_issue_forces_the_issue_sensor_on_any_name(tmp_path: Path) -> None:
    bad = write(tmp_path, "draft.md", "just words\n")
    good = write(tmp_path, "draft2.md", ISSUE_OK)
    assert len(of(run("--kind", "issue", bad, cwd=tmp_path), "issue-body")) == 3
    assert of(run("--kind", "issue", good, cwd=tmp_path), "issue-body") == []


# ---- pr-body (advisory) --------------------------------------------------------------------


def test_pr_body_valid_passes(tmp_path: Path) -> None:
    name = write(tmp_path, "pr-12.md", PR_OK)
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "pr-body") == []


@pytest.mark.parametrize("name", ["pr-3.md", "fix.pr.md"])
def test_pr_body_without_closes_is_one_advisory_finding(tmp_path: Path, name: str) -> None:
    write(tmp_path, name, "Adds the thing.\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert len(of(r, "pr-body")) == 1
    assert of(r, "pr-body")[0][0] == name
    assert of(r, "pr-body")[0][3] == "advisory"


@pytest.mark.parametrize("word", ["Closes", "closes", "Fixes", "FIXES", "Resolves", "resolves"])
def test_pr_body_accepts_every_closing_word(tmp_path: Path, word: str) -> None:
    name = write(tmp_path, "pr-4.md", f"Body.\n\n{word} #41\n")
    assert of(run(name, cwd=tmp_path), "pr-body") == []


def test_pr_body_near_miss_closes_without_a_number(tmp_path: Path) -> None:
    name = write(tmp_path, "pr-4.md", "Body.\n\nCloses #\nCloses the loop\n")
    assert len(of(run(name, cwd=tmp_path), "pr-body")) == 1


@pytest.mark.parametrize(
    "line",
    [
        "Co-Authored-By: Someone <someone@example.invalid>",
        "Generated with a tool",
    ],
)
def test_pr_body_attribution_line_is_one_finding(tmp_path: Path, line: str) -> None:
    name = write(tmp_path, "pr-5.md", PR_OK + f"\n{line}\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert len(of(r, "pr-body")) == 1


def test_pr_body_findings_add_up_one_per_problem(tmp_path: Path) -> None:
    name = write(tmp_path, "pr-6.md", "Body.\nCo-Authored-By: A <a@example.invalid>\n")
    assert len(of(run(name, cwd=tmp_path), "pr-body")) == 2


def test_kind_pr_forces_the_pr_sensor_on_any_name(tmp_path: Path) -> None:
    bad = write(tmp_path, "body.md", "Body.\n")
    good = write(tmp_path, "body2.md", PR_OK)
    assert len(of(run("--kind", "pr", bad, cwd=tmp_path), "pr-body")) == 1
    assert of(run("--kind", "pr", good, cwd=tmp_path), "pr-body") == []


# ---- private-text (blocking) ---------------------------------------------------------------


def test_private_text_ip_is_blocking_on_its_line_and_never_echoed(tmp_path: Path) -> None:
    name = write(tmp_path, "config.txt", f"a\nb\nserver = {IP}\nd\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert of(r, "private-text") == [("config.txt", 3, "private-text", "blocking")]
    assert IP not in r.stdout + r.stderr


@pytest.mark.parametrize(
    "text",
    [
        "version 1.2.3.999",
        "octet 256.1.1.1 too big",
        "version 1.2.3",
        "local 127.0.0.1",
        "any 0.0.0.0",
        "doc 192.0.2.7",
        "doc 198.51.100.9",
        "doc 203.0.113.250",
    ],
)
def test_private_text_ip_near_misses_are_clean(tmp_path: Path, text: str) -> None:
    name = write(tmp_path, "n.txt", text + "\n")
    r = run(name, cwd=tmp_path)
    assert of(r, "private-text") == [], text
    assert r.returncode == 0


def test_private_text_ip_edge_octets_are_flagged(tmp_path: Path) -> None:
    name = write(tmp_path, "n.txt", "x 255.255.255.255 y\n1.1.1.1\n")
    got = of(run(name, cwd=tmp_path), "private-text")
    assert [f[1] for f in got] == [1, 2]


@pytest.mark.parametrize(
    "path",
    [WIN_BACK, WIN_FWD, WIN_PUBLIC, LINUX_HOME, MAC_HOME],
    ids=["win-back", "win-fwd", "win-public", "linux", "mac"],
)
def test_private_text_user_home_path_is_blocking(tmp_path: Path, path: str) -> None:
    name = write(tmp_path, "p.txt", f"ok\nsee {path} here\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert of(r, "private-text") == [("p.txt", 2, "private-text", "blocking")]
    assert path not in r.stdout + r.stderr


@pytest.mark.parametrize("text", ["/home/", "/usr/local/bin/tool", "C:\\Windows\\System32\\x"])
def test_private_text_non_home_paths_are_clean(tmp_path: Path, text: str) -> None:
    name = write(tmp_path, "p.txt", f"see {text}\n")
    r = run(name, cwd=tmp_path)
    assert of(r, "private-text") == [], text


@pytest.mark.parametrize(
    "secret",
    [
        SECRET36,
        "gh" + "o_" + "B2" * 18,
        "gh" + "s_" + "c3" * 18,
        PAT22,
        PAT22 + "_xyz_9",
        AWS16,
        KEY_HEADER,
    ],
    ids=["ghp", "gho", "ghs", "pat22", "pat-long", "aws", "private-key"],
)
def test_private_text_secret_shapes_are_blocking_and_never_echoed(
    tmp_path: Path, secret: str
) -> None:
    name = write(tmp_path, "s.env", f"one\ntwo\nTOKEN={secret}\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert of(r, "private-text") == [("s.env", 3, "private-text", "blocking")]
    assert secret not in r.stdout + r.stderr


@pytest.mark.parametrize(
    "text",
    [SECRET35, PAT21, AWS15, "akia" + "abcdefgh01234567", "gh" + "p_" + "A" * 20, "ghp_"],
    ids=["ghp35", "pat21", "aws15", "aws-lower", "ghp-short", "ghp-bare"],
)
def test_private_text_secret_near_misses_are_clean(tmp_path: Path, text: str) -> None:
    name = write(tmp_path, "s.env", f"TOKEN={text}\n")
    r = run(name, cwd=tmp_path)
    assert of(r, "private-text") == [], text
    assert r.returncode == 0


def test_private_text_one_finding_per_offending_line_in_order(tmp_path: Path) -> None:
    text = f"clean\n{IP}\nclean\n{WIN_BACK}\n{SECRET36}\n"
    name = write(tmp_path, "m.txt", text)
    got = of(run(name, cwd=tmp_path), "private-text")
    assert [f[1] for f in got] == [2, 4, 5]


def test_private_text_allow_marker_skips_only_that_line(tmp_path: Path) -> None:
    text = f"fixture {IP}  # sense: allow\nreal {IP}\n{SECRET36} sense: allow\n"
    name = write(tmp_path, "f.txt", text)
    r = run(name, cwd=tmp_path)
    assert of(r, "private-text") == [("f.txt", 2, "private-text", "blocking")]
    assert r.returncode == 2


def test_private_text_allow_marker_on_every_offending_line_is_clean(tmp_path: Path) -> None:
    name = write(tmp_path, "f.txt", f"{IP} sense: allow\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert findings(r) == []


def test_private_text_skips_binary_files(tmp_path: Path) -> None:
    p = tmp_path / "blob.bin"
    p.write_bytes(b"\x00\x01\x02" + f" {IP} {SECRET36}\n".encode())
    r = run("blob.bin", cwd=tmp_path)
    assert r.returncode == 0
    assert findings(r) == []


def test_private_text_runs_on_any_text_file_name(tmp_path: Path) -> None:
    for name in ("code.py", "deploy.yml", "README", "x.json"):
        write(tmp_path, name, f"a = '{IP}'\n")
        assert of(run(name, cwd=tmp_path), "private-text") == [
            (name, 1, "private-text", "blocking")
        ], name


@pytest.mark.skipif(len(HOSTNAME) < 4, reason="host name shorter than 4 characters")
def test_private_text_own_host_name_is_blocking_whole_word_case_insensitive(
    tmp_path: Path,
) -> None:
    text = f"ok\nlogin on {HOSTNAME.upper()} now\nprefix{HOSTNAME} and {HOSTNAME}zz\n"
    name = write(tmp_path, "h.txt", text)
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert of(r, "private-text") == [("h.txt", 2, "private-text", "blocking")]
    assert HOSTNAME.lower() not in (r.stdout + r.stderr).lower()


@pytest.mark.skipif(len(HOSTNAME) < 4, reason="host name shorter than 4 characters")
def test_private_text_host_name_in_the_allow_line_is_skipped(tmp_path: Path) -> None:
    name = write(tmp_path, "h.txt", f"on {HOSTNAME} sense: allow\n")
    assert of(run(name, cwd=tmp_path), "private-text") == []


# ---- decision-revert (advisory) ------------------------------------------------------------

D_GOOD = (
    "# Decisions\n\n## D1 . first\nBody without it.\n\n"
    "## D2 . second\nWhy.\n\nTo revert: undo the change.\n"
)


def test_decision_revert_last_entry_with_revert_passes(tmp_path: Path) -> None:
    name = write(tmp_path, "DECISIONS.md", D_GOOD)
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "decision-revert") == []


def test_decision_revert_last_entry_without_revert_is_found_on_its_heading(
    tmp_path: Path,
) -> None:
    text = "# Decisions\n\n## D1 . first\nTo revert: x.\n\n## D2 . second\nWhy.\nMore.\n"
    name = write(tmp_path, "DECISIONS.md", text)
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0, "advisory"
    assert of(r, "decision-revert") == [("DECISIONS.md", 6, "decision-revert", "advisory")]


def test_decision_revert_an_earlier_entry_lacking_revert_gives_no_finding(
    tmp_path: Path,
) -> None:
    name = write(tmp_path, "DECISIONS.md", D_GOOD)
    assert of(run(name, cwd=tmp_path), "decision-revert") == []


def test_decision_revert_is_case_insensitive(tmp_path: Path) -> None:
    text = "## D1 . a\nx\n\n## D2 . b\nREVERT by removing the key.\n"
    name = write(tmp_path, "DECISIONS.md", text)
    assert of(run(name, cwd=tmp_path), "decision-revert") == []


def test_decision_revert_in_a_previous_entry_does_not_count_for_the_last(
    tmp_path: Path,
) -> None:
    text = "## D1 . a\nrevert: yes\n\n## D2 . b\nnothing\n\n## D3 . c\nnothing\n"
    name = write(tmp_path, "DECISIONS.md", text)
    assert of(run(name, cwd=tmp_path), "decision-revert") == [
        ("DECISIONS.md", 7, "decision-revert", "advisory")
    ]


def test_decision_revert_stops_at_the_next_heading(tmp_path: Path) -> None:
    text = "## D1 . a\nwhy\n\n## Notes\nrevert something else\n"
    name = write(tmp_path, "DECISIONS.md", text)
    assert of(run(name, cwd=tmp_path), "decision-revert") == [
        ("DECISIONS.md", 1, "decision-revert", "advisory")
    ]


def test_decision_revert_runs_in_a_sub_folder_and_only_on_that_name(tmp_path: Path) -> None:
    bad = "## D1 . a\nno way back\n"
    nested = write(tmp_path, "docs/factory/DECISIONS.md", bad)
    other = write(tmp_path, "docs/factory/NOTES.md", bad)
    assert len(of(run(nested, cwd=tmp_path), "decision-revert")) == 1
    assert of(run(other, cwd=tmp_path), "decision-revert") == []


# ---- exam-and-code (--staged, blocking) ----------------------------------------------------


def stage(base: Path, *names: str) -> None:
    for n in names:
        write(base, n, "x = 1\n")
    git(base, "add", "--", *names)


def test_staged_exam_with_code_is_one_blocking_finding(tmp_path: Path) -> None:
    repo(tmp_path)
    stage(tmp_path, "labs/m/tests/acceptance/test_a.py", "labs/m/app/main.py")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 2, r.stdout + r.stderr
    assert len(of(r, "exam-and-code")) == 1
    assert of(r, "exam-and-code")[0][3] == "blocking"


def test_staged_exam_only_is_fine(tmp_path: Path) -> None:
    repo(tmp_path)
    stage(tmp_path, "tests/acceptance/test_a.py", "labs/m/tests/acceptance/test_b.py")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert of(r, "exam-and-code") == []


def test_staged_code_only_is_fine(tmp_path: Path) -> None:
    repo(tmp_path)
    stage(tmp_path, "src/a.py", "src/b.py")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "exam-and-code") == []


def test_staged_exam_with_docs_only_is_fine(tmp_path: Path) -> None:
    repo(tmp_path)
    stage(tmp_path, "tests/acceptance/test_a.py", "docs/notes.md", "docs/factory/DECISIONS.md")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert of(r, "exam-and-code") == []


def test_staged_ignores_unstaged_changes(tmp_path: Path) -> None:
    repo(tmp_path)
    stage(tmp_path, "tests/acceptance/test_a.py")
    write(tmp_path, "src/unstaged.py", "y = 2\n")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "exam-and-code") == []


def test_staged_uses_the_profiles_exam_globs(tmp_path: Path) -> None:
    repo(tmp_path, "exam:\n  - 'spec/**'\n")
    stage(tmp_path, "spec/a_spec.py", "src/x.py")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 2, r.stdout + r.stderr
    assert len(of(r, "exam-and-code")) == 1


def test_staged_default_glob_is_replaced_by_the_profiles_globs(tmp_path: Path) -> None:
    repo(tmp_path, "exam:\n  - 'spec/**'\n")
    stage(tmp_path, "tests/acceptance/test_a.py", "src/x.py")
    r = run("--staged", cwd=tmp_path)
    assert r.returncode == 0, "with these globs tests/acceptance is code, so nothing is mixed"
    assert of(r, "exam-and-code") == []


# ---- the hook ------------------------------------------------------------------------------


def event(path: str | Path, key: str = "file_path") -> str:
    return json.dumps(
        {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {key: str(path)}}
    )


@pytest.mark.parametrize("key", ["file_path", "filePath"])
def test_hook_blocking_finding_goes_to_stderr_with_exit_2(tmp_path: Path, key: str) -> None:
    write(tmp_path, "a.txt", f"x\n{IP}\n")
    p = tmp_path / "a.txt"
    r = run("--hook", cwd=tmp_path, stdin=event(p, key))
    assert r.returncode == 2, r.stdout + r.stderr
    assert (str(p), 2, "private-text", "blocking") in [
        f for f in findings(r) if f[2] == "private-text"
    ]
    err = [ln for ln in r.stderr.splitlines() if "private-text" in ln]
    assert len(err) == 1
    assert "private-text" not in r.stdout
    assert IP not in r.stdout + r.stderr


def test_hook_advisory_finding_goes_to_stdout_with_exit_0(tmp_path: Path) -> None:
    write(tmp_path, "issue-3.md", "just words\n")
    p = tmp_path / "issue-3.md"
    r = run("--hook", cwd=tmp_path, stdin=event(p))
    assert r.returncode == 0, r.stdout + r.stderr
    out = [ln for ln in r.stdout.splitlines() if "issue-body" in ln]
    assert len(out) == 3
    assert "issue-body" not in r.stderr


def test_hook_with_blocking_and_advisory_splits_the_streams(tmp_path: Path) -> None:
    write(tmp_path, "issue-3.md", f"just words\n{IP}\n")
    r = run("--hook", cwd=tmp_path, stdin=event(tmp_path / "issue-3.md"))
    assert r.returncode == 2
    assert "private-text blocking" in r.stderr
    assert "issue-body advisory" in r.stdout
    assert "issue-body" not in r.stderr
    assert "private-text" not in r.stdout


def test_hook_clean_file_is_silent_exit_0(tmp_path: Path) -> None:
    write(tmp_path, "ok.txt", "fine\n")
    r = run("--hook", cwd=tmp_path, stdin=event(tmp_path / "ok.txt"))
    assert r.returncode == 0
    assert r.stdout.strip() == "" and r.stderr.strip() == ""


@pytest.mark.parametrize(
    "stdin",
    [
        "",
        "not json at all",
        "{broken",
        "[]",
        "null",
        json.dumps({"tool_input": {}}),
        json.dumps({"hook_event_name": "PostToolUse"}),
        json.dumps({"tool_input": {"file_path": ""}}),
    ],
    ids=["empty", "text", "broken", "list", "null", "no-path", "no-tool-input", "empty-path"],
)
def test_hook_unusable_event_exits_0_silently(tmp_path: Path, stdin: str) -> None:
    r = run("--hook", cwd=tmp_path, stdin=stdin)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "" and r.stderr.strip() == ""
    assert "Traceback" not in r.stderr


def test_hook_nonexistent_path_exits_0_silently(tmp_path: Path) -> None:
    r = run("--hook", cwd=tmp_path, stdin=event(tmp_path / "gone.txt"))
    assert r.returncode == 0
    assert r.stdout.strip() == "" and r.stderr.strip() == ""


# ---- project sensors (profile key `sensors:`) ----------------------------------------------


def test_project_sensor_forbid_one_finding_per_matching_line(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: no-todo, pattern: '*.cfgx', mode: advisory, forbid: 'TODO'}"),
    )
    name = write(tmp_path, "a.cfgx", "ok\nTODO one\nok\nTODO two\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "no-todo") == [
        ("a.cfgx", 2, "no-todo", "advisory"),
        ("a.cfgx", 4, "no-todo", "advisory"),
    ]


def test_project_sensor_blocking_mode_fails_the_command(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: no-fixme, pattern: '*.cfgx', mode: blocking, forbid: 'FIXME'}"),
    )
    name = write(tmp_path, "a.cfgx", "ok\nFIXME\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert of(r, "no-fixme") == [("a.cfgx", 2, "no-fixme", "blocking")]


def test_project_sensor_forbid_passes_on_a_valid_file(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: no-fixme, pattern: '*.cfgx', mode: blocking, forbid: 'FIXME'}"),
    )
    name = write(tmp_path, "a.cfgx", "all good\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 0
    assert of(r, "no-fixme") == []


def test_project_sensor_require_gives_one_whole_file_finding_when_nothing_matches(
    tmp_path: Path,
) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: has-header, pattern: '*.cfgx', mode: advisory, require: '^# header'}"),
    )
    name = write(tmp_path, "a.cfgx", "one\ntwo\n")
    r = run(name, cwd=tmp_path)
    assert of(r, "has-header") == [("a.cfgx", 0, "has-header", "advisory")]
    assert r.returncode == 0


def test_project_sensor_require_passes_when_some_line_matches(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: has-header, pattern: '*.cfgx', mode: blocking, require: '^# header'}"),
    )
    name = write(tmp_path, "a.cfgx", "one\n# header here\ntwo\n")
    r = run(name, cwd=tmp_path)
    assert of(r, "has-header") == []
    assert r.returncode == 0


def test_project_sensor_only_runs_on_files_its_pattern_matches(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: no-todo, pattern: '*.cfgx', mode: advisory, forbid: 'TODO'}"),
    )
    name = write(tmp_path, "other.txt", "TODO\n")
    assert of(run(name, cwd=tmp_path), "no-todo") == []


def test_project_sensors_run_beside_the_built_in_ones(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml(
            "{id: no-todo, pattern: '*.cfgx', mode: advisory, forbid: 'TODO'}",
            "{id: has-header, pattern: '*.cfgx', mode: advisory, require: '^# header'}",
        ),
    )
    name = write(tmp_path, "a.cfgx", f"TODO\nip {IP}\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 2
    assert [f[2] for f in findings(r) if f[2] != "has-header"] == ["no-todo", "private-text"]
    assert of(r, "has-header") == [("a.cfgx", 0, "has-header", "advisory")]


def test_project_sensor_applies_through_the_hook_too(tmp_path: Path) -> None:
    profile(
        tmp_path,
        sensors_yaml("{id: no-fixme, pattern: '*.cfgx', mode: blocking, forbid: 'FIXME'}"),
    )
    write(tmp_path, "a.cfgx", "FIXME\n")
    r = run("--hook", cwd=tmp_path, stdin=event(tmp_path / "a.cfgx"))
    assert r.returncode == 2
    assert "no-fixme blocking" in r.stderr


# ---- profile validation of `sensors:` ------------------------------------------------------


def check_profile(base: Path, extra: str) -> subprocess.CompletedProcess[str]:
    profile(base, extra)
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check", ".factory/factory.yaml"],
        cwd=base,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_profile_accepts_valid_sensors(tmp_path: Path) -> None:
    r = check_profile(
        tmp_path,
        sensors_yaml(
            "{id: a-one, pattern: '*.x', mode: advisory, forbid: 'TODO'}",
            "{id: b-two, pattern: 'docs/*.md', mode: blocking, require: '^# '}",
        ),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ok" in r.stdout


BAD_SENSORS = {
    "unknown-mode": "{id: a-one, pattern: '*.x', mode: loud, forbid: 'TODO'}",
    "both": "{id: a-one, pattern: '*.x', mode: advisory, forbid: 'a', require: 'b'}",
    "neither": "{id: a-one, pattern: '*.x', mode: advisory}",
    "bad-regex": "{id: a-one, pattern: '*.x', mode: advisory, forbid: '(unclosed'}",
    "bad-require-regex": "{id: a-one, pattern: '*.x', mode: advisory, require: '[z-a]'}",
    "clash-issue-body": "{id: issue-body, pattern: '*.x', mode: advisory, forbid: 'a'}",
    "clash-pr-body": "{id: pr-body, pattern: '*.x', mode: advisory, forbid: 'a'}",
    "clash-private-text": "{id: private-text, pattern: '*.x', mode: advisory, forbid: 'a'}",
    "clash-decision-revert": "{id: decision-revert, pattern: '*.x', mode: advisory, forbid: 'a'}",
    "clash-exam-and-code": "{id: exam-and-code, pattern: '*.x', mode: advisory, forbid: 'a'}",
    "no-id": "{pattern: '*.x', mode: advisory, forbid: 'a'}",
    "no-mode": "{id: a-one, pattern: '*.x', forbid: 'a'}",
    "no-pattern": "{id: a-one, mode: advisory, forbid: 'a'}",
}


@pytest.mark.parametrize("case", sorted(BAD_SENSORS))
def test_profile_check_reports_a_bad_sensor_entry(tmp_path: Path, case: str) -> None:
    r = check_profile(tmp_path, sensors_yaml(BAD_SENSORS[case]))
    assert r.returncode != 0, r.stdout + r.stderr
    assert re.search(r"^sensors\[0\]", r.stdout, re.M), r.stdout + r.stderr
    assert "unknown key" not in r.stdout, "sensors: must be a known key with its own checks"


@pytest.mark.parametrize("case", sorted(BAD_SENSORS))
def test_sense_with_a_bad_sensor_entry_prints_the_problem_and_exits_4(
    tmp_path: Path, case: str
) -> None:
    profile(tmp_path, sensors_yaml(BAD_SENSORS[case]))
    name = write(tmp_path, "a.x", "fine\n")
    r = run(name, cwd=tmp_path)
    assert r.returncode == 4, r.stdout + r.stderr
    assert "sensors[0]" in r.stdout + r.stderr
    assert findings(r) == []
    assert "Traceback" not in r.stdout + r.stderr


def test_profile_reports_the_index_of_the_bad_entry(tmp_path: Path) -> None:
    r = check_profile(
        tmp_path,
        sensors_yaml(
            "{id: a-one, pattern: '*.x', mode: advisory, forbid: 'a'}",
            BAD_SENSORS["unknown-mode"],
        ),
    )
    assert r.returncode != 0
    assert re.search(r"^sensors\[1\]", r.stdout, re.M), r.stdout
    assert "unknown key" not in r.stdout
    assert "sensors[0]" not in r.stdout


# ---- criterion 3: speed, no network, no model ----------------------------------------------


def test_sense_file_exists_with_the_documented_finding_shape(tmp_path: Path) -> None:
    mod = sense_api()
    p = write(tmp_path, "t.txt", f"a\n{IP}\n")
    got = mod.sense_file(tmp_path / p)
    assert len(got) == 1
    f = got[0]
    assert (f.line, f.sensor, f.mode) == (2, "private-text", "blocking")
    assert isinstance(f.message, str) and f.message
    assert f.path
    assert IP not in f.message
    assert [x.sensor for x in mod.sense_file(tmp_path / p, None, None)] == ["private-text"]


def test_sense_file_kind_forces_the_body_sensors(tmp_path: Path) -> None:
    mod = sense_api()
    p = write(tmp_path, "body.md", "just words\n")
    assert {f.sensor for f in mod.sense_file(tmp_path / p, kind="issue")} == {"issue-body"}
    assert {f.sensor for f in mod.sense_file(tmp_path / p, kind="pr")} == {"pr-body"}


def test_sense_on_a_normal_file_takes_under_a_second_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = sense_api()

    def no_network(*_a: object, **_k: object) -> None:
        raise AssertionError("a sensor touched the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    monkeypatch.setattr(socket, "gethostbyname", no_network)

    lines = [f"line {i}: some ordinary text, version 1.2.3, path /usr/bin/x" for i in range(197)]
    lines[100] = f"leak {IP}"
    p = write(tmp_path, "big.txt", "\n".join(lines) + "\n")
    q = write(tmp_path, "issue-1.md", ISSUE_OK + "\n".join(lines))
    mod.sense_file(tmp_path / p)  # warm up imports and caches
    start = time.perf_counter()
    got = mod.sense_file(tmp_path / p)
    got_issue = mod.sense_file(tmp_path / q)
    elapsed = time.perf_counter() - start
    assert [f.line for f in got if f.sensor == "private-text"] == [101]
    leak_line = ISSUE_OK.count(chr(10)) + 101
    assert [(f.sensor, f.line) for f in got_issue] == [("private-text", leak_line)]
    assert not [f for f in got_issue if f.sensor == "issue-body"]
    assert elapsed < 1.0, f"two senses took {elapsed:.2f} s"


# ---- criterion 4: documentation ------------------------------------------------------------

SENSOR_IDS = ("issue-body", "pr-body", "private-text", "decision-revert", "exam-and-code")


def test_methodology_lists_the_sensors_and_the_profile_key() -> None:
    text = (ROOT / "docs" / "methodology.md").read_text(encoding="utf-8")
    missing = [s for s in SENSOR_IDS if s not in text]
    assert not missing, f"docs/methodology.md does not name {missing}"
    assert "sensors:" in text


def test_tools_doc_documents_the_sense_command() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert "factory-tools sense" in text
