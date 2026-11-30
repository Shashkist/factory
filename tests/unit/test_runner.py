import os
import plistlib
from pathlib import Path

from factory_tools import runner


def test_sign_in_pattern_ignores_the_early_warning() -> None:
    assert runner.signed_out("API Error: 401 OAuth token has expired - Please run /login")
    assert runner.signed_out("fine\nNot logged in")
    assert not runner.signed_out("Your sign-in ends between 02:00 and 04:00 (status 401 soon)")
    assert not runner.signed_out("all good")


def test_lock_holder_parsing(tmp_path: Path) -> None:
    f = tmp_path / "l"
    assert runner.lock_holder(f) is None
    f.write_text("123\nextra\n", encoding="utf-8")
    assert runner.lock_holder(f) == 123
    f.write_text("not a pid", encoding="utf-8")
    assert runner.lock_holder(f) is None
    f.write_text("", encoding="utf-8")
    assert runner.lock_holder(f) is None


def test_lock_is_exclusive_and_stale_ones_are_replaced(tmp_path: Path) -> None:
    f = tmp_path / "sub" / "l"
    assert runner.take_lock(f)
    assert f.read_text(encoding="utf-8").split()[0] == str(os.getpid())
    assert not runner.take_lock(f)  # held by this live process
    f.write_text("0\n", encoding="utf-8")  # never a live pid
    assert runner.take_lock(f)


def test_entries_name_the_repo_dir_and_interval(tmp_path: Path) -> None:
    cmds, files = runner.entry("windows", 45, tmp_path)
    assert files == {} and cmds[0][:3] == ["schtasks", "/Create", "/TN"]
    assert "45" in cmds[0] and str(tmp_path) in cmds[0][-1]
    _, files = runner.entry("macos", 2, tmp_path)
    plist = plistlib.loads(next(iter(files.values())).encode())
    assert plist["StartInterval"] == 120
    assert plist["ProgramArguments"][-4:-2] == ["runner", "once"]
    _, files = runner.entry("linux", 10, tmp_path)
    timer = next(t for p, t in files.items() if p.name.endswith(".timer"))
    assert "OnUnitActiveSec=10min" in timer


def test_removal_names_the_entry(tmp_path: Path) -> None:
    assert runner.removal("windows")[0][0][:2] == ["schtasks", "/Delete"]
    assert [p.name for p in runner.removal("linux")[1]] == [
        "factory-runner.timer", "factory-runner.service",
    ]
