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


def test_error_class_keeps_only_the_plain_text_before_the_first_colon() -> None:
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


def test_newest_count_reads_the_body_and_only_the_viewers_comments() -> None:
    i = issue(1, "1", count=5)
    i["comments"] = [{"body": "Count: 9", "author": {"login": "bot"}},
                     {"body": "Count: 99", "author": {"login": "mallory"}},
                     {"body": "Count: " + "9" * 5000, "author": {"login": "bot"}}]  # fmt: skip
    assert signals.newest_count(i, "bot") == 9
    assert signals.newest_count({"body": "", "comments": []}, "bot") == 0


def test_error_class_is_a_plain_type_name_or_a_fixed_word() -> None:
    assert signals.error_class("john.smith@corp.example login failed") == "Error"
    assert signals.error_class("anything", {"type": "KeyError"}) == "KeyError"
    assert signals.error_class("a b: x", {"type": "a b"}) == "Error"
    assert signals.error_class("x" * 80 + ": y") == "Error"


def test_only_an_exception_type_name_becomes_the_class() -> None:
    for head in ("jsmith", "alice.cohen", "Jürgen", "db.internal.corp",
                 "rk_prod_AbCdEfGhIjKlMnOpQrSt", "pk_AbCdEfGhIjKlMnOpQrStUvWx",
                 "ErrorHandler"):  # fmt: skip
        assert signals.error_class(f"{head}: login failed") == "Error", head
        assert signals.error_class("x", {"type": head}) == "Error", head
    for name in ("ValueError", "requests.ConnectionError", "RuntimeWarning", "SystemExit",
                 "KeyboardInterrupt", "StopIteration", "MyException"):  # fmt: skip
        assert signals.error_class(f"{name}: boom") == name


def test_a_release_stays_plain_only_when_it_is_digits_and_dots() -> None:
    for rel in ("1.0+GH-1", "v1.GH-1", "www.evil.example", "1.0.0-rc1"):
        sig = signals.merge([item("1", lastRelease={"version": rel})])[0]
        assert f"Release: `{rel}`" in signals.issue_body(sig), rel
        assert f"Release: `{rel}`" in signals.comment_body(sig), rel
    for rel in ("1", "1.4.0", "2026.12.3.1"):
        sig = signals.merge([item("1", lastRelease={"version": rel})])[0]
        assert f"Release: {rel}\n" in signals.issue_body(sig), rel


def test_a_count_comment_also_rewrites_the_body_release() -> None:
    sig = signals.merge([item("1", count=9, lastRelease={"version": "2.0.0"})])[0]
    body = signals.updated_body("Signal: sentry:1\nCount: 3\nRelease: 1.0.0\n", sig, True)
    assert signals._newest_release({"body": body, "comments": [{}] * 150}, "bot") == "2.0.0"


def test_odd_releases_are_rendered_inert_and_read_back() -> None:
    for rel in ("@name", "GH-1"):
        sig = signals.merge([item("1", lastRelease={"version": rel})])[0]
        body = signals.issue_body(sig)
        assert f"Release: `{rel}`" in body
        assert signals._newest_release({"body": body, "comments": []}, "bot") == rel
    plain = signals.merge([item("1")])[0]
    assert "Release: 1.0\n" in signals.comment_body(plain)


def test_updated_body_keeps_the_marker_and_moves_the_state_lines() -> None:
    sig = signals.merge([item("1", count=9)])[0]
    old = ["Signal: sentry:1", "Count: 3", "Release: 0.9", ""]
    assert signals.updated_body(chr(10).join(old), sig, True).split(chr(10)) == [
        "Signal: sentry:1", "Count: 9", "Release: 1.0", ""
    ]
    assert "Count: 9" in signals.updated_body("Signal: sentry:1", sig, False)


def test_a_loopback_http_origin_is_allowed_and_other_http_is_not() -> None:
    assert signals.check_origin("https://sentry.io") is None
    assert signals.check_origin("http://127.0.0.1:9") is None
    assert signals.check_origin("http://sentry.example.test") is not None
    assert signals.check_origin("ftp://x") is not None


def test_merge_compares_last_seen_as_times() -> None:
    a = item("1", count=1, lastSeen="2026-12-01T09:00:00+00:00")
    b = item("1", count=2, lastSeen="2026-12-01T08:00:00Z")
    assert signals.merge([a, b])[0].last_seen == "2026-12-01T09:00:00+00:00"


def test_plan_decides_each_case() -> None:
    sigs = signals.merge([item(str(k), count=8) for k in range(1, 6)])
    issues = [
        issue(1, "1", count=2),
        issue(2, "2", state="closed", release="0.9"),
        issue(3, "3", state="closed"),
        issue(4, "4", count=8),
    ]
    actions = [a for a, _, _ in signals.plan(sigs, issues, NOW, "bot")]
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
