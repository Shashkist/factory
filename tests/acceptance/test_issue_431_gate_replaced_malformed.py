"""Issue #431 (D154): every malformed answer about a replaced PR is a read failure.

Observable behaviour only: `python -m factory_tools merge-gate` against the fake `gh` of the
merge gate world (see test_issue_393_gate_replaces_verdicts.py and
test_issue_427_replaced_verdicts_closedat.py for the `Replaces #n` rules this builds on), with a
DECISIONS.md the exam writes. No live GitHub call. Pull request #9 closes #5; the replaced PR is
#11 of the same repository, served by the fake as the answer of `gh pr view 11`.

The contract this exam pins (D154, D134 item 5 and amendment 1):

1. A replaced PR whose answer is malformed (`comments` a string, a `None` entry in `comments`, a
   comment `author` a string, a comment `body` an int, a verdict whose `createdAt` is null or an
   int next to string ones) cannot be read. Past the review-round limit (any own verdict
   labelled above 2) the gate HOLDs with a line that contains `replaced PR #11 cannot be read:`;
   within the limit the output is exactly what the same PR gives without the replaced one
   (`MERGE`, exit 0, no extra line, D134 amendment 1). In no case does the gate crash: no
   `Traceback` on stderr.
2. An answer of `{}`, or one without `state`, also cannot be read; it is never reported as
   `open, not closed`.
3. (D154 item 2) A replaced PR that is closed but whose `closedAt` is an int, a string that is
   not an ISO 8601 time, or missing (absent or null), cannot be read either: past the limit the
   same HOLD line, instead of counting every verdict. Within the limit exactly `MERGE`.
4. docs/tools.md (merge-gate section) says which closing references feed `Decides:` (a
   `Closes` reference by repository and number: the form qualified with this repository counts,
   another repository's does not), and the naming rule is stated for "a counted `Replaces`
   line".
5. One place parses the repository of the PR's URL: the `_here` and the claim paths must agree
   for every URL shape (trailing slash, `/files`, other case), and the module has one URL
   pattern, not two copies (the only structural check of this exam).

Controls: well-formed replaced PRs give today's output.
"""

import ast
import re
from pathlib import Path
from typing import Any

import pytest
from merge_gate_world import HEAD, OLD, Gate, claim_comment, verdict

ROOT = Path(__file__).resolve().parents[2]
GATE_SRC = ROOT / "src" / "factory_tools" / "pipeline" / "merge_gate.py"
TOOLS_MD = ROOT / "docs" / "tools.md"

DEC = "DECISIONS.md"
TOP = "# Decisions\n\nSome intro.\n\n"
SHA_A = "4bd809c" + "0" * 33
PEOPLE = "Shashkist"
SESSION = "lf-pass-1"
NOTE = "D50 decides round 3"
UNREADABLE = "replaced PR #11 cannot be read:"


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


def good_comments() -> list[Any]:
    """Rounds 1 and 2 CHANGES by the author, before the PR closed at 23:00."""
    return [v("CHANGES", 1, 7, sha=SHA_A), v("CHANGES", 2, 8, sha=SHA_A), talk(9)]


def old_pr(comments: Any = None, **over: Any) -> dict[str, Any]:
    """A closed, unmerged PR #11 that closes #5, as the fake serves it."""
    out: dict[str, Any] = {
        "author": {"login": PEOPLE},
        "body": "What.\n\nCloses #5\n",
        "state": "CLOSED",
        "closed": True,
        "closedAt": at(23),
        "createdAt": at(1),
        "mergedAt": None,
        "closingIssuesReferences": [{"number": 5}],
        "headRefOid": SHA_A,
        "headRefName": "f/5-old",
        "baseRefName": "main",
        "isCrossRepository": False,
        "commits": [{"oid": SHA_A}],
        "statusCheckRollup": [],
        "comments": good_comments() if comments is None else comments,
        "url": "https://github.com/Shashkist/factory/pull/11",
    }
    out.update(over)
    return out


def body(*lines: str) -> str:
    return "What.\n\nCloses #5\n" + "".join("\n" + ln for ln in lines) + "\n"


def decides(*ks: int) -> str:
    marks = "".join("Decides: #5 round " + str(k) + "\n" for k in ks)
    return "## D50 · a decision\n**Decision.** The reasons.\n" + marks + "\n"


def past(make, old: dict[str, Any]) -> tuple[Gate, str]:
    """Own round 3 APPROVE at the head (past the limit), #11 named by `Replaces`."""
    gh = make(body=body("Replaces #11"), comments=[v("APPROVE", 3, 12, sha=HEAD)])
    gh.other_prs = {"11": old}
    path = gh.base / DEC
    path.write_text(TOP + decides(3), encoding="utf-8")
    return gh, str(path)


