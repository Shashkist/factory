import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from factory_tools import profile, retro
from factory_tools import retro_collect as rc


def test_scrub_hides_tokens_and_emails_but_not_plain_words() -> None:
    text = "risk-free task-list ghp_" + "a1B2c3D4e5F6 sk-" + "abcdef123456 a.b@example.com"
    assert rc.scrub(text) == "risk-free task-list [redacted] [redacted] [redacted]"


def test_scrub_flags_sk_after_a_letter_like_the_exam_token_rx() -> None:
    assert rc.scrub("risk-assessment") == "ri[redacted]"


def test_amendment_forms_are_recognised_at_the_line_start_only() -> None:
    forms = ("**D5 amendment 1**", "> **D5 amendment**", "**Amendment 2 (x)**", "**Amended after")
    for ok in forms:
        assert rc._AMENDMENT.match(ok), ok
    assert not rc._AMENDMENT.match("see **D5 amendment** above")


def test_every_amendment_form_of_the_real_files_is_recognised() -> None:
    forms = (
        "> **Amendment (owner, 2026-11-20):**",
        "**Amended during the build.**",
        "**Amended 2026-11-22 (#56).**",
        "**Amended (review of #83).**",
        "- **Amended by #99 (x):**",
        "**Amendment (same day).**",
        "**Amendment 1.**",
    )
    for ok in forms:
        assert rc._AMENDMENT.match(ok), ok
    assert not rc._AMENDMENT.match("Amendment 1 is described below")
    assert not rc._AMENDMENT.match("**Amendments are listed**")


def test_a_decides_inside_a_widened_amendment_line_counts() -> None:
    assert rc._decides_lines(["- **Amended by #99 (x):** Decides: #99 "], 99) == 1
    assert rc._decides_lines(["see Decides: #99 here"], 99) == 0


def test_scrub_hides_a_token_after_an_email_shape() -> None:
    assert "abcdef" not in rc.scrub("x@y.ghs_" + "abcdef123456")


def test_an_address_is_replaced_whole_when_a_token_shape_sits_inside_it() -> None:
    assert rc.scrub("desk-support@acme.com") == "[redacted]"
    assert rc.scrub("risk-management@corp.example") == "[redacted]"
    assert rc.scrub("me@sk-" + "abcdefghijkl.example") == "[redacted]"
    assert rc.scrub("x@y.ghs_" + "abcdef123456") == "[redacted]"
    assert rc.scrub("a desk-support@acme.com, b") == "a [redacted], b"


def test_amendment_headings_of_every_level_are_counted() -> None:
    heads = (
        "## D38 amendment (2026-11-21, #94)",
        "### D101 amendment 1 · 2026-12-03 · #302 round 4",
    )
    for ok in heads:
        assert rc._AMENDMENT.match(ok), ok
    assert not rc._AMENDMENT.match("# D38 amendment")
    assert not rc._AMENDMENT.match("## D38 · a new entry")
    now = "## D1 · x\n" + "\n".join(heads) + "\n"
    assert rc._decisions(now, "## D1 · x\n")["amendments"] == 2


def test_no_baseline_is_read_for_a_file_that_does_not_exist(tmp_path: Path) -> None:
    win = rc.Window(date(2026, 11, 20), date(2026, 11, 21))
    assert rc._baseline_of(tmp_path, win, "missing.md") == ""  # not a checkout: no git call


def test_window_is_whole_days_in_utc() -> None:
    w = rc.Window(date(2026, 11, 20), date(2026, 11, 21))
    assert w.has("2026-11-20T00:00:00Z") and w.has("2026-11-21T23:59:59+00:00")
    assert not w.has("2026-11-19T23:59:59Z") and not w.has("2026-11-22T00:00:00Z")
    assert not w.has("2026-11-20T01:00:00+02:00") and not w.has(None)


def test_stats_of_nothing_are_null() -> None:
    assert rc._stats([]) == {"count": 0, "median": None, "worst": None}
    assert rc._stats([1, 2, 3, 10])["median"] == 2.5


