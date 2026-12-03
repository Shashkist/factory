"""Issue #175: `factory-tools docs check` keeps docs true (D107 is the contract).

Run here as `python -m factory_tools docs check [--root DIR] [--profile PATH]` in a temporary
git repository. Pinned reading of the decision:
  output    one line per finding on stdout, `<file>:<line>: <kind>: <target>`, sorted by file
            then line number (numeric), then a summary line `docs check: <n> finding(s)` or
            `docs check: no drift`. File paths are relative to the root with forward slashes.
  target    dead-link: the link target as written (without anchor); missing-file: the path as
            written; missing-command: the script path for `python x.py`, the unknown word for
            `factory-tools <word>` (the tests only require the target text to contain it).
  profile   `--profile PATH`, default `<cwd>/.factory/factory.yaml`; `docs_check` is `report`
            (default) or `enforce`.
"""

import re
import subprocess
from pathlib import Path

import pytest
import yaml
from helpers import ROOT, run_module

PROFILE_OK = 'methodology: "0.1"\n'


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
        check=True,
        capture_output=True,
        text=True,
    )


def put(repo: Path, rel: str, lines: list[str] | str) -> None:
    text = lines if isinstance(lines, str) else "\n".join(lines) + "\n"
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def make_repo(tmp_path: Path, files: dict[str, list[str] | str], untracked=()) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for rel, body in files.items():
        put(repo, rel, body)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fixture")
    for rel, body in untracked:
        put(repo, rel, body)
    return repo


def check(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run_module("factory_tools", "docs", "check", *args, cwd=repo)


def lines_of(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln for ln in proc.stdout.splitlines() if ln.strip()]


BASE = {
    "scripts/real.py": "print('x')\n",
    "docs/a.md": ["# A", "", "## sec"],
    "src/pkg/__init__.py": "",
    "src/pkg/there.py": "",
}

VALID_README = [
    "# Valid",  # 1
    "",
    "Run `factory-tools pick` or `python scripts/real.py`.",  # 3
    "Also `uv run scripts/real.py` and `uv run python scripts/real.py`.",  # 4
    "See [a](docs/a.md), [sec](docs/a.md#sec), [top](#top), [web](https://example.com/x),",  # 5
    "[mail](mailto:a@b.c), [q](docs/a.md?x=1) and the file `docs/a.md`.",  # 6
    "Placeholders `<folder>/retros/<date>.md`, glob `docs/*.md`, flag `--out/x`,",  # 7
    "unknown root `nothere/x.md`, url `https://e.com/docs/x`, `python -m pytest`,",  # 8
    "`python -m pkg.there`.",  # 9
    "```",
    "factory-tools pick --limit 1",
    "python3 scripts/real.py",
    "```",
]


def test_valid_doc_passes_with_no_drift(tmp_path: Path) -> None:
    repo = make_repo(tmp_path, {**BASE, "README.md": VALID_README})
    proc = check(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines_of(proc) == ["docs check: no drift"]


def test_removed_script_is_missing_command(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {**BASE, "README.md": ["# T", "", "Run `python scripts/merge_gate.py` now."]},
    )
    proc = check(repo)
    out = lines_of(proc)
    assert len(out) == 2, proc.stdout
    assert re.fullmatch(r"README\.md:3: missing-command: .*scripts/merge_gate\.py.*", out[0])
    assert out[1] == "docs check: 1 finding(s)"


def test_removed_script_forms_in_fences_and_uv_run(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": [
                "# T",
                "```",
                "python3 scripts/old3.py --x",
                "uv run python scripts/old_uv.py",
                "uv run scripts/old_uv2.py",
                "```",
            ],
        },
    )
    out = lines_of(check(repo))
    assert len(out) == 4, out
    for line_no, name in ((3, "old3.py"), (4, "old_uv.py"), (5, "old_uv2.py")):
        assert re.fullmatch(
            rf"README\.md:{line_no}: missing-command: .*scripts/{re.escape(name)}.*",
            out[line_no - 3],
        ), out
    assert out[3] == "docs check: 3 finding(s)"


def test_unknown_factory_tools_subcommand_is_missing_command(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": ["# T", "", "`factory-tools frobnicate --x`", "`factory-tools pick`"],
        },
    )
    out = lines_of(check(repo))
    assert len(out) == 2, out
    assert re.fullmatch(r"README\.md:3: missing-command: .*frobnicate.*", out[0])
    assert out[1] == "docs check: 1 finding(s)"