def within(make, old: dict[str, Any]) -> Gate:
    """Own round 1 APPROVE at the head (within the limit), #11 named by `Replaces`."""
    gh = make(body=body("Replaces #11"))
    gh.other_prs = {"11": old}
    return gh


def go(gh: Gate, log: str | None = None) -> tuple[int, list[str], str]:
    extra = ["--decisions", log] if log else []
    proc = gh.command("merge-gate", "9", "--session", SESSION, *extra)
    out = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return proc.returncode, out, proc.stderr


def assert_unreadable_hold(result: tuple[int, list[str], str]) -> None:
    code, out, err = result
    assert "Traceback" not in err, err
    assert code == 1, (out, err)
    assert any(x.startswith("HOLD: ") and UNREADABLE in x for x in out), out
    assert not any("open, not closed" in x for x in out), out


def assert_unchanged_within_limit(result: tuple[int, list[str], str]) -> None:
    code, out, err = result
    assert "Traceback" not in err, err
    assert (code, out) == (0, ["MERGE"]), (out, err)


# --- criterion 1: malformed shapes are read failures ------------------------------------------


def with_extra(extra: dict[str, Any]) -> list[Any]:
    return good_comments() + [extra]


SHAPES: dict[str, Any] = {
    "comments_is_a_string": lambda: "not a list of comments",
    "comments_holds_none": lambda: [None],
    "author_is_a_string_on_a_verdict": lambda: with_extra(
        {"author": PEOPLE, "body": "Review round 2: CHANGES at " + SHA_A, "createdAt": at(9)}
    ),
    "author_is_a_string_on_a_comment": lambda: with_extra(
        {"author": PEOPLE, "body": "Looks fine so far.", "createdAt": at(9)}
    ),
    "body_is_an_int": lambda: with_extra(
        {"author": {"login": PEOPLE}, "body": 5, "createdAt": at(9)}
    ),
    "verdict_created_at_is_null_alone": lambda: [
        {**v("CHANGES", 1, 7, sha=SHA_A), "createdAt": None}
    ],
    "verdict_created_at_is_null_next_to_strings": lambda: with_extra(
        {**v("CHANGES", 2, 9, sha=SHA_A), "createdAt": None}
    ),
    "verdict_created_at_is_an_int_next_to_strings": lambda: with_extra(
        {**v("CHANGES", 2, 9, sha=SHA_A), "createdAt": 20261124}
    ),
}


@pytest.mark.parametrize("shape", list(SHAPES))
def test_criterion_1_past_the_limit_a_malformed_replaced_pr_holds_as_unreadable(make, shape):
    gh, log = past(make, old_pr(SHAPES[shape]()))
    assert_unreadable_hold(go(gh, log))


@pytest.mark.parametrize("shape", list(SHAPES))
def test_criterion_1_within_the_limit_a_malformed_replaced_pr_changes_nothing(make, shape):
    assert_unchanged_within_limit(go(within(make, old_pr(SHAPES[shape]()))))


# --- criterion 2: {} and a missing state are unreadable, never "open, not closed" -------------


def without_state() -> dict[str, Any]:
    old = old_pr()
    del old["state"]
    return old


ANSWERS: dict[str, Any] = {"empty_object": lambda: {}, "no_state": without_state}


@pytest.mark.parametrize("answer", list(ANSWERS))
def test_criterion_2_past_the_limit_the_answer_is_unreadable_not_open(make, answer):
    gh, log = past(make, ANSWERS[answer]())
    assert_unreadable_hold(go(gh, log))


@pytest.mark.parametrize("answer", list(ANSWERS))
def test_criterion_2_within_the_limit_the_answer_changes_nothing_and_prints_no_line(
    make, answer
):
    assert_unchanged_within_limit(go(within(make, ANSWERS[answer]())))


# --- D154 item 2: an unreadable or missing closedAt is a read failure -------------------------


def no_closed_at() -> dict[str, Any]:
    old = old_pr()
    del old["closedAt"]
    return old


CLOSED_AT: dict[str, Any] = {
    "an_int": lambda: old_pr(closedAt=20261124),
    "not_an_iso_time": lambda: old_pr(closedAt="yesterday evening"),
    "null": lambda: old_pr(closedAt=None),
    "absent": no_closed_at,
}


@pytest.mark.parametrize("kind", list(CLOSED_AT))
def test_item_2_past_the_limit_an_unreadable_closed_at_holds_instead_of_counting_all(make, kind):
    # Counting every verdict (the old reading) would give rounds 1 and 2 CHANGES and a MERGE.
    gh, log = past(make, CLOSED_AT[kind]())
    assert_unreadable_hold(go(gh, log))


