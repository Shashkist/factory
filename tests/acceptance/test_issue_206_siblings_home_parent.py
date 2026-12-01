"""Exam for #206: `export --siblings` is refused when the parent contains the home folder.

Spec: D77 and its amendment 1 (the `--siblings` guards), issue #206.

  refusal   `--siblings` is refused (exit 2, the reason named, nothing written) whenever the
            resolved home folder is inside the resolved parent of `--out`, not only when it
            equals it. The same with `--check`. A parent equal to the home folder stays refused.
  beside    a parent beside the home folder (home not inside it) still works and writes the
            sibling allow.

Home is simulated with HOME and USERPROFILE together (`Path.home()` reads USERPROFILE on
Windows and HOME on POSIX), so the cases run on both.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env

PLUGIN = ROOT / "plugin"


def export(*args: str, cwd: Path, home: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode", *args],
        cwd=cwd,
        env=env({"HOME": str(home), "USERPROFILE": str(home)}),
        capture_output=True,
        text=True,
        timeout=120,
    )


def said(r: subprocess.CompletedProcess[str]) -> str:
    return (r.stdout + r.stderr).replace("\\", "/")


def checkout(tmp: Path) -> Path:
    repo = tmp / "checkout"
    shutil.copytree(PLUGIN, repo / "plugin")
    return repo


def files_under(d: Path) -> list[str]:
    if not d.exists():
        return []
    return sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())


def layout(tmp: Path, home_rel: str, out_rel: str) -> tuple[Path, Path]:
    """Resolved home and out folders under a resolved temp root (home exists, out does not)."""
    root = tmp.resolve()
    home = root / home_rel
    home.mkdir(parents=True)
    out = root / out_rel
    out.parent.mkdir(parents=True, exist_ok=True)
    return home, out


# home inside the parent of --out: (home, out) relative to the temp root
INSIDE = [
    pytest.param("home", "myrepo", id="home-is-a-child-of-the-parent"),
    pytest.param("a/home", "myrepo", id="home-is-deeper-in-the-parent"),
    pytest.param("myrepo/../home", "myrepo", id="home-spelled-with-dotdot"),
    pytest.param("home", "home/myrepo", id="parent-equals-home"),
]


@pytest.mark.parametrize(("home_rel", "out_rel"), INSIDE)
def test_siblings_is_refused_when_home_is_inside_the_parent(
    tmp_path: Path, home_rel: str, out_rel: str
) -> None:
    home, out = layout(tmp_path, home_rel, out_rel)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    assert "home" in said(r).lower(), said(r)
    assert "siblings" in said(r).lower(), said(r)


@pytest.mark.parametrize(("home_rel", "out_rel"), INSIDE)
def test_a_refused_siblings_export_writes_nothing(
    tmp_path: Path, home_rel: str, out_rel: str
) -> None:
    home, out = layout(tmp_path, home_rel, out_rel)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    assert files_under(out) == []
    assert not (out.parent / "opencode.json").exists()
    assert not (out.parent / ".opencode").exists()


@pytest.mark.parametrize(("home_rel", "out_rel"), INSIDE)
def test_check_with_siblings_is_refused_too(tmp_path: Path, home_rel: str, out_rel: str) -> None:
    home, out = layout(tmp_path, home_rel, out_rel)
    r = export("--siblings", "--check", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    assert "home" in said(r).lower(), said(r)
    assert files_under(out) == []


def test_check_refusal_also_holds_after_a_plain_export(tmp_path: Path) -> None:
    home, out = layout(tmp_path, "home", "myrepo")
    repo = checkout(tmp_path)
    assert export("--out", str(out), cwd=repo, home=home).returncode == 0
    before = files_under(out)
    r = export("--siblings", "--check", "--out", str(out), cwd=repo, home=home)
    assert r.returncode == 2, said(r)
    assert files_under(out) == before


def test_the_plain_export_still_works_with_home_in_the_parent(tmp_path: Path) -> None:
    """Only `--siblings` is guarded: without it the output holds no machine path."""
    home, out = layout(tmp_path, "home", "myrepo")
    r = export("--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 0, said(r)
    assert (out / "opencode.json").is_file()


def test_a_parent_beside_the_home_folder_still_works(tmp_path: Path) -> None:
    home, out = layout(tmp_path, "h/home", "w/myrepo")
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 0, said(r)
    parent = out.parent.as_posix()
    cfg = json.loads((out / "opencode.json").read_text(encoding="utf-8"))
    assert f"{parent}/*" in json.dumps(cfg), cfg


def test_check_with_siblings_beside_the_home_folder_agrees_with_the_write(
    tmp_path: Path,
) -> None:
    home, out = layout(tmp_path, "h/home", "w/myrepo")
    repo = checkout(tmp_path)
    assert export("--siblings", "--out", str(out), cwd=repo, home=home).returncode == 0
    r = export("--siblings", "--check", "--out", str(out), cwd=repo, home=home)
    assert r.returncode == 0, said(r)
