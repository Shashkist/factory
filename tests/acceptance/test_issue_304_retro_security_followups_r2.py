"""Exam for #304, review round 1 (D143 amendment 1): added to the first exam, nothing in it relaxed.

The first exam (test_issue_304_retro_security_followups.py) stays the contract of everything not
named here. This file pins the three decisions of the amendment:

1. After `retro security --facts FILE` merges `security`, it re-judges every entry of
   `previous_retro.actions` in FILE whose `verify_by.metric` starts with `security.`: `current` is
   the merged count, `met` the comparison, the same rule as `retro collect`. Every other action is
   left exactly as it was. The facts file used here is written by the real `retro collect` (the fake
   `gh` world of the #169 exam, a previous report with `Verify by:` lines), not made up by hand.
2. A candidate's title says `no new` and holds the kind as printed on stdout, the same whatever
   the count; its body says the number counts findings added since the recorded head.
3. The retro agent, the retro skill and the OpenCode agent copy use the interface: `--since` from
   the newest complete report's `head:` line (date fallback, also on exit 4), `--facts` and
   `--candidates`, no longer one candidate per `route issue` line, `not-judged` lines kept out of
   the findings; the skill's dispatch keeps finding text out of progress details; the agent's
   Privacy line covers a data-exposure action.

Mutation check (each mutant must fail at least one case here): no re-judge after the merge
(test_security_actions_are_rejudged_*), a re-judge that also touches the other actions
(test_other_actions_are_left_as_they_were), a title without "no new" (test_candidate_title_*), a
body that does not say the count is of added findings (test_candidate_body_*), docs still on the
date only (test_*_use_the_head_line_*), docs still on one candidate per line
(test_*_no_longer_say_one_candidate_per_route_issue_line).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT
from test_issue_169_retro_collect import RETROS, SINCE, World, full_world
from test_issue_173_retro_security import Repo, ok, window_run
from test_issue_304_retro_security_followups import D1, D4, leaks, ten_unpinned

# The report the real `retro collect` reads: two security actions (#60, #61), the actions of the
# #169 exam that are not security ones (#1, #6 have a number, #50 has a metric that does not exist).
REPORT = """# Retro 2026-11-20

status: complete

## 1. Previous retro actions

