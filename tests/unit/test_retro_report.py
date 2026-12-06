import argparse
import json
from datetime import date
from pathlib import Path

import pytest

from factory_tools import retro_collect as rc
from factory_tools import retro_report as rr


def test_render_has_nine_ordered_headings_and_the_actions() -> None:
    def act(n: int, state: str, current: float | None, met: bool | None) -> dict[str, object]:
        vb = {"metric": f"a.m{n}", "op": "<=", "value": 1, "current": current, "met": met}
        return {"issue": n, "state": state, "verify_by": vb}

    facts = {
        "since": "2026-11-20",
        "until": "2026-12-01",
        "previous_retro": {
            "actions": [
                act(5, "open", 4, False),
                act(6, "closed", 0, True),
                act(7, "open", None, None),
            ]
        },
    }
    text = rr.render("o/r", date(2026, 12, 1), facts)
    assert rr.problems(text) == []
    items = [ln for ln in text.splitlines() if ln.startswith("- #")]
    assert "not working" in items[0]
    assert "not working" not in items[1] and "working" in items[1]
    assert "unknown" in items[2]
    assert "Verify by:" not in text


def test_collect_does_not_reread_item_1_lines_as_actions(tmp_path: Path) -> None:
    facts = {
        "previous_retro": {
            "actions": [
                {
                    "issue": 5,
                    "state": "open",
                    "verify_by": {"metric": "a.m", "op": "<=", "value": 1, "met": False},
                }
            ]
        }
    }
    text = rr.render("o/r", date(2026, 11, 1), facts).replace("unfinished", "complete")
    folder = tmp_path / "retros"
    folder.mkdir()
    (folder / "2026-11-01.md").write_text(text, encoding="utf-8")
    assert rc._previous(folder, date(2026, 12, 1), {})[1] == []


def test_problems_names_missing_heading_and_unlinked_item() -> None:
    good = rr.render("o/r", date(2026, 12, 1), {})
    assert rr.problems(good.replace("## 5. Error triage", "## Error")) == [
        "missing heading: 5. Error triage"
    ]
    bad = good.replace(rr._BODY[2], "- a claim\n  continued over #4\n- no evidence here")
    assert rr.problems(bad) == [
        "item under heading 2 has no link (#n, URL, D<n> or L<n>): - no evidence here"
    ]


def test_problems_requires_a_status_line() -> None:
    text = rr.render("o/r", date(2026, 12, 1), {}).replace("status: unfinished", "")
    assert any("status" in p for p in rr.problems(text))


def test_parse_candidates_ranks_by_priority_and_reports_bad_ones() -> None:
    mk = lambda t, p, v="m.x <= 1": {"title": t, "priority": p, "verify_by": v}  # noqa: E731
    ranked, bad = rr.parse_candidates([mk("a", "p2"), mk("b", "p0"), mk("c", "p2"), mk("d", "p1")])
    assert [c["title"] for c in ranked] == ["b", "d", "a", "c"] and bad == []
    _, bad = rr.parse_candidates([mk("e", "p1", "m.x ~ 1"), mk("f", "p9"), {"verify_by": "x"}])
    assert len(bad) == 3 and bad[0].startswith("e:")
    assert rr.parse_candidates({})[1]


def test_with_actions_puts_opened_before_and_watched_last() -> None:
    base = "## 9. X\n\ntext\n"
    out = rr._with_actions(base, ["- #1 (p0) Verify by: a <= 1"], ["- w (p2)"])
    assert out.index("## Actions") < out.index("- #1") < out.index("## Watched") < out.index("- w")
    again = rr._with_actions(out, [], ["- w2 (p2)"])
    assert again.count("## Watched") == 1 and again.rstrip().endswith("- w2 (p2)")


def _run_actions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cands: list[dict[str, str]],
    fail: tuple[str, ...] = (),
    report: str = "## 9. X\n\ntext\n",
) -> tuple[int, str, list[tuple[str, ...]]]:
    (tmp_path / "c.json").write_text(json.dumps(cands), encoding="utf-8")
    (tmp_path / "r.md").write_text(report, encoding="utf-8")
    calls: list[tuple[str, ...]] = []

    def fake(*args: str, stdin: str | None = None) -> str:
        calls.append(args)
        if args[:2] != ("issue", "list") and any(f in args for f in fail):
            raise RuntimeError(f"gh {args[0]} failed: HTTP 403")
        if args[:2] == ("issue", "list"):
            return "[]"
        return f"https://github.com/{args[args.index('-R') + 1]}/issues/{len(calls)}\n"

    monkeypatch.setattr(rr, "_gh", fake)
    args = argparse.Namespace(
        repo="o/r", candidates=str(tmp_path / "c.json"), report=str(tmp_path / "r.md"),
        dry_run=False, visibility="public",
    )  # fmt: skip
    code = rr.run_actions(args)
    return code, (tmp_path / "r.md").read_text(encoding="utf-8"), calls


