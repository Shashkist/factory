import json
from pathlib import Path

import pytest

from factory_tools.pipeline import merge_gate
from factory_tools.pipeline.merge_gate import _decisions_path

WANT = "docs/factory/DECISIONS.md"


@pytest.mark.parametrize(
    "spelling",
    [WANT, "./" + WANT, r"docs\factory\DECISIONS.md", r".\docs\factory\DECISIONS.md"],
)
def test_relative_spellings_agree(spelling):
    assert _decisions_path(spelling) == WANT


def test_absolute_inside_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    absolute = Path(tmp_path).resolve() / "docs" / "factory" / "DECISIONS.md"
    assert _decisions_path(str(absolute)) == WANT


def test_outside_root_is_none(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _decisions_path("../DECISIONS.md") is None
    assert _decisions_path(str(tmp_path.resolve().parent / "x.md")) is None


def test_other_file_stays_other():
    assert _decisions_path("./docs/other.md") == "docs/other.md"


# ---- the D98 verdict coverage reads the path as given (only the CI round counter normalises) ----

X = "1" * 40
Y = "2" * 40


def _decide(monkeypatch, decisions):
    for name in (
        "_check_reasons", "_binding_reasons", "_commit_reasons", "_claim_reasons", "_count_reasons"
    ):
        monkeypatch.setattr(merge_gate, name, lambda *a, **k: [])
    pr = {
        "number": 9, "author": {"login": "me"}, "body": "", "headRefOid": Y,
        "commits": [{"oid": X}, {"oid": Y}], "closingIssuesReferences": [],
        "comments": [{"author": {"login": "me"}, "createdAt": "2026-01-01T00:00:00Z",
                      "body": f"Review round 1: APPROVE at {X}"}],
    }

    def run(args):
        if args[:1] == ["api"] and "/contents/" in args[-1]:
            raise RuntimeError("gh: Not Found (HTTP 404)")
        if args[:1] == ["api"]:
            return json.dumps({"files": [{"filename": WANT}]})
        return json.dumps(pr)

    return merge_gate.decide("9", "s", run=run, decisions=decisions)


def test_coverage_with_the_plain_path_covers_a_decisions_only_commit(monkeypatch):
    assert _decide(monkeypatch, WANT) == []


def test_coverage_with_a_dot_slash_path_does_not_cover_as_on_main(monkeypatch):
    held = _decide(monkeypatch, "./" + WANT)
    assert held and "no APPROVE verdict for head" in held[0]
