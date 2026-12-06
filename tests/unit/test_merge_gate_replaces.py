"""Unit tests of the `Replaces #n` reading of the merge gate (#393, D134); `gh` is faked."""

import json
from typing import Any

import pytest

from factory_tools.pipeline.merge_gate import _replaced_verdicts, replaces_refs

SHA = "a1b2c3d"
URL = "https://github.com/o/r/pull/9"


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
    got = _replaced_verdicts({"body": body, "url": URL}, gh, "me", {5}, ignored)
    return got, ignored, calls


def test_counts_closed_unmerged_same_issue_in_created_order_by_the_author_only() -> None:
    prs = {
        "11": old("2026-01-02", [verdict(2), verdict(3, who="other")]),
        "12": old("2026-01-01", [verdict(1)]),
    }
    (verdicts, reasons), ignored, _ = read(prs, "Replaces #11\nReplaces #12")
    assert [v[0] for v in verdicts] == [1, 2]
    assert reasons == [] and ignored == []


def test_the_pr_closing_through_its_body_line_counts() -> None:
    prs = {"11": old("1", [verdict(1)], closingIssuesReferences=[])}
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
    (verdicts, reasons), ignored, _ = read({"11": old("1", [verdict(1)], **over)}, "Replaces #11")
    assert verdicts == [] and reasons == []
    assert len(ignored) == 1 and "#11" in ignored[0] and word in ignored[0]


def test_another_repository_is_ignored_unread_and_the_own_one_is_read() -> None:
    prs = {"11": old("1", [verdict(1)])}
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

    _, reasons = _replaced_verdicts({"body": "Replaces #4", "url": URL}, gh, "me", {5}, [])
    assert len(reasons) == 1 and "#4" in reasons[0]


def test_without_a_replaces_line_nothing_is_read() -> None:
    (verdicts, reasons), ignored, calls = read({}, "Closes #5")
    assert (verdicts, reasons, ignored, calls) == ([], [], [], [])
