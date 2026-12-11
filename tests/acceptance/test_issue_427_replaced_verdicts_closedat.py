"""Issue #427 (D151): replaced PRs count only up to `closedAt`, and every closed PR must be named.

Observable behaviour only: `python -m factory_tools merge-gate` against the fake `gh` of the
merge gate world (see test_issue_393_gate_replaces_verdicts.py for the `Replaces #n` rule this
amends), with a DECISIONS.md the exam writes. No live GitHub call. Pull request #9 closes #5.

The contract this exam pins (D151):

1. A replaced PR's verdicts count only when posted at or before that PR's `closedAt`
   (a verdict exactly at `closedAt` counts). Each later verdict by the author is ignored and the
   gate prints exactly one line per ignored verdict, naming the PR (`#11`) and saying the verdict
   was posted after the PR closed (the line contains `#<n>`, `after` and `closed`). It is a note
   line, not a HOLD reason; it prints on MERGE and on HOLD (after the HOLD lines, before the
   `D<n> decides` note lines and `MERGE`, as the other `Replaces` lines do). A comment that is no
   verdict prints nothing.
2. When the body has at least one `Replaces` line that is counted, every closed, unmerged PR of
   this repository that closes the same issue as this PR must be named by a `Replaces` line. When
   this PR's own verdicts are past the review-round limit (any own verdict labelled above 2) and
   such a PR is not named, the gate HOLDs with a reason naming that PR (`#12`) and saying it is
   `not named` by `Replaces`. Within the limit this changes nothing and prints nothing. Merged,
   open and other-issue PRs need not be named. If the closed PRs cannot be read, past the limit
   the gate HOLDs with a reason that says the closed pull requests `cannot be read`; within the
   limit the output is exactly `MERGE`.
3. Without a counted `Replaces` line nothing changes: the output is byte-identical to today's
   and the gate makes no `pr list` call.

The exact `gh` call the fake world answers (the implementer must use it; the fake refuses any
other flag, for example `--search`):

    gh pr list --state closed --limit 1000 \
      --json number,state,mergedAt,closedAt,closingIssuesReferences,body

(scoped with `-R <owner/name>` like every other call of the gate). The fake lists the closed,
not merged, PRs newest number first (the real `--state closed` also returns merged ones, which the
gate must filter out itself), at most `--limit` of them (default 30, as the real gh), each
with the requested fields only; the `closedAt` of a replaced PR is read from `pr view` too (add
`closedAt` to the fields of the existing `pr view <n>` call), or from this list, either is served.
A PR counts as closing the issue by `closingIssuesReferences` or a `Closes #n` body line, as
`closed_issues` already decides. The call is made only when a `Replaces` line is counted.
"""

from pathlib import Path
from typing import Any

import pytest
from merge_gate_world import HEAD, OLD, Gate, verdict

DEC = "DECISIONS.md"
TOP = "# Decisions\n\nSome intro.\n\n"
ASKED = "HOLD: review round 3 was not asked for by a CHANGES verdict on this PR"
SHA_A = "4bd809c" + "0" * 33
SHA_B = "07d3731" + "1" * 33
PEOPLE = "Shashkist"
LIST_CALL = ["pr", "list"]


@pytest.fixture
def make(tmp_path: Path):
    def build(**over):
        return Gate(tmp_path, **over)

    return build


def at(hour: int, minute: int = 0, second: int = 0) -> str:
    return f"2026-11-24T{hour:02d}:{minute:02d}:{second:02d}Z"


def v(kind: str, k: int, hour: int, sha: str = OLD, **t: int) -> dict[str, Any]:
    return verdict(kind, sha=sha, k=k, at=at(hour, **t), author=PEOPLE)


def talk(hour: int) -> dict[str, Any]:
    return {"author": {"login": PEOPLE}, "body": "Looks fine so far.", "createdAt": at(hour)}


def pr(
    comments: list[dict[str, Any]],
    closed: str | None = at(23),
    state: str = "CLOSED",
    issue: int = 5,
    head: str = SHA_A,
) -> dict[str, Any]:
    """A PR as the fake serves it; closed unmerged at `closed` unless said otherwise."""
    return {
        "author": {"login": PEOPLE},
        "body": "What.\n\nCloses #" + str(issue) + "\n",
        "state": state,
        "closed": state != "OPEN",
        "closedAt": closed if state != "OPEN" else None,
        "mergedAt": closed if state == "MERGED" else None,
        "closingIssuesReferences": [{"number": issue}],
        "headRefOid": head,
        "headRefName": "f/" + str(issue) + "-old",
        "baseRefName": "main",
        "isCrossRepository": False,
        "commits": [{"oid": head}],
        "statusCheckRollup": [],
        "comments": comments,
        "url": "https://github.com/Shashkist/factory/pull/11",
    }


