"""Issue #393: past the review-round limit the merge gate counts the verdicts of replaced PRs.

Observable behaviour only: `python -m factory_tools merge-gate` against the fake `gh` of the
merge gate world, with a DECISIONS.md the exam writes. No live GitHub call. Pull request #9
closes issue #5; the replaced pull requests are #11, #12 and #13 of the same repository, served
with the field names `gh pr view --json` really has (`state`, `closed`, `mergedAt`,
`closingIssuesReferences`, `body`, `comments`, `author`, ...).

The contract this exam pins (the implementer may not change it):

* A PR body line that is only `Replaces #<n>` (same line rules as `Part of #n`: up to three
  leading spaces, any case, one number, nothing else on the line, not in fenced or indented
  code, an HTML comment, a quote or a list item; one or more such lines) names a PR whose
  verdicts count as earlier rounds. It counts only when that PR is of this repository, closed,
  not merged, and closes the same issue as this PR. The verdicts of the counted PRs come in
  posting order (`createdAt`), before this PR's own verdicts, and the rest of D38 amendment 2
  (and D36, D95) is applied to that combined list, with every verdict by the PR author only.
* Any other `Replaces` reference (open, merged, another repository, another issue) is ignored
  and the gate prints exactly one line that names the reference and says why; that line is not
  a HOLD line, and the verdict is what it would be without the `Replaces` line.
* A replaced PR that cannot be read holds, naming it, past the review-round limit (this PR's own
  verdicts above the limit); within the limit it changes nothing (D134 amendment 1).
  Without `Replaces`, nothing changes.
* docs/tools.md (the merge-gate section) describes the rule: it contains `Replaces #`.
"""

from pathlib import Path
from typing import Any

import pytest
from merge_gate_world import HEAD, OLD, OTHER, Gate, verdict

ROOT = Path(__file__).resolve().parents[2]
DEC = "DECISIONS.md"
TOP = "# Decisions\n\nSome intro.\n\n"
ASKED = "HOLD: review round 3 was not asked for by a CHANGES verdict on this PR"
SHA_A = "4bd809c" + "0" * 33
SHA_B = "07d3731" + "1" * 33
SHA_C = "99ecf65" + "2" * 33
PEOPLE = "Shashkist"


@pytest.fixture
def make(tmp_path: Path):
    def build(**over):
        return Gate(tmp_path, **over)

    return build


def at(hour: int) -> str:
    return f"2026-11-24T{hour:02d}:00:00Z"


def v(kind: str, k: int, hour: int, sha: str = OLD, author: str = PEOPLE) -> dict[str, Any]:
    """One verdict comment of round k posted at an hour of the day."""
    return verdict(kind, sha=sha, k=k, at=at(hour), author=author)


def talk(hour: int) -> dict[str, Any]:
    """A comment that is no verdict."""
    return {"author": {"login": PEOPLE}, "body": "Looks fine so far.", "createdAt": at(hour)}