def test_flakes_need_a_green_run_after_a_red_one_of_the_same_workflow_and_sha() -> None:
    def r(wf: str, sha: str, c: str, at: str) -> dict[str, str]:
        return {"workflowName": wf, "headSha": sha, "conclusion": c, "createdAt": at}

    runs = [
        r("CI", "a", "failure", "2026-11-25T10:00:00Z"),
        r("CI", "a", "success", "2026-11-25T11:00:00Z"),
        r("CI", "b", "success", "2026-11-25T10:00:00Z"),
        r("CI", "b", "failure", "2026-11-25T11:00:00Z"),
        r("CI", "c", "failure", "2026-11-25T10:00:00Z"),
        r("Deploy", "c", "success", "2026-11-25T11:00:00Z"),
    ]
    assert rc._flakes("o/r", runs) == 1


def test_decisions_and_owner_diffs() -> None:
    then = "## D1 x\n**D1 amendment 1.** a\n- [ ] **O1 a\n"
    now = then + "## D2 y\n**D1 amendment 2.** b\nReverts: D1\n- [x] **O2 b\n"
    now = now.replace("- [ ] **O1", "- [x] **O1")
    assert rc._decisions(now, then) == {"new_entries": 1, "amendments": 1, "reverts": 1}
    assert rc._owner(now, then) == {"added": 1, "ticked": 2}


def test_lookup_uses_dotted_numbers_and_flatten_adds_booleans() -> None:
    facts = {"a": {"b": 3, "c": True, "d": None}, "e": "x"}
    assert rc._lookup(facts, "a.b") == 3
    assert rc._lookup(facts, "a.c") is None and rc._lookup(facts, "a.z.q") is None
    assert rc._flatten(facts) == [("a.b", 3), ("a.c", "true")]


def test_gh_joins_pages_and_fails_as_no_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        def __init__(self, code: int, out: str) -> None:
            self.returncode, self.stdout, self.stderr = code, out, "boom"

    monkeypatch.setattr(rc.subprocess, "run", lambda *a, **k: Done(0, "[1,2]\n[3]"))
    assert rc._gh("api", "x") == [1, 2, 3]
    monkeypatch.setattr(rc.subprocess, "run", lambda *a, **k: Done(1, ""))
    with pytest.raises(retro.NoVerdict):
        rc._gh("api", "x")


def test_since_last_reads_the_newest_complete_report(tmp_path: Path) -> None:
    folder = tmp_path / "docs" / "factory" / "retros"
    folder.mkdir(parents=True)
    (folder / "2026-11-10.md").write_text("status: complete\n", encoding="utf-8")
    (folder / "2026-11-20.md").write_text("status: complete\n", encoding="utf-8")
    (folder / "2026-11-30.md").write_text("status: unfinished\n", encoding="utf-8")
    prof = profile.ShippingProfile(
        methodology="0.1", owner_files=profile.OwnerFiles(decisions="docs/factory/DECISIONS.md")
    )
    assert rc.since_last(tmp_path, prof) == date(2026, 11, 20)
    for f in folder.glob("*.md"):
        f.unlink()
    with pytest.raises(retro.NoVerdict):
        rc.since_last(tmp_path, prof)


def test_since_last_names_the_readme_relative_never_absolute(tmp_path: Path) -> None:
    folder = tmp_path / "docs" / "factory" / "retros"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("no date here\n", encoding="utf-8")
    prof = profile.ShippingProfile(
        methodology="0.1", owner_files=profile.OwnerFiles(decisions="docs/factory/DECISIONS.md")
    )
    with pytest.raises(retro.NoVerdict) as ei:
        rc.since_last(tmp_path, prof)
    assert "docs/factory/retros/README.md" in str(ei.value)
    assert str(tmp_path) not in str(ei.value)
    (folder / "README.md").unlink()
    with pytest.raises(retro.NoVerdict) as ei2:
        rc.since_last(tmp_path, prof)
    assert str(tmp_path) not in str(ei2.value)


