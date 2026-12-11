from factory_tools.pick import _rank, parse_depends

R = "o/r"


def test_depends_forms() -> None:
    body = "Depends on #3, o/x#4\n- Depends on none\nIt no longer depends on #9.\n"
    assert parse_depends(body, R) == [(R, 3), ("o/x", 4)]


def test_depends_url_and_duplicates() -> None:
    body = "Depends on https://github.com/a/b/issues/7 and #7\nDepends on #7"
    assert parse_depends(body, R) == [("a/b", 7), (R, 7)]


def test_rank_order() -> None:
    assert _rank({"priority:p0", "type:incident"}) < _rank({"priority:p0"}) < _rank({"priority:p1"})
    assert _rank({"priority:p3"}) < _rank(set())


def _args(**kw):  # type: ignore[no-untyped-def]
    import argparse

    base = {"repo": None, "repos_file": None, "profile": "none.yaml", "limit": None}
    return argparse.Namespace(**{**base, **kw})


def test_empty_list_without_repo_exits_one(tmp_path, monkeypatch, capsys):  # type: ignore[no-untyped-def]
    from factory_tools import pick

    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    monkeypatch.chdir(tmp_path)
    assert pick.run_command(_args()) == 1
    assert "no repository" in capsys.readouterr().err


def test_lf_repos_file_is_honoured(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    from factory_tools import pick

    f = tmp_path / "list.yaml"
    f.write_text("- repo: o/r\n", encoding="utf-8")
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    monkeypatch.chdir(tmp_path)
    seen = []
    monkeypatch.setattr(
        pick, "pick",
        lambda repos, names, budget=None, status_hook=None: (seen.append(repos) or [], []),
    )
    assert pick.run_command(_args()) == 0
    assert seen == [["o/r"]]


def test_label_names_from_profile(tmp_path):  # type: ignore[no-untyped-def]
    from factory_tools import pick

    f = tmp_path / "p.yaml"
    f.write_text("labels:\n  p0: urgent\n  incident: outage\n", encoding="utf-8")
    names = pick._label_names(str(f))
    assert names["p1"] == "priority:p1"
    assert pick._rank({"urgent", "outage"}, names) == 0
    assert pick._rank({"urgent"}, names) == 1


def test_limit_must_be_positive():  # type: ignore[no-untyped-def]
    import argparse

    import pytest

    from factory_tools import pick

    assert pick._positive("3") == 3
    for bad in ("0", "-1"):
        with pytest.raises(argparse.ArgumentTypeError):
            pick._positive(bad)
