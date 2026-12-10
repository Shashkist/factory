"""Issue #405, review round 1 of PR #470: cases for the criteria the first exam left out.

Adds to `test_issue_405_health_row_followups.py` (which is unchanged):
- criterion 5: a decisions path that is absolute or has `..`, `?`, `#` is ignored; the default folders are
  read and no `gh api` call leaves `repos/<owner>/<name>/contents/`.
- criterion 6: a non-UTF-8 facts file is skipped with one stderr line naming it; the older valid file shows.
- criterion 2 edge: a `404` inside the repository or folder name is not a 404 answer.
- item 8: snapshot.json is strict JSON; a NaN or infinity in a facts file never reaches it as `NaN`.

Same seams as the first exam (the real builder, `--fixtures`, a fake `gh` on every `gh` call). The non-UTF-8
case runs in fixture mode only: the fake `gh` hands out text. All values are synthetic.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import posixpath
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import env
from test_issue_6_dashboard import NOW, bare_env
from test_issue_147_private_repos import SITECUSTOMIZE
from test_issue_405_health_row_followups import (
    FAKE_GH,
    NEW,
    OLD,
    REPO,
    build_live,
    facts,
    stderr_lines,
    tile,
)

OWNER_REPO_PREFIX = f"repos/{REPO}/contents/"


def profile_with(decisions: str) -> str:
    quoted = decisions.replace("'", "''")
    return f"methodology: \"0.1\"\nowner_files:\n  decisions: '{quoted}'\n"


def api_paths(root: Path) -> list[str]:
    log = root / "calls.jsonl"
    if not log.is_file():
        return []
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        args = json.loads(line)
        if args[:1] == ["api"]:
            out += [a.lstrip("/") for a in args[1:] if a.lstrip("/").startswith("repos/")]
    return out


# ---- criterion 5 -----------------------------------------------------------------------------------------

BAD_DECISIONS = [
    pytest.param("../../../victim/secret/contents/docs/DECISIONS.md", id="dotdot"),
    pytest.param("docs/../../../victim/secret/contents/docs/DECISIONS.md", id="dotdot-inside"),
    pytest.param("..\\..\\..\\victim\\secret\\contents\\docs\\DECISIONS.md", id="dotdot-backslash"),
    pytest.param("docs\\..\\..\\victim\\DEC.md", id="dotdot-backslash-inside"),
    pytest.param("/abs/victim/DEC.md", id="absolute"),
    pytest.param("\\abs\\victim\\DEC.md", id="absolute-backslash"),
    pytest.param("docs/x?ref=evil/DEC.md", id="question-mark"),
    pytest.param("docs/x#frag/DEC.md", id="hash"),
    pytest.param("docs\\x?ref=evil\\DEC.md", id="question-mark-backslash"),
    pytest.param("docs\\x#frag\\DEC.md", id="hash-backslash"),
]


@pytest.mark.parametrize("decisions", BAD_DECISIONS)
def test_c5_a_bad_decisions_path_is_ignored_and_the_default_folders_are_read(
        tmp_path: Path, decisions: str) -> None:
    p, snap = build_live(tmp_path, profile=profile_with(decisions), files={OLD: facts(3), NEW: facts(7)})
    assert p.returncode == 0, p.stdout + p.stderr
    # the default folders of a profile without the key: .factory/retros first
    assert tile(snap, "timeouts")["value"] == 7, "the bad decisions path was not ignored"


@pytest.mark.parametrize("decisions", BAD_DECISIONS)
def test_c5_no_api_call_leaves_the_connected_repositorys_contents_path(tmp_path: Path, decisions: str) -> None:
    p, _ = build_live(tmp_path, profile=profile_with(decisions), files={OLD: facts(3), NEW: facts(7)})
    assert p.returncode == 0, p.stdout + p.stderr
    paths = api_paths(tmp_path)
    assert paths, "the builder made no gh api call at all"
    for path in paths:
        assert path.startswith(OWNER_REPO_PREFIX), f"a call left the repository: {path!r}"
        rel = path[len(OWNER_REPO_PREFIX):]
        assert not any(c in rel for c in "?#\\"), f"a call carries a query, fragment or backslash: {path!r}"
        assert ".." not in rel.split("/"), f"a call carries a '..' segment: {path!r}"
        assert posixpath.normpath(path).startswith(OWNER_REPO_PREFIX), f"a call resolves outside: {path!r}"
        assert "victim" not in path


def test_c5_control_a_normal_relative_decisions_path_picks_its_sibling_retros_folder(tmp_path: Path) -> None:
    custom = "docs/custom/retros/2026-12-01.facts.json"
    p, snap = build_live(
        tmp_path, profile=profile_with("docs/custom/DEC.md"), files={OLD: facts(3), NEW: facts(7), custom: facts(5)})
    assert p.returncode == 0, p.stdout + p.stderr
    assert tile(snap, "timeouts")["value"] == 5
    assert f"{OWNER_REPO_PREFIX}docs/custom/retros" in api_paths(tmp_path)


def test_c5_control_a_nested_relative_decisions_path_with_dots_in_names_is_kept(tmp_path: Path) -> None:
    custom = "docs/v1.2/a..b/retros/2026-12-01.facts.json"
    p, snap = build_live(tmp_path, profile=profile_with("docs/v1.2/a..b/DEC.md"), files={NEW: facts(7), custom: facts(5)})
    assert p.returncode == 0, p.stdout + p.stderr
    assert tile(snap, "timeouts")["value"] == 5, "'..' inside a name is not a '..' segment"


# ---- criterion 6 -----------------------------------------------------------------------------------------

def build_fixture_bytes(root: Path, files: dict[str, bytes]) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
    fx = root / "fx"
    folder = fx / REPO.replace("/", "__") / "retros"
    folder.mkdir(parents=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    repos = root / "repos.yaml"
    repos.write_text(f"- repo: {REPO}\n  default: true\n  visibility: public\n", encoding="utf-8")
    cwd = root / "cwd"
    cwd.mkdir()
    p = subprocess.run(
        [sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out",
         str(root / "site"), "--fixtures", str(fx), "--now", NOW],
        cwd=cwd, env=bare_env(), capture_output=True, text=True, encoding="utf-8", timeout=120)
    snap_path = root / "site" / "snapshot.json"
    snap = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else {}
    return p, snap


def test_c6_a_non_utf8_facts_file_is_skipped_by_name_and_the_older_valid_file_is_shown(tmp_path: Path) -> None:
    p, snap = build_fixture_bytes(tmp_path, {
        "2026-12-01.facts.json": json.dumps(facts(timeouts=4, red=1, runs=10)).encode("utf-8"),
        "2026-12-08.facts.json": b"\xff\xfe"})
    assert p.returncode == 0, p.stdout + p.stderr
    lines = stderr_lines(p)
    assert len(lines) == 1, f"expected one stderr line, got {lines!r}"
    assert "2026-12-08.facts.json" in lines[0], f"the line does not name the bad file: {lines[0]!r}"
    t = tile(snap, "timeouts")
    assert t is not None, "the whole Health row was dropped because of one bad file"
    assert t["value"] == 4
    assert tile(snap, "red")["value"] == 10.0


def test_c6_a_non_utf8_older_file_is_skipped_by_name_and_the_newer_one_is_shown(tmp_path: Path) -> None:
    p, snap = build_fixture_bytes(tmp_path, {
        "2026-12-01.facts.json": b"\xff\xfe",
        "2026-12-08.facts.json": json.dumps(facts(timeouts=6)).encode("utf-8")})
    assert p.returncode == 0, p.stdout + p.stderr
    lines = stderr_lines(p)
    assert len(lines) == 1 and "2026-12-01.facts.json" in lines[0], lines
    assert tile(snap, "timeouts")["value"] == 6


# ---- criterion 2 edge: "404" inside a name ---------------------------------------------------------------

def build_named(root: Path, repo: str, profile: str, errors: dict[str, str], not_found: str = "HTTP 404: Not Found"
                ) -> subprocess.CompletedProcess[str]:
    """The first exam's live build, for another repository name (the fake gh ignores the name)."""
    fake = root / "fake_gh.py"
    fake.write_text(FAKE_GH, encoding="utf-8")
    data = root / "data.json"
    data.write_text(json.dumps({"profile": profile, "files": {}, "errors": errors, "reverse": False,
                                "not_found": not_found}), encoding="utf-8")
    site = root / "site_py"
    site.mkdir()
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
    repos = root / "list.yaml"
    repos.write_text(f"- repo: {repo}\n  default: true\n  visibility: public\n", encoding="utf-8")
    e = env({"FAKE_GH_DATA": str(data), "FAKE_GH_LOG": str(root / "calls.jsonl"),
             "HOME": str(root), "USERPROFILE": str(root)})
    e.pop("FACTORY_PRIVATE_READ_TOKEN", None)
    e["PYTHONPATH"] = str(site) + os.pathsep + e["PYTHONPATH"]
    cwd = root / "cwd"
    cwd.mkdir()
    return subprocess.run(
        [sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out",
         str(root / "site"), "--now", NOW],
        cwd=cwd, env=e, capture_output=True, text=True, encoding="utf-8", timeout=180)


