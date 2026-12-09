import json
from typing import Any

import pytest

from factory_tools import claims, debt, profile


@pytest.mark.parametrize(
    "title,labels,expected",
    [
        ("Plain", [], False),
        ("Plain", ["type:debt"], True),
        ("Plain", ["tech-debt"], False),
        ("Nits (review of #346)", [], True),
        ("Nits (FROM #12)", [], True),
        ("Layers (from AI-DLC rules)", [], False),
        ("Broken (from #12", [], False),
        ("Maybe (from #)", [], False),
    ],
)
def test_is_debt(title: str, labels: list[str], expected: bool) -> None:
    assert debt.is_debt(title, labels) is expected


def test_is_debt_custom_label() -> None:
    assert debt.is_debt("x", ["tech-debt"], "tech-debt")


def _closed(
    reason: str, at: str, title: str = "t", labels: tuple[str, ...] = ()
) -> dict[str, Any]:
    return {
        "stateReason": reason,
        "closedAt": at,
        "title": title,
        "labels": [{"name": n} for n in labels],
    }


def _runner(closed: Any, views: dict[str, Any]) -> Any:
    def run(args: list[str]) -> str:
        if args[:2] == ["issue", "list"]:
            return json.dumps(closed)
        return json.dumps(views[args[2]])

    return run


def _row(number: int, claimed: Any) -> dict[str, Any]:
    return {"repo": "o/r", "number": number, "claim": {"claimed": claimed}}


PLAIN = {"title": "A", "labels": []}
DEBT = {"title": "B (from #1)", "labels": []}


def test_claims_since_debt_counts_live_claims_and_a_live_debt_claim_resets() -> None:
    closed = [_closed("COMPLETED", "2026-11-01T00:00:00Z")]
    run = _runner(closed, {"5": PLAIN, "6": DEBT})
    row5 = _row(5, "2026-12-01T00:00:00+00:00")
    assert debt.claims_since_debt(["o/r"], [row5], "type:debt", run) == 2
    row6 = _row(6, "2026-12-02T00:00:00+00:00")
    assert debt.claims_since_debt(["o/r"], [row5, row6], "type:debt", run) == 0
    row7 = _row(5, "2026-12-03T00:00:00+00:00")
    assert debt.claims_since_debt(["o/r"], [row6, row7], "type:debt", run) == 1


def test_claims_older_than_the_last_debt_closure_do_not_count() -> None:
    closed = [_closed("COMPLETED", "2026-12-03T00:00:00Z", labels=("type:debt",))]
    run = _runner(closed, {"1": PLAIN})
    old = [_row(1, "2026-11-20T00:00:00+00:00") for _ in range(4)]
    assert debt.claims_since_debt(["o/r"], old, "type:debt", run) == 0
    fresh = [*old, _row(1, "2026-12-03T10:00:00+00:00")]
    assert debt.claims_since_debt(["o/r"], fresh, "type:debt", run) == 1


def test_a_claim_without_a_usable_time_is_not_counted() -> None:
    run = _runner([], {"1": PLAIN})
    bare = {"repo": "o/r", "number": 1}
    rows = [_row(1, None), _row(1, "soon"), bare, _row(1, "2026-12-01T00:00:00Z")]
    assert debt.claims_since_debt(["o/r"], rows, "type:debt", run) == 1


def test_closures_count_after_the_newest_completed_debt_closure() -> None:
    closed = [
        _closed("COMPLETED", "2026-11-01T00:00:00Z"),
        _closed("COMPLETED", "2026-11-03T00:00:00Z"),
        _closed("NOT_PLANNED", "2026-11-04T00:00:00Z", labels=("type:debt",)),
        _closed("COMPLETED", "2026-11-02T00:00:00Z", labels=("type:debt",)),
    ]
    assert debt.claims_since_debt(["o/r"], [], "type:debt", _runner(closed, {})) == 1


def test_a_parked_debt_claim_is_only_the_anchor_not_a_reset() -> None:
    closed = [_closed("COMPLETED", f"2026-12-0{2 + n % 2}T0{n}:00:00Z") for n in range(10)]
    run = _runner(closed, {"1": PLAIN, "9": DEBT})
    rows = [
        _row(9, "2026-11-20T00:00:00+00:00"),
        _row(1, "2026-12-04T00:00:00+00:00"),
        _row(1, "2026-12-04T01:00:00+00:00"),
    ]
    assert debt.claims_since_debt(["o/r"], rows, "type:debt", run) == 12


def test_a_newer_debt_closure_moves_the_anchor_past_a_parked_debt_claim() -> None:
    closed = [_closed("COMPLETED", "2026-12-01T00:00:00Z", labels=("type:debt",))]
    closed += [_closed("COMPLETED", f"2026-12-02T0{n}:00:00Z") for n in range(6)]
    closed += [_closed("COMPLETED", "2026-11-25T00:00:00Z")]
    run = _runner(closed, {"9": DEBT})
    rows = [_row(9, "2026-11-20T00:00:00+00:00")]
    assert debt.claims_since_debt(["o/r"], rows, "type:debt", run) == 6