def test_missing_python_module_under_a_root_package(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {**BASE, "README.md": ["# T", "`python -m pkg.gone`", "`python -m pkg.there`"]},
    )
    out = lines_of(check(repo))
    assert len(out) == 2, out
    assert re.fullmatch(r"README\.md:2: missing-command: .*pkg\.gone.*", out[0])


def test_dead_link_exact_line_and_anchor_ignored(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": ["# T", "", "[gone](docs/nope.md) and [ok](docs/a.md#whatever)"],
        },
    )
    proc = check(repo)
    assert lines_of(proc) == [
        "README.md:3: dead-link: docs/nope.md",
        "docs check: 1 finding(s)",
    ]


def test_dead_link_with_anchor_on_missing_file_is_reported(tmp_path: Path) -> None:
    repo = make_repo(tmp_path, {**BASE, "README.md": ["# T", "[x](docs/nope.md#part)"]})
    out = lines_of(check(repo))
    assert len(out) == 2, out
    assert re.fullmatch(r"README\.md:2: dead-link: docs/nope\.md.*", out[0])


def test_link_resolves_from_the_linking_files_folder_not_the_root(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": "# Root\n",
            "docs/guide.md": [
                "# G",  # 1
                "[root-only](README.md)",  # 2: exists only relative to the repo root
                "[ok](../README.md)",  # 3
                "[sibling](a.md)",  # 4
                "[bad-sibling](docs/a.md)",  # 5: docs/docs/a.md does not exist
            ],
        },
    )
    assert lines_of(check(repo)) == [
        "docs/guide.md:2: dead-link: README.md",
        "docs/guide.md:5: dead-link: docs/a.md",
        "docs check: 2 finding(s)",
    ]


def test_gone_backticked_repo_path_is_missing_file(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": [
                "# T",
                "Gone: `docs/gone.md` and `scripts/old.sh`.",
                "Not repo paths: `nothere/x.md`, `<d>/x.md`, `docs/*.md`, `-x/y`, `a b/c`.",
            ],
        },
    )
    assert lines_of(check(repo)) == [
        "README.md:2: missing-file: docs/gone.md",
        "README.md:2: missing-file: scripts/old.sh",
        "docs check: 2 finding(s)",
    ]


def test_findings_sorted_by_file_then_numeric_line(tmp_path: Path) -> None:
    body = ["# T"] + [""] * 7 + ["[nine](n9.md)", "[ten](n10.md)"]  # lines 9 and 10
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "zeta.md": ["# Z", "[z](zz.md)"],
            "docs/b.md": body,
            "alpha.md": ["# A", "", "[a](aa.md)"],
        },
    )
    assert lines_of(check(repo)) == [
        "alpha.md:3: dead-link: aa.md",
        "docs/b.md:9: dead-link: n9.md",
        "docs/b.md:10: dead-link: n10.md",
        "zeta.md:2: dead-link: zz.md",
        "docs check: 4 finding(s)",
    ]


def test_untracked_markdown_and_retros_are_not_scanned(tmp_path: Path) -> None:
    bad = ["# T", "[x](gone.md) `python scripts/gone.py` `docs/gone.md`"]
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": ["# T", "[x](gone-real.md)"],
            "retros/2026-12-01.md": bad,
            "docs/retros/old.md": bad,
        },
        untracked=[("untracked.md", bad)],
    )
    assert lines_of(check(repo)) == [
        "README.md:2: dead-link: gone-real.md",
        "docs check: 1 finding(s)",
    ]


def test_root_option_checks_another_directory(tmp_path: Path) -> None:
    repo = make_repo(tmp_path, {**BASE, "README.md": ["# T", "[x](gone.md)"]})
    proc = run_module("factory_tools", "docs", "check", "--root", str(repo), cwd=tmp_path)
    assert lines_of(proc) == ["README.md:2: dead-link: gone.md", "docs check: 1 finding(s)"]


