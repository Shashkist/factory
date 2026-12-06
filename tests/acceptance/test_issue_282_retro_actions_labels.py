"""Exam for #282: `retro actions` opens issues that carry the ready label and a type label.

`factory-tools retro actions` is run against `fake_gh_retro_labels.py` (the fake `gh` of #170 plus
labels that must exist, and the fields `pick` reads); the exam reads the labels of the issues the
fake holds, what the command prints and writes, and what `factory-tools pick` lists afterwards.

Interfaces fixed here (D86 amendment 7 should record them):

- The profile is the one `retro actions` finds at `.factory/factory.yaml` of the working
  directory (the default path of the other commands; a `--profile` option may exist, the exam does
  not use it). No file means the default names.
- Every issue opened in the run's own repository (`--repo`, any letter case) gets exactly these
  labels: `from:retro`, `priority:<p>`, the ready label (`labels.ready`, default `status:ready`)
  and one type label. An issue opened in another repository (a candidate `repo` that differs from
  `--repo`, case-insensitively) keeps exactly `from:retro` and `priority:<p>`: no ready label, no
  type label, no warning about a label (D139).
- The type label is the candidate's `type` key when it has one, else `feature`. A type name is
  looked up in the profile `labels` map (`type: bug` with `labels.bug: kind/bug` gives `kind/bug`);
  a name the map does not hold becomes `type:<name>` (`type: bug` gives `type:bug`). The default
  `feature` is `labels.feature`, default `type:feature`. `type: null` is the same as no key.
- A `type` that is present and not a string is refused like the other candidate fields (D86
  amendments 5 and 6): exit 2, `retro actions:` and the candidate's title and `type` on stderr,
  before any `gh` call (the fake records none), nothing written. Also with `--dry-run`.
- A label the target repository does not have (`gh issue create` fails with `could not add
  label: '<name>' not found`, and makes no issue) is a warning, not a failed create: the issue is
  made with the labels the repository has, exit 0, `opened` line and Actions line as usual, and
  exactly one stderr line that says `warning` and names the label (for one candidate).
- With every label present stderr stays empty.
- `docs/tools.md`, section `factory-tools retro actions`, names `labels.ready`, `labels.feature`
  and the candidate key `type` (each in backticks, as written here).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE
from test_issue_170_retro_role import FACTORY, REPO, World, facts, init

FAKE = Path(__file__).resolve().parent / "fake_gh_retro_labels.py"
VERIFY = "prs.past_limit_merges <= 1"
DEFAULT_REPO_LABELS = [
    "status:ready", "status:in-progress", "type:feature", "type:bug", "type:incident",
    "type:chore", "priority:p0", "priority:p1", "priority:p2",
]  # fmt: skip
CUSTOM_PROFILE = """\
methodology: "0.1"
verify:
  main:
    cwd: .
    run:
      - echo ok
labels:
  ready: ready-to-build
  feature: kind/feature
  bug: kind/bug
