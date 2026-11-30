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