def test_render_is_stable_and_scrubbed() -> None:
    facts: dict[str, Any] = {"repo": "o/r", "n": 2, "x": {"v": 1.5, "name": "a@b.co"}}
    text, md = rc.render(facts)
    assert text == rc.render(facts)[0] and text.endswith("}\n")
    assert json.loads(text)["x"]["name"] == "[redacted]"
    assert "| n | 2 |" in md and "| x.v | 1.5 |" in md


def test_previous_resolves_a_cross_repository_action_in_its_own_repository(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "retros"
    folder.mkdir()
    (folder / "2026-11-20.md").write_text(
        "status: complete\n\n## Actions\n"
        "- Acme/App#12 (p1) Verify by: ci.runs >= 0\n"
        "- #12 (p2) Verify by: ci.runs >= 0\n"
        "- me/repo#13 (p2) Verify by: ci.runs >= 0\n"
        "- owner#5 (p2) Verify by: ci.runs >= 0\n"
        "- a/b/c#6 (p2) Verify by: ci.runs >= 0\n",
        encoding="utf-8",
    )
    seen: list[tuple[str, int]] = []

    def read(r: str, n: int) -> str:
        seen.append((r, n))
        return "closed"

    _, acts = rc._previous(folder, date(2026, 12, 1), {12: "open"}, read, "Me/Repo")
    assert [(a["repo"], a["issue"], a["state"]) for a in acts] == [
        ("Acme/App", 12, "closed"),
        ("Me/Repo", 12, "open"),
        ("Me/Repo", 13, "closed"),
    ]
    assert {r for r, _ in seen} == {"Acme/App", "Me/Repo"}


def _prev(tmp_path: Path, body: str) -> tuple[list[dict[str, Any]], list[tuple[str, int]]]:
    folder = tmp_path / "retros"
    folder.mkdir()
    (folder / "2026-11-20.md").write_text("status: complete\n\n" + body, encoding="utf-8")
    seen: list[tuple[str, int]] = []

    def read(r: str, n: int) -> str:
        seen.append((r, n))
        return "open"

    return rc._previous(folder, date(2026, 12, 1), {}, read, "me/repo")[1], seen


V = " (p1) Verify by: ci.runs >= 0\n"


def test_previous_reads_no_reference_that_is_not_a_clean_repository(tmp_path: Path) -> None:
    refs = ("--help/x#6", "../..#5", "x@Acme/client-app#12", "a:b/c#5", "Acme/app#7")
    acts, seen = _prev(tmp_path, "## Actions\n" + "".join(f"- {r}{V}" for r in refs))
    assert [(a["repo"], a["issue"]) for a in acts] == [("Acme/app", 7)]
    assert seen == [("Acme/app", 7)]


def test_previous_reads_another_repository_only_under_actions(tmp_path: Path) -> None:
    body = (
        f"## 1. Previous\n- Acme/app#3{V}\n## Actions\n- Acme/app#4{V}\n"
        f"## Watched\n- Acme/app#5{V}"
    )
    acts, _ = _prev(tmp_path, body)
    assert [a["issue"] for a in acts] == [4]


def test_previous_keeps_a_bare_number_outside_actions(tmp_path: Path) -> None:
    acts, _ = _prev(tmp_path, f"## 1. Previous\n- #3{V}")
    assert [(a["repo"], a["issue"]) for a in acts] == [("me/repo", 3)]


def test_previous_merges_duplicate_actions(tmp_path: Path) -> None:
    body = f"## Actions\n- Acme/app#4{V}- acme/APP#4{V}- #8{V}- me/repo#8{V}- ME/Repo#8{V}"
    acts, seen = _prev(tmp_path, body)
    assert [(a["repo"], a["issue"]) for a in acts] == [("Acme/app", 4), ("me/repo", 8)]
    assert len(seen) == 2