def test_a_claim_on_an_issue_the_closed_list_holds_counts_once() -> None:
    closed = [{**_closed("COMPLETED", "2026-12-02T00:00:00Z"), "number": 4}]
    run = _runner(closed, {"4": PLAIN})
    rows = [_row(4, "2026-12-01T00:00:00+00:00")]
    assert debt.claims_since_debt(["o/r"], rows, "type:debt", run) == 1


def test_a_debt_event_without_a_time_counts_nothing_after_it() -> None:
    closed = [
        _closed("COMPLETED", "", labels=("type:debt",)),
        _closed("COMPLETED", "2026-12-02T00:00:00Z"),
    ]
    assert debt.claims_since_debt(["o/r"], [], "type:debt", _runner(closed, {})) == 0


@pytest.mark.parametrize(
    "closed,view",
    [
        ({"a": 1}, PLAIN),
        (["x"], PLAIN),
        ([{"labels": "bad"}], PLAIN),
        ([], ["not", "a", "dict"]),
        ([], {"title": "A", "labels": ["bad"]}),
    ],
)
def test_malformed_answers_raise_runtime_error(closed: Any, view: Any) -> None:
    run = _runner(closed, {"1": view})
    with pytest.raises(RuntimeError):
        debt.claims_since_debt(["o/r"], [_row(1, "2026-12-01T00:00:00Z")], "type:debt", run)


def test_claims_since_debt_raises_when_a_list_cannot_be_read() -> None:
    def run(args: list[str]) -> str:
        raise RuntimeError("down")

    with pytest.raises(RuntimeError, match="o/r"):
        debt.claims_since_debt(["o/r"], [], "type:debt", run)


def test_parse_debt() -> None:
    assert profile.parse_debt({}) == (profile.Debt(), [])
    assert profile.parse_debt({"every_nth_claim": 3})[0] == profile.Debt(3, 21)
    got, problems = profile.parse_debt(5)
    assert got is None and "mapping" in problems[0].message
    got, problems = profile.parse_debt({"max_age_days": True})
    assert got is None and problems[0].path == "debt.max_age_days"


def test_the_closed_list_is_read_newest_update_first() -> None:
    seen: list[list[str]] = []

    def run(args: list[str]) -> str:
        seen.append(args)
        return "[]"

    debt.claims_since_debt(["o/r"], [], "type:debt", run)
    (call,) = seen
    assert call[call.index("--search") + 1] == "sort:updated-desc"


def _comment(session: str, claimed: str, stolen_from: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"session": session, "claimed": claimed}
    if stolen_from:
        data["stolen_from"] = stolen_from
    return {"body": claims.MARKER + "\n" + json.dumps(data) + "\n" + claims.END}


FIRST = "2026-11-20T09:00:00Z"
TAKEN_OVER = "2026-12-04T12:59:14Z"


def _taken_over(number: int) -> dict[str, Any]:
    return {"repo": "o/r", "number": number,
            "claim": {"session": "lf-b", "claimed": TAKEN_OVER, "stolen_from": "lf-a"}}


def test_a_takeover_does_not_make_an_old_claim_new() -> None:
    closed = [_closed("COMPLETED", "2026-12-03T10:00:00Z", labels=("type:debt",))]
    comments = [_comment("lf-a", FIRST), _comment("lf-b", TAKEN_OVER, "lf-a")]
    view = {**PLAIN, "comments": comments}
    run = _runner(closed, {str(n): view for n in range(1, 5)})
    rows = [_taken_over(n) for n in range(1, 5)]
    assert debt.claims_since_debt(["o/r"], rows, "type:debt", run) == 0


def test_a_taken_over_debt_claim_keeps_its_first_time_as_the_anchor() -> None:
    closed = [_closed("COMPLETED", "2026-12-01T00:00:00Z"),
              _closed("COMPLETED", "2026-12-02T00:00:00Z")]
    comments = [_comment("lf-a", FIRST), _comment("lf-b", TAKEN_OVER, "lf-a")]
    run = _runner(closed, {"7": {**DEBT, "comments": comments}})
    assert debt.claims_since_debt(["o/r"], [_taken_over(7)], "type:debt", run) == 2


def test_a_chain_of_takeovers_goes_back_to_the_first_claim() -> None:
    closed = [_closed("COMPLETED", "2026-12-01T00:00:00Z", labels=("type:debt",))]
    comments = [
        _comment("lf-a", FIRST),
        _comment("lf-x", "2026-11-25T00:00:00Z", "lf-a"),
        _comment("lf-b", TAKEN_OVER, "lf-x"),
    ]
    row = {"repo": "o/r", "number": 3,
           "claim": {"session": "lf-b", "claimed": TAKEN_OVER, "stolen_from": "lf-x"}}
    run = _runner(closed, {"3": {**PLAIN, "comments": comments}})
    assert debt.claims_since_debt(["o/r"], [row], "type:debt", run) == 0


