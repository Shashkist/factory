"""#499: whole-path scrub, BOM and bidi clean, a decisions value that names a directory."""

import pytest

from factory_tools import profile, progress


@pytest.mark.parametrize(
    "path",
    [
        "C:\\Users\\First Last\\AppData\\hosts.yml",
        "D:/profiles/x.yaml",
        "c:/users/dev/t.txt",
        "/mnt/data/f.db",
    ],
)
def test_scrub_replaces_whole_path(path: str) -> None:
    assert progress.scrub("open " + path) == "open <path>"


def test_scrub_keeps_url_and_plain_text() -> None:
    assert progress.scrub("see c: drive, 3 of 4") == "see c: drive, 3 of 4"


def test_clean_drops_bom_and_bidi() -> None:
    assert progress.clean("\ufeffa\u202eb\u2066c\u2069") == "abc"


@pytest.mark.parametrize("rel", [".", "./", "..", "docs/", "docs/..", "a/b/../.."])
def test_directory_problem(rel: str) -> None:
    assert profile._directory_problem(rel) is not None


@pytest.mark.parametrize("rel", ["docs/D.md", "docs/v1.0/D.md", "docs/../a/D.md"])
def test_file_is_no_directory(rel: str) -> None:
    assert profile._directory_problem(rel) is None
