"""Exam for #178, review round 1 of PR #336: a private client's name must not reach the factory.

D110 item 4 (private client: the factory issue holds no name, link or detail from the client).
Round 1 found that `verify_by` is copied into the factory issue unchecked, and that the leak check
folds only ASCII. The rule pinned here: no field of a candidate that reaches the factory issue
carries the client's owner or repository name, whatever the separators, case or look-alike letters.

Fields the tool copies into a factory issue: `public_title` (title), `public_body` (body),
`verify_by` (the `Verify by:` line) and `priority` (the `priority:<p>` label). Every other candidate
field (`title`, `body`, `repo`, `kind`, and anything unknown such as `labels`) is not copied.

Look-alike letters are written as \\u escapes on purpose (fullwidth, circled, mathematical bold).
Everything runs through `factory-tools retro actions` with the fake gh of the #170 exam.
"""

from pathlib import Path
from typing import Any

import pytest
from test_issue_170_retro_role import FACTORY, REPO, World
from test_issue_178_retro_feedback import (
    PUBLIC_BODY,
    PUBLIC_TITLE,
    cand,
    nothing_happened,
    private_methodology,
    report_text,
    run_actions,
)


@pytest.fixture()
def w(tmp_path: Path) -> World:
    return World(tmp_path)


OWNER, NAME = REPO.split("/")  # Acme, client-app

FULLWIDTH_OWNER = "\uff21\uff23\uff2d\uff25"  # ACME, fullwidth capitals
FULLWIDTH_OWNER_LOW = "\uff41\uff43\uff4d\uff45"  # acme
CIRCLED_OWNER = "\u24d0\u24d2\u24dc\u24d4"  # acme in circled letters
MATH_BOLD_OWNER = "\U0001d400\U0001d41c\U0001d426\U0001d41e"  # Acme in mathematical bold
FULLWIDTH_NAME = "\uff43\uff4c\uff49\uff45\uff4e\uff54\uff0d\uff41\uff50\uff50"  # client-app
ZWSP = "\u200b"


def leak_stopped(w: World, cands: list[dict[str, Any]], what: str) -> None:
    run_actions(w, [])
    before = report_text(w)
    r = run_actions(w, cands, init=False)
    assert r.returncode == 2, (what, r.returncode, r.stderr)
    assert "names the client" in r.stderr, (what, r.stderr)
    nothing_happened(w, before)
    assert w.created(FACTORY) == []


# ------------------------------------------------------------ 1: verify_by and the separators


@pytest.mark.parametrize(
    "verify_by",
    [
        "acme_client_app.crashes <= 0",
        "AcmeClientApp.x <= 0",
        "acme.client_app.y <= 0",
        "ACME_CLIENT_APP.crashes <= 0",
        "client_app.crashes <= 0",
        "Acme.crashes <= 0",
        "acme.crashes <= 0",
    ],
)
def test_a_methodology_verify_by_naming_the_private_client_stops_everything(
    w: World, verify_by: str
) -> None:
    leak_stopped(w, [private_methodology(verify_by=verify_by)], verify_by)


@pytest.mark.parametrize("verify_by", ["acme_client_app.crashes <= 0", "AcmeClientApp.x <= 0"])
def test_a_kindless_candidate_for_the_factory_with_a_leaking_verify_by_stops_everything(
    w: World, verify_by: str
) -> None:
    c = cand(
        "Fix the guard", None, repo=FACTORY, public_title=PUBLIC_TITLE, public_body=PUBLIC_BODY,
        verify_by=verify_by,
    )  # fmt: skip
    leak_stopped(w, [c], verify_by)


def test_a_clean_verify_by_is_still_filed(w: World) -> None:
    c = private_methodology(verify_by="guard.unmasked_prints <= 0")
    r = run_actions(w, [c])
    assert r.returncode == 0, r.stderr
    [issue] = w.created(FACTORY)
    assert issue["title"] == PUBLIC_TITLE
    assert "Verify by: guard.unmasked_prints <= 0" in issue["body"]


def test_a_leaking_verify_by_of_a_code_candidate_stays_in_the_client_repo(w: World) -> None:
    # the client's own repository is where its detail belongs: no refusal
    c = cand("Fix the export", "code", verify_by="acme_client_app.crashes <= 0")
    r = run_actions(w, [c])
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in w.created(REPO)] == ["Fix the export"]
    assert w.created(FACTORY) == []


# ------------------------------------------------------------------- 2: look-alike letters

LOOKALIKES = {
    "fullwidth capitals": FULLWIDTH_OWNER,
    "fullwidth small": FULLWIDTH_OWNER_LOW,
    "circled": CIRCLED_OWNER,
    "math bold": MATH_BOLD_OWNER,
    "fullwidth repo name": FULLWIDTH_NAME,
}
# verify_by takes only word characters: no circled letters, no hyphen
VERIFY_LOOKALIKES = {
    "fullwidth capitals": FULLWIDTH_OWNER,
    "fullwidth small": FULLWIDTH_OWNER_LOW,
    "math bold": MATH_BOLD_OWNER,
}