def test_a_stolen_from_loop_ends() -> None:
    comments = [
        _comment("lf-a", "2026-11-25T00:00:00Z", "lf-b"),
        _comment("lf-b", TAKEN_OVER, "lf-a"),
    ]
    claim = {"session": "lf-b", "claimed": TAKEN_OVER, "stolen_from": "lf-a"}
    assert debt._first_claimed(claim, comments) == "2026-11-25T00:00:00Z"


def test_a_claim_without_stolen_from_keeps_its_own_time() -> None:
    comments = [_comment("lf-a", FIRST), _comment("lf-b", TAKEN_OVER)]
    claim = {"session": "lf-b", "claimed": TAKEN_OVER}
    assert debt._first_claimed(claim, comments) == TAKEN_OVER


def _cmt(cid: int, at: str, **fields: Any) -> dict[str, Any]:
    data = {"session": "a", "branch": "b", "claimed": at, "heartbeat": at, "step": "x"}
    data.update(fields)
    return {"id": cid, "createdAt": at, "body": claims.render(data)}


def test_first_claimed_steal_back_gives_the_first_claim_of_the_session() -> None:
    first = _cmt(1, "2026-11-01T00:00:00Z", session="a")
    stolen = _cmt(2, "2026-11-02T00:00:00Z", session="b", stolen_from="a")
    back = _cmt(3, "2026-11-03T00:00:00Z", session="a", stolen_from="b")
    written: list[list[str]] = []

    def run(args: list[str]) -> str:
        written.append(args)
        return ""

    read = [
        (claims.parse_claim(first["body"]) or {}, 1),
        (claims.parse_claim(back["body"]) or {}, 3),
    ]
    claims._retract_older(5, read, "a", 3, "taken back", run)
    assert len(written) == 1
    retracted = {**first, "body": written[0][-1].removeprefix("body=")}
    assert "claimed" not in (claims.parse_claim(retracted["body"]) or {})
    parsed = claims.parse_claim(back["body"])
    # listed out of order on purpose: createdAt decides
    assert debt._first_claimed(parsed, [back, stolen, retracted]) == "2026-11-01T00:00:00Z"


def test_first_claimed_stops_at_a_release_by_the_stealer() -> None:
    a = _cmt(1, "2026-11-01T00:00:00Z", session="a")
    released = {
        "id": 2,
        "createdAt": "2026-11-02T00:00:00Z",
        "body": claims.retraction("b", "done", None, "a"),
    }
    c = _cmt(3, "2026-11-03T00:00:00Z", session="c", stolen_from="a")
    got = debt._first_claimed(claims.parse_claim(c["body"]), [a, released, c])
    assert got == "2026-11-03T00:00:00Z"


def _stood_down(id_: int, at: str, session: str) -> dict[str, Any]:
    return {"id": id_, "createdAt": at, "body": claims.retraction(session, "stood down: lost")}


def test_first_claimed_ignores_a_third_sessions_stand_down() -> None:
    a = _cmt(1, "2026-11-10T09:00:00Z", session="a")
    x = _stood_down(2, "2026-11-10T09:00:02Z", "x")
    b = _cmt(3, "2026-11-20T00:00:00Z", session="b", stolen_from="a")
    got = debt._first_claimed(claims.parse_claim(b["body"]), [a, x, b])
    assert got == "2026-11-10T09:00:00Z"


def test_first_claimed_ignores_the_old_holders_later_stand_down() -> None:
    a = _cmt(1, "2026-11-10T00:00:00Z", session="a")
    b = _cmt(2, "2026-11-20T00:00:00Z", session="b", stolen_from="a")
    down = _stood_down(3, "2026-11-21T00:00:00Z", "a")
    c = _cmt(4, "2026-11-26T00:00:00Z", session="c", stolen_from="b")
    got = debt._first_claimed(claims.parse_claim(c["body"]), [a, b, down, c])
    assert got == "2026-11-10T00:00:00Z"


def test_first_claimed_passes_a_stealers_superseded_claim() -> None:
    # B stole from A, went quiet and claimed again: B's first comment is retracted as
    # superseded and keeps `stolen_from` A, but the issue never went back to ready
    a = _cmt(1, "2026-11-10T00:00:00Z", session="a")
    superseded = {
        "id": 2,
        "createdAt": "2026-11-15T00:00:00Z",
        "body": claims.retraction("b", "superseded", None, "a"),
    }
    b2 = _cmt(3, "2026-11-20T00:00:00Z", session="b", stolen_from="a",
              claimed="2026-11-15T00:00:00Z")
    got = debt._first_claimed(claims.parse_claim(b2["body"]), [a, superseded, b2])
    assert got == "2026-11-10T00:00:00Z"


@pytest.mark.parametrize("bad", [5, ["a"], {"s": 1}, True])
def test_first_claimed_ends_the_chain_at_a_non_string_stolen_from(bad: Any) -> None:
    a = _cmt(1, "2026-11-01T00:00:00Z", session="a")
    b = _cmt(2, "2026-11-02T00:00:00Z", session="b", stolen_from="a")
    parsed = claims.parse_claim(b["body"]) or {}
    parsed["stolen_from"] = bad
    assert debt._first_claimed(parsed, [a, b]) == "2026-11-02T00:00:00Z"
