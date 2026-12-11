"""Unit tests of the `Replaces #n` reading of the merge gate (#393, D134); `gh` is faked."""

import json
from typing import Any

import pytest

from factory_tools.pipeline.merge_gate import (
    _checked_comments,
    _closed_at,
    _pr_url_repo,
    _replaced_verdicts,
    _unnamed_reasons,
    closed_issues,
    replaces_refs,
)

SHA = "a1b2c3d"
URL = "https://github.com/o/r/pull/9"
HERE = ("o/r", 5)
DAY = "2026-01-01"


@pytest.mark.parametrize(
    "body, expected",
    [
        ("Replaces #11", [("", 11)]),
        ("  REPLACES   #11  \nreplaces #12", [("", 11), ("", 12)]),
        ("Replaces #11\nReplaces #11", [("", 11)]),
        ("Replaces o/r#11", [("o/r", 11)]),
        ("Replaces #11 and more", []),
        ("Replaces #11, #12", []),
        ("    Replaces #11", []),
        ("> Replaces #11", []),
        ("- Replaces #11", []),
        ("```\nReplaces #11\n```", []),
        ("<!-- Replaces #11 -->", []),
        ("Replaces #11a", []),
    ],
)
def test_replaces_refs(body: str, expected: list[tuple[str, int]]) -> None:
    assert replaces_refs(body) == expected


def verdict(k: int, kind: str = "CHANGES", who: str = "me") -> dict[str, Any]:
    return {
        "author": {"login": who},
        "body": f"Review round {k}: {kind} at {SHA}",
        "createdAt": f"2026-01-01T0{k}:00:00Z",
    }


def old(created: str, comments: list[dict[str, Any]], **over: Any) -> dict[str, Any]:
    pr = {
        "state": "CLOSED",
        "mergedAt": None,
        "createdAt": created,
        "closedAt": "2026-02-01T00:00:00Z",
        "body": "Closes #5",
        "closingIssuesReferences": [{"number": 5}],
        "comments": comments,
    }
    return {**pr, **over}


def read(prs: dict[str, Any], body: str):
    calls: list[list[str]] = []

    def gh(args: list[str]) -> str:
        calls.append(args)
        if args[2] not in prs:
            raise RuntimeError("no pull request " + args[2])
        return json.dumps(prs[args[2]])

    ignored: list[str] = []
    got = _replaced_verdicts({"body": body, "url": URL}, gh, "me", {HERE}, ignored)
    return got, ignored, calls


def test_counts_closed_unmerged_same_issue_in_created_order_by_the_author_only() -> None:
    prs = {
        "11": old("2026-01-02", [verdict(2), verdict(3, who="other")]),
        "12": old(DAY, [verdict(1)]),
    }
    (verdicts, reasons), ignored, _ = read(prs, "Replaces #11\nReplaces #12")
    assert [v[0] for v in verdicts] == [1, 2]
    assert reasons == [] and ignored == []


def test_the_pr_closing_through_its_body_line_counts() -> None:
    prs = {"11": old(DAY, [verdict(1)], closingIssuesReferences=[])}
    (verdicts, _), ignored, _ = read(prs, "Replaces #11")
    assert len(verdicts) == 1 and ignored == []


@pytest.mark.parametrize(
    "over, word",
    [
        ({"state": "OPEN"}, "open"),
        ({"state": "MERGED", "mergedAt": "2026-01-01"}, "merged"),
        ({"closingIssuesReferences": [{"number": 7}], "body": ""}, "#7"),
        ({"closingIssuesReferences": [], "body": ""}, "no issue"),
    ],
)
def test_ignored_references_say_why_in_one_line(over: dict[str, Any], word: str) -> None:
    (verdicts, reasons), ignored, _ = read({"11": old(DAY, [verdict(1)], **over)}, "Replaces #11")
    assert verdicts == [] and reasons == []
    assert len(ignored) == 1 and "#11" in ignored[0] and word in ignored[0]


