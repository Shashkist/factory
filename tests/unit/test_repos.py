"""Unit tests for the list editing in `factory_tools.repos` (the command is the #129 exam)."""

from typing import Any

import yaml

from factory_tools import repos

LISTED = "# the repositories\n- repo: a/one\n  path: /x/one\n  ship: main-ci\n  default: true\n"
ENTRIES: list[dict[str, Any]] = yaml.safe_load(LISTED)
NEW = {"repo": "a/two", "path": "C:\\x\\two", "ship": "deploy-smoke", "default": False}


def test_add_appends_a_block_and_keeps_the_comment() -> None:
    out = repos._add(LISTED, ENTRIES, NEW)
    assert out.startswith("# the repositories\n")
    assert yaml.safe_load(out) == [*ENTRIES, NEW]


def test_add_falls_back_to_a_dump_when_the_text_is_not_a_block_list() -> None:
    out = repos._add("[]\n", [], NEW)
    assert yaml.safe_load(out) == [NEW]


def test_remove_drops_only_the_named_entry_and_keeps_the_comment() -> None:
    text = repos._add(LISTED, ENTRIES, NEW)
    out = repos._remove(text, yaml.safe_load(text), "a/two")
    assert out == LISTED


def test_remove_of_an_entry_written_with_quotes() -> None:
    text = LISTED + '- repo: "a/two"\n  path: /x/two\n  ship: main-ci\n  default: false\n'
    out = repos._remove(text, yaml.safe_load(text), "a/two")
    assert [e["repo"] for e in yaml.safe_load(out)] == ["a/one"]


def test_the_repository_slug_pattern() -> None:
    assert repos.SLUG.match("acme/app-1.x_y")
    for bad in ("app", "a/b/c", "acme/", "/app", "a/b&c", "a/b\n"):
        assert not repos.SLUG.match(bad)