def replaced(
    comments: list[dict[str, Any]],
    state: str = "CLOSED",
    issue: int = 5,
    head: str = SHA_A,
) -> dict[str, Any]:
    """A PR as `gh pr view --json` returns it: closed and unmerged unless said otherwise."""
    merged = state == "MERGED"
    return {
        "author": {"login": PEOPLE},
        "body": "What.\n\nCloses #" + str(issue) + "\n",
        "state": state,
        "closed": state != "OPEN",
        "closedAt": None if state == "OPEN" else "2026-11-25T12:00:00Z",
        "mergedAt": "2026-11-23T12:00:00Z" if merged else None,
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


def decides(n: int, ref: int, *ks: int) -> str:
    marks = "".join("Decides: #" + str(ref) + " round " + str(k) + "\n" for k in ks)
    return "## D" + str(n) + " · a decision\n**Decision.** The reasons.\n" + marks + "\n"


def write_log(gh: Gate, *entries: str) -> str:
    path = gh.base / DEC
    path.write_text(TOP + "".join(entries), encoding="utf-8")
    return str(path)


def world(
    make,
    own: list[dict[str, Any]],
    lines: list[str],
    others: dict[str, dict[str, Any]] | None = None,
    log: tuple[int, ...] = (3,),
) -> tuple[Gate, str]:
    """PR #9 (with `own` verdicts and `lines` in its body), the other PRs, a log deciding `log`."""
    gh = make(body=body(*lines), comments=own)
    gh.other_prs = others or {}
    return gh, write_log(gh, decides(50, 5, *log) if log else "")


def go(gh: Gate, log: str) -> tuple[int, list[str]]:
    return gh.run("--decisions", log)


def just_hold(result: tuple[int, list[str]], expected: str) -> None:
    code, out = result
    assert code == 1 and out == [expected], result


def merges(result: tuple[int, list[str]]) -> None:
    code, out = result
    assert code == 0 and out[-1] == "MERGE", result
    assert not [x for x in out if x.startswith("HOLD")], result


def mentions(out: list[str], ref: str) -> list[str]:
    return [x for x in out if ref in x]


# The #375 shape: #382 round 1 CHANGES, #387 round 2 CHANGES, #391 round 3 APPROVE at head.
def shape_375(gh_lines: list[str] | None = None) -> dict[str, Any]:
    return {
        "own": [v("APPROVE", 3, 12, sha=HEAD)],
        "lines": gh_lines if gh_lines is not None else ["Replaces #11", "Replaces #12"],
        "others": {
            "11": replaced([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
        },
    }


# The #421 shape: #418 round 1 CHANGES, #420 no verdict, this PR round 3 CHANGES, round 4 APPROVE.
def shape_421(lines: list[str] | None = None) -> dict[str, Any]:
    return {
        "own": [v("CHANGES", 3, 11, sha=OLD), v("APPROVE", 4, 12, sha=HEAD)],
        "lines": lines if lines is not None else ["Replaces #11", "Replaces #12"],
        "others": {
            "11": replaced([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([talk(9), talk(10)], head=SHA_B),
        },
        "log": (3, 4),
    }


# --- criterion 1: the replaced PRs' verdicts count as earlier rounds -------------------------


def test_criterion_1_the_375_shape_merges(make):
    gh, log = world(make, **shape_375())
    code, out = go(gh, log)
    merges((code, out))
    assert any("D50" in x and "round 3" in x for x in out), out


def test_criterion_1_the_421_shape_merges(make):
    gh, log = world(make, **shape_421())
    code, out = go(gh, log)
    merges((code, out))
    assert any("D50" in x and "round 3" in x for x in out), out
    assert any("D50" in x and "round 4" in x for x in out), out


def test_criterion_1_one_replaced_pr_holding_the_asking_round_merges(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": replaced([v("CHANGES", 2, 9, sha=SHA_A)])},
    )
    merges(go(gh, log))


def test_criterion_1_a_replaced_pr_with_two_verdicts_counts_both(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": replaced([v("CHANGES", 1, 8, sha=SHA_A), v("CHANGES", 2, 9, sha=SHA_A)])},
    )
    merges(go(gh, log))


def test_criterion_1_the_replaced_prs_come_in_posting_order_not_line_order(make):
    spec = shape_375(["Replaces #12", "Replaces #11"])
    gh, log = world(make, **spec)
    merges(go(gh, log))


def test_criterion_1_replaced_verdicts_come_before_this_prs_own_whatever_their_times(make):
    spec = shape_375()
    spec["own"] = [v("APPROVE", 3, 7, sha=HEAD)]  # own verdict stamped earlier than both
    gh, log = world(make, **spec)
    merges(go(gh, log))


@pytest.mark.parametrize(
    "line", ["replaces #11", "REPLACES #11", "  Replaces #11", "   Replaces #11  ", "Replaces  #11"]
)
def test_criterion_1_the_line_forms_that_count(make, line):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=[line],
        others={"11": replaced([v("CHANGES", 2, 9, sha=SHA_A)])},
    )
    merges(go(gh, log))


def test_criterion_1_the_line_among_other_prose_lines_counts(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Some words.", "Replaces #11", "More words."],
        others={"11": replaced([v("CHANGES", 2, 9, sha=SHA_A)])},
    )
    merges(go(gh, log))


@pytest.mark.parametrize(
    "lines",
    [
        ["This PR replaces #11 and goes on."],
        ["Replaces #11 in full."],
        ["Replaces #11, #12"],
        ["Replaces #11 #12"],
        ["`Replaces #11`"],
        ["> Replaces #11"],
        ["- Replaces #11"],
        ["* Replaces #11"],
        ["1. Replaces #11"],
        ["    Replaces #11"],
        ["\tReplaces #11"],
        ["```", "Replaces #11", "```"],
        ["~~~", "Replaces #11", "~~~"],
        ["```", "Replaces #11"],
        ["<!--", "Replaces #11", "-->"],
        ["<!-- Replaces #11 -->"],
        ["Replaces #11a"],
        ["Replaces ##11"],
    ],
    ids=lambda x: "|".join(x),
)
def test_a_replaces_line_that_is_not_its_own_clean_line_does_not_count(make, lines):
    spec = shape_375(lines)
    spec["others"] = {
        "11": replaced([v("CHANGES", 2, 9, sha=SHA_A)]),
        "12": replaced([v("CHANGES", 1, 8, sha=SHA_A)]),
    }
    gh, log = world(make, **spec)
    just_hold(go(gh, log), ASKED)


# --- criterion 2: references that are ignored, one line saying why ---------------------------


def ignored_case(make, ref: str, other: dict[str, Any]):
    """The #375 shape where the chain is complete only through `ref`: ignoring it holds."""
    spec = {
        "own": [v("APPROVE", 3, 12, sha=HEAD)],
        "lines": ["Replaces " + ref],
        "others": {"11": other},
    }
    gh, log = world(make, **spec)
    return gh, log


CASES = {
    "open": (
        "#11",
        replaced([v("CHANGES", 2, 9, sha=SHA_A)], state="OPEN"),
        ["open", "not closed"],
    ),
    "merged": ("#11", replaced([v("CHANGES", 2, 9, sha=SHA_A)], state="MERGED"), ["merged"]),
    "another repository": (
        OTHER + "#11",
        replaced([v("CHANGES", 2, 9, sha=SHA_A)]),
        ["repository", "repo", OTHER.lower()],
    ),
    "another issue": (
        "#11",
        replaced([v("CHANGES", 2, 9, sha=SHA_A)], issue=77),
        ["issue", "#77", "closes"],
    ),
}


@pytest.mark.parametrize("name", list(CASES))
def test_criterion_2_an_ignored_reference_prints_one_line_and_the_gate_holds_as_today(make, name):
    ref, other, words = CASES[name]
    gh, log = ignored_case(make, ref, other)
    code, out = go(gh, log)
    assert code == 1, out
    assert [x for x in out if x.startswith("HOLD")] == [ASKED], out
    said = [x for x in out if not x.startswith("HOLD")]
    assert len(said) == 1, out
    assert "#11" in said[0], out
    assert any(w.lower() in said[0].lower() for w in words), (words, said)


def test_criterion_2_another_repository_is_not_read(make):
    ref, other, _ = CASES["another repository"]
    gh, log = ignored_case(make, ref, other)
    go(gh, log)
    for call in gh.calls():
        assert OTHER not in call and OTHER.lower() not in [c.lower() for c in call], call


@pytest.mark.parametrize("name", list(CASES))
def test_criterion_2_an_ignored_reference_on_a_gate_that_merges_prints_the_line_then_merge(
    make, name
):
    ref, other, _ = CASES[name]
    gh = make(body=body("Replaces " + ref))  # round 1 APPROVE at head: within the limit
    gh.other_prs = {"11": other}
    code, out = gh.run()
    assert code == 0 and out[-1] == "MERGE", out
    assert len(mentions(out, "#11")) == 1, out
    assert not mentions(out, "HOLD"), out


def test_criterion_2_a_good_reference_next_to_an_ignored_one_still_counts(make):
    spec = shape_375(["Replaces #11", "Replaces #12", "Replaces #13"])
    spec["others"]["13"] = replaced([v("CHANGES", 2, 9, sha=SHA_A)], state="OPEN")
    gh, log = world(make, **spec)
    code, out = go(gh, log)
    merges((code, out))
    assert len(mentions(out, "#13")) == 1, out


def test_a_replaced_pr_that_cannot_be_read_holds_with_a_reason_naming_it(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #99"],
        others={},
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any(x.startswith("HOLD") and "99" in x for x in out), out


def test_a_replaced_pr_that_cannot_be_read_changes_nothing_within_the_limit(make):
    # D134 amendment 1: round 1 APPROVE at the head, an unknown replaced PR: exactly MERGE,
    # the same as the older #214 exam pins for `Replaces #3`.
    gh = make(body=body("Replaces #99"))
    code, out = gh.run()
    assert code == 0, out
    assert out == ["MERGE"], out
    assert not any("99" in x for x in out), out


# --- criterion 3: the rest of D38 amendment 2 over the combined list -------------------------


def test_criterion_3_a_replaced_prs_approve_inside_the_span_holds(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": replaced([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([v("APPROVE", 2, 10, sha=SHA_B)], head=SHA_B),
        },
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 2 was not a CHANGES verdict, more followed" in x for x in out), out


def test_criterion_3_a_replaced_approve_at_the_limit_before_own_rounds_holds(make):
    gh, log = world(
        make,
        own=[v("CHANGES", 3, 11, sha=OLD), v("APPROVE", 4, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": replaced([v("APPROVE", 2, 9, sha=SHA_A)])},
        log=(3, 4),
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 2 was not a CHANGES verdict, more followed" in x for x in out), out


def test_criterion_3_labels_must_increase_from_the_replaced_pr_to_the_next(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": replaced([v("CHANGES", 3, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([v("CHANGES", 2, 10, sha=SHA_B)], head=SHA_B),
        },
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("not strictly after" in x for x in out), out


def test_criterion_3_a_replaced_label_equal_to_the_next_one_holds(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": replaced([v("CHANGES", 3, 8, sha=SHA_A)])},
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 3 follows round 3, not strictly after it" in x for x in out), out


def test_criterion_3_a_replaced_label_above_the_own_label_holds(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": replaced([v("CHANGES", 4, 8, sha=SHA_A)])},
        log=(3, 4),
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 3 follows round 4, not strictly after it" in x for x in out), out


def test_criterion_3_an_approve_at_the_replaced_head_never_counts_for_this_head(make):
    gh, log = world(
        make,
        own=[],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": replaced([v("CHANGES", 2, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([v("APPROVE", 3, 10, sha=SHA_C)], head=SHA_C),
        },
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("APPROVE" in x for x in out if x.startswith("HOLD")), out


def test_criterion_3_a_replaced_approve_at_this_prs_sha_does_not_count_either(make):
    gh, log = world(
        make,
        own=[],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": replaced([v("CHANGES", 2, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([v("APPROVE", 3, 10, sha=HEAD)], head=HEAD),
        },
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("APPROVE" in x for x in out if x.startswith("HOLD")), out


def test_criterion_3_a_later_own_changes_over_the_approve_at_head_holds(make):
    spec = shape_375()
    spec["own"] = [v("APPROVE", 3, 12, sha=HEAD), v("CHANGES", 4, 13, sha=HEAD)]
    gh, log = world(make, **spec)
    code, out = go(gh, log)
    assert code == 1, out


def test_criterion_3_the_latest_approve_at_another_sha_than_the_head_holds(make):
    spec = shape_375()
    spec["own"] = [v("APPROVE", 3, 12, sha=OLD)]
    gh, log = world(make, **spec)
    code, out = go(gh, log)
    assert code == 1, out
    assert any("APPROVE" in x for x in out if x.startswith("HOLD")), out


def test_criterion_3_every_extra_round_still_needs_its_d_entry_round_3(make):
    gh, log = world(make, **shape_375(), log=())
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 3" in x and "no D-entry" in x for x in out), out


def test_criterion_3_every_extra_round_still_needs_its_d_entry_round_4_of_the_421_shape(make):
    spec = shape_421()
    spec["log"] = (3,)
    gh, log = world(make, **spec)
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 4" in x and "no D-entry" in x for x in out), out
    assert not any("round 3" in x and "no D-entry" in x for x in out), out


def test_criterion_3_a_decides_line_naming_the_replaced_pr_only_does_not_decide(make):
    gh = make(body=body(*shape_375()["lines"]), comments=shape_375()["own"])
    gh.other_prs = shape_375()["others"]
    log = write_log(gh, decides(50, 11, 3))
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 3" in x and "no D-entry" in x for x in out), out


def test_criterion_3_the_decides_line_for_this_pr_number_decides(make):
    gh = make(body=body(*shape_375()["lines"]), comments=shape_375()["own"])
    gh.other_prs = shape_375()["others"]
    log = write_log(gh, decides(50, 9, 3))
    merges(go(gh, log))


def test_criterion_3_a_verdict_by_someone_else_on_a_replaced_pr_does_not_ask_for_a_round(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11"],
        others={"11": replaced([v("CHANGES", 2, 9, sha=SHA_A, author="someone-else")])},
    )
    code, out = go(gh, log)
    assert code == 1, out
    assert any("round 3 was not asked for" in x for x in out), out


def test_criterion_3_a_verdict_by_someone_else_on_a_replaced_pr_does_not_break_the_span(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=["Replaces #11", "Replaces #12"],
        others={
            "11": replaced([v("CHANGES", 1, 8, sha=SHA_A)], head=SHA_A),
            "12": replaced([v("APPROVE", 2, 10, sha=SHA_B, author="someone-else")], head=SHA_B),
        },
    )
    merges(go(gh, log))


def test_criterion_3_the_author_option_names_who_may_give_verdicts_on_replaced_prs_too(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD, author="lead")],
        lines=["Replaces #11"],
        others={"11": replaced([v("CHANGES", 2, 9, sha=SHA_A, author="lead")])},
    )
    merges(gh.run("--decisions", log, "--author", "lead"))
    just_hold(gh.run("--decisions", log), "HOLD: no APPROVE verdict for head " + HEAD[:7])


# --- criterion 4: without a Replaces line the gate is as it was ------------------------------


def unnamed(make, spec: dict[str, Any]) -> tuple[Gate, str]:
    """The same world, the replaced PRs served, but no `Replaces` line in the body."""
    spec = dict(spec)
    spec["lines"] = []
    return world(make, **spec)


def test_criterion_4_the_375_shape_without_a_replaces_line_holds_as_before(make):
    gh, log = unnamed(make, shape_375())
    just_hold(go(gh, log), ASKED)


def test_criterion_4_the_421_shape_without_a_replaces_line_holds_as_before(make):
    gh, log = unnamed(make, shape_421())
    just_hold(go(gh, log), ASKED)


def test_criterion_4_round_3_not_asked_for_holds_with_the_replaced_prs_around(make):
    gh, log = world(
        make,
        own=[v("APPROVE", 3, 12, sha=HEAD)],
        lines=[],
        others={"11": replaced([v("CHANGES", 2, 9, sha=SHA_A)])},
    )
    just_hold(go(gh, log), ASKED)
    assert not [c for c in gh.calls() if c[:3] == ["pr", "view", "11"]], gh.calls()


def test_criterion_4_without_the_line_no_other_pr_is_read(make):
    gh, log = unnamed(make, shape_375())
    go(gh, log)
    assert not [c for c in gh.calls() if c[:2] == ["pr", "view"] and c[2] != "9"], gh.calls()


def test_criterion_4_an_own_chain_past_the_limit_still_merges(make):
    gh = make(comments=[v("CHANGES", 1, 8), v("CHANGES", 2, 9), v("APPROVE", 3, 12, sha=HEAD)])
    log = write_log(gh, decides(50, 5, 3))
    code, out = go(gh, log)
    merges((code, out))
    assert any("D50" in x for x in out), out


def test_criterion_4_rounds_within_the_limit_still_print_only_merge(make):
    gh = make()
    gh.other_prs = {"11": replaced([v("CHANGES", 1, 9, sha=SHA_A)])}
    assert gh.run() == (0, ["MERGE"])


def test_criterion_4_an_own_extra_round_without_a_d_entry_still_holds(make):
    gh = make(comments=[v("CHANGES", 1, 8), v("CHANGES", 2, 9), v("APPROVE", 3, 12, sha=HEAD)])
    log = write_log(gh)
    code, out = go(gh, log)
    assert code == 1 and any("round 3" in x and "no D-entry" in x for x in out), out


def test_criterion_4_a_replaces_line_does_not_relax_the_other_rules(make):
    spec = shape_375()
    gh, log = world(make, **spec)
    gh.pr["statusCheckRollup"] = [
        {"__typename": "CheckRun", "name": "unit", "status": "COMPLETED", "conclusion": "FAILURE"}
    ]
    code, out = go(gh, log)
    assert code == 1 and any("unit" in x for x in out), out


# --- criterion 5: docs/tools.md describes the rule -------------------------------------------


def test_criterion_5_docs_tools_describes_replaces_in_the_merge_gate_section():
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    start = text.index("## `factory-tools merge-gate`")
    end = text.find("\n## ", start + 1)
    section = text[start : end if end != -1 else len(text)]
    assert "Replaces #" in section