def test_another_repository_is_ignored_unread_and_the_own_one_is_read() -> None:
    prs = {"11": old(DAY, [verdict(1)])}
    (verdicts, _), ignored, calls = read(prs, "Replaces x/y#11\nReplaces O/R#11")
    assert len(verdicts) == 1
    assert len(ignored) == 1 and "x/y#11" in ignored[0] and "repository" in ignored[0]
    assert len(calls) == 1


def test_an_unreadable_pr_holds_naming_it() -> None:
    (verdicts, reasons), _, _ = read({}, "Replaces #99")
    assert verdicts == [] and len(reasons) == 1 and "#99" in reasons[0]


def test_an_answer_that_is_not_json_holds() -> None:
    def gh(args: list[str]) -> str:
        return "not json"

    _, reasons = _replaced_verdicts({"body": "Replaces #4", "url": URL}, gh, "me", {HERE}, [])
    assert len(reasons) == 1 and "#4" in reasons[0]


def test_without_a_replaces_line_nothing_is_read() -> None:
    (verdicts, reasons), ignored, calls = read({}, "Closes #5")
    assert (verdicts, reasons, ignored, calls) == ([], [], [], [])


def elsewhere(n: int = 5) -> dict[str, Any]:
    return {"number": n, "repository": {"name": "other", "owner": {"login": "Acme"}}}


def test_an_issue_of_another_repository_with_the_same_number_does_not_match() -> None:
    over = {"closingIssuesReferences": [elsewhere()], "body": "Closes Acme/other#5"}
    (verdicts, reasons), ignored, _ = read({"11": old(DAY, [verdict(1)], **over)}, "Replaces #11")
    assert verdicts == [] and reasons == []
    assert len(ignored) == 1 and "acme/other#5" in ignored[0]


def test_closed_issues_reads_references_and_qualified_body_lines() -> None:
    pr = {
        "closingIssuesReferences": [elsewhere(), {"number": 6}, {"number": 7, "url": "https://github.com/X/y/issues/7"}],
        "body": "Closes #8\nCloses O/R#9\nCloses Z/z#10\nCloses #11 now",
    }
    assert closed_issues(pr, "o/r") == {
        ("acme/other", 5), ("o/r", 6), ("x/y", 7), ("o/r", 8), ("o/r", 9), ("z/z", 10),
    }


def test_the_same_pr_named_bare_and_qualified_is_read_once() -> None:
    prs = {"11": old(DAY, [verdict(1), verdict(2)])}
    (verdicts, _), _, calls = read(prs, "Replaces #11\nReplaces o/r#11")
    assert [v[0] for v in verdicts] == [1, 2] and len(calls) == 1


def test_a_malformed_closing_reference_holds_naming_the_pr() -> None:
    prs = {"11": old(DAY, [verdict(1)], closingIssuesReferences=[{"url": "x"}])}
    (verdicts, reasons), _, _ = read(prs, "Replaces #11")
    assert verdicts == [] and len(reasons) == 1 and "#11 cannot be read" in reasons[0]


# ---- D134 amendment 1: an unreadable replaced PR holds only past the review-round limit ----

HEAD = "9" * 40
OLD = "8" * 40


