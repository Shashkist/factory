"""Exam for #210: the OpenCode export drops the relative `../*` allow and guards folders of homes.

Spec: the OpenCode export section; D81 (decision for #210).

  base rule   OpenCode matches permission patterns as text against canonical absolute paths and
              never resolves a relative `../*`, so the export no longer writes it. Without
              `--siblings` the external-directory permission is exactly `{"*": "deny"}`; with
              it, `*` deny, the absolute parent allow, the parent dot deny. The committed copy
              `plugin/opencode/opencode.json` follows and still holds no machine path.
  homes       `--siblings` is refused (exit 2, the parent named, nothing written) when the
              resolved parent of `--out` is a folder of homes (`/home`, `/Users`, `C:/Users` in
              any spelling, the parent of the runner's own home), contains one, or is a home
              folder directly inside one. The guard works on path text: nothing needs to exist.
  regression  a parent that is not near any home still works; the #206 refusals stay.

The runner's home is simulated with HOME and USERPROFILE together. Cases on `/home` and `/Users`
spell POSIX paths and are defined on POSIX only; cases on `C:/Users` and its UNC spellings spell
drive paths and are defined on Windows only. Nothing is skipped: the CI gate refuses a skip.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env

PLUGIN = ROOT / "plugin"


def export(*args: str, cwd: Path, home: Path | str) -> subprocess.CompletedProcess[str]:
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


def fake_home(tmp: Path) -> Path:
    """A home that is not under any real folder of homes: <tmp>/users/me (exists)."""
    home = tmp.resolve() / "users" / "me"
    home.mkdir(parents=True)
    return home


def external(out: Path) -> dict[str, str]:
    cfg = json.loads((out / "opencode.json").read_text(encoding="utf-8"))
    return cfg["permission"]["external_directory"]


def nothing_written(r: subprocess.CompletedProcess[str], out: Path) -> None:
    assert not (out / "opencode.json").exists(), said(r)
    assert not (out / ".opencode").exists(), said(r)


def work_out(tmp: Path) -> Path:
    out = tmp.resolve() / "work" / "project"
    out.mkdir(parents=True)
    return out


# ---- base rule: no relative allow --------------------------------------------------------


def test_the_generated_config_holds_no_relative_key(tmp_path: Path) -> None:
    out = work_out(tmp_path)
    r = export("--out", str(out), cwd=checkout(tmp_path), home=fake_home(tmp_path))
    assert r.returncode == 0, said(r)
    assert not [k for k in external(out) if k.startswith("..")], external(out)


def test_without_the_flag_the_external_directory_permission_is_deny_all(tmp_path: Path) -> None:
    out = work_out(tmp_path)
    r = export("--out", str(out), cwd=checkout(tmp_path), home=fake_home(tmp_path))
    assert r.returncode == 0, said(r)
    assert external(out) == {"*": "deny"}


def test_with_the_flag_it_is_deny_all_then_the_absolute_parent_then_the_dot_deny(
    tmp_path: Path,
) -> None:
    out = work_out(tmp_path)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=fake_home(tmp_path))
    assert r.returncode == 0, said(r)
    parent = out.parent.as_posix()
    ext = external(out)
    assert list(ext.items()) == [
        ("*", "deny"),
        (f"{parent}/*", "allow"),
        (f"{parent}/.*", "deny"),
    ]
    assert not [k for k in ext if k.startswith("..")], ext


def test_check_agrees_with_a_write_of_the_new_config(tmp_path: Path) -> None:
    out = work_out(tmp_path)
    repo, home = checkout(tmp_path), fake_home(tmp_path)
    assert export("--out", str(out), cwd=repo, home=home).returncode == 0
    r = export("--check", "--out", str(out), cwd=repo, home=home)
    assert r.returncode == 0, said(r)


def test_check_reports_an_older_export_that_still_holds_the_relative_allow(
    tmp_path: Path,
) -> None:
    out = work_out(tmp_path)
    repo, home = checkout(tmp_path), fake_home(tmp_path)
    assert export("--out", str(out), cwd=repo, home=home).returncode == 0
    path = out / "opencode.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["permission"]["external_directory"]["../*"] = "allow"
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    r = export("--check", "--out", str(out), cwd=repo, home=home)
    assert r.returncode != 0, said(r)


def test_committed_copy_is_deny_all_and_holds_no_machine_path() -> None:
    text = (ROOT / "plugin" / "opencode" / "opencode.json").read_text(encoding="utf-8")
    cfg = json.loads(text)
    assert cfg["permission"]["external_directory"] == {"*": "deny"}
    for here in (ROOT.as_posix(), ROOT.parent.as_posix()):
        assert here not in text.replace("\\\\", "/")


# ---- folders of homes ----------------------------------------------------------------------
# The cases are defined per platform (not skipped): the CI gate refuses any skipped case.


def refuse(tmp: Path, home: Path, out: str, parent: str, *extra: str) -> None:
    r = export("--siblings", *extra, "--out", out, cwd=checkout(tmp), home=home)
    assert r.returncode == 2, said(r)
    assert parent.lower() in said(r).lower(), said(r)
    assert "siblings" in said(r).lower(), said(r)


if sys.platform != "win32":
    # the runner's home is a fake one under tmp, so only the folder-of-homes rule can refuse
    POSIX_REFUSED = [
        pytest.param("/home/repo", "/home", id="slash-home"),
        pytest.param("/home/repo/", "/home", id="slash-home-trailing-slash"),
        pytest.param("/home/ilia/repo", "/home/ilia", id="another-users-home"),
        pytest.param("/Users/repo", "/Users", id="slash-Users"),
        pytest.param("/Users/bob/repo", "/Users/bob", id="another-users-home-on-a-mac"),
    ]

    @pytest.mark.parametrize(("out", "parent"), POSIX_REFUSED)
    def test_siblings_is_refused_for_a_posix_folder_of_homes(
        tmp_path: Path, out: str, parent: str
    ) -> None:
        refuse(tmp_path, fake_home(tmp_path), out, parent)

    @pytest.mark.parametrize(("out", "parent"), POSIX_REFUSED)
    def test_check_with_siblings_is_refused_for_a_folder_of_homes(
        tmp_path: Path, out: str, parent: str
    ) -> None:
        refuse(tmp_path, fake_home(tmp_path), out, parent, "--check")

    @pytest.mark.parametrize(
        "out", ["/home/repo", "/home/ilia/repo", "/Users/repo", "/Users/bob/repo"]
    )
    def test_a_refused_siblings_export_writes_nothing_for_a_folder_of_homes(
        tmp_path: Path, out: str
    ) -> None:
        r = export("--siblings", "--out", out, cwd=checkout(tmp_path), home=fake_home(tmp_path))
        assert r.returncode == 2, said(r)
        nothing_written(r, Path(out))
        nothing_written(r, Path(out).parent)

    def test_the_guard_does_not_need_the_folders_to_exist(tmp_path: Path) -> None:
        out = "/home/no-such-user-210/no-such-repo"
        assert not Path(out).exists()
        refuse(tmp_path, fake_home(tmp_path), out, "/home/no-such-user-210")

    def test_a_home_directly_under_a_root_does_not_make_every_top_level_folder_a_home_folder(
        tmp_path: Path,
    ) -> None:
        # --check writes nothing, so this needs no write access to `/`; it must not be a refusal
        r = export("--siblings", "--check", "--out", "/workspace/repo", cwd=checkout(tmp_path),
                   home="/root")  # fmt: skip
        assert r.returncode != 2, said(r)
        assert "refused" not in said(r).lower(), said(r)

else:
    WINDOWS_REFUSED = [
        pytest.param("C:/Users/repo", id="forward-slashes"),
        pytest.param("C:\\Users\\repo", id="back-slashes"),
        pytest.param("c:/Users/repo", id="lowercase-drive-letter"),
        pytest.param("c:\\users\\repo", id="lowercase-everything"),
        pytest.param("C:/Users/repo/", id="trailing-slash"),
        pytest.param("C:/Users/../Users/repo", id="dotdot-spelling"),
        pytest.param("\\\\?\\C:\\Users\\repo", id="extended-length-prefix"),
        pytest.param("C:/Users/bob/repo", id="another-users-home"),
        pytest.param("c:\\Users\\bob\\repo", id="another-users-home-back-slashes"),
    ]
    # network spellings of the same folder: the parent need not exist, the home folder may
    UNC_REFUSED = [
        pytest.param(f"{host}\\{user}\\repo", id=f"{label}-{user}")
        for label, host in (
            ("unc-localhost", "\\\\localhost\\C$\\Users"),
            ("unc-extended", "\\\\?\\UNC\\localhost\\C$\\Users"),
            ("unc-loopback-lowercase", "\\\\127.0.0.1\\c$\\Users"),
        )
        for user in ("no-such-user-210", "Public")
    ]

    @pytest.mark.parametrize("out", [*WINDOWS_REFUSED, *UNC_REFUSED])
    def test_siblings_is_refused_for_a_drive_folder_of_homes(tmp_path: Path, out: str) -> None:
        # `Public` is a real, world-writable profile folder: code without the guard would write a
        # real export there. `--check` reaches the same refusal and writes nothing (D4(g), #220).
        extra = ("--check",) if out.endswith("\\Public\\repo") else ()
        r = export("--siblings", *extra, "--out", out, cwd=checkout(tmp_path),
                   home=fake_home(tmp_path))  # fmt: skip
        assert r.returncode == 2, said(r)
        assert "users" in said(r).lower(), said(r)
        assert "siblings" in said(r).lower(), said(r)
        nothing_written(r, Path(out))

    def test_check_with_siblings_is_refused_for_the_drive_folder_of_homes(tmp_path: Path) -> None:
        refuse(tmp_path, fake_home(tmp_path), "C:/Users/repo", "Users", "--check")

    def test_a_home_directly_under_a_root_does_not_make_every_top_level_folder_a_home_folder(
        tmp_path: Path,
    ) -> None:
        r = export("--siblings", "--check", "--out", "C:/workspace/repo", cwd=checkout(tmp_path),
                   home="C:\\me")  # fmt: skip
        assert r.returncode != 2, said(r)
        assert "refused" not in said(r).lower(), said(r)


# ---- the runner's own folder of homes (any platform) --------------------------------------


def test_siblings_is_refused_for_a_home_folder_beside_the_runners_home(tmp_path: Path) -> None:
    home = fake_home(tmp_path)  # <tmp>/users/me
    out = home.parent / "other" / "repo"  # parent <tmp>/users/other, which does not exist
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    assert (home.parent / "other").as_posix().lower() in said(r).lower(), said(r)
    assert not (home.parent / "other").exists()


def test_siblings_is_refused_for_the_parent_of_the_runners_home(tmp_path: Path) -> None:
    home = fake_home(tmp_path)
    out = home.parent / "repo"  # parent <tmp>/users: the folder holding the home
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    assert home.parent.as_posix().lower() in said(r).lower(), said(r)
    nothing_written(r, out)


def test_check_with_siblings_is_refused_beside_the_runners_home(tmp_path: Path) -> None:
    home = fake_home(tmp_path)
    out = home.parent / "other" / "repo"
    r = export("--siblings", "--check", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)


def test_a_refused_siblings_export_writes_nothing_beside_the_runners_home(
    tmp_path: Path,
) -> None:
    home = fake_home(tmp_path)
    out = home.parent / "other" / "repo"
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    nothing_written(r, out)
    assert not (home.parent / "other").exists()


# ---- regressions -------------------------------------------------------------------------


def test_a_parent_that_is_not_near_any_home_still_works(tmp_path: Path) -> None:
    home = fake_home(tmp_path)
    out = tmp_path.resolve() / "projects" / "repo"
    out.parent.mkdir(parents=True)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 0, said(r)
    assert f"{out.parent.as_posix()}/*" in external(out)


def test_check_with_siblings_agrees_with_the_write_for_a_parent_not_near_a_home(
    tmp_path: Path,
) -> None:
    home = fake_home(tmp_path)
    out = tmp_path.resolve() / "projects" / "repo"
    out.parent.mkdir(parents=True)
    repo = checkout(tmp_path)
    assert export("--siblings", "--out", str(out), cwd=repo, home=home).returncode == 0
    r = export("--siblings", "--check", "--out", str(out), cwd=repo, home=home)
    assert r.returncode == 0, said(r)


def test_the_206_refusal_stays_when_the_home_is_inside_the_parent(tmp_path: Path) -> None:
    home = tmp_path.resolve() / "home"
    home.mkdir()
    out = tmp_path.resolve() / "myrepo"
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    nothing_written(r, out)


def test_the_206_refusal_stays_when_the_parent_equals_the_home(tmp_path: Path) -> None:
    home = tmp_path.resolve() / "home"
    home.mkdir()
    out = home / "myrepo"
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 2, said(r)
    nothing_written(r, out)


def test_the_plain_export_is_not_refused_in_a_folder_of_homes(tmp_path: Path) -> None:
    """Only `--siblings` is guarded; without it nothing absolute is written."""
    home = fake_home(tmp_path)
    out = home.parent / "other" / "repo"
    out.mkdir(parents=True)
    r = export("--out", str(out), cwd=checkout(tmp_path), home=home)
    assert r.returncode == 0, said(r)
    assert external(out) == {"*": "deny"}


# ---- #208 leftovers: a linked home and a literal `~` home ----------------------------------


def link(src: Path, target: Path) -> None:
    """A link at `src` pointing at the folder `target`: a junction on Windows, else a symlink."""
    if sys.platform == "win32":
        r = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(src), str(target)], capture_output=True, text=True
        )
        assert r.returncode == 0, r.stdout + r.stderr
    else:
        src.symlink_to(target, target_is_directory=True)


def test_siblings_is_refused_when_a_link_to_the_home_sits_inside_the_parent(
    tmp_path: Path,
) -> None:
    root = tmp_path.resolve()
    real = root / "real" / "me"
    real.mkdir(parents=True)
    (root / "users").mkdir()
    link(root / "users" / "me", real)
    out = root / "users" / "myrepo"
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=real)
    assert r.returncode == 2, said(r)
    assert "siblings" in said(r).lower(), said(r)
    nothing_written(r, out)
    assert not (root / "users" / "opencode.json").exists()


def test_siblings_with_a_literal_tilde_home_is_refused_without_a_traceback(
    tmp_path: Path,
) -> None:
    out = tmp_path.resolve() / "work" / "project"
    out.mkdir(parents=True)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home=Path("~"))
    assert r.returncode == 2, said(r)
    assert "Traceback" not in said(r), said(r)
    assert said(r).strip(), "a message is expected"
    nothing_written(r, out)


def test_siblings_with_an_empty_home_is_refused_without_a_traceback(tmp_path: Path) -> None:
    out = tmp_path.resolve() / "work" / "project"
    out.mkdir(parents=True)
    r = export("--siblings", "--out", str(out), cwd=checkout(tmp_path), home="")
    assert r.returncode == 2, said(r)
    assert "Traceback" not in said(r), said(r)
    assert said(r).strip(), "a message is expected"
    nothing_written(r, out)
