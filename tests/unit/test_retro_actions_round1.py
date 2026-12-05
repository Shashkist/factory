import argparse
import json
from pathlib import Path
from typing import Any

import pytest

from factory_tools import retro_report as rr


def _cand(title: Any, **extra: Any) -> dict[str, Any]:
    return {"title": title, "priority": "p1", "verify_by": "a.m <= 1", **extra}


def _args(tmp_path: Path) -> argparse.Namespace:
    return argparse.Namespace(
        repo="o/r", candidates=str(tmp_path / "c.json"), report=str(tmp_path / "r.md"),
        dry_run=False, visibility="public",
    )  # fmt: skip


def test_a_create_that_failed_after_github_made_the_issue_is_adopted_on_the_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "c.json").write_text(
        json.dumps([_cand("t0"), _cand("t1"), _cand("t2")]), encoding="utf-8"
    )
    (tmp_path / "r.md").write_text("## 9. X\n\ntext\n", encoding="utf-8")
    server: dict[str, int] = {}
    state = {"next": 101, "fail": "t1"}

    def fake(*args: str, stdin: str | None = None) -> str:
        if args[:2] == ("issue", "list"):
            return json.dumps([{"number": n, "title": t} for t, n in server.items()])
        if args[:2] == ("issue", "create"):
            title = args[args.index("--title") + 1]
            n = state["next"]
            state["next"] += 1
            server[title] = n
            if title == state["fail"]:
                raise RuntimeError("gh issue failed: timeout")
            return f"https://github.com/o/r/issues/{n}\n"
        return ""

    monkeypatch.setattr(rr, "_gh", fake)
    assert rr.run_actions(_args(tmp_path)) == 1
    state["fail"] = ""
    assert rr.run_actions(_args(tmp_path)) == 0
    text = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert all(f"- #{n} " in text for n in (101, 102, 103)) and len(server) == 3


@pytest.mark.parametrize(
    "bad",
    [
        {"priority": ["p1"]},
        {"title": 5},
        {"kind": ["code"]},
        {"body": 3},
        {"repo": 7},
    ],
)
def test_a_badly_typed_field_exits_2_before_any_gh_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: dict[str, Any]
) -> None:
    (tmp_path / "c.json").write_text(json.dumps([{**_cand("x"), **bad}]), encoding="utf-8")
    (tmp_path / "r.md").write_text("## 9. X\n", encoding="utf-8")
    calls: list[Any] = []
    monkeypatch.setattr(rr, "_gh", lambda *a, **k: calls.append(a) or "[]")
    assert rr.run_actions(_args(tmp_path)) == 2 and calls == []


def test_titles_are_stripped_before_matching_and_creating() -> None:
    ranked, bad = rr.parse_candidates([_cand("  Fix x ")])
    assert bad == [] and ranked[0]["title"] == "Fix x"


@pytest.mark.parametrize(
    "bad", [{"public_title": ["X"]}, {"public_body": {"a": 1}}, {"public_title": 5}]
)
def test_a_badly_typed_public_field_exits_2_before_any_gh_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: dict[str, Any]
) -> None:
    ok = {"public_title": "Pt", "public_body": "Pb"}
    cand = {**_cand("x", kind="methodology"), **ok, **bad}
    (tmp_path / "c.json").write_text(json.dumps([cand]), encoding="utf-8")
    (tmp_path / "r.md").write_text("## 9. X\n", encoding="utf-8")
    calls: list[Any] = []
    monkeypatch.setattr(rr, "_gh", lambda *a, **k: calls.append(a) or "[]")
    args = _args(tmp_path)
    args.visibility = "private"
    assert rr.run_actions(args) == 2 and calls == []


def test_an_open_issue_title_is_stripped_before_matching(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "c.json").write_text(json.dumps([_cand("t1")]), encoding="utf-8")
    (tmp_path / "r.md").write_text("## 9. X\n", encoding="utf-8")
    calls: list[Any] = []

    def fake(*args: str, stdin: str | None = None) -> str:
        calls.append(args)
        return json.dumps([{"number": 5, "title": "t1 "}]) if args[:2] == ("issue", "list") else ""

    monkeypatch.setattr(rr, "_gh", fake)
    assert rr.run_actions(_args(tmp_path)) == 0
    assert not any(a[:2] == ("issue", "create") for a in calls)


def test_a_blank_title_says_no_title() -> None:
    _, bad = rr.parse_candidates([_cand("   ")])
    assert bad == ["candidate 1: no title"]


def test_a_failed_report_write_exits_1_with_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "c.json").write_text(json.dumps([_cand("A")]), encoding="utf-8")
    (tmp_path / "r.md").write_text("## 9. X\n", encoding="utf-8")

    def fake(*args: str, stdin: str | None = None) -> str:
        return "[]" if args[:2] == ("issue", "list") else "https://github.com/o/r/issues/1\n"

    def boom(report: Path, text: str) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(rr, "_gh", fake)
    monkeypatch.setattr(rr, "_write_report", boom)
    assert rr.run_actions(_args(tmp_path)) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "denied" in err[0]