def _decide_unreadable(monkeypatch, tmp_path, rounds):
    """decide() with `Replaces #7` that gh cannot read; every other rule passes."""
    from factory_tools.pipeline import merge_gate

    log = tmp_path / "DECISIONS.md"
    log.write_text("## D1\nDecides: #9 round 3\n", encoding="utf-8")
    for name in (
        "_check_reasons", "_binding_reasons", "_commit_reasons", "_claim_reasons", "_count_reasons"
    ):
        monkeypatch.setattr(merge_gate, name, lambda *a, **k: [])
    comments = [
        {"author": {"login": "me"}, "createdAt": f"2026-01-01T00:00:{i:02d}Z",
         "body": f"Review round {k}: {kind} at {sha}"}
        for i, (k, kind, sha) in enumerate(rounds)
    ]
    pr = {"number": 9, "author": {"login": "me"}, "body": "Replaces #7", "headRefOid": HEAD,
          "comments": comments, "closingIssuesReferences": [], "url": URL}

    def run(args: list[str]) -> str:
        if args[:1] == ["api"] and "/contents/" in args[1]:
            raise RuntimeError("gh: Not Found (HTTP 404)")
        if "7" in args:
            raise RuntimeError("no pull request 7")
        return json.dumps(pr)

    ignored: list[str] = []
    got = merge_gate.decide("9", "s", run=run, decisions=str(log), ignored=ignored)
    return got, ignored


def test_an_unreadable_replaced_pr_adds_nothing_within_the_limit(monkeypatch, tmp_path) -> None:
    got, ignored = _decide_unreadable(
        monkeypatch, tmp_path, [(1, "CHANGES", OLD), (2, "APPROVE", HEAD)]
    )
    assert not any("cannot be read" in r for r in got)
    assert ignored == []


def test_an_unreadable_replaced_pr_holds_past_the_limit(monkeypatch, tmp_path) -> None:
    got, _ = _decide_unreadable(
        monkeypatch, tmp_path, [(1, "CHANGES", OLD), (2, "CHANGES", OLD), (3, "APPROVE", HEAD)]
    )
    assert any("replaced PR #7 cannot be read" in r for r in got)


# --- D151 (#427): verdicts up to closedAt, every closed PR of the issue named -------------------


def test_verdicts_after_closed_at_are_ignored_one_line_each() -> None:
    prs = {"11": old(DAY, [verdict(1), verdict(2), verdict(3)], closedAt="2026-01-01T01:30:00Z")}
    (verdicts, _), ignored, _ = read(prs, "Replaces #11")
    assert [v[0] for v in verdicts] == [1]
    assert len(ignored) == 2 and all("#11" in x and "after" in x and "closed" in x for x in ignored)


def test_a_verdict_exactly_at_closed_at_counts_and_a_missing_closed_at_is_unreadable() -> None:
    prs = {"11": old(DAY, [verdict(1), verdict(2)], closedAt="2026-01-01T02:00:00Z")}
    (verdicts, _), ignored, _ = read(prs, "Replaces #11")
    assert [v[0] for v in verdicts] == [1, 2] and ignored == []
    prs = {"11": old(DAY, [verdict(1), verdict(2)], closedAt=None)}
    (verdicts, reasons), ignored, _ = read(prs, "Replaces #11")
    assert verdicts == [] and len(reasons) == 1 and "#11 cannot be read" in reasons[0]


def test_a_closed_at_without_a_zone_is_read_as_utc() -> None:
    prs = {"11": old(DAY, [verdict(1), verdict(2)], closedAt="2026-01-01T01:00:00")}
    (verdicts, _), ignored, _ = read(prs, "Replaces #11")
    assert [v[0] for v in verdicts] == [1] and len(ignored) == 1


def test_counted_numbers_are_reported_only_for_counted_prs() -> None:
    prs = {"11": old(DAY, [verdict(1)]), "12": old(DAY, [], state="OPEN")}
    counted: set[int] = set()
    gh = lambda a: json.dumps(prs[a[2]])  # noqa: E731
    pr = {"body": "Replaces #11\nReplaces #12", "url": URL}
    _replaced_verdicts(pr, gh, "me", {HERE}, [], counted)
    assert counted == {11}


def closed_row(n: int, **over: Any) -> dict[str, Any]:
    return {
        "number": n, "state": "CLOSED", "mergedAt": None, "closedAt": "2026-01-01T00:00:00Z",
        "closingIssuesReferences": [{"number": 5}], "body": "", **over,
    }


