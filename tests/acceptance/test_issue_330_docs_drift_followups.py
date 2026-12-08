"""Issue #330: `factory-tools docs check` follow-ups (D145 is the contract; D107 is the base).

Scope here: criteria 3, 4 and 5 of #330 and the robustness notes of the #331 reviews. Criteria 1
and 2 and the #332 exam notes are #461.

Run as `python -m factory_tools docs check [--root DIR] [--profile PATH]` in a temporary git
repository. Pinned reading of D145:
  markers   a line `<!-- docs-check: off -->` turns checking off until a line
            `<!-- docs-check: on -->` or the end of the file; nothing in between is reported,
            lines after it keep their real numbers; other files are not affected.
  dated     files the profile names as decisions and owner files (their defaults
            `.factory/DECISIONS.md` and `.factory/OWNER.md` when the profile does not say), and
            any file named STATE.md or history.md in any case, are not scanned.
  suffix    `path:line`, `path:line:col` and `path#anchor` in inline code are checked as `path`;
            a missing path is a `missing-file` finding whose target is the path (a trailing
            `:line` or `#anchor` may stay in the target text).
  shapes    `NAME=value factory-tools <word>`, `bash <path>.sh`, `sh <path>.sh` and `./<path>`
            in a fenced block are `missing-command` findings when the word is unknown or the path
            is missing (for `./<path>` `missing-file` is accepted as well).
  never     tracked symlinks, links through a symlink or a Windows junction, and paths that leave
            the root are skipped, never followed.
  #331      a NUL path segment is skipped (on Windows) and never an "unexpected error"; stdout
            closed at start gives no misleading error (report mode 0, enforce mode 1 with
            findings); a pipe closed after more than a pipe buffer of output exits 0; lines split
            on "\\n" only; a git failure other than "not a git repository" is said as what it is.

This module starts a child process and reads a pipe, so it carries the #352 group marker.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import SRC, env, module_file

pytestmark = pytest.mark.xdist_group("process-trees")

PROFILE_OK = 'methodology: "0.1"\n'
OFF = "<!-- docs-check: off -->"
ON = "<!-- docs-check: on -->"


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The exam environment without GIT_* (a hook's variables must not steer fixture git)."""
    e = {k: v for k, v in env(extra).items() if not k.startswith("GIT_")}
    return e


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "user.name=fixture",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        cwd=repo,
        env=clean_env(),
        check=True,
        capture_output=True,
        text=True,
    )


