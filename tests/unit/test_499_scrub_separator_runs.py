"""#499 round 2: doubled separators, forward-slash UNC, schemes, whitespace-only decisions."""

import time

import pytest

from factory_tools import profile, progress, retro_collect

CASES = [
    "C:\\\\Users\\\\Jo O'Neil Smith\\\\AppData\\\\x.txt",
    "C:\\Users\\First Last\\x",
    "C://Users/First Last/x",
    "C:\\\\Users/First Last//x",
    "//server/share/First Last/x",
    "//wsl$/Ubuntu/home/First Last/x",
    "file:///C:/Users/First Last/x",
    "\\\\\\\\server\\\\share\\\\First Last\\\\x",
    "\\\\?\\\\C:\\\\Users\\\\First Last\\\\x",
    "/home//First Last//x",
    "/home\\\\First Last\\\\x",
]


@pytest.mark.parametrize("path", CASES)
def test_no_folder_leaks(path: str) -> None:
    for out in (
        progress.scrub("open " + path),
        progress.clean("open " + path),
        retro_collect._stderr("open " + path),
    ):
        assert "Last" not in out and "Smith" not in out and "Users" not in out, out


def test_real_oserror_text() -> None:
    try:
        open("C:\\fake root\\Jo O'Neil Smith\\x.txt")  # noqa: SIM115
    except OSError as exc:
        text = str(exc)
    assert "Smith" not in progress.scrub(text)
    assert "Smith" not in retro_collect._stderr(text)


def test_urls_survive() -> None:
    url = "https://github.com/o/r/pull/1"
    assert progress.scrub("see " + url).startswith("see ")


@pytest.mark.parametrize("name", ["docs/\t", "docs/ \t ", "docs/\u3000", "\t"])
def test_whitespace_only_is_directory(name: str) -> None:
    assert profile._directory_problem(name) is not None


def test_adversarial_input_is_fast() -> None:
    text = ("C:\\" + " " * 50 + "\\\\" * 20 + " ") * 4000
    text += " " * 250000 + "\\" * 100000
    start = time.perf_counter()
    progress.scrub(text)
    assert time.perf_counter() - start < 1.0