RATE = "HTTP 403: API rate limit exceeded for user ID 1. (HTTP 403)"
NAMES_WITH_404 = [
    pytest.param("acme/http-404-page", "docs/custom/DEC.md", "docs/custom/retros", id="repository-name"),
    pytest.param("acme/site", "docs/404/DEC.md", "docs/404/retros", id="folder-name"),
    pytest.param("acme/http-404-page", "docs/404/DEC.md", "docs/404/retros", id="both"),
]


@pytest.mark.parametrize("repo,decisions,folder", NAMES_WITH_404)
def test_c2_a_rate_limit_error_still_prints_one_line_when_a_name_contains_404(
        tmp_path: Path, repo: str, decisions: str, folder: str) -> None:
    p = build_named(tmp_path, repo, profile_with(decisions), {folder: RATE})
    assert p.returncode == 0, p.stdout + p.stderr
    lines = stderr_lines(p)
    assert len(lines) == 1, f"expected one stderr line, got {lines!r}"
    assert repo in lines[0], lines[0]


@pytest.mark.parametrize("repo,decisions,folder", NAMES_WITH_404)
def test_c2_a_real_404_stays_silent_when_a_name_contains_404(
        tmp_path: Path, repo: str, decisions: str, folder: str) -> None:
    p = build_named(tmp_path, repo, profile_with(decisions), {})
    assert p.returncode == 0, p.stdout + p.stderr
    assert stderr_lines(p) == [], p.stderr