"""


def one(title: str, priority: str = "p1", **extra: Any) -> dict[str, Any]:
    return {
        "title": title, "priority": priority, "verify_by": VERIFY, "body": f"Evidence: #12 {title}",
        **extra,
    }  # fmt: skip


def labels_of(priority: str, ready: str, kind: str) -> list[str]:
    return sorted(["from:retro", f"priority:{priority}", ready, kind])


@pytest.fixture()
def w(tmp_path: Path) -> World:
    world = World(tmp_path)
    prepare(world)
    return world


def prepare(
    w: World, have: list[str] | None = None, profile: str | None = None,
    factory_have: list[str] | None = None,
) -> None:
    """The fake with labels that must exist (`have`, default all of the default names; a list
    without `from:retro`, which the tool creates), and the profile file when one is given."""
    (w.site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(FAKE)), "utf-8")
    repos = {
        REPO: {"next": 100, "labels": list(DEFAULT_REPO_LABELS if have is None else have),
               "issues": []},
        FACTORY: {"next": 100, "labels": list(
            DEFAULT_REPO_LABELS if factory_have is None else factory_have), "issues": []},
    }  # fmt: skip
    w.state_path.write_text(json.dumps({"calls": [], "repos": repos}), encoding="utf-8")
    prof = w.cwd / ".factory" / "factory.yaml"
    if profile is not None:
        prof.parent.mkdir(parents=True, exist_ok=True)
        prof.write_text(profile, encoding="utf-8", newline="\n")


def fresh_report(w: World) -> Path:
    r = init(w, facts())
    assert r.returncode == 0, r.stderr
    return w.retros / "2026-12-01.md"


def actions(
    w: World, c: list[dict[str, Any]], rep: Path, *extra: str
) -> subprocess.CompletedProcess[str]:
    path = w.write_json("cands.json", c)
    args = ("--repo", REPO, "--candidates", str(path), "--report", str(rep))
    return w.tool("actions", *args, *extra)


def run_ok(
    w: World, c: list[dict[str, Any]], *extra: str
) -> tuple[subprocess.CompletedProcess[str], Path]:
    rep = fresh_report(w)
    r = actions(w, c, rep, *extra)
    assert r.returncode == 0, (r.stdout, r.stderr)
    return r, rep


def made(w: World, repo: str = REPO) -> dict[str, list[str]]:
    """Title -> sorted labels of the issues the run opened in the repository."""
    return {i["title"]: sorted(i["labels"]) for i in w.created(repo)}


def lines_naming(stderr: str, label: str) -> list[str]:
    return [ln for ln in stderr.splitlines() if label in ln]


def pick_lines(w: World, *extra: str) -> list[str]:
    e = env(
        {
            "FAKE_GH_STATE": str(w.state_path),
            "HOME": str(w.base),
            "USERPROFILE": str(w.base),
            "LF_PROGRESS_FILE": str(w.base / "progress.jsonl"),
        }
    )
    e["PYTHONPATH"] = str(w.site) + os.pathsep + e["PYTHONPATH"]
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "pick", "--repo", REPO, *extra],
        cwd=w.cwd, env=e, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 0, (r.stdout, r.stderr)
    return r.stdout.splitlines()


# ------------------------------------------- criterion 1: the ready label and a type label


def test_c1_every_opened_issue_carries_the_ready_label_and_the_default_type_label(
    w: World,
) -> None:
    c = [one("Fix a", "p0"), one("Fix b", "p1"), one("Fix c", "p2")]
    run_ok(w, c)
    assert made(w) == {
        "Fix a": labels_of("p0", "status:ready", "type:feature"),
        "Fix b": labels_of("p1", "status:ready", "type:feature"),
        "Fix c": labels_of("p2", "status:ready", "type:feature"),
    }


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("bug", "type:bug"),
        ("incident", "type:incident"),
        ("feature", "type:feature"),
        ("chore", "type:chore"),
    ],
)
def test_c1_a_candidate_type_names_the_type_label(w: World, kind: str, label: str) -> None:
    run_ok(w, [one("Fix a", type=kind)])
    assert made(w) == {"Fix a": labels_of("p1", "status:ready", label)}


def test_c1_a_candidate_type_that_is_null_is_the_default(w: World) -> None:
    run_ok(w, [one("Fix a", type=None)])
    assert made(w) == {"Fix a": labels_of("p1", "status:ready", "type:feature")}


def test_c1_the_labels_are_on_the_create_call_itself(w: World) -> None:
    run_ok(w, [one("Fix a", type="bug")])
    [call] = [x for x in w.state()["calls"] if x[:2] == ["issue", "create"]]
    given = [call[i + 1] for i, a in enumerate(call) if a == "--label"]
    assert sorted(given) == labels_of("p1", "status:ready", "type:bug")


@pytest.mark.parametrize("bad", [5, True, 1.5, ["bug"], {"name": "bug"}])
@pytest.mark.parametrize("flags", [(), ("--dry-run",)], ids=["live", "dry-run"])
def test_c1_a_type_that_is_not_a_string_is_refused_with_exit_2_before_any_gh_call(
    w: World, bad: Any, flags: tuple[str, ...]
) -> None:
    rep = fresh_report(w)
    before = rep.read_text(encoding="utf-8")
    c = [one("Fix k01"), one("Fix k02", type=bad), one("Fix k03")]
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


def test_c1_a_profile_that_renames_labels_gets_its_names(w: World) -> None:
    have = ["ready-to-build", "kind/feature", "kind/bug", "type:chore", "priority:p1"]
    prepare(w, have=have, profile=CUSTOM_PROFILE)
    c = [one("Fix a"), one("Fix b", type="bug"), one("Fix c", type="chore")]
    r, _ = run_ok(w, c)
    assert made(w) == {
        "Fix a": labels_of("p1", "ready-to-build", "kind/feature"),
        "Fix b": labels_of("p1", "ready-to-build", "kind/bug"),
        "Fix c": labels_of("p1", "ready-to-build", "type:chore"),
    }
    assert r.stderr == ""


def test_c1_a_profile_without_a_labels_block_keeps_the_default_names(w: World) -> None:
    plain = CUSTOM_PROFILE.split("labels:")[0]
    prepare(w, profile=plain)
    run_ok(w, [one("Fix a")])
    assert made(w) == {"Fix a": labels_of("p1", "status:ready", "type:feature")}


def test_c1_an_issue_sent_to_another_repository_keeps_from_retro_and_priority_only(
    w: World,
) -> None:
    c = [one("Fix a"), one("Fix b", "p2", repo=FACTORY, type="bug")]
    r, _ = run_ok(w, c, "--visibility", "public")
    assert made(w, REPO) == {"Fix a": labels_of("p1", "status:ready", "type:feature")}
    assert made(w, FACTORY) == {"Fix b": sorted(["from:retro", "priority:p2"])}
    assert r.stderr == ""


def test_c1_a_candidate_repo_that_is_the_run_repository_in_other_case_is_labelled(
    w: World,
) -> None:
    run_ok(w, [one("Fix a", repo=REPO.upper())])
    assert made(w) == {"Fix a": labels_of("p1", "status:ready", "type:feature")}


# --------------------------------------- criterion 2: a missing label is a warning, not a failure


def check_made_without(
    w: World, r: subprocess.CompletedProcess[str], rep: Path, missing: list[str]
) -> None:
    base = labels_of("p1", "status:ready", "type:feature")
    assert made(w) == {"Fix a": sorted(x for x in base if x not in missing)}
    assert [ln for ln in r.stdout.splitlines() if ln.startswith("opened ")] == [
        f"opened {REPO}#100 Fix a"
    ]
    text = rep.read_text(encoding="utf-8")
    assert re.search(r"^- #100 \(p1\) Verify by:", text, re.M), text
    assert "Watched" not in text
    assert "Traceback" not in r.stderr


def have_without(*names: str) -> list[str]:
    return [x for x in DEFAULT_REPO_LABELS if x not in names]


@pytest.mark.parametrize("missing", ["type:feature", "status:ready"])
def test_c2_a_label_the_repository_lacks_is_one_warning_line_and_the_issue_is_still_made(
    w: World, missing: str
) -> None:
    prepare(w, have=have_without(missing))
    r, rep = run_ok(w, [one("Fix a")])
    check_made_without(w, r, rep, [missing])
    [line] = lines_naming(r.stderr, missing)
    assert "warning" in line.lower(), line
    assert len(r.stderr.strip().splitlines()) == 1, r.stderr


def test_c2_each_missing_label_has_its_own_warning_line(w: World) -> None:
    prepare(w, have=have_without("status:ready", "type:feature"))
    r, rep = run_ok(w, [one("Fix a")])
    check_made_without(w, r, rep, ["status:ready", "type:feature"])
    [ready] = lines_naming(r.stderr, "status:ready")
    [kind] = lines_naming(r.stderr, "type:feature")
    assert ready != kind
    assert "warning" in ready.lower() and "warning" in kind.lower()


def test_c2_a_missing_custom_label_is_named_as_the_profile_spells_it(w: World) -> None:
    prepare(w, have=["ready-to-build", "kind/bug", "priority:p1"], profile=CUSTOM_PROFILE)
    r, _ = run_ok(w, [one("Fix a")])
    assert made(w) == {"Fix a": sorted(["from:retro", "priority:p1", "ready-to-build"])}
    [line] = lines_naming(r.stderr, "kind/feature")
    assert "warning" in line.lower()


def test_c2_several_candidates_are_all_made_when_a_label_is_missing(w: World) -> None:
    prepare(w, have=have_without("type:feature"))
    rep = fresh_report(w)
    r = actions(w, [one("Fix a"), one("Fix b"), one("Fix c")], rep)
    assert r.returncode == 0, r.stderr
    assert sorted(made(w)) == ["Fix a", "Fix b", "Fix c"]
    assert all("type:feature" not in v and "status:ready" in v for v in made(w).values())
    assert len([ln for ln in r.stdout.splitlines() if ln.startswith("opened ")]) == 3
    assert lines_naming(r.stderr, "type:feature"), r.stderr
    text = rep.read_text(encoding="utf-8")
    assert len(re.findall(r"^- #1\d\d \(p1\)", text, re.M)) == 3, text


def test_c2_with_every_label_present_stderr_stays_empty(w: World) -> None:
    r, _ = run_ok(w, [one("Fix a")])
    assert r.stderr == ""


# ------------------------------------------------ criterion 3: pick lists an opened action


def test_c3_pick_lists_the_actions_a_retro_opened_best_first(w: World) -> None:
    run_ok(w, [one("Fix low", "p2"), one("Fix top", "p0"), one("Fix mid", "p1", type="bug")])
    assert pick_lines(w) == [
        f"{REPO}#100\tp0\tFix top",
        f"{REPO}#101\tp1\tFix mid",
        f"{REPO}#102\tp2\tFix low",
    ]


def test_c3_pick_with_a_profile_that_renames_the_ready_label_lists_them(w: World) -> None:
    prepare(w, have=["ready-to-build", "kind/feature", "priority:p1"], profile=CUSTOM_PROFILE)
    run_ok(w, [one("Fix a")])
    assert pick_lines(w) == [f"{REPO}#100\tp1\tFix a"]


def test_c3_pick_lists_an_action_whose_type_label_is_missing_in_the_repository(w: World) -> None:
    prepare(w, have=have_without("type:feature"))
    run_ok(w, [one("Fix a")])
    assert pick_lines(w) == [f"{REPO}#100\tp1\tFix a"]


def test_c3_control_pick_does_not_list_a_retro_issue_that_is_not_ready(w: World) -> None:
    state = w.state()
    state["repos"][REPO]["issues"].append(
        {"number": 7, "title": "By hand", "state": "open",
         "labels": ["from:retro", "priority:p1"], "body": ""}
    )  # fmt: skip
    w.state_path.write_text(json.dumps(state), encoding="utf-8")
    assert pick_lines(w) == []


# ------------------------------------------------------------ criterion 4: docs/tools.md


def retro_actions_doc() -> str:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    m = re.search(r"^### `factory-tools retro actions`.*?(?=^### )", text, re.M | re.S)
    assert m, "no retro actions section in docs/tools.md"
    return m.group(0)


@pytest.mark.parametrize("phrase", ["`labels.ready`", "`labels.feature`", "`type`"])
def test_c4_the_docs_of_retro_actions_name_the_ready_and_type_labels(phrase: str) -> None:
    assert phrase in retro_actions_doc()
