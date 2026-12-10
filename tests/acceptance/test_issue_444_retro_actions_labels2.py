"""Exam for #444: follow-ups of #282 (labels of `retro actions`, the debt label of `retro collect`).

Reuses the fakes and helpers of the #282 exam (`fake_gh_retro_labels.py`, the #170 `World`, the
#176 retro world). Interfaces fixed here (D153 amends D139):

- Criterion 1 (D153): in the run's own repository (`--repo`) a `gh issue create` that fails
  because the priority label does not exist there fails the create, as a missing `from:retro`
  does: the candidate goes under `## Watched` (no `## Actions` line), the later candidates are
  still opened, the command exits 1, and stderr names the label (not as a `warning`). The ready
  and type labels stay warnings (exit 0). An issue sent to another repository keeps
  `priority:<p>` and a missing one there stays a warning (exit 0).
- Criterion 3: the priority label of an issue opened in the own repository is the profile's
  `labels.p0`..`labels.p3` (read as `pick` reads them), default `priority:<p>`.
- Criterion 4: a candidate `type` that is a status or priority key of the profile (`ready`,
  `in-progress`, `in-review`, `needs-owner`, `blocked`, `done`, `p0`..`p3`) is a usage error like a
  `type` that is not a string: exit 2, `retro actions:` first on stderr naming the candidate and
  `type`, no `gh` call, nothing written, also with `--dry-run`. A type key (`bug`, `feature`,
  `chore`, `incident`, `debt`) still works.
- Criterion 5: `retro collect` reads `labels.debt` as `pick.read_labels` does: an empty value
  is no name, so the default `type:debt` applies (the strict loader would read the empty name).
- Criterion 2 and the docs: `docs/tools.md`, section `factory-tools retro actions`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
from test_issue_170_retro_role import FACTORY, REPO, World
from test_issue_176_debt_budget import DEBT, collect, over, retro_issue, retro_world
from test_issue_282_retro_actions_labels import (
    CUSTOM_PROFILE,
    DEFAULT_REPO_LABELS,
    actions,
    fresh_report,
    have_without,
    labels_of,
    lines_naming,
    made,
    one,
    pick_lines,
    prepare,
    retro_actions_doc,
    run_ok,
)

BASE = 'methodology: "0.1"\nverify:\n  main:\n    cwd: .\n    run:\n      - echo ok\n'
PRIO = BASE + "labels:\n  p0: prio/critical\n  p1: prio/high\n  p2: prio/normal\n  p3: prio/low\n"
PRIO_HAVE = [
    "status:ready", "type:feature", "type:bug", "type:chore", "type:incident", "type:debt",
    "prio/critical", "prio/high", "prio/normal", "prio/low",
]  # fmt: skip


@pytest.fixture()
def w(tmp_path: Path) -> World:
    world = World(tmp_path)
    prepare(world)
    return world


def opened_lines(r: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln for ln in r.stdout.splitlines() if ln.startswith("opened ")]


def watched_of(rep: Path) -> str:
    text = rep.read_text(encoding="utf-8")
    assert "## Watched" in text, text
    return text.split("## Watched", 1)[1]


def action_lines(rep: Path) -> list[str]:
    return re.findall(r"^- #\d+ \(p\d\) Verify by:.*$", rep.read_text(encoding="utf-8"), re.M)


# --------------------------------- criterion 1: a missing priority label fails the create (D153)


def test_c1_a_missing_priority_label_in_the_own_repository_fails_that_create(w: World) -> None:
    prepare(w, have=have_without("priority:p1"))
    rep = fresh_report(w)
    r = actions(w, [one("Fix a", "p1"), one("Fix b", "p2")], rep)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "Traceback" not in r.stderr
    assert made(w) == {"Fix b": labels_of("p2", "status:ready", "type:feature")}
    assert opened_lines(r) == [f"opened {REPO}#100 Fix b"]
    assert "Fix a" in watched_of(rep) and "Fix b" not in watched_of(rep)
    assert len(action_lines(rep)) == 1 and "#100 (p2)" in action_lines(rep)[0]
    [line] = lines_naming(r.stderr, "priority:p1")
    assert "warning" not in line.lower(), line


def test_c1_the_later_candidates_are_still_opened_after_the_failed_create(w: World) -> None:
    prepare(w, have=have_without("priority:p1"))
    rep = fresh_report(w)
    c = [one("Fix a", "p0"), one("Fix b", "p1"), one("Fix c", "p2")]
    r = actions(w, c, rep)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert sorted(made(w)) == ["Fix a", "Fix c"]
    assert len(opened_lines(r)) == 2
    assert "Fix b" in watched_of(rep)


def test_c1_a_missing_priority_label_wins_over_a_missing_ready_label(w: World) -> None:
    prepare(w, have=have_without("priority:p1", "status:ready"))
    rep = fresh_report(w)
    r = actions(w, [one("Fix a", "p1")], rep)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert made(w) == {}
    assert opened_lines(r) == []
    assert "Fix a" in watched_of(rep) and action_lines(rep) == []


def test_c1_a_profile_priority_label_the_repository_lacks_fails_the_create(w: World) -> None:
    prepare(w, have=[x for x in PRIO_HAVE if x != "prio/high"], profile=PRIO)
    rep = fresh_report(w)
    r = actions(w, [one("Fix a", "p1"), one("Fix b", "p2")], rep)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert sorted(made(w)) == ["Fix b"]
    assert "Fix a" in watched_of(rep)
    assert lines_naming(r.stderr, "prio/high"), r.stderr


def test_c1_control_a_missing_priority_label_in_another_repository_stays_a_warning(
    w: World,
) -> None:
    prepare(w, factory_have=have_without("priority:p2"))
    c = [one("Fix a"), one("Fix b", "p2", repo=FACTORY)]
    r, rep = run_ok(w, c, "--visibility", "public")
    assert made(w, FACTORY) == {"Fix b": ["from:retro"]}
    assert made(w, REPO) == {"Fix a": labels_of("p1", "status:ready", "type:feature")}
    [line] = lines_naming(r.stderr, "priority:p2")
    assert "warning" in line.lower(), line
    assert "Watched" not in rep.read_text(encoding="utf-8")


@pytest.mark.parametrize("missing", ["status:ready", "type:feature"])
def test_c1_control_a_missing_ready_or_type_label_stays_a_warning(
    w: World, missing: str
) -> None:
    prepare(w, have=have_without(missing))
    r, rep = run_ok(w, [one("Fix a", "p1"), one("Fix b", "p2")])
    assert sorted(made(w)) == ["Fix a", "Fix b"]
    lines = lines_naming(r.stderr, missing)
    assert len(lines) == 2 and all("warning" in ln.lower() for ln in lines), r.stderr
    assert "Watched" not in rep.read_text(encoding="utf-8")


# ------------------------------------------ criterion 2: docs/tools.md says why a create fails


def sentences(text: str) -> list[str]:
    flat = " ".join(text.split())
    return re.split(r"(?<=[.;])\s+(?=[A-Z`(])", flat)


def test_c2_the_docs_say_a_missing_from_retro_label_fails_the_create_by_the_duplicate_check() -> (
    None
):
    hits = [
        s for s in sentences(retro_actions_doc())
        if "`from:retro`" in s
        and re.search(r"\bfail", s, re.I)
        and re.search(r"missing|lacks?|absent|not exist|does not have|no such", s, re.I)
        and "duplicate" in s.lower()
    ]  # fmt: skip
    assert hits, "no sentence says a missing from:retro label fails the create (duplicate check)"


def test_c2_the_docs_say_a_missing_priority_label_in_the_own_repository_fails_the_create() -> None:
    hits = [
        s for s in sentences(retro_actions_doc())
        if "priority" in s.lower()
        and re.search(r"\bfail", s, re.I)
        and re.search(r"missing|lacks?|absent|not exist|does not have|no such", s, re.I)
        and re.search(r"own repo|`--repo`|run's", s, re.I)
    ]  # fmt: skip
    assert hits, "no sentence says a missing priority label in the own repository fails"


# ------------------------------------------- criterion 3: the priority label is the profile's


def test_c3_the_priority_label_comes_from_the_profile_labels(w: World) -> None:
    prepare(w, have=PRIO_HAVE, profile=PRIO)
    c = [one("Fix a", "p0"), one("Fix b", "p1"), one("Fix c", "p2", type="bug")]
    r, _ = run_ok(w, c)
    assert made(w) == {
        "Fix a": sorted(["from:retro", "prio/critical", "status:ready", "type:feature"]),
        "Fix b": sorted(["from:retro", "prio/high", "status:ready", "type:feature"]),
        "Fix c": sorted(["from:retro", "prio/normal", "status:ready", "type:bug"]),
    }
    assert r.stderr == ""


def test_c3_the_label_is_on_the_create_call_and_the_default_name_is_not(w: World) -> None:
    prepare(w, have=PRIO_HAVE, profile=PRIO)
    run_ok(w, [one("Fix a", "p1")])
    [call] = [x for x in w.state()["calls"] if x[:2] == ["issue", "create"]]
    given = [call[i + 1] for i, a in enumerate(call) if a == "--label"]
    assert "prio/high" in given and "priority:p1" not in given


def test_c3_a_profile_that_renames_one_priority_keeps_the_default_for_the_others(
    w: World,
) -> None:
    profile = BASE + "labels:\n  p1: prio/high\n"
    prepare(w, have=have_without("priority:p1") + ["prio/high"], profile=profile)
    r, _ = run_ok(w, [one("Fix a", "p1"), one("Fix b", "p2")])
    assert made(w) == {
        "Fix a": sorted(["from:retro", "prio/high", "status:ready", "type:feature"]),
        "Fix b": labels_of("p2", "status:ready", "type:feature"),
    }
    assert r.stderr == ""


def test_c3_without_priority_names_in_the_profile_the_default_applies(w: World) -> None:
    prepare(w, profile=CUSTOM_PROFILE, have=[
        "ready-to-build", "kind/feature", "priority:p0", "priority:p1", "priority:p2"])  # fmt: skip
    run_ok(w, [one("Fix a", "p0")])
    assert made(w) == {
        "Fix a": sorted(["from:retro", "priority:p0", "ready-to-build", "kind/feature"])
    }


def test_c3_an_issue_sent_to_another_repository_keeps_the_default_priority_name(
    w: World,
) -> None:
    prepare(w, have=PRIO_HAVE, profile=PRIO)
    r, _ = run_ok(w, [one("Fix b", "p2", repo=FACTORY)], "--visibility", "public")
    assert made(w, FACTORY) == {"Fix b": sorted(["from:retro", "priority:p2"])}
    assert r.stderr == "" or lines_naming(r.stderr, "priority:p2")  # missing there: a warning


def test_c3_pick_ranks_an_action_by_the_profile_priority_label(w: World) -> None:
    prepare(w, have=PRIO_HAVE, profile=PRIO)
    run_ok(w, [one("Fix low", "p2"), one("Fix top", "p0")])
    assert pick_lines(w) == [f"{REPO}#100\tp0\tFix top", f"{REPO}#101\tp2\tFix low"]


# ---------------------------------- criterion 4: a type is looked up only among the type keys

STATUS_AND_PRIORITY_KEYS = [
    "ready", "in-progress", "in-review", "needs-owner", "blocked", "done", "p0", "p1", "p2", "p3",
]  # fmt: skip
TYPE_KEYS = {"bug", "feature", "chore", "incident", "debt"}


def test_c4_the_refused_keys_cover_every_status_and_priority_key_of_the_sources() -> None:
    """A future status key must be added to the literal list above (and so refused)."""
    from factory_tools import pick, repos

    root = Path(__file__).resolve().parents[2]
    default_keys = set(pick.DEFAULT_LABELS) - TYPE_KEYS
    starter_keys = set(re.findall(r"^  ([\w-]+): ", repos.STARTER.split("labels:")[1], re.M))
    doc = (root / "docs" / "profile.md").read_text(encoding="utf-8")
    doc_keys = set()
    for block in re.findall(r"^labels:\n((?:  .*\n)+)", doc, re.M):
        doc_keys |= set(re.findall(r"^  ([\w-]+): ", block, re.M))
    for keys in (default_keys, starter_keys - TYPE_KEYS, doc_keys - TYPE_KEYS):
        assert keys <= set(STATUS_AND_PRIORITY_KEYS), keys - set(STATUS_AND_PRIORITY_KEYS)
    assert "done" in starter_keys and "done" in doc_keys


@pytest.mark.parametrize("flags", [(), ("--dry-run",)], ids=["live", "dry-run"])
@pytest.mark.parametrize("profile", [None, CUSTOM_PROFILE], ids=["no-profile", "custom"])
@pytest.mark.parametrize("key", STATUS_AND_PRIORITY_KEYS)
def test_c4_a_type_that_is_a_status_or_priority_key_is_a_usage_error(
    w: World, key: str, profile: str | None, flags: tuple[str, ...]
) -> None:
    if profile is not None:
        prepare(w, profile=profile)
    rep = fresh_report(w)
    before = rep.read_text(encoding="utf-8")
    c = [one("Fix k01"), one("Fix k02", type=key), one("Fix k03")]
    r = actions(w, c, rep, *flags)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "Traceback" not in r.stderr
    assert r.stderr.startswith("retro actions:"), r.stderr
    assert "Fix k02" in r.stderr
    assert "type" in r.stderr.lower().replace("fix k02", "")
    assert w.state()["calls"] == []
    assert w.created(REPO) == [] and w.created(FACTORY) == []
    assert rep.read_text(encoding="utf-8") == before
    assert "opened " not in r.stdout and "would open" not in r.stdout


@pytest.mark.parametrize("key", ["bug", "feature", "chore", "incident", "debt"])
def test_c4_control_a_real_type_key_still_names_the_type_label(w: World, key: str) -> None:
    prepare(w, have=[*DEFAULT_REPO_LABELS, "type:debt"])
    run_ok(w, [one("Fix a", type=key)])
    assert made(w) == {"Fix a": labels_of("p1", "status:ready", f"type:{key}")}


def test_c4_control_a_profile_type_key_still_maps_to_its_label(w: World) -> None:
    profile = CUSTOM_PROFILE + "  debt: tech-debt\n"
    have = ["ready-to-build", "kind/feature", "kind/bug", "tech-debt", "priority:p1"]
    prepare(w, have=have, profile=profile)
    run_ok(w, [one("Fix a", type="bug"), one("Fix b", type="debt")])
    assert made(w) == {
        "Fix a": labels_of("p1", "ready-to-build", "kind/bug"),
        "Fix b": labels_of("p1", "ready-to-build", "tech-debt"),
    }


# ----------------------------- criterion 5: `retro collect` reads the debt label like `pick`


def test_c5_an_empty_debt_label_in_the_profile_means_the_default_name(tmp_path: Path) -> None:
    issues = [
        retro_issue(1, state="open", created="2026-09-01T00:00:00Z", labels=[DEBT]),
        retro_issue(2, state="open", created="2026-09-02T00:00:00Z", labels=["other"]),
    ]
    facts = collect(retro_world(tmp_path, issues, 'labels:\n  debt: ""\n'))
    assert over(facts) == [(1, 91)]
    assert facts["debt"]["open"] == 1


def test_c5_control_a_named_debt_label_is_used_beside_other_renamed_labels(
    tmp_path: Path,
) -> None:
    issues = [
        retro_issue(1, state="open", created="2026-09-01T00:00:00Z", labels=["tech-debt"]),
        retro_issue(2, state="open", created="2026-09-02T00:00:00Z", labels=[DEBT]),
    ]
    extra = "labels:\n  debt: tech-debt\n  ready: ready-to-build\n"
    facts = collect(retro_world(tmp_path, issues, extra))
    assert over(facts) == [(1, 91)]
    assert facts["debt"]["open"] == 1


def test_c5_control_without_a_labels_block_the_default_debt_label_applies(
    tmp_path: Path,
) -> None:
    issues = [retro_issue(1, state="open", created="2026-09-01T00:00:00Z", labels=[DEBT])]
    facts = collect(retro_world(tmp_path, issues))
    assert over(facts) == [(1, 91)]
