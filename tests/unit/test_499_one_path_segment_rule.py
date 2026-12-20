"""#499 (D168): one path segment rule for the drive, POSIX-root and UNC forms."""

import pytest

from factory_tools import profile, progress


@pytest.mark.parametrize(
    "path",
    [
        "/c/Users/First Last/AppData/gh/hosts.yml",
        "/Users/First Last/Library/x.db",
        "/mnt/data/First Last/f.db",
        "\\\\server\\share\\First Last\\f.txt",
        "\\\\?\\C:\\Users\\First Last\\f.txt",
        "C:\\Users\\Jo O'Neil Smith\\f.txt",
        "C:/Users/Jo & Co (old)/f.txt",
    ],
)
def test_spaces_inside_folder_names_are_one_path(path: str) -> None:
    assert progress.scrub("open " + path) == "open <path>"


def test_last_segment_is_cut_at_first_space() -> None:
    assert progress.scrub("C:\\Users\\dev\\My Secret.txt") == "<path> Secret.txt"


@pytest.mark.parametrize(
    "text",
    [
        "time 10:30",
        "see c: drive",
        "ratio 3:4 and a/b",
        "see https://labs.shashkist.com/a/b c",
    ],
)
def test_ordinary_text_survives(text: str) -> None:
    assert progress.scrub(text) == text


@pytest.mark.parametrize("rel", ["docs/...", "docs/ ", "...", "   ", "docs/. ."])
def test_dots_and_spaces_name_is_a_directory(rel: str) -> None:
    assert profile._directory_problem(rel) == "must name a file, not a directory"


def test_dotted_file_name_is_accepted() -> None:
    assert profile._directory_problem("docs/.decisions.md") is None