@pytest.mark.parametrize("kind", list(CLOSED_AT))
def test_item_2_within_the_limit_an_unreadable_closed_at_changes_nothing(make, kind):
    assert_unchanged_within_limit(go(within(make, CLOSED_AT[kind]())))


# --- controls: well-formed replaced PRs give today's output ------------------------------------


def test_control_a_well_formed_replaced_pr_past_the_limit_merges_with_the_note(make):
    gh, log = past(make, old_pr())
    code, out, err = go(gh, log)
    assert "Traceback" not in err, err
    assert (code, out) == (0, [NOTE, "MERGE"]), (out, err)


def test_control_a_well_formed_replaced_pr_within_the_limit_merges(make):
    assert_unchanged_within_limit(go(within(make, old_pr())))


def test_control_a_closed_at_with_an_offset_is_readable_and_cuts(make):
    old = old_pr(closedAt="2026-11-24T23:00:00+00:00")
    gh, log = past(make, old)
    assert go(gh, log)[:2] == (0, [NOTE, "MERGE"])


def test_control_a_late_verdict_is_still_ignored_with_its_one_line(make):
    old = old_pr(good_comments() + [v("CHANGES", 3, 23, sha=SHA_A, minute=30)])
    gh, log = past(make, old)
    code, out, err = go(gh, log)
    assert "Traceback" not in err and code == 0 and out[-1] == "MERGE", (out, err)
    assert len([x for x in out if "#11" in x and "after" in x and "closed" in x]) == 1, out
    assert not any(UNREADABLE in x for x in out), out


# --- criterion 3: docs/tools.md ---------------------------------------------------------------


def gate_section() -> str:
    text = TOOLS_MD.read_text(encoding="utf-8")
    start = text.index("## `factory-tools merge-gate`")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def test_criterion_3_docs_say_which_closing_references_feed_decides():
    section = gate_section()
    qualified = re.compile(r"Closes\s+owner/(?:name|repo)#<?n>?")
    hits = list(qualified.finditer(section))
    assert hits, "no qualified `Closes owner/name#n` form in the merge-gate section"
    others = re.compile(r"(?:another|other|different) repositor", re.IGNORECASE)
    for m in hits:
        window = section[max(0, m.start() - 400) : m.end() + 400]
        if "Decides" in window and others.search(window):
            return
    raise AssertionError("the qualified Closes form is not tied to Decides and other repositories")


def test_criterion_3_docs_state_the_naming_rule_for_a_counted_replaces_line():
    assert re.search(r"counted\s+`Replaces`\s+line", gate_section())


# --- criterion 4: one reading of the PR URL's repository --------------------------------------

URLS = [
    "https://github.com/Shashkist/factory/pull/9",
    "https://github.com/Shashkist/factory/pull/9/",
    "https://github.com/Shashkist/factory/pull/9/files",
    "https://github.com/SHASHKIST/Factory/pull/9/files",
]


@pytest.mark.parametrize("url", URLS)
def test_criterion_4_the_replaces_and_claim_paths_read_the_same_repository(make, url):
    # `Replaces`/`Closes` (counted by repository) and `Part of owner/name#n` (the claim path)
    # both depend on the repository read from the URL; all must agree for every URL shape.
    text = (
        "What.\n\nCloses Shashkist/factory#5\n\nPart of Shashkist/factory#6\n\n"
        "Replaces Shashkist/factory#11\n"
    )
    gh = make(
        body=text,
        url=url,
        comments=[v("APPROVE", 3, 12, sha=HEAD)],
        closingIssuesReferences=[
            {"number": 5, "url": "https://github.com/Shashkist/factory/issues/5"}
        ],
    )
    gh.other_prs = {"11": old_pr()}
    gh.issues = {"5": [claim_comment()], "6": [claim_comment(number=6)]}
    path = gh.base / DEC
    path.write_text(TOP + decides(3), encoding="utf-8")
    code, out, err = go(gh, str(path))
    assert "Traceback" not in err, err
    assert (code, out) == (0, [NOTE, "MERGE"]), (out, err)


def _code_strings(tree: ast.AST) -> list[str]:
    """String constants of the module that are not docstrings."""
    docs = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
        and n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }
    return [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
    ]


def test_criterion_4_the_module_has_one_pr_url_pattern_not_two_copies():
    # Structural: a PR URL is split at "/pull/" and matched against the `github.com/<o>/<n>`
    # pattern; today both happen twice (in `_here` and in `_claim_reasons`). One helper: once.
    strings = _code_strings(ast.parse(GATE_SRC.read_text(encoding="utf-8")))
    split_at_pull = [s for s in strings if "/pull/" in s]
    repo_patterns = [s for s in strings if r"github\.com/(" in s and "/actions/" not in s]
    assert len(split_at_pull) <= 1, split_at_pull
    assert len(repo_patterns) <= 1, repo_patterns