## Actions
- #1 Fix the flaky deploy. Verify by: ci.red_runs_on_main < 3
- #6 An open one. Verify by: ci.flake_candidates == 0
- #50 Not in this list. Verify by: nosuch.metric > 1
- #60 Pin the actions. Verify by: security.counts.unpinned_action == 0
- #61 No secret in the tree. Verify by: security.counts.secret < 1
"""
SECURITY_ISSUES = (60, 61)


def collected_facts(base: Path) -> dict[str, Any]:
    """The facts file exactly as `retro collect` writes it, with a security action in the report."""
    w: World = full_world(base)
    w.report("2026-11-20.md", REPORT)
    proc = w.collect(SINCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (w.cwd / RETROS / "2026-11-20.md").read_text(encoding="utf-8") == REPORT
    return w.facts()


def action(facts: dict[str, Any], n: int) -> dict[str, Any]:
    found = [a for a in facts["previous_retro"]["actions"] if a["issue"] == n]
    assert len(found) == 1, (n, facts["previous_retro"])
    return found[0]


def security_run(base: Path, steps: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Collect, then `retro security --facts` on a window with `steps` unpinned actions."""
    before = collected_facts(base / "collect")
    for n in SECURITY_ISSUES:  # the shape is the real one: collect cannot judge a security metric
        v = action(before, n)["verify_by"]
        assert v["current"] is None and v["met"] is None, v
    (base / "repo").mkdir()
    repo = Repo(base / "repo")
    start = repo.commit({"README.md": "base\n"}, D1)
    if steps:
        flow = "".join(f"      - uses: acme/tool{n}@v1\n" for n in range(steps))
        wf = f"name: T\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n{flow}"
        repo.commit({".github/workflows/t.yml": wf}, D4)
    else:
        repo.commit({"README.md": "next\n"}, D4)
    facts = base / "retro-facts.json"
    # a stale marker on a non-security action: only a re-judge of that action can change it
    stale = action(before, 1)["verify_by"]
    stale["current"], stale["met"] = 42, True
    facts.write_text(json.dumps(before, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    ok(window_run(repo, "--since", start, "--facts", str(facts)))
    return before, json.loads(facts.read_text(encoding="utf-8"))


# ---- amendment 1: the next retro judges the security action ---------------------------------


def test_security_actions_are_rejudged_after_the_merge_with_no_finding(tmp_path: Path) -> None:
    _, after = security_run(tmp_path, 0)
    assert after["security"]["counts"]["unpinned_action"] == 0
    for n in SECURITY_ISSUES:
        v = action(after, n)["verify_by"]
        assert v["current"] == 0 and not isinstance(v["current"], bool), (n, v)
        assert v["met"] is True, (n, v)


def test_security_actions_are_rejudged_after_the_merge_with_findings(tmp_path: Path) -> None:
    _, after = security_run(tmp_path, 2)
    assert after["security"]["counts"]["unpinned_action"] == 2
    unpinned = action(after, 60)["verify_by"]
    assert unpinned["current"] == 2 and unpinned["met"] is False, unpinned
    secret = action(after, 61)["verify_by"]  # another security key is judged by its own count
    assert secret["current"] == 0 and secret["met"] is True, secret


def test_a_rejudged_action_keeps_everything_else_it_had(tmp_path: Path) -> None:
    before, after = security_run(tmp_path, 2)
    for n in SECURITY_ISSUES:
        old, new = action(before, n), action(after, n)
        assert {k: v for k, v in new.items() if k != "verify_by"} == {
            k: v for k, v in old.items() if k != "verify_by"
        }
        keep = ("metric", "op", "value")
        assert {k: new["verify_by"][k] for k in keep} == {k: old["verify_by"][k] for k in keep}
    assert set(action(after, 60)) == set(action(before, 60))


def test_other_actions_are_left_as_they_were(tmp_path: Path) -> None:
    before, after = security_run(tmp_path, 2)
    for n in (1, 6, 50):
        assert action(after, n) == action(before, n), n
    assert action(after, 1)["verify_by"]["current"] == 42  # the stale marker is still there
    assert action(after, 50)["verify_by"]["current"] is None
    assert [a["issue"] for a in after["previous_retro"]["actions"]] == [
        a["issue"] for a in before["previous_retro"]["actions"]
    ]


def test_the_rest_of_the_facts_file_is_kept_by_the_rejudge(tmp_path: Path) -> None:
    before, after = security_run(tmp_path, 2)
    rest = {k: v for k, v in after.items() if k != "security"}
    assert set(rest) == set(before)
    for key in before:
        if key != "previous_retro":
            assert after[key] == before[key], key
    for key in ("report", "actions_open", "actions_closed"):
        assert after["previous_retro"][key] == before["previous_retro"][key], key


def test_a_facts_file_without_previous_actions_is_merged_as_before(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    start = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({".github/workflows/ten.yml": ten_unpinned()}, D4)
    for name, content in (
        ("none.json", {"since": "2026-11-01"}),
        ("empty.json", {"previous_retro": {"report": None, "actions": []}}),
    ):
        facts = tmp_path / name
        facts.write_text(json.dumps(content), encoding="utf-8")
        ok(window_run(repo, "--since", start, "--facts", str(facts)))
        data = json.loads(facts.read_text(encoding="utf-8"))
        assert data["security"]["counts"]["unpinned_action"] == 10
        assert {k: v for k, v in data.items() if k != "security"} == content


# ---- amendment 2: what the count measures ---------------------------------------------------


def candidates(base: Path, steps: int, trigger: str = "push") -> list[dict[str, Any]]:
    base.mkdir()
    repo = Repo(base)
    start = repo.commit({"README.md": "base\n"}, D1)
    flow = "".join(f"      - uses: acme/tool{n}@v1\n" for n in range(steps))
    wf = f"name: T\non: {trigger}\njobs:\n  t:\n    runs-on: x\n    steps:\n{flow}"
    repo.commit({".github/workflows/t.yml": wf}, D4)
    out = base / "candidates.json"
    ok(window_run(repo, "--since", start, "--candidates", str(out)))
    leaks(out)
    items: list[dict[str, Any]] = json.loads(out.read_text(encoding="utf-8"))
    return items


def test_candidate_title_says_no_new_with_the_kind_whatever_the_count(tmp_path: Path) -> None:
    titles = []
    for name, n in (("one", 1), ("few", 3), ("many", 10)):
        (item,) = candidates(tmp_path / name, n)
        low = item["title"].lower()
        assert re.search(r"\bno new\b.*\bunpinned-action\b", low), item["title"]
        titles.append(item["title"])
    assert len(set(titles)) == 1, titles


def test_candidate_title_says_no_new_for_every_kind(tmp_path: Path) -> None:
    items = candidates(tmp_path / "two", 3, "\n  push:\n  pull_request_target:")
    assert len(items) == 2, items
    for item, kind in zip(items, ("unpinned-action", "pull-request-target"), strict=True):
        assert re.search(rf"\bno new\b.*\b{kind}\b", item["title"].lower()), item["title"]


def test_candidate_body_says_the_count_is_of_findings_added_since_the_recorded_head(
    tmp_path: Path,
) -> None:
    for name, n in (("few", 3), ("many", 10)):
        (item,) = candidates(tmp_path / name, n)
        body = " ".join(item["body"].lower().split())
        assert re.search(r"\badded\b.{0,40}\bsince\b.{0,40}\bhead\b", body), item["body"]
        assert "finding" in body, item["body"]


# ---- amendment 3 and 4: the role files use the interface ------------------------------------

AGENT = ROOT / "plugin" / "agents" / "retro.md"
SKILL = ROOT / "plugin" / "skills" / "retro" / "SKILL.md"
OPENCODE = ROOT / "plugin" / "opencode" / ".opencode" / "agents" / "retro.md"
ALL_THREE = [pytest.param(p, id=p.parent.name + "-" + p.name) for p in (AGENT, SKILL, OPENCODE)]
AGENTS = [pytest.param(p, id=p.parent.parent.name) for p in (AGENT, OPENCODE)]


def squash(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert not [c for c in text if ord(c) < 32 and c not in "\n\t"], "control byte"
    return " ".join(text.lower().split())


@pytest.mark.parametrize("path", ALL_THREE)
def test_roles_mention_the_facts_and_candidates_flags(path: Path) -> None:
    text = squash(path)
    calls = [text[m.start() : m.start() + 700] for m in re.finditer(r"retro security", text)]
    assert calls, "no retro security call"
    for word in ("--facts", "--candidates", "retro-facts.json"):  # in the call's own paragraph
        assert any(word in c for c in calls), word


@pytest.mark.parametrize("path", ALL_THREE)
def test_roles_use_the_head_line_as_since_with_the_date_fallback(path: Path) -> None:
    text = squash(path)
    assert "head:" in text
    window = [text[m.start() : m.start() + 600] for m in re.finditer(r"head:", text)]
    assert any("--since" in w for w in window), window
    fallback = r"\b(missing|absent|no head|exit(s| code)? 4)\b[\s\S]{0,250}\bdate\b"
    assert any(re.search(fallback, w) for w in window), window  # the date is what it falls back to
    assert any(re.search(r"\bexit(s| code)? 4\b", w) for w in window), window
    assert any("unknown" in w or "ref" in w for w in window), window


@pytest.mark.parametrize("path", ALL_THREE)
def test_roles_no_longer_say_one_candidate_per_route_issue_line(path: Path) -> None:
    text = squash(path)
    unit = r"each `?route issue`? line (becomes|goes|gets|is an?|is turned|yields|turns|opens)"
    assert not re.search(unit, text)
    assert not re.search(r"one (action )?candidate (per|for each) `?route issue", text)


@pytest.mark.parametrize("path", ALL_THREE)
def test_roles_keep_not_judged_lines_out_of_the_findings(path: Path) -> None:
    text = squash(path)
    assert "not-judged" in text
    after = [text[m.end() : m.end() + 300] for m in re.finditer(r"not-judged", text)]
    assert any("finding" in a and re.search(r"\b(not|never|without|no)\b", a) for a in after), after
    around = [
        text[max(0, m.start() - 300) : m.end() + 300] for m in re.finditer(r"not-judged", text)
    ]
    assert any("item 6" in a or "security review" in a for a in around), around  # listed there


@pytest.mark.parametrize("path", AGENTS)
def test_the_agents_merge_the_candidates_file_instead_of_one_per_line(path: Path) -> None:
    text = squash(path)
    near = [
        text[max(0, m.start() - 300) : m.end() + 300] for m in re.finditer(r"--candidates", text)
    ]
    assert any("merge" in n for n in near), near


def test_the_skill_dispatch_keeps_finding_text_out_of_progress_details() -> None:
    text = squash(SKILL)
    assert re.search(r"progress detail[^.]{0,120}\b(never|no|not)\b[^.]{0,80}finding", text), (
        "progress details and finding text"
    )


@pytest.mark.parametrize("path", AGENTS)
def test_the_agent_privacy_line_covers_a_data_exposure_action(path: Path) -> None:
    lines = [x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith("Privacy:")]
    assert len(lines) == 1, lines
    low = " ".join(lines[0].lower().split())
    assert re.search(r"data[- ]exposure", low), lines[0]
    assert "advisory" in low and ("same" in low or "follows" in low), lines[0]


def test_the_exam_r2_holds_no_secret_literal() -> None:
    text = Path(__file__).read_text(encoding="utf-8")
    assert not re.search(r"gh[pousr]_[A-Za-z0-9]{36}", text)
    assert not [c for c in text if ord(c) < 32 and c not in "\n\t"]