def unnamed(rows: Any, named: set[int]) -> list[str]:
    calls: list[list[str]] = []

    def gh(args: list[str]) -> str:
        calls.append(args)
        if rows is None:
            raise RuntimeError("gh failed: HTTP 502")
        return rows if isinstance(rows, str) else json.dumps(rows)

    got = _unnamed_reasons({"number": 9, "url": URL}, gh, {HERE}, named)
    assert len(calls) == 1 and "--limit" in calls[0] and "1000" in calls[0]
    return got


def test_unnamed_closed_pr_of_the_issue_holds_naming_it() -> None:
    rows = [closed_row(12), closed_row(11)]
    got = unnamed(rows, {11})
    assert len(got) == 1 and "#12" in got[0] and "not named" in got[0]


def test_unnamed_skips_merged_other_issue_and_this_pr_itself() -> None:
    rows = [
        closed_row(12, state="MERGED", mergedAt="2026-01-01"),
        closed_row(13, closingIssuesReferences=[{"number": 7}]),
        closed_row(9),
        closed_row(14, closingIssuesReferences=[], body="Closes #5"),
    ]
    got = unnamed(rows, set())
    assert len(got) == 1 and "#14" in got[0]


def test_unnamed_unreadable_list_holds_saying_so() -> None:
    for rows in (None, "not json", "{}"):
        got = unnamed(rows, set())
        assert len(got) == 1 and "cannot be read" in got[0] and "closed" in got[0]


def test_a_list_cut_off_at_the_limit_is_a_read_failure() -> None:
    others = [closed_row(100 + i, closingIssuesReferences=[{"number": 7}]) for i in range(1000)]
    got = unnamed(others, set())
    assert len(got) == 1 and "cannot be read" in got[0] and "closed" in got[0]
    got = unnamed(others[:999], set())
    assert got == []


@pytest.mark.parametrize(
    "url, base, repo",
    [
        ("https://github.com/O/R/pull/9/files", "https://github.com/o/r", "o/r"),
        ("https://github.com/o/r/pull/9/", "https://github.com/o/r", "o/r"),
        (None, "", ""),
        ("https://example.com/x", "https://example.com/x", ""),
    ],
)
def test_pr_url_repo(url, base, repo):
    assert _pr_url_repo(url) == (base, repo)


@pytest.mark.parametrize(
    "comments",
    [
        "text",
        [None],
        [{"author": "me", "body": "x"}],
        [{"author": {"login": 5}, "body": "x"}],
        [{"author": {"login": "me"}, "body": 5}],
        [{"author": {"login": "me"}, "body": "Review round 1: CHANGES at abc1234"}],
        [
            {
                "author": {"login": "me"},
                "body": "Review round 1: CHANGES at abc1234",
                "createdAt": 20261124,
            }
        ],
    ],
)
def test_checked_comments_rejects_malformed(comments):
    with pytest.raises(ValueError):
        _checked_comments(comments, "me")


def test_checked_comments_accepts_good():
    good = [{"author": None, "body": None, "createdAt": None}]
    assert _checked_comments(good, "me") == good


def test_checked_comments_rejects_null_or_missing():
    with pytest.raises(ValueError, match="comments is not a list"):
        _checked_comments(None, "me")


@pytest.mark.parametrize("raw", [None, 20261124, "yesterday"])
def test_closed_at_rejects(raw):
    with pytest.raises(ValueError):
        _closed_at(raw)


def test_closed_at_accepts_iso():
    assert _closed_at("2026-11-24T10:00:00Z") == "2026-11-24T10:00:00Z"


# --- D155 (#431 round 3): an unreadable createdAt holds instead of reordering verdicts ----------