@pytest.mark.parametrize("form", sorted(LOOKALIKES))
def test_look_alike_letters_in_the_public_title_are_a_leak(w: World, form: str) -> None:
    c = private_methodology(public_title=f"Guard misses secrets seen at {LOOKALIKES[form]}")
    leak_stopped(w, [c], form)


@pytest.mark.parametrize("form", sorted(LOOKALIKES))
def test_look_alike_letters_in_the_public_body_are_a_leak(w: World, form: str) -> None:
    c = private_methodology(public_body=f"{PUBLIC_BODY} It happened at {LOOKALIKES[form]}.")
    leak_stopped(w, [c], form)


@pytest.mark.parametrize("form", sorted(VERIFY_LOOKALIKES))
def test_look_alike_letters_in_verify_by_are_a_leak(w: World, form: str) -> None:
    c = private_methodology(verify_by=f"{VERIFY_LOOKALIKES[form]}.crashes <= 0")
    leak_stopped(w, [c], form)


def test_look_alike_letters_in_the_full_name_are_a_leak(w: World) -> None:
    full = f"{FULLWIDTH_OWNER}\uff0f{FULLWIDTH_NAME}"  # fullwidth solidus
    leak_stopped(w, [private_methodology(public_body=f"{PUBLIC_BODY} See {full}.")], "full name")


@pytest.mark.parametrize("field", ["public_title", "public_body"])
def test_a_zero_width_space_inside_the_name_stays_a_leak(w: World, field: str) -> None:
    value = f"Guard misses secrets seen at Ac{ZWSP}me"
    leak_stopped(w, [private_methodology(**{field: value})], field)


def test_clean_text_with_unrelated_wide_letters_is_still_filed(w: World) -> None:
    # control: fullwidth letters that do not spell the client are fine
    wide = "\uff27\uff55\uff41\uff52\uff44"  # Guard
    # in the body, which the tool does not print: the exam harness reads output as cp1252
    r = run_actions(w, [private_methodology(public_body=f"{wide} misses secrets")])
    assert r.returncode == 0, r.stderr
    [issue] = w.created(FACTORY)
    assert f"{wide} misses secrets" in issue["body"]


# ---------------------------------------------------- 3: every copied field, owner and name

TOKENS = [OWNER, OWNER.lower(), OWNER.upper(), NAME, NAME.upper(), REPO, REPO.lower()]
WORD_TOKENS = [
    "Acme",
    "acme",
    "ACME",
    "client_app",
    "CLIENT_APP",
    "acme_client_app",
    "AcmeClientApp",
]


@pytest.mark.parametrize("token", TOKENS)
def test_no_token_of_the_client_reaches_the_factory_in_the_public_title(
    w: World, token: str
) -> None:
    leak_stopped(w, [private_methodology(public_title=f"Guard {token} misses")], token)


@pytest.mark.parametrize("token", TOKENS)
def test_no_token_of_the_client_reaches_the_factory_in_the_public_body(
    w: World, token: str
) -> None:
    leak_stopped(w, [private_methodology(public_body=f"{PUBLIC_BODY} {token}")], token)


@pytest.mark.parametrize("token", WORD_TOKENS)
def test_no_token_of_the_client_reaches_the_factory_in_verify_by(w: World, token: str) -> None:
    leak_stopped(w, [private_methodology(verify_by=f"{token}.crashes <= 0")], token)


@pytest.mark.parametrize("token", TOKENS)
def test_a_client_name_in_the_priority_is_refused_and_never_labelled(w: World, token: str) -> None:
    run_actions(w, [])
    before = report_text(w)
    r = run_actions(w, [private_methodology(priority=token)], init=False)
    assert r.returncode == 2, r.stderr
    nothing_happened(w, before)
    assert w.created(FACTORY) == []


@pytest.mark.parametrize("field", ["labels", "assignees", "milestone", "note", "repo", "area"])
def test_fields_that_are_not_copied_carry_no_client_name_into_the_factory(
    w: World, field: str
) -> None:
    value: Any = ["acme", "Acme/client-app"] if field in ("labels", "assignees") else REPO
    c = private_methodology(**{field: value})
    r = run_actions(w, [c])
    assert r.returncode == 0, r.stderr
    [issue] = w.created(FACTORY)
    assert sorted(issue["labels"]) == ["from:retro", "priority:p1"], issue["labels"]
    sent = " ".join([issue["title"], issue["body"], *issue["labels"]]).lower()
    for token in ("acme", "client-app", "client_app"):
        assert token not in sent, (field, token, sent)
    for call in w.state()["calls"]:
        if call[:2] == ["issue", "create"] and FACTORY in call:
            assert "acme" not in " ".join(call).lower(), call