def body(*lines: str) -> str:
    return "What.\n\nCloses #5\n" + "".join("\n" + ln for ln in lines) + "\n"


def decides(ref: int, *ks: int) -> str:
    marks = "".join("Decides: #" + str(ref) + " round " + str(k) + "\n" for k in ks)
    return "## D50 · a decision\n**Decision.** The reasons.\n" + marks + "\n"


def world(
    make,
    own: list[dict[str, Any]],
    lines: list[str],
    others: dict[str, dict[str, Any]],
    log: tuple[int, ...] = (3,),
) -> tuple[Gate, str]:
    gh = make(body=body(*lines), comments=own)
    gh.other_prs = others
    path = gh.base / DEC
    path.write_text(TOP + (decides(5, *log) if log else ""), encoding="utf-8")
    return gh, str(path)


def go(gh: Gate, log: str) -> tuple[int, list[str]]:
    return gh.run("--decisions", log)


def lists(gh: Gate) -> list[list[str]]:
    return [c for c in gh.calls() if c[:2] == LIST_CALL]


def late_lines(out: list[str], ref: str) -> list[str]:
    """The note lines about verdicts posted after the PR closed."""
    return [
        x
        for x in out
        if not x.startswith("HOLD") and ref in x and "after" in x.lower() and "closed" in x.lower()
    ]


NOTE = "D50 decides round 3"


# --- criterion 1: a replaced PR's verdicts count only up to its closedAt -----------------------


def repro_1(late: dict[str, Any] | None = None, closed: str = at(10)) -> dict[str, Any]:
    """#11 round 1 CHANGES 08:00, round 2 at 13:00 after it closed at 10:00; own round 3 12:00."""
    late = late or v("CHANGES", 2, 13, sha=SHA_A)
    return {
        "own": [v("APPROVE", 3, 12, sha=HEAD)],
        "lines": ["Replaces #11"],
        "others": {"11": pr([v("CHANGES", 1, 8, sha=SHA_A), late], closed=closed)},
    }


def test_criterion_1_the_issue_repro_ignores_the_late_verdict_with_one_line_and_merges(make):
    gh, log = world(make, **repro_1())
    code, out = go(gh, log)
    assert code == 0, out
    assert out[-1] == "MERGE" and not [x for x in out if x.startswith("HOLD")], out
    assert len(late_lines(out, "#11")) == 1, out
    assert [x for x in out if "#11" in x] == late_lines(out, "#11"), out
    assert out == [late_lines(out, "#11")[0], NOTE, "MERGE"], out


def test_criterion_1_a_late_verdict_that_would_break_the_span_is_ignored_not_counted(make):
    # Counted, #11's round 2 APPROVE would sit inside the span with more following: HOLD.
    gh, log = world(make, **repro_1(late=v("APPROVE", 2, 13, sha=SHA_A)))
    code, out = go(gh, log)
    assert code == 0 and out[-1] == "MERGE", out
    assert not any("was not a CHANGES verdict" in x for x in out), out
    assert len(late_lines(out, "#11")) == 1, out


def test_criterion_1_a_late_verdict_that_asked_for_the_round_does_not_ask_any_more(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": pr([v("CHANGES", 2, 13, sha=SHA_A)], closed=at(10))},
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert [x for x in out if x.startswith("HOLD")] == [ASKED], out
    assert len(late_lines(out, "#11")) == 1, out
    assert out[-1] == late_lines(out, "#11")[0], out


def test_criterion_1_every_late_verdict_has_its_own_line(make):
    late = [v("CHANGES", 2, 13, sha=SHA_A), v("CHANGES", 3, 14, sha=SHA_A)]
    spec = repro_1()
    spec["others"]["11"] = pr([v("CHANGES", 1, 8, sha=SHA_A)] + late, closed=at(10))
    gh, log = world(make, **spec)
    code, out = go(gh, log)
    assert code == 0 and out[-1] == "MERGE", out
    assert len(late_lines(out, "#11")) == 2, out
    assert len([x for x in out if "#11" in x]) == 2, out


def test_criterion_1_each_replaced_pr_has_its_own_closed_at(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": pr([v("CHANGES", 1, 8, sha=SHA_A), v("CHANGES", 2, 11, sha=SHA_A)], closed=at(9)),
            "12": pr([v("CHANGES", 2, 11, sha=SHA_B)], closed=at(12), head=SHA_B),
        },
    )
    code, out = go(gh, log)
    assert code == 0 and out[-1] == "MERGE", out
    assert len(late_lines(out, "#11")) == 1, out
    assert late_lines(out, "#12") == [], out