def put(repo: Path, rel: str, content: list[str] | str | bytes) -> None:
    if isinstance(content, bytes):
        data = content
    else:
        text = content if isinstance(content, str) else "\n".join(content) + "\n"
        data = text.encode("utf-8")
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def make_repo(
    tmp_path: Path,
    files: dict[str, list[str] | str | bytes],
    links: tuple[tuple[str, str, bool], ...] = (),
) -> Path:
    """A committed repository. `links` are (path in the repo, target as written, is_dir)
    symlinks that are tracked like any file."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for rel, body in files.items():
        put(repo, rel, body)
    for rel, target, is_dir in links:
        try:
            os.symlink(target, repo / rel, target_is_directory=is_dir)
        except OSError:
            pytest.skip("this machine cannot create symlinks")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fixture")
    return repo


def check(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "docs", "check", *args],
        cwd=repo,
        env=clean_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def lines_of(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln for ln in proc.stdout.split("\n") if ln.strip()]


FINDING = re.compile(r"^(.+?):(\d+): ([a-z-]+): (.*)$")


def findings(proc: subprocess.CompletedProcess[str]) -> list[tuple[str, int, str, str]]:
    out = []
    for ln in lines_of(proc):
        m = FINDING.match(ln)
        if m:
            out.append((m.group(1), int(m.group(2)), m.group(3), m.group(4)))
    return out


def n(lines: list[str], needle: str) -> int:
    """The 1-based number of the first line containing `needle`."""
    for i, line in enumerate(lines, 1):
        if needle in line:
            return i
    raise AssertionError(f"{needle!r} is not in the fixture")


def assert_findings(
    proc: subprocess.CompletedProcess[str], expected: list[tuple[str, int, str, str]]
) -> None:
    """Exactly these findings, in order: (file, line, kind regex, target regex), and the
    summary line that counts them."""
    got = findings(proc)
    shown = proc.stdout + proc.stderr
    assert len(got) == len(expected), shown
    for (f, line, kind, target), (ef, eline, ekind, etarget) in zip(got, expected, strict=True):
        assert (f, line) == (ef, eline), shown
        assert re.fullmatch(ekind, kind), shown
        assert re.fullmatch(etarget, target), shown
    last = lines_of(proc)[-1] if lines_of(proc) else ""
    want = f"docs check: {len(expected)} finding(s)" if expected else "docs check: no drift"
    assert last == want, shown


BASE: dict[str, list[str] | str | bytes] = {
    "scripts/real.py": "print('x')\n",
    "scripts/real.sh": "echo x\n",
    "docs/a.md": ["# A", "", "## sec"],
    "src/pkg/__init__.py": "",
    "src/pkg/there.py": "",
}

CONTROL = "[control](gone-control.md)"


def control(f: str, line: int) -> tuple[str, int, str, str]:
    return (f, line, "dead-link", "gone-control.md")


# ---- region markers ---------------------------------------------------------------------


def test_marker_region_reports_nothing_between_off_and_on(tmp_path: Path) -> None:
    lines = [
        "# T",
        "[before](gone-before.md)",
        OFF,
        "[in-link](gone-in.md) and `docs/gone-in.md` and `factory-tools nonsense-in`",
        "```",
        "python scripts/gone-in.py",
        "```",
        ON,
        "[after](gone-after.md)",
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines})
    proc = check(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert_findings(
        proc,
        [
            ("README.md", n(lines, "gone-before"), "dead-link", "gone-before.md"),
            ("README.md", n(lines, "gone-after"), "dead-link", "gone-after.md"),
        ],
    )


def test_marker_off_without_on_runs_to_the_end_of_the_file(tmp_path: Path) -> None:
    lines = ["# T", "[before](gone-before.md)", OFF, "[x](gone-x.md)", "`docs/gone-y.md`"]
    repo = make_repo(
        tmp_path, {**BASE, "README.md": lines, "other.md": ["# O", "[o](gone-other.md)"]}
    )
    assert_findings(
        check(repo),
        [
            ("README.md", 2, "dead-link", "gone-before.md"),
            ("other.md", 2, "dead-link", "gone-other.md"),
        ],
    )


def test_marker_regions_can_repeat_and_do_not_leak_into_other_files(tmp_path: Path) -> None:
    lines = [
        "# T",
        OFF,
        "[a](gone-a.md)",
        ON,
        "[b](gone-b.md)",
        OFF,
        "[c](gone-c.md)",
        ON,
        "[d](gone-d.md)",
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines, "zzz.md": ["# Z", "[z](gone-z.md)"]})
    assert_findings(
        check(repo),
        [
            ("README.md", 5, "dead-link", "gone-b.md"),
            ("README.md", 9, "dead-link", "gone-d.md"),
            ("zzz.md", 2, "dead-link", "gone-z.md"),
        ],
    )


def test_a_file_with_everything_off_leaves_enforce_mode_green(tmp_path: Path) -> None:
    lines = ["# T", OFF, "[a](gone-a.md) `scripts/gone.sh`", "`factory-tools nonsense`"]
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": lines,
            ".factory/factory.yaml": PROFILE_OK + "docs_check: enforce\n",
        },
    )
    proc = check(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert_findings(proc, [])


# ---- dated records ----------------------------------------------------------------------

DRIFT = ["# D", "[gone](gone-dated.md) and `docs/gone-dated.md`"]


def test_default_decisions_and_owner_files_are_skipped_without_a_profile(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            ".factory/DECISIONS.md": DRIFT,
            ".factory/OWNER.md": DRIFT,
            ".factory/NOTES.md": ["# N", "[n](gone-notes.md)"],
        },
    )
    assert_findings(check(repo), [(".factory/NOTES.md", 2, "dead-link", "gone-notes.md")])


def test_profile_without_owner_files_keeps_the_default_dated_files(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            ".factory/factory.yaml": PROFILE_OK,
            ".factory/DECISIONS.md": DRIFT,
            ".factory/OWNER.md": DRIFT,
            "README.md": ["# T", "[r](gone-readme.md)"],
        },
    )
    assert_findings(check(repo), [("README.md", 2, "dead-link", "gone-readme.md")])


OWNER_FILES = (
    "owner_files:\n  decisions: docs/factory/DECISIONS.md\n  owner: docs/factory/OWNER.md\n"
)


def test_profile_owner_files_are_skipped(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            ".factory/factory.yaml": PROFILE_OK + OWNER_FILES,
            "docs/factory/DECISIONS.md": DRIFT,
            "docs/factory/OWNER.md": DRIFT,
            "docs/factory/OTHER.md": ["# O", "[o](gone-other.md)"],
        },
    )
    assert_findings(check(repo), [("docs/factory/OTHER.md", 2, "dead-link", "gone-other.md")])


def test_profile_option_owner_files_are_skipped(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "docs/factory/DECISIONS.md": DRIFT,
            "docs/factory/OWNER.md": DRIFT,
            "README.md": ["# T", "[r](gone-readme.md)"],
        },
    )
    prof = tmp_path / "elsewhere.yaml"
    prof.write_bytes((PROFILE_OK + OWNER_FILES).encode())
    assert_findings(
        check(repo, "--profile", str(prof)), [("README.md", 2, "dead-link", "gone-readme.md")]
    )


@pytest.mark.parametrize(
    "name",
    [
        "STATE.md",
        "state.md",
        "State.md",
        "docs/factory/STATE.md",
        "history.md",
        "History.md",
        "HISTORY.md",
        "docs/History.md",
    ],
)
def test_state_and_history_files_are_skipped_in_any_case(tmp_path: Path, name: str) -> None:
    repo = make_repo(tmp_path, {**BASE, name: DRIFT, "README.md": ["# T", "[r](gone-readme.md)"]})
    assert_findings(check(repo), [("README.md", 2, "dead-link", "gone-readme.md")])


def test_only_whole_file_names_count_as_dated_records(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "STATES.md": ["# S", "[s](gone-states.md)"],
            "old-history.md": ["# H", "[h](gone-oldhistory.md)"],
            "docs/history/notes.md": ["# N", "[n](gone-notes.md)"],
            "docs/state/README.md": ["# R", "[r](gone-staterm.md)"],
        },
    )
    assert_findings(
        check(repo),
        [
            ("STATES.md", 2, "dead-link", "gone-states.md"),
            ("docs/history/notes.md", 2, "dead-link", "gone-notes.md"),
            ("docs/state/README.md", 2, "dead-link", "gone-staterm.md"),
            ("old-history.md", 2, "dead-link", "gone-oldhistory.md"),
        ],
    )


def test_dated_records_do_not_fail_enforce_mode(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            ".factory/factory.yaml": PROFILE_OK + "docs_check: enforce\n",
            ".factory/DECISIONS.md": DRIFT,
            "STATE.md": DRIFT,
            "docs/history.md": DRIFT,
        },
    )
    proc = check(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert_findings(proc, [])


# ---- path:line, path:line:col, path#anchor ----------------------------------------------


def test_path_with_line_column_or_anchor_is_checked_as_the_path(tmp_path: Path) -> None:
    lines = [
        "# T",
        "ok `docs/a.md:12` and `docs/a.md:12:5` and `docs/a.md#sec` and `docs/a.md#nope`",
        "ok `scripts/real.py:3` and `scripts/real.sh:3:9`",
        "gone `docs/gone1.md:12`",
        "gone `docs/gone2.md:3:7`",
        "gone `docs/gone3.md#top`",
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines})
    assert_findings(
        check(repo),
        [
            ("README.md", 4, "missing-file", r"docs/gone1\.md(:12)?"),
            ("README.md", 5, "missing-file", r"docs/gone2\.md(:3:7)?"),
            ("README.md", 6, "missing-file", r"docs/gone3\.md(#top)?"),
        ],
    )


# ---- shapes that were missed ------------------------------------------------------------


def test_env_prefix_before_factory_tools_is_a_command_position(tmp_path: Path) -> None:
    lines = [
        "# T",
        "`FOO=bar factory-tools frobnicate`",
        "`A=1 B=2 factory-tools quux`",
        "`cd x && FOO=bar factory-tools zing`",
        "`FOO=bar uv run factory-tools plugh`",
        "`FOO=bar factory-tools pick` is a real command.",
        "Prose FOO=bar factory-tools notacommand is not code.",
        "```",
        "DEBUG=1 factory-tools wibble",
        "$ GH_TOKEN=x factory-tools wobble",
        "FOO=bar factory-tools pick --limit 1",
        "```",
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines})
    assert_findings(
        check(repo),
        [
            ("README.md", 2, "missing-command", r".*frobnicate.*"),
            ("README.md", 3, "missing-command", r".*quux.*"),
            ("README.md", 4, "missing-command", r".*zing.*"),
            ("README.md", 5, "missing-command", r".*plugh.*"),
            ("README.md", 9, "missing-command", r".*wibble.*"),
            ("README.md", 10, "missing-command", r".*wobble.*"),
        ],
    )


def test_bash_and_sh_scripts_that_are_gone_are_missing_commands(tmp_path: Path) -> None:
    lines = [
        "# T",
        "`bash scripts/gone1.sh` and `sh scripts/gone2.sh --x`",
        "`bash scripts/real.sh` and `sh scripts/real.sh` exist.",
        "```",
        "bash scripts/gone3.sh",
        "$ sh scripts/gone4.sh now",
        "bash scripts/real.sh",
        "```",
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines})
    assert_findings(
        check(repo),
        [
            ("README.md", 2, "missing-command", r".*scripts/gone1\.sh.*"),
            ("README.md", 2, "missing-command", r".*scripts/gone2\.sh.*"),
            ("README.md", 5, "missing-command", r".*scripts/gone3\.sh.*"),
            ("README.md", 6, "missing-command", r".*scripts/gone4\.sh.*"),
        ],
    )


def test_dot_slash_paths_in_fenced_code_are_checked(tmp_path: Path) -> None:
    lines = [
        "# T",
        "```",
        "./scripts/gone1.sh --flag",
        "$ ./scripts/gone2.sh",
        "./scripts/real.sh",
        "```",
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines})
    assert_findings(
        check(repo),
        [
            ("README.md", 3, "missing-(command|file)", r".*scripts/gone1\.sh.*"),
            ("README.md", 4, "missing-(command|file)", r".*scripts/gone2\.sh.*"),
        ],
    )


# ---- never outside the root -------------------------------------------------------------


def test_paths_that_leave_the_root_are_skipped(tmp_path: Path) -> None:
    (tmp_path / "outside.md").write_text("# out\n")
    lines = [
        "# T",
        "[a](../outside.md) [b](../nope.md) [c](C:/nope.md)",
        "`bash ../nope.sh` `sh /opt/nope.sh` `python ../nope.py` `../nope/x.md`",
        "```",
        "bash ../nope.sh",
        "sh /opt/nope.sh",
        "./../nope.sh",
        "bash C:/nope.sh",
        "```",
        CONTROL,
    ]
    repo = make_repo(tmp_path, {**BASE, "README.md": lines})
    assert_findings(check(repo), [control("README.md", n(lines, "control"))])


def test_tracked_symlinks_are_not_followed(tmp_path: Path) -> None:
    (tmp_path / "outside.md").write_text("[x](gone-outside.md)\n")
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "real-doc.md": ["# R", "[x](gone-real.md)"],
            "README.md": [
                "# T",
                "[f](dl/gone-via-link.md) `dl/gone-token.md` `python dl/gone.py`",
                "`bash dl/gone.sh` and `FOO=1 factory-tools pick`",
                "```",
                "bash dl/gone.sh",
                "./dl/gone.sh",
                "```",
                CONTROL,
            ],
        },
        links=(
            ("ln-in.md", "real-doc.md", False),
            ("ln-out.md", "../outside.md", False),
            ("dl", "docs", True),
        ),
    )
    assert_findings(
        check(repo),
        [control("README.md", 8), ("real-doc.md", 2, "dead-link", "gone-real.md")],
    )


if sys.platform == "win32":

    def test_windows_junctions_are_not_followed(tmp_path: Path) -> None:
        repo = make_repo(
            tmp_path,
            {
                **BASE,
                "README.md": [
                    "# T",
                    "[a](jn-in/gone-a.md) [b](jn-out/gone-b.md) `jn-in/gone-c.md`",
                    "`bash jn-in/gone.sh`",
                    "```",
                    "./jn-in/gone.sh",
                    "```",
                    CONTROL,
                ],
            },
        )
        outside = tmp_path / "outside"
        outside.mkdir()
        for name, target in (("jn-in", repo / "docs"), ("jn-out", outside)):
            made = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(repo / name), str(target)],
                capture_output=True,
                text=True,
            )
            assert made.returncode == 0, made.stdout + made.stderr
        proc = check(repo)
        assert_findings(proc, [control("README.md", 7)])


# ---- #331: a NUL path segment -----------------------------------------------------------


@pytest.mark.parametrize("mode", ["report", "enforce"])
@pytest.mark.parametrize(
    "shape",
    [
        "`NUL/x`",
        "`nul/x.md`",
        "`docs/Nul/x.md`",
        "[l](NUL)",
        "[l](docs/nul/y.md)",
        "`python -m nul`",
        "`python NUL/x.py`",
        "`bash NUL/x.sh`",
    ],
)
def test_a_nul_path_segment_is_not_an_unexpected_error(
    tmp_path: Path, shape: str, mode: str
) -> None:
    lines = ["# T", shape, CONTROL]
    files: dict[str, list[str] | str | bytes] = {**BASE, "README.md": lines}
    if mode == "enforce":
        files[".factory/factory.yaml"] = PROFILE_OK + "docs_check: enforce\n"
    proc = check(make_repo(tmp_path, files))
    assert "unexpected error" not in proc.stderr + proc.stdout, proc.stdout + proc.stderr
    assert proc.returncode == (1 if mode == "enforce" else 0), proc.stdout + proc.stderr
    got = findings(proc)
    assert control("README.md", 3) in got, proc.stdout + proc.stderr
    if sys.platform == "win32":  # there NUL is a device: skipped, never a finding
        assert_findings(proc, [control("README.md", 3)])


# ---- #331: stdout closed at start -------------------------------------------------------

LAUNCH = (
    "import runpy, sys; sys.stdout = None; "
    "sys.argv = ['factory_tools', 'docs', 'check', *sys.argv[1:]]; "
    "runpy.run_module('factory_tools', run_name='__main__')"
)


def run_without_stdout(repo: Path, how: str) -> subprocess.CompletedProcess[str]:
    if how == "none":
        argv = [sys.executable, "-c", LAUNCH]
    else:  # a real closed descriptor, as `>&-` leaves it (POSIX shells)
        argv = ["sh", "-c", 'exec "$@" >&-', "sh", sys.executable, "-m", "factory_tools"]
        argv += ["docs", "check"]
    return subprocess.run(
        argv,
        cwd=repo,
        env=clean_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=120,
    )


CLOSED_HOW = ["none"] if sys.platform == "win32" else ["none", "fd"]


@pytest.mark.parametrize("how", CLOSED_HOW)
def test_closed_stdout_in_report_mode_exits_zero_without_a_misleading_error(
    tmp_path: Path, how: str
) -> None:
    repo = make_repo(tmp_path, {**BASE, "README.md": ["# T", CONTROL]})
    proc = run_without_stdout(repo, how)
    assert proc.returncode == 0, proc.stderr
    assert "unexpected error" not in proc.stderr
    assert "Traceback" not in proc.stderr


@pytest.mark.parametrize("how", CLOSED_HOW)
def test_closed_stdout_in_enforce_mode_exits_one_with_findings(tmp_path: Path, how: str) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": ["# T", CONTROL],
            ".factory/factory.yaml": PROFILE_OK + "docs_check: enforce\n",
        },
    )
    proc = run_without_stdout(repo, how)
    assert proc.returncode == 1, proc.stderr
    assert "unexpected error" not in proc.stderr
    assert "Traceback" not in proc.stderr


@pytest.mark.parametrize("how", CLOSED_HOW)
def test_closed_stdout_in_enforce_mode_exits_zero_without_findings(
    tmp_path: Path, how: str
) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": ["# T", "fine"],
            ".factory/factory.yaml": PROFILE_OK + "docs_check: enforce\n",
        },
    )
    proc = run_without_stdout(repo, how)
    assert proc.returncode == 0, proc.stderr
    assert "unexpected error" not in proc.stderr


# ---- #331: a pipe closed after more than the pipe buffer --------------------------------


def test_a_closed_pipe_after_more_than_a_pipe_buffer_exits_zero(tmp_path: Path) -> None:
    pad = "x" * 200
    body = ["# T"] + [f"[l](gone-{i:05d}-{pad}.md)" for i in range(6000)]
    repo = make_repo(tmp_path, {**BASE, "README.md": body})
    proc = subprocess.Popen(
        [sys.executable, "-m", "factory_tools", "docs", "check"],
        cwd=repo,
        env=clean_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    first = proc.stdout.readline().decode("utf-8", "replace")
    proc.stdout.close()  # the reader goes away; well over 1 MiB is still to come
    try:
        code = proc.wait(timeout=90)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise
    err = proc.stderr.read().decode("utf-8", "replace")
    proc.stderr.close()
    assert first.startswith("README.md:2: dead-link: gone-00000-"), first
    assert code == 0, err
    assert "Traceback" not in err and "unexpected error" not in err, err


# ---- #331: lines split on \n only -------------------------------------------------------

SEPARATORS = ["\x85", "\u2028", "\u2029", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e"]


@pytest.mark.parametrize("sep", SEPARATORS, ids=[f"U+{ord(s):04X}" for s in SEPARATORS])
def test_other_line_separators_keep_editor_line_numbers(tmp_path: Path, sep: str) -> None:
    text = (
        "# T\n"
        f"first{sep}second [a](gone-a.md)\n"
        f"x{sep}y{sep}z\n"
        "[b](gone-b.md)\n"
        f"```{sep}\n"
        "python scripts/gone-c.py\n"
        "```\n"
        "[d](gone-d.md)\n"
    )
    repo = make_repo(tmp_path, {**BASE, "README.md": text.encode("utf-8")})
    assert_findings(
        check(repo),
        [
            ("README.md", 2, "dead-link", "gone-a.md"),
            ("README.md", 4, "dead-link", "gone-b.md"),
            ("README.md", 6, "missing-command", r"scripts/gone-c\.py"),
            ("README.md", 8, "dead-link", "gone-d.md"),
        ],
    )


@pytest.mark.parametrize("sep", SEPARATORS, ids=[f"U+{ord(s):04X}" for s in SEPARATORS])
def test_a_link_across_another_line_separator_is_still_checked(tmp_path: Path, sep: str) -> None:
    text = f"# T\n[te{sep}xt](gone-across.md)\n[ok](docs/a.md)\n[late](gone-late.md)\n"
    repo = make_repo(tmp_path, {**BASE, "README.md": text.encode("utf-8")})
    assert_findings(
        check(repo),
        [
            ("README.md", 2, "dead-link", "gone-across.md"),
            ("README.md", 4, "dead-link", "gone-late.md"),
        ],
    )


@pytest.mark.parametrize("sep", ["\x85", "\u2028", "\u2029"])
def test_a_separator_inside_a_target_is_escaped_on_one_line(tmp_path: Path, sep: str) -> None:
    text = f"# T\n`docs/gone{sep}x.md`\n[late](gone-late.md)\n"
    repo = make_repo(tmp_path, {**BASE, "README.md": text.encode("utf-8")})
    proc = check(repo)
    escaped = sep.encode("unicode_escape").decode()
    assert sep not in proc.stdout, repr(proc.stdout)
    assert_findings(
        proc,
        [
            ("README.md", 2, "missing-file", re.escape(f"docs/gone{escaped}x.md")),
            ("README.md", 3, "dead-link", "gone-late.md"),
        ],
    )


def test_crlf_files_keep_their_line_numbers_and_clean_targets(tmp_path: Path) -> None:
    text = (
        "# T\r\n[a](gone-a.md)\r\n```\r\npython scripts/gone-b.py\r\n```\r\n"
        "`docs/gone-c.md`\r\n[d](gone-d.md)\r\n"
    )
    repo = make_repo(tmp_path, {**BASE, "README.md": text.encode("utf-8")})
    assert_findings(
        check(repo),
        [
            ("README.md", 2, "dead-link", "gone-a.md"),
            ("README.md", 4, "missing-command", r"scripts/gone-b\.py"),
            ("README.md", 6, "missing-file", r"docs/gone-c\.md"),
            ("README.md", 7, "dead-link", "gone-d.md"),
        ],
    )


def test_the_source_has_no_literal_line_separator_characters() -> None:
    path = module_file("factory_tools.docs_check")
    assert path is not None, f"factory_tools.docs_check not found under {SRC}"
    text = path.read_text(encoding="utf-8")
    assert "\u2028" not in text, "U+2028 must be written as an escape"
    assert "\u2029" not in text, "U+2029 must be written as an escape"


# ---- #331: a git failure other than "not a git repository" ------------------------------


def test_a_git_failure_is_reported_as_what_it_is(tmp_path: Path) -> None:
    repo = make_repo(tmp_path, {**BASE, "README.md": ["# T", CONTROL]})
    (repo / ".git" / "index").write_bytes(b"this is not a git index file at all\n" * 4)
    proc = check(repo)
    shown = (proc.stdout + proc.stderr).lower()
    assert "not a git repository" not in shown, shown
    assert "git" in shown, shown
    assert "no drift" not in shown and "finding(s)" not in shown, shown
    assert proc.returncode in (0, 2), shown


def test_a_git_failure_in_enforce_mode_is_an_error_not_a_finding(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": ["# T", CONTROL],
            ".factory/factory.yaml": PROFILE_OK + "docs_check: enforce\n",
        },
    )
    (repo / ".git" / "index").write_bytes(b"this is not a git index file at all\n" * 4)
    proc = check(repo)
    shown = (proc.stdout + proc.stderr).lower()
    assert "not a git repository" not in shown, shown
    assert proc.returncode == 2, shown


def test_a_folder_that_is_not_a_repository_still_says_so_and_exits_two(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    put(plain, "README.md", "# T\n")
    proc = check(plain)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "not a git repository" in (proc.stdout + proc.stderr).lower()
    assert "no drift" not in proc.stdout