@pytest.mark.parametrize("created", [None, 20261124, "yesterday", ""])
def test_a_present_but_unreadable_created_at_of_a_replaced_pr_is_a_read_failure(created) -> None:
    prs = {"11": old(DAY, [verdict(1)]), "12": old("2026-01-02", [verdict(2)])}
    prs["12"]["createdAt"] = created
    (verdicts, reasons), _, _ = read(prs, "Replaces #11\nReplaces #12")
    assert [v[0] for v in verdicts] == [1]
    assert len(reasons) == 1 and "#12 cannot be read" in reasons[0] and "createdAt" in reasons[0]


def test_a_missing_created_at_key_of_a_replaced_pr_still_counts() -> None:
    prs = {"11": old(DAY, [verdict(1)])}
    del prs["11"]["createdAt"]
    (verdicts, reasons), _, _ = read(prs, "Replaces #11")
    assert [v[0] for v in verdicts] == [1] and reasons == []


def test_checked_comments_missing_time_ok_allows_only_a_missing_key() -> None:
    bare = [{"author": {"login": "me"}, "body": "Review round 1: CHANGES at abc1234"}]
    assert _checked_comments(bare, "me", True) == bare
    for bad in (None, 20261124, "yesterday"):
        with pytest.raises(ValueError, match="createdAt"):
            _checked_comments([{**bare[0], "createdAt": bad}], "me", True)


def _decide_own(monkeypatch, tmp_path, comments):
    """decide() with no `Replaces` line; every other rule passes."""
    from factory_tools.pipeline import merge_gate

    log = tmp_path / "DECISIONS.md"
    log.write_text("## D1\n", encoding="utf-8")
    for name in (
        "_check_reasons", "_binding_reasons", "_commit_reasons", "_claim_reasons", "_count_reasons"
    ):
        monkeypatch.setattr(merge_gate, name, lambda *a, **k: [])
    pr = {"number": 9, "author": {"login": "me"}, "body": "", "headRefOid": HEAD,
          "comments": comments, "closingIssuesReferences": [], "url": URL}

    def run(args: list[str]) -> str:
        if args[:1] == ["api"] and "/contents/" in args[1]:
            raise RuntimeError("gh: Not Found (HTTP 404)")
        return json.dumps(pr)

    return merge_gate.decide("9", "s", run=run, decisions=str(log))


def _own(k: int, kind: str, at: Any = "missing") -> dict[str, Any]:
    c: dict[str, Any] = {"author": {"login": "me"}, "body": f"Review round {k}: {kind} at {HEAD}"}
    if at != "missing":
        c["createdAt"] = at
    return c


def test_an_own_verdict_with_a_null_created_at_holds_instead_of_sorting_first(
    monkeypatch, tmp_path
) -> None:
    good = [_own(2, "APPROVE", "2026-01-01T10:00:00Z"), _own(2, "CHANGES", "2026-01-01T11:00:00Z")]
    got = _decide_own(monkeypatch, tmp_path, good)
    assert f"no APPROVE verdict for head {HEAD[:7]}" in got
    bad = [_own(2, "APPROVE", "2026-01-01T10:00:00Z"), _own(2, "CHANGES", None)]
    got = _decide_own(monkeypatch, tmp_path, bad)
    assert any(r.startswith("the comments of this PR cannot be read") for r in got)
    assert got != []


@pytest.mark.parametrize("comments", ["text", [None], [{"author": "me", "body": "x"}]])
def test_malformed_own_comments_hold(monkeypatch, tmp_path, comments) -> None:
    got = _decide_own(monkeypatch, tmp_path, comments)
    assert any(r.startswith("the comments of this PR cannot be read") for r in got)


def test_own_verdicts_without_a_created_at_key_read_as_before(monkeypatch, tmp_path) -> None:
    got = _decide_own(monkeypatch, tmp_path, [_own(1, "APPROVE")])
    assert not any("cannot be read" in r for r in got)
    assert f"no APPROVE verdict for head {HEAD[:7]}" not in got
    got = _decide_own(monkeypatch, tmp_path, None)
    assert not any("cannot be read" in r for r in got)