# ---- item 8: strict JSON ---------------------------------------------------------------------------------

def _reject_constant(name: str) -> Any:
    raise ValueError(f"snapshot.json holds the non-JSON constant {name}")


@pytest.mark.parametrize("raw", [
    pytest.param('{"passes": {"timeouts": NaN}, "ci": {"runs": 10, "red_runs_on_main": 1}}', id="nan-timeouts"),
    pytest.param('{"passes": {"timeouts": Infinity}, "ci": {"runs": 10, "red_runs_on_main": 1}}', id="inf-timeouts"),
    pytest.param('{"passes": {"timeouts": 1}, "ci": {"runs": NaN, "red_runs_on_main": -Infinity}}', id="nan-runs"),
    pytest.param('{"passes": {"timeouts": NaN}, "ci": {"runs": 1e999, "red_runs_on_main": 1}}', id="overflow-literal"),
])
def test_item8_snapshot_json_is_strict_json_whatever_the_facts_hold(tmp_path: Path, raw: str) -> None:
    """Python's json.loads accepts NaN and Infinity, so a facts file can carry them into the tiles. The
    builder must fail loudly (no snapshot.json written, non-zero exit) or write strictly valid JSON (those
    tiles dropped); it must never write the bare constants NaN, Infinity or -Infinity."""
    p, _ = build_fixture_bytes(tmp_path, {
        "2026-12-01.facts.json": json.dumps(facts(timeouts=2, red=1, runs=10)).encode("utf-8"),
        "2026-12-08.facts.json": raw.encode("utf-8")})
    snap_path = tmp_path / "site" / "snapshot.json"
    if p.returncode != 0:
        assert not snap_path.is_file() or _strict(snap_path), "failed, but left a snapshot.json that is not strict JSON"
        return
    assert snap_path.is_file(), p.stdout + p.stderr
    assert _strict(snap_path), "snapshot.json is not strict JSON (NaN or Infinity written)"


def _strict(path: Path) -> bool:
    try:
        json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except ValueError:
        return False
    return True


def test_item8_an_ordinary_build_still_writes_strict_json(tmp_path: Path) -> None:
    p, _ = build_fixture_bytes(tmp_path, {"2026-12-01.facts.json": json.dumps(facts(timeouts=2, red=1, runs=10)).encode("utf-8")})
    assert p.returncode == 0, p.stdout + p.stderr
    assert _strict(tmp_path / "site" / "snapshot.json")