def _cand(title: str, **extra: str) -> dict[str, str]:
    return {"title": title, "priority": "p1", "verify_by": "a.m <= 1", **extra}


def test_two_same_title_candidates_open_one_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, calls = _run_actions(tmp_path, monkeypatch, [_cand("Same"), _cand("Same")])
    assert sum(1 for c in calls if c[:2] == ("issue", "create")) == 1
    listing = next(c for c in calls if c[:2] == ("issue", "list"))
    assert "--limit" in listing and "1000" in listing


def test_cross_repository_action_line_is_under_actions_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, text, _ = _run_actions(tmp_path, monkeypatch, [_cand("X", repo="Shashkist/factory")])
    assert "## Actions" in text and "- Shashkist/factory#" in text and "Verify by:" in text
    folder = tmp_path / "retros"
    folder.mkdir()
    (folder / "2026-11-01.md").write_text("status: complete\n" + text, encoding="utf-8")
    got = rc._previous(folder, date(2026, 12, 1), {}, lambda r, n: "open", "o/r")[1]
    assert [(a["repo"], a["state"]) for a in got] == [("Shashkist/factory", "open")]


def test_own_repository_in_another_case_is_written_as_a_bare_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, text, _ = _run_actions(tmp_path, monkeypatch, [_cand("Y", repo="O/R")])
    assert "- #" in text and "O/R#" not in text


def test_a_failing_label_create_is_a_warning_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, text, calls = _run_actions(tmp_path, monkeypatch, [_cand("A")], fail=("label",))
    assert code == 0 and "- #" in text and "warning" in capsys.readouterr().err
    label = next(c for c in calls if c[:2] == ("label", "create"))
    assert "--force" not in label and "--color" in label


def test_a_failing_issue_create_goes_to_watched_and_later_ones_still_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, text, calls = _run_actions(
        tmp_path,
        monkeypatch,
        [_cand("Bad", repo="Shashkist/factory"), _cand("Good")],
        fail=("Shashkist/factory",),
    )
    assert code == 1
    assert text.index("## Watched") < text.index("Bad") and "- #" in text
    assert [c for c in calls if c[:2] == ("issue", "create")][-1][5] == "Good"


