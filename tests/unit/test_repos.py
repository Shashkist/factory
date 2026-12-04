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
    asked: list[tuple[str, ...]] = []

    def gh(*a: str) -> str:
        asked.append(a)
        return json.dumps(prs)

    monkeypatch.setattr(repos, "_gh", gh)
    assert not req.already_requested("f/connect-app") and not said
    fields = asked[0][asked[0].index("--json") + 1].split(",")
    assert {"url", "title", "isCrossRepository", "author"} <= set(fields)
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


def _req() -> "repos._Request":
    req = object.__new__(repos._Request)
    req.slug, req.origin, req.here, req._me = "acme/app", "o/factory", None, "lf-bot"  # type: ignore[attr-defined]
    return req


def test_a_fork_pr_with_the_same_branch_is_not_the_factorys_own(
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    import json

    fork = {"url": "u/fork", "title": "chore(factory): connect acme/app", "isCrossRepository": True,
            "author": {"login": "lf-bot"}}
    monkeypatch.setattr(repos, "_gh", lambda *a: json.dumps([fork]))
    assert _req().open_pr("o/factory", "f/connect-app") is None


def test_members_must_be_a_list(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "members.yaml"
    for text, want in (("members:\n  - a\n  - b\n", ["a", "b"]), ("", []), ("members:\n", []),
                       ("members: alice\n", []), ("- alice\n", [])):
        f.write_text(text, encoding="utf-8")
        assert repos._members(f) == want
    f.write_text("members: alice\n", encoding="utf-8")
    capsys.readouterr()
    repos._members(f)
    assert "members.yaml" in capsys.readouterr().err


def test_a_list_without_a_repo_key_is_refused_with_a_comment_and_exit_1(
    monkeypatch, tmp_path, capsys,  # type: ignore[no-untyped-def]
) -> None:
    import argparse
    import json

    said: list[str] = []

    def gh(*a: str) -> str:
        if a[:2] == ("issue", "view") and "comments" in a:
            return json.dumps({"comments": []})
        if a[:2] == ("issue", "view"):
            return json.dumps({"number": 1, "title": "Connect repository a/b", "state": "OPEN",
                               "labels": [], "author": {"login": "o"},
                               "body": "repo: a/b\nship: main-ci\n"})
        if a[:2] == ("repo", "view"):
            return json.dumps({"nameWithOwner": "o/f", "defaultBranchRef": {"name": "main"}})
        if a[:2] == ("issue", "comment"):
            said.append(a[-1])
        return ""

    monkeypatch.setattr(repos, "_gh", gh)
    monkeypatch.setattr(repos, "_origin_slug", lambda *a: "o/f")
    monkeypatch.setattr(repos, "_fetch", lambda *a: None)
    monkeypatch.setattr(repos, "_show", lambda *a: "- clone: /x\n  ship: main-ci\n")
    monkeypatch.chdir(tmp_path)
    ns = argparse.Namespace(issue=1, repo="o/f", verb="connect", owner="o", clone_root=None)
    assert repos.run(ns) == 1
    assert said and "could not be read" in said[0] and "repo:" not in said[0]
    assert "Traceback" not in capsys.readouterr().err


def test_a_slug_that_makes_no_valid_branch_name_is_refused_before_anything_else(
    monkeypatch, tmp_path,  # type: ignore[no-untyped-def]
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    req = _req()
    req.here, req.entry, req.name = tmp_path, None, "x.lock"  # type: ignore[assignment]
    req.slug = "a/x.lock"
    said: list[str] = []
    req.say = lambda text, close: said.append(text)  # type: ignore[method-assign]

    def boom(*a: object, **k: object) -> None:
        raise AssertionError("went on past the branch name check")

    monkeypatch.setattr(repos, "_gh", boom)
    req.connect()
    assert said and "not valid" in said[0]


def test_the_pages_slug_pattern_is_the_clis() -> None:
    from pathlib import Path

    static = Path(repos.__file__).parent / "dashboard" / "static"
    js = (static / "app.js").read_text(encoding="utf-8")
    part = repos.PART
    assert "/^" + part + "\\/" + part + "$/.test(repo)" in js
    assert 'id="connect-msg"' in (static / "index.html").read_text(encoding="utf-8")


def test_members_rejects_non_mappings_non_strings_and_broken_yaml(tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "members.yaml"
    for text, want in (("just text\n", []),
                       ("members:\n  - a\n  - 5\n  - [b]\n  - c\n", ["a", "c"]),
                       ("members: [a\n  b: : :\n", [])):
        f.write_text(text, encoding="utf-8")
        capsys.readouterr()
        assert repos._members(f) == want
        err = capsys.readouterr().err
        assert "members.yaml" in err and str(f) in err and "Traceback" not in err
