import base64
import json

import pytest

from factory_tools.pipeline import merge_gate
from factory_tools.pipeline.merge_gate import _decisions_path

WANT = "docs/factory/DECISIONS.md"


@pytest.mark.parametrize(
    "spelling",
    [
        WANT,
        "./" + WANT,
        r"docs\factory\DECISIONS.md",
        r".\docs\factory\DECISIONS.md",
        "docs/x/../factory/./DECISIONS.md",
    ],
)
def test_spellings_agree(spelling):
    assert _decisions_path(spelling) == WANT


def test_other_file_stays_other():
    assert _decisions_path("./docs/other.md") == "docs/other.md"


# ---- D131: the repository path comes from the base profile, normalised once ----

X = "1" * 40
Y = "2" * 40


def _decide(monkeypatch, profile_text, read=None):
    for name in ("_check_reasons", "_binding_reasons", "_claim_reasons", "_count_reasons"):
        monkeypatch.setattr(merge_gate, name, lambda *a, **k: [])
    monkeypatch.setattr(merge_gate, "_ci_run_shas", lambda *a, **k: {X, Y})
    pr = {
        "number": 9, "author": {"login": "me"}, "body": "", "headRefOid": Y,
        "headRefName": "f/x", "baseRefName": "main",
        "commits": [{"oid": X}, {"oid": Y}], "closingIssuesReferences": [],
        "comments": [{"author": {"login": "me"}, "createdAt": "2026-01-01T00:00:00Z",
                      "body": f"Review round 1: APPROVE at {X}"}],
    }

    def run(args):
        if args[:1] == ["api"] and "/contents/" in args[-1]:
            content = base64.b64encode(profile_text.encode()).decode()
            return json.dumps({"type": "file", "content": content})
        if args[:1] == ["api"]:
            parent = X if args[-1].endswith(Y) else "0" * 40
            return json.dumps({"files": [{"filename": "ops/log.md"}], "parents": [{"sha": parent}]})
        return json.dumps(pr)

    return merge_gate.decide("9", "s", run=run, decisions=read)


@pytest.mark.parametrize(
    "spelling", ["ops/log.md", "./ops/log.md", r"ops\log.md", "ops/x/../log.md"]
)
def test_a_profile_spelling_covers_a_decisions_only_head(monkeypatch, spelling):
    text = f"methodology: '0.1'\nowner_files:\n  decisions: '{spelling}'\n"
    assert _decide(monkeypatch, text) == []


def test_an_outside_read_file_does_not_change_the_repository_path(monkeypatch, tmp_path):
    text = "methodology: '0.1'\nowner_files:\n  decisions: ops/log.md\n"
    assert _decide(monkeypatch, text, read=str(tmp_path / "other" / "DECISIONS.md")) == []


# ---- the classifier ----


def _records(files_by_oid, commits):
    def run(args):
        return json.dumps(files_by_oid[args[-1].rsplit("/", 1)[1]])

    pr = {"commits": [{"oid": o} for o in commits]}
    return merge_gate._classify(pr, run, "o/r", None, WANT, {})


def _only(parent, name=WANT, **extra):
    return {"files": [{"filename": name, **extra}], "parents": [{"sha": parent}]}


A = "a" * 40
B = "b" * 40
C = "c" * 40


def test_a_linear_commit_that_touches_only_the_file_is_decisions_only():
    got = _records({A: _only("0" * 40, "x.py"), B: _only(A)}, [A, B])
    assert [r["decisions_only"] for r in got] == [False, True]


def test_a_rename_into_the_file_is_not_decisions_only():
    got = _records({A: _only("0" * 40, previous_filename="old.md")}, [A])
    assert got[0]["decisions_only"] is False
    assert got[0]["names"] == [WANT, "old.md"]


def test_an_empty_commit_is_not_decisions_only():
    got = _records({A: {"files": [], "parents": [{"sha": "0" * 40}]}}, [A])
    assert got[0]["decisions_only"] is False


@pytest.mark.parametrize(
    "info",
    [
        {"files": [{"filename": WANT}], "parents": [{"sha": A}, {"sha": "9" * 40}]},
        {"files": [{"filename": WANT}], "parents": [{"sha": "9" * 40}]},
        {"files": [{"filename": WANT}], "parents": []},
        {"files": [{"filename": WANT}]},
    ],
)
def test_a_merge_a_foreign_parent_or_no_parents_is_not_decisions_only(info):
    got = _records({A: _only("0" * 40, "x.py"), B: info}, [A, B])
    assert got[1]["decisions_only"] is False


def test_the_walk_stops_at_a_commit_that_is_not_decisions_only():
    recs = _records(
        {A: _only("0" * 40, "x.py"), B: {"files": [{"filename": WANT}]}, C: _only(B)},
        [A, B, C],
    )
    assert merge_gate._covering({"headRefOid": C.upper()}, None, None, WANT, recs) == [C, B]


def test_a_read_error_is_kept_in_the_record_and_fetched_once():
    calls = []

    def run(args):
        calls.append(args)
        raise RuntimeError("boom")

    pr = {"commits": [{"oid": A.upper()}, {"oid": A}]}
    got = merge_gate._classify(pr, run, "o/r", None, WANT, {})
    assert [r["error"] is not None for r in got] == [True, True]
    assert len(calls) == 1
