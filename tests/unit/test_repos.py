"""Unit tests for the list editing in `factory_tools.repos` (the command is the #129 exam)."""

from factory_tools import repos

LISTED = (
    "# the repositories\n"
    "- repo: a/one\n  clone: /x/one\n  ship: main-ci\n  default: true\n"
    "# a/two: client work\n"
    "- repo: a/two\n  clone: /x/two\n  ship: main-ci\n  default: false\n"
    "# a/three: client work\n"
    "- repo: a/three\n  clone: /x/three\n  ship: main-ci\n  default: false\n"
)
NEW = {"repo": "a/new", "clone": "C:\\x\\new", "ship": "deploy-smoke"}


def test_add_appends_an_unquoted_block_and_keeps_the_text() -> None:
    out = repos._add(LISTED, NEW)
    assert out.startswith(LISTED)
    assert [e["repo"] for e in repos._entries(out)] == ["a/one", "a/two", "a/three", "a/new"]
    assert repos._entries(out)[-1]["clone"] == "C:\\x\\new"


def test_remove_drops_the_entry_and_its_heading_and_keeps_the_next_heading() -> None:
    out = repos._remove(LISTED, "a/two")
    assert "a/two" not in out.replace("# a/two: client work", "") and "# a/two" not in out
    assert "# a/three: client work" in out and "# the repositories" in out
    assert [e["repo"] for e in repos._entries(out)] == ["a/one", "a/three"]


def test_remove_matches_case_and_quotes_and_the_last_entry() -> None:
    text = LISTED + '# a/four\n- repo: "A/Four"\n  clone: /x/four\n'
    assert repos._remove(text, "a/four") == LISTED


def test_the_repository_slug_pattern() -> None:
    assert repos.SLUG.match("acme/app-1.x_y")
    for bad in ("app", "a/b/c", "acme/", "/app", "a/b&c", "a/b\n", "acme/..", "-x/y", "../.."):
        assert not repos.SLUG.match(bad)


def test_only_the_factorys_own_list_pr_counts_as_already_requested(
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    import json

    req = object.__new__(repos._Request)
    req.slug, req.origin, req.here = "acme/app", "o/factory", None
    req._me = "lf-bot"  # type: ignore[attr-defined]
    said: list[str] = []
    req.say = lambda text, close: said.append(text)  # type: ignore[method-assign]
    prs = [
        {"url": "u/fork", "title": "chore(factory): connect acme/app", "isCrossRepository": True},
        {"url": "u/other", "title": "chore(factory): connect other/app"},
    ]
    monkeypatch.setattr(repos, "_gh", lambda *a: json.dumps(prs))
    assert not req.already_requested("f/connect-app") and not said
    own = {"url": "u/own", "title": "chore(factory): connect ACME/app", "isCrossRepository": False,
           "author": {"login": "LF-bot"}}
    prs.append(own)
    assert req.already_requested("f/connect-app") and "u/own" in said[0]


def test_say_skips_a_comment_equal_to_the_newest_one(
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    import json

    calls: list[tuple[str, ...]] = []
    comments = [{"body": "older"}, {"body": "same text\n"}]

    def gh(*a: str) -> str:
        calls.append(a)
        return json.dumps({"comments": comments}) if a[1] == "view" else ""

    monkeypatch.setattr(repos, "_gh", gh)
    repos._say(5, "o/f", "same text", True)
    assert [c[1] for c in calls] == ["view", "close"]
    calls.clear()
    repos._say(5, "o/f", "older", False)
    assert [c[1] for c in calls] == ["view", "comment"]


def test_parse_repos_text_reads_text_like_the_file() -> None:
    from factory_tools import claims

    assert [e["repo"] for e in claims.parse_repos_text(LISTED)] == ["a/one", "a/two", "a/three"]
