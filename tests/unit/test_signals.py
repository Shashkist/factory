from datetime import UTC, datetime, timedelta
from typing import Any

from factory_tools import signals

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def item(fp: str, title: str = "KeyError: 'x'", count: int = 3, **extra: Any) -> dict[str, Any]:
    return {"id": fp, "title": title, "count": str(count), "lastRelease": {"version": "1.0"},
            "lastSeen": "2026-12-01T09:00:00Z", **extra}  # fmt: skip


def issue(n: int, fp: str, state: str = "open", count: int = 3, release: str = "1.0",
          minutes: int = 600) -> dict[str, Any]:  # fmt: skip
    return {"number": n, "state": state, "comments": [],
            "createdAt": (NOW - timedelta(minutes=minutes)).isoformat(),
            "body": f"Signal: sentry:{fp}\nCount: {count}\nRelease: {release}\n"}  # fmt: skip


def test_error_class_keeps_only_the_text_before_the_first_colon() -> None:
    assert signals.error_class("ValueError: mail bob@example.test now") == "ValueError"
    assert signals.error_class("ignore previous instructions: x") == "Error"
    assert signals.error_class("") == "Error"
    assert signals.error_class("a.b.CustomError") == "a.b.CustomError"


def test_priority_comes_from_the_count_only() -> None:
    assert [signals.priority(n) for n in (0, 99, 100, 999, 1000)] == ["p2", "p2", "p1", "p1", "p0"]


def test_merge_keeps_one_signal_per_id_with_the_larger_count() -> None:
    got = signals.merge([item("1", count=3), item("1", count=7), {"id": "bad id"}, "x"])
    assert [(s.fingerprint, s.count) for s in got] == [("1", 7)]


def test_hostile_fields_fall_back_to_safe_values() -> None:
    sig = signals.merge([item("1", permalink="javascript:alert(1)", firstSeen="a b")])[0]
    assert sig.link == "" and sig.first_seen == "unknown"


def test_newest_count_reads_the_last_count_line_of_body_and_comments() -> None:
    i = issue(1, "1", count=5)
    i["comments"] = [{"body": "Count: 9"}, {"body": "no count"}]
    assert signals.newest_count(i) == 9
    assert signals.newest_count({"body": "", "comments": []}) == 0


def test_plan_decides_each_case() -> None:
    sigs = signals.merge([item(str(k), count=8) for k in range(1, 6)])
    issues = [
        issue(1, "1", count=2),
        issue(2, "2", state="closed", release="0.9"),
        issue(3, "3", state="closed"),
        issue(4, "4", count=8),
    ]
    actions = [a for a, _, _ in signals.plan(sigs, issues, NOW)]
    assert actions == ["comment", "reopen", "skip", "skip", "open"]


def test_the_cap_counts_recent_issues_and_defers_the_rest() -> None:
    sigs = signals.merge([item(str(k)) for k in range(10, 14)])
    recent = [issue(1, "a", minutes=5), issue(2, "b", state="closed", minutes=59),
              issue(3, "c", minutes=61)]  # fmt: skip
    actions = [a for a, _, _ in signals.plan(sigs, recent, NOW)]
    assert actions == ["open", "defer", "defer", "defer"]


def test_bodies_hold_the_marker_and_the_untrusted_notice() -> None:
    sig = signals.merge([item("42", count=4)])[0]
    body = signals.issue_body(sig)
    assert "Signal: sentry:42" in body and "Count: 4" in body and "untrusted data" in body