def _creates(calls: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    return [c for c in calls if c[:2] == ("issue", "create")]


def test_two_runs_with_ten_candidates_open_seven_in_total(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cands = [_cand(f"T{i}") for i in range(10)]
    _, text, first = _run_actions(tmp_path, monkeypatch, cands)
    _, text2, second = _run_actions(tmp_path, monkeypatch, cands, report=text)
    assert len(_creates(first)) == 7 and len(_creates(second)) == 0
    assert text2.count("\n- #") == 7


def test_a_resumed_run_after_three_opened_opens_at_most_four(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = "## 9. X\n\n## Actions\n\n" + "".join(f"- #{n} (p1) Verify by: a\n" for n in (1, 2, 3))
    cands = [_cand(f"T{i}") for i in range(10)]
    _, text, calls = _run_actions(tmp_path, monkeypatch, cands, report=done)
    assert len(_creates(calls)) == 4 and text.count("\n- #") == 7


def test_watched_entries_are_not_reopened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rep = "## 9. X\n\n## Watched\n\n- Old one (p1, o/r; a.m <= 1)\n"
    cands = [_cand("Old one"), _cand("New")]
    _, _, calls = _run_actions(tmp_path, monkeypatch, cands, report=rep)
    made = _creates(calls)
    assert len(made) == 1 and made[0][5] == "New"


def test_a_foreign_repository_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cands = [_cand("Evil", repo="other/thing"), _cand("Fine")]
    _, _, calls = _run_actions(tmp_path, monkeypatch, cands)
    assert len(_creates(calls)) == 1 and "other/thing" in capsys.readouterr().err


def test_item_one_decides_own_repository_from_the_report_repo() -> None:
    from factory_tools import retro_report as rr

    v = {"metric": "m", "op": ">", "value": 1}
    acts = [
        {"repo": "O/R", "issue": 3, "verify_by": v},
        {"repo": "x/y", "issue": 4, "verify_by": v},
    ]
    facts = {"repo": "other/one", "previous_retro": {"actions": acts}}
    lines = rr._previous_lines(facts, "o/r")
    assert lines[0].startswith("- #3 ") and lines[1].startswith("- x/y#4 ")


def _namespace(tmp_path: Path, report: Path) -> argparse.Namespace:
    return argparse.Namespace(
        repo="o/r", candidates=str(tmp_path / "c.json"), report=str(report),
        dry_run=False, visibility="public",
    )  # fmt: skip


def test_with_actions_inserts_at_the_end_of_the_actions_section() -> None:
    base = "## Actions\n\n- #1 (p1) Verify by: a\n\n## Notes\n\ntext\n\n## Watched\n\n- w\n"
    out = rr._with_actions(base, ["- #2 (p1) Verify by: a"], ["- w2"])
    assert out.index("- #1") < out.index("- #2") < out.index("## Notes") < out.index("## Watched")
    assert out.endswith("- w\n- w2\n") and rr._listed_actions(out) == 2


def test_with_actions_appends_to_an_actions_section_that_is_last() -> None:
    out = rr._with_actions("## Actions\n\n- #1 (p1) Verify by: a\n", ["- #2 (p1) Verify by: a"], [])
    assert out == "## Actions\n\n- #1 (p1) Verify by: a\n- #2 (p1) Verify by: a\n"


def test_watched_lines_match_whole_and_a_title_with_a_priority_like_part_is_kept() -> None:
    text = "## Watched\n\n- Trim (p1 users) x (p2, o/r; a.m <= 1)\n* Other (p0, o/r; b <= 2)\n"
    c = {"title": "Trim (p1 users) x", "priority": "p2", "verify_by": "a.m  <=  1"}
    assert rr._watch_line(c, "o/r") in rr._watched_lines(text)
    assert rr._watch_line({**c, "title": "Trim"}, "o/r") not in rr._watched_lines(text)
    assert rr._watch_line({**c, "priority": "p0"}, "o/r") not in rr._watched_lines(text)


@pytest.mark.parametrize("bad", [5, True, ["a/b"], {"x": 1}])
def test_a_repo_that_is_not_a_string_is_a_problem(bad: object) -> None:
    good, problems = rr.parse_candidates([{**_cand("Odd"), "repo": bad}])
    assert good == [] and problems == ["Odd: repo is not a string"]
    assert rr.parse_candidates([{**_cand("Ok"), "repo": None}])[1] == []


def test_a_non_string_repo_is_exit_2_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cands = [_cand("A"), {**_cand("B"), "repo": 5}]
    code, text, calls = _run_actions(tmp_path, monkeypatch, cands)
    assert code == 2 and calls == [] and text == "## 9. X\n\ntext\n"
    err = capsys.readouterr().err
    assert err.startswith("retro actions:") and "B" in err and "repo" in err


def test_the_report_gets_each_action_line_right_after_its_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = tmp_path / "r.md"
    seen: list[str] = []

    def fake(*args: str, stdin: str | None = None) -> str:
        if args[:2] == ("issue", "list"):
            return "[]"
        if args[:2] == ("issue", "create"):
            seen.append(report.read_text(encoding="utf-8"))
            if len(seen) == 3:
                raise KeyboardInterrupt
        return f"https://github.com/o/r/issues/{len(seen)}\n"

    (tmp_path / "c.json").write_text(json.dumps([_cand(f"T{i}") for i in range(5)]), "utf-8")
    report.write_text("## 9. X\n", encoding="utf-8")
    monkeypatch.setattr(rr, "_gh", fake)
    with pytest.raises(KeyboardInterrupt):
        rr.run_actions(_namespace(tmp_path, report))
    assert [rr._listed_actions(t) for t in seen] == [0, 1, 2]
    assert rr._listed_actions(report.read_text(encoding="utf-8")) == 2
    assert not (tmp_path / "r.md.tmp").exists()


def test_an_open_candidate_the_report_does_not_list_is_adopted_and_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "c.json").write_text(json.dumps([_cand(f"T{i}") for i in range(10)]), "utf-8")
    report = tmp_path / "r.md"
    report.write_text("## Actions\n\n- #1 (p1) Verify by: a.m <= 1\n", encoding="utf-8")
    made: list[str] = []

    def fake(*args: str, stdin: str | None = None) -> str:
        if args[:2] == ("issue", "list"):
            return json.dumps([{"number": n, "title": f"T{n - 1}"} for n in (1, 2)])
        if args[:2] == ("issue", "create"):
            made.append(args[5])
        return f"https://github.com/o/r/issues/{10 + len(made)}\n"

    monkeypatch.setattr(rr, "_gh", fake)
    assert rr.run_actions(_namespace(tmp_path, report)) == 0
    text = report.read_text(encoding="utf-8")
    assert "- #2 (p1) Verify by: a.m <= 1" in text and text.count("\n- #") == 7
    assert made == ["T2", "T3", "T4", "T5", "T6"]
    assert rr._listed_numbers(text, "o/r") >= {("o/r", 1), ("o/r", 2)}
