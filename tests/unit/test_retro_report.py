from datetime import date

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
    assert out.index("- #1") < out.index("## Watched") < out.index("- w")
    again = rr._with_actions(out, [], ["- w2 (p2)"])
    assert again.count("## Watched") == 1 and again.rstrip().endswith("- w2 (p2)")