def test_not_a_git_repository_is_a_usage_error(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    put(plain, "README.md", "# T\n")
    proc = check(plain)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "no drift" not in proc.stdout
    assert "invalid choice" not in proc.stderr  # the command exists; the error is about git
    assert "git" in (proc.stdout + proc.stderr).lower()


# ---- AC2: report only until the profile opts in ----------------------------------------


def drifted(tmp_path: Path, profile: str | None) -> tuple[Path, list[str]]:
    files: dict[str, list[str] | str] = {**BASE, "README.md": ["# T", "[x](gone.md)"]}
    if profile is not None:
        files[".factory/factory.yaml"] = profile
    return make_repo(tmp_path, files), [
        "README.md:2: dead-link: gone.md",
        "docs check: 1 finding(s)",
    ]


@pytest.mark.parametrize(
    "profile",
    [None, PROFILE_OK, PROFILE_OK + "docs_check: report\n"],
    ids=["no-profile", "key-absent", "report"],
)
def test_findings_do_not_fail_without_opt_in(tmp_path: Path, profile: str | None) -> None:
    repo, expected = drifted(tmp_path, profile)
    proc = check(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines_of(proc) == expected


def test_explicit_profile_option_report(tmp_path: Path) -> None:
    repo, expected = drifted(tmp_path, None)
    prof = tmp_path / "elsewhere.yaml"
    prof.write_bytes((PROFILE_OK + "docs_check: report\n").encode())
    proc = check(repo, "--profile", str(prof))
    assert proc.returncode == 0
    assert lines_of(proc) == expected


def test_enforce_fails_with_findings_and_still_prints_them(tmp_path: Path) -> None:
    repo, expected = drifted(tmp_path, PROFILE_OK + "docs_check: enforce\n")
    proc = check(repo)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert lines_of(proc) == expected


def test_enforce_via_profile_option(tmp_path: Path) -> None:
    repo, expected = drifted(tmp_path, None)
    prof = tmp_path / "enforce.yaml"
    prof.write_bytes((PROFILE_OK + "docs_check: enforce\n").encode())
    proc = check(repo, "--profile", str(prof))
    assert proc.returncode == 1
    assert lines_of(proc) == expected


def test_enforce_passes_when_there_is_no_drift(tmp_path: Path) -> None:
    repo = make_repo(
        tmp_path,
        {
            **BASE,
            "README.md": VALID_README,
            ".factory/factory.yaml": PROFILE_OK + "docs_check: enforce\n",
        },
    )
    proc = check(repo)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines_of(proc) == ["docs check: no drift"]


@pytest.mark.parametrize("value", ["strict", "true", "'yes'", "[]"])
def test_invalid_docs_check_value_is_a_profile_error(tmp_path: Path, value: str) -> None:
    repo, _ = drifted(tmp_path, PROFILE_OK + f"docs_check: {value}\n")
    proc = check(repo)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "invalid choice" not in proc.stderr  # the command exists; the error is the profile
    assert "docs_check" in proc.stdout + proc.stderr
    assert "finding(s)" not in proc.stdout


def test_profile_check_refuses_invalid_docs_check(tmp_path: Path) -> None:
    prof = tmp_path / ".factory" / "factory.yaml"
    put(tmp_path, ".factory/factory.yaml", PROFILE_OK + "docs_check: strict\n")
    proc = run_module("factory_tools", "profile", "check", str(prof), cwd=tmp_path)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "docs_check" in proc.stdout + proc.stderr
    assert "unknown key" not in proc.stdout + proc.stderr  # a known key with a bad value


@pytest.mark.parametrize("value", ["report", "enforce"])
def test_profile_check_accepts_valid_docs_check(tmp_path: Path, value: str) -> None:
    prof = tmp_path / ".factory" / "factory.yaml"
    put(tmp_path, ".factory/factory.yaml", PROFILE_OK + f"docs_check: {value}\n")
    proc = run_module("factory_tools", "profile", "check", str(prof), cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_ci_workflow_runs_docs_check_and_repo_profile_does_not_enforce() -> None:
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    steps = [s for job in wf["jobs"].values() for s in job.get("steps", [])]
    runs = [s for s in steps if re.search(r"factory-tools\s+docs\s+check", str(s.get("run", "")))]
    assert runs, "no CI step runs `factory-tools docs check`"
    for step in runs:
        assert "enforce" not in str(step.get("run", ""))
    prof = yaml.safe_load((ROOT / ".factory" / "factory.yaml").read_text(encoding="utf-8"))
    assert prof.get("docs_check", "report") == "report"