def test_criterion_1_a_verdict_exactly_at_closed_at_counts(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": pr([v("CHANGES", 2, 10, sha=SHA_A)], closed=at(10))},
    )
    assert go(gh, log) == (0, [NOTE, "MERGE"])


def test_criterion_1_a_verdict_one_second_after_closed_at_is_ignored(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": pr([v("CHANGES", 2, 10, sha=SHA_A, second=1)], closed=at(10))},
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert [x for x in out if x.startswith("HOLD")] == [ASKED], out
    assert len(late_lines(out, "#11")) == 1, out


def test_criterion_1_a_comment_that_is_no_verdict_after_closing_prints_nothing(make):
    spec = repro_1()
    spec["others"]["11"] = pr(
        [v("CHANGES", 1, 8, sha=SHA_A), v("CHANGES", 2, 9, sha=SHA_A), talk(13)], closed=at(10)
    )
    gh, log = world(make, **spec)
    assert go(gh, log) == (0, [NOTE, "MERGE"])


def test_criterion_1_all_verdicts_before_closing_print_no_line(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": pr([v("CHANGES", 1, 8, sha=SHA_A), v("CHANGES", 2, 9, sha=SHA_A)])},
    )
    assert go(gh, log) == (0, [NOTE, "MERGE"])


# --- criterion 2: every closed, unmerged PR of the issue must be named -------------------------


def pair() -> dict[str, dict[str, Any]]:
    """#11 rounds 1 and 2 CHANGES, #12 round 3 APPROVE (a verdict that is not the last round)."""
    return {
        "11": pr([v("CHANGES", 1, 7, sha=SHA_A), v("CHANGES", 2, 8, sha=SHA_A)], closed=at(9)),
        "12": pr([v("APPROVE", 3, 10, sha=SHA_B)], closed=at(11), head=SHA_B),
    }


def two_prs(make, lines: list[str], others: dict[str, dict[str, Any]] | None = None):
    return world(
        make,
        own=[v("APPROVE", 4, 12, sha=HEAD)],
        lines=lines,
        others=others if others is not None else pair(),
        log=(3, 4),
    )


def test_criterion_2_naming_both_holds_as_before(make):
    gh, log = two_prs(make, ["Replaces #11", "Replaces #12"])
    code, out = go(gh, log)
    assert code == 1, out
    assert out == ["HOLD: review round 3 was not a CHANGES verdict, more followed"], out
    assert len(lists(gh)) >= 1, gh.calls()


def test_criterion_2_naming_only_one_of_two_closed_prs_holds_naming_the_other(make):
    gh, log = two_prs(make, ["Replaces #11"])
    code, out = go(gh, log)
    assert code == 1, out
    assert len(out) == 1 and out[0].startswith("HOLD: "), out
    text = out[0].lower()
    assert "#12" in out[0] and "not named" in text and "replaces" in text, out
    assert "#11" not in out[0], out


def test_criterion_2_naming_only_the_other_one_holds_naming_the_first(make):
    gh, log = two_prs(make, ["Replaces #12"])
    code, out = go(gh, log)
    assert code == 1, out
    holds = [x for x in out if x.startswith("HOLD: ")]
    assert any("#11" in x and "not named" in x.lower() for x in holds), out
    assert not any("#12" in x and "not named" in x.lower() for x in holds), out


def test_criterion_2_the_unnamed_pr_holds_even_with_no_verdict_of_its_own(make):
    others = {
        "11": pr([v("CHANGES", 1, 7, sha=SHA_A), v("CHANGES", 2, 8, sha=SHA_A)], closed=at(9)),
        "12": pr([talk(10)], closed=at(11), head=SHA_B),
    }
    gh, log = two_prs(make, ["Replaces #11"], others)
    code, out = go(gh, log)
    assert code == 1 and len(out) == 1, out
    assert "#12" in out[0] and "not named" in out[0].lower(), out


def test_criterion_2_the_hold_does_not_depend_on_the_line_order(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #12"],
        others={
            "11": pr([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
            "12": pr([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
        },
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any(x.startswith("HOLD") and "#11" in x and "not named" in x.lower() for x in out), out


def test_criterion_2_within_the_limit_an_unnamed_closed_pr_changes_nothing(make):
    gh = make(body=body("Replaces #11"))  # round 1 APPROVE at the head
    gh.other_prs = pair()
    assert gh.run() == (0, ["MERGE"])


def test_criterion_2_within_the_limit_an_unreadable_list_changes_nothing(make):
    gh = make(body=body("Replaces #11"))
    gh.other_prs = pair()
    gh.pr_list_error = "HTTP 502: bad gateway"
    assert gh.run() == (0, ["MERGE"])


def test_criterion_2_past_the_limit_an_unreadable_list_holds_saying_so(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": pr([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
            "12": pr([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
        },
    )
    assert go(gh, log)[0] == 0  # the same world merges while the list can be read
    gh.pr_list_error = "HTTP 502: bad gateway"
    code, out = go(gh, log)
    assert code == 1 and len(out) == 1 and out[0].startswith("HOLD: "), out
    assert "cannot be read" in out[0].lower() and "closed" in out[0].lower(), out


def test_criterion_2_only_closed_unmerged_prs_of_the_same_issue_need_naming(make):
    others = {
        "11": pr([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
        "12": pr([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
        "13": pr([v("CHANGES", 2, 9, sha=SHA_B)], issue=77),
        "14": pr([v("CHANGES", 2, 9, sha=SHA_B)], state="MERGED"),
        "15": pr([v("CHANGES", 2, 9, sha=SHA_B)], state="OPEN"),
    }
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11", "Replaces #12"],
        others=others,
    )
    assert go(gh, log) == (0, [NOTE, "MERGE"])


def test_criterion_2_the_unnamed_pr_is_found_whatever_the_number_of_closed_prs(make):
    others = {
        "11": pr([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
        "12": pr([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
    }
    for n in range(100, 140):  # newer closed PRs of other issues push #12 off a default page
        others[str(n)] = pr([], issue=77)
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others=others,
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("#12" in x and "not named" in x.lower() for x in out if x.startswith("HOLD")), out


def test_criterion_2_without_a_counted_line_the_naming_rule_does_not_apply(make):
    # The only reference is a merged PR: ignored (D134), so no reference counts and #12, closed
    # and unnamed, is not asked for: the gate holds as it always did and says nothing of #12.
    others = {
        "11": pr([v("CHANGES", 2, 9, sha=SHA_A)], state="MERGED"),
        "12": pr([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
    }
    gh, log = world(
        make, own=[v("APPROVE", 3, 12, sha=HEAD)], lines=["Replaces #11"], others=others
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert [x for x in out if x.startswith("HOLD")] == [ASKED], out
    assert not [x for x in out if "#12" in x or "not named" in x.lower()], out


# --- criterion 3: without Replaces nothing changes --------------------------------------------


def test_criterion_3_no_replaces_line_the_output_is_as_before_and_no_list_is_read(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=[],
        others=pair(),
    )
    assert go(gh, log) == (1, [ASKED])
    assert lists(gh) == [], gh.calls()


def test_criterion_3_an_own_chain_past_the_limit_merges_with_the_same_lines(make):
    gh = make(comments=[v("CHANGES", 1, 8), v("CHANGES", 2, 9), v("APPROVE", 3, 12, sha=HEAD)])
    gh.other_prs = pair()
    path = gh.base / DEC
    path.write_text(TOP + decides(5, 3), encoding="utf-8")
    assert go(gh, str(path)) == (0, [NOTE, "MERGE"])
    assert lists(gh) == [], gh.calls()


def test_criterion_3_rounds_within_the_limit_print_only_merge_and_read_no_list(make):
    gh = make()
    gh.other_prs = pair()
    assert gh.run() == (0, ["MERGE"])
    assert lists(gh) == [], gh.calls()


def test_criterion_3_an_unreadable_list_is_not_read_without_a_replaces_line(make):
    gh = make(comments=[v("CHANGES", 1, 8), v("CHANGES", 2, 9), v("APPROVE", 3, 12, sha=HEAD)])
    gh.pr_list_error = "HTTP 502: bad gateway"
    path = gh.base / DEC
    path.write_text(TOP + decides(5, 3), encoding="utf-8")
    assert go(gh, str(path)) == (0, [NOTE, "MERGE"])
