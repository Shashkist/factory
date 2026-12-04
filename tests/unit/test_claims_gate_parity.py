"""Helpers added for #191: newest run of a check, commit count, reserved branch, label names."""

import argparse
import json
from pathlib import Path
from typing import Any

import pytest

from factory_tools import claims
from factory_tools.pipeline import merge_gate

T1, T2 = "2026-11-27T10:00:00Z", "2026-11-27T10:10:00Z"


def run(name: str, conclusion: str, start: str | None = None, **extra: str) -> dict[str, str]:
    c = {"name": name, "conclusion": conclusion, "status": "COMPLETED", **extra}
    if start:
        c["startedAt"] = start
    return c


def test_newest_run_wins_whatever_the_order() -> None:
    old, new = run("unit", "FAILURE", T1), run("unit", "SUCCESS", T2)
    assert merge_gate._newest_runs([old, new]) == ([new], [])
    assert merge_gate._newest_runs([new, old]) == ([new], [])


@pytest.mark.parametrize(
    "pair",
    [
        [run("u", "A"), run("u", "B")],
        [run("u", "A", T1), run("u", "B", T1)],
        [run("u", "A"), run("u", "B", T1)],
    ],
)
def test_runs_that_cannot_be_ordered_are_kept_and_held(pair: list[dict[str, str]]) -> None:
    kept, reasons = merge_gate._newest_runs(pair)
    assert kept == pair and len(reasons) == 1 and "u" in reasons[0]


@pytest.mark.parametrize("stamps", [(None, None), (T1, T1), (None, T1)])
def test_unordered_runs_with_the_same_result_are_kept_without_a_hold(
    stamps: tuple[str | None, str | None],
) -> None:
    pair = [run("u", "SUCCESS", stamps[0]), run("u", "SUCCESS", stamps[1])]
    assert merge_gate._newest_runs(pair) == (pair, [])


def test_unordered_green_and_red_hold() -> None:
    pair = [run("u", "SUCCESS"), run("u", "FAILURE")]
    kept, reasons = merge_gate._newest_runs(pair)
    assert kept == pair and len(reasons) == 1


def test_unordered_identical_failures_are_judged_by_the_failure() -> None:
    pair = [run("u", "FAILURE"), run("u", "FAILURE")]
    kept, reasons = merge_gate._newest_runs(pair)
    assert reasons == []
    assert merge_gate._check_reasons(kept + [run("exam-integrity", "SUCCESS")]) == [
        "u ended in failure",
        "u ended in failure",
        f"{merge_gate.EXAM_GATE} has not run",
    ]


def test_unordered_runs_differing_in_status_hold() -> None:
    pair = [run("u", "SUCCESS"), {**run("u", "SUCCESS"), "status": "IN_PROGRESS"}]
    assert len(merge_gate._newest_runs(pair)[1]) == 1


def test_workflows_are_separate_groups() -> None:
    a = run("build", "FAILURE", T1, workflowName="ci")
    b = run("build", "SUCCESS", T2, workflowName="x")
    assert merge_gate._newest_runs([a, b]) == ([a, b], [])


def test_a_bad_timestamp_has_no_stamp() -> None:
    assert merge_gate._stamp({"startedAt": "nope"}) is None
    assert merge_gate._stamp({}) is None


def pr(listed: int) -> dict[str, Any]:
    return {"number": 9, "commits": [{"oid": str(i)} for i in range(listed)]}


def gh(out: str | Exception) -> Any:
    def call(argv: list[str]) -> str:
        if isinstance(out, Exception):
            raise out
        return out

    return call


def test_commit_count_holds_only_past_the_listing() -> None:
    assert merge_gate._count_reasons(pr(2), gh(json.dumps({"commits": 2})), "o/r") == []
    held = merge_gate._count_reasons(pr(2), gh(json.dumps({"commits": 3})), "o/r")
    assert len(held) == 1 and "3" in held[0] and "commit" in held[0]


@pytest.mark.parametrize("out", [RuntimeError("gh failed: 502"), "[]", "{}", "not json"])
def test_commit_count_unreadable_holds(out: str | Exception) -> None:
    held = merge_gate._count_reasons(pr(2), gh(out), None)
    assert len(held) == 1 and "commit" in held[0]


def released(branch: str | None, cid: int, reserve: bool = True) -> tuple[dict[str, Any], int]:
    c: dict[str, Any] = {"released": "t", "session": "s"}
    if reserve and branch:
        c["reserved_branch"] = branch
    return c, cid


def test_reserved_is_the_unparked_tail_until_a_later_comment() -> None:
    assert claims._reserved([released("f/a", 1), released("f/b", 2)]) == ["f/b", "f/a"]
    assert claims._reserved([released("f/a", 1), released(None, 2, False)]) == []
    assert claims._reserved([released("f/a", 1), ({"session": "s"}, 2)]) == []
    assert claims._reserved([]) == []


def test_retraction_keeps_the_reserved_branch() -> None:
    body = claims.retraction("s", "un-parked", reserved_branch="f/a")
    assert (claims.parse_claim(body) or {})["reserved_branch"] == "f/a"
    assert "reserved_branch" not in (claims.parse_claim(claims.retraction("s", "x")) or {})


def test_label_names_come_from_the_profile_or_the_defaults(tmp_path: Path) -> None:
    f = tmp_path / "p.yaml"
    f.write_text('labels:\n  in-review: "rv"\n', encoding="utf-8")
    names = claims._label_names(argparse.Namespace(profile=str(f)))
    assert names["in-review"] == "rv" and names["blocked"] == "status:blocked"
    missing = claims._label_names(argparse.Namespace(profile=str(tmp_path / "none")))
    assert missing["needs-owner"] == "status:needs-owner"
