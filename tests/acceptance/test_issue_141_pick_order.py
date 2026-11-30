"""Issue #141: new claims come from the pick order; the resume list holds in-flight work only.

Contract chosen for `factory-tools pick` (run here as `python -m factory_tools pick ...`):
  scope     the repositories are the ones named with `--repo owner/name` (repeatable), else
            every entry of the running checkout's `docs/factory/repos.yaml` (relative to the
            working directory, the file `status` reads). Every `gh` call names its repository
            with -R, so no lookup of the current repository is needed.
  label     the ready label is `labels.ready` of the profile (`--profile PATH`, default
            `.factory/factory.yaml` in the working directory), `status:ready` when the profile
            or the key is absent.
  candidates  open issues carrying the ready label, except: claimed ones (a live claim comment
            in the format of `factory-tools claim`, found as `status` finds it), and ones with
            an open dependency. A dependency is a line starting `Depends on` in the issue body:
            `#n` (same repository) or `owner/name#n` (another one); `Depends on none` is none;
            prose such as "no longer depends on #3" is not one. A closed dependency does not
            block.
  order     incident p0 (labels priority:p0 and type:incident), then p0, p1, p2, p3, then
            issues without a priority label; oldest `createdAt` first within a priority.
  output    one line per issue on stdout, best first: `owner/name#n<TAB>pK<TAB>title`, where pK
            is p0 .. p3 (an incident is p0 too) or `-` without a priority label. Nothing else
            on stdout. No candidate: empty stdout, exit 0.
  --limit N print only the first N lines (default: all).
  exit      0 when every repository was read (even with no candidate); 1 when a repository
            could not be read: it is named on stderr and the others are still printed; 2 for
            bad arguments (argparse).
  read-only only `gh issue list` and `gh issue view`, each with -R.
The skill file is `plugin/skills/factory/SKILL.md`; its rules are looked up by robust
case-insensitive patterns inside the section of step 0 and of step 3, never whole sentences.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE, claim_body

FAKE = Path(__file__).resolve().parent / "fake_gh_pick.py"
SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"
F = "Shashkist/factory"
LF = "Shashkist/Learning_factory"
READY = "status:ready"


def issue(
    title: str,
    labels: list[str],
    created: str = "2026-11-10T00:00:00Z",
    body: str = "",
    state: str = "open",
    comments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "title": title,
        "labels": labels,
        "created": created,
        "body": body,
        "state": state,
        "comments": comments or [],
    }


class World:
    def __init__(self, base: Path, repos: dict[str, dict[str, dict[str, Any]]]) -> None:
        self.base = base
        self.state_path = base / "state.json"
        self.home = base / "home"
        self.home.mkdir()
        self.cwd = base / "work"
        (self.cwd / "docs" / "factory").mkdir(parents=True)
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        self.state_path.write_text(
            json.dumps({"calls": [], "repos": {r: {"issues": i} for r, i in repos.items()}}),
            encoding="utf-8",
        )
        (self.cwd / "docs" / "factory" / "repos.yaml").write_text(
            "".join("- repo: " + r + "\n" for r in repos), encoding="utf-8"
        )

    def calls(self) -> list[list[str]]:
        calls: list[list[str]] = json.loads(self.state_path.read_text(encoding="utf-8"))["calls"]
        return calls

    def pick(self, *argv: str) -> subprocess.CompletedProcess[str]:
        e = env(
            {
                "FAKE_GH_STATE": str(self.state_path),
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e.pop("LF_REPOS_FILE", None)
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "pick", *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def lines(self, *argv: str) -> list[str]:
        r = self.pick(*argv)
        assert r.returncode == 0, r.stderr
        return r.stdout.splitlines()


def ids(lines: list[str]) -> list[str]:
    return [ln.split("\t")[0] for ln in lines]


def make(tmp_path: Path, f: dict[str, dict[str, Any]], lf: dict[str, dict[str, Any]]) -> World:
    return World(tmp_path, {F: f, LF: lf})


# --- criterion 2: `factory-tools pick` ---


def test_pick_is_a_factory_tools_command_with_repo_and_limit(tmp_path: Path) -> None:
    w = make(tmp_path, {}, {})
    r = w.pick("--help")
    assert r.returncode == 0, r.stderr
    assert "--repo" in r.stdout and "--limit" in r.stdout
    top = subprocess.run(
        [sys.executable, "-m", "factory_tools", "--help"],
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "pick" in top.stdout


def test_pick_orders_incident_then_p0_p1_p2_p3_then_unlabelled_across_repositories(
    tmp_path: Path,
) -> None:
    w = make(
        tmp_path,
        {
            "1": issue("F p2", [READY, "priority:p2"]),
            "2": issue("F p0 incident", [READY, "priority:p0", "type:incident"]),
            "3": issue("F none", [READY]),
            "4": issue("F p1", [READY, "priority:p1"]),
        },
        {
            "1": issue("LF p3", [READY, "priority:p3"]),
            "2": issue("LF p0", [READY, "priority:p0"]),
            "3": issue("LF p1", [READY, "priority:p1"]),
        },
    )
    assert ids(w.lines()) == [
        F + "#2",
        LF + "#2",
        F + "#4",
        LF + "#3",
        F + "#1",
        LF + "#1",
        F + "#3",
    ]


def test_pick_orders_oldest_first_within_a_priority(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {
            "1": issue("newer", [READY, "priority:p1"], created="2026-11-20T00:00:00Z"),
            "2": issue("oldest", [READY, "priority:p1"], created="2026-11-01T00:00:00Z"),
        },
        {"1": issue("middle", [READY, "priority:p1"], created="2026-11-10T00:00:00Z")},
    )
    assert ids(w.lines()) == [F + "#2", LF + "#1", F + "#1"]


def test_pick_prints_repository_number_priority_and_title_tab_separated(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {"7": issue("Seven: a title", [READY, "priority:p1"])},
        {
            "9": issue("Nine", [READY, "priority:p0", "type:incident"]),
            "8": issue("Eight", [READY]),
        },
    )
    r = w.pick()
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        LF + "#9\tp0\tNine",
        F + "#7\tp1\tSeven: a title",
        LF + "#8\t-\tEight",
    ]


def test_pick_lists_only_open_issues_with_the_ready_label(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {
            "1": issue("ready", [READY, "priority:p1"]),
            "2": issue("in progress, no ready", ["status:in-progress", "priority:p1"]),
            "3": issue("needs owner", ["status:needs-owner", "priority:p0"]),
            "4": issue("closed", [READY, "priority:p1"], state="closed"),
            "5": issue("done", ["status:done", "priority:p1"]),
        },
        {},
    )
    assert ids(w.lines()) == [F + "#1"]


def test_pick_leaves_out_claimed_issues(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {
            "1": issue(
                "claimed here",
                [READY, "status:in-progress", "priority:p0"],
                comments=[
                    {
                        "id": 11,
                        "body": claim_body("sess-a", "f/1-x"),
                        "url": "https://github.com/" + F + "/issues/1#issuecomment-11",
                    }
                ],
            ),
            "2": issue("free", [READY, "priority:p1"]),
        },
        {
            "1": issue(
                "claimed there",
                [READY, "status:in-progress", "priority:p0"],
                comments=[
                    {
                        "id": 12,
                        "body": claim_body("sess-b", "f/1-y"),
                        "url": "https://github.com/" + LF + "/issues/1#issuecomment-12",
                    }
                ],
            ),
            "2": issue("free too", [READY, "priority:p2"]),
        },
    )
    assert ids(w.lines()) == [F + "#2", LF + "#2"]


def test_pick_leaves_out_an_issue_with_an_open_dependency_and_keeps_a_closed_one(
    tmp_path: Path,
) -> None:
    w = make(
        tmp_path,
        {
            "1": issue("open dep", [READY, "priority:p0"], body="Some text.\n\nDepends on #3\n"),
            "2": issue("closed dep", [READY, "priority:p1"], body="Depends on #4"),
            "3": issue("the open dependency", ["status:in-review"]),
            "4": issue("the closed dependency", ["status:done"], state="closed"),
            "5": issue("no dep", [READY, "priority:p2"], body="Depends on none"),
            "6": issue("prose", [READY, "priority:p3"], body="It no longer depends on #3."),
        },
        {},
    )
    assert ids(w.lines()) == [F + "#2", F + "#5", F + "#6"]


def test_pick_honours_a_dependency_in_another_repository(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {
            "1": issue("waits for LF", [READY, "priority:p0"], body="Depends on " + LF + "#1"),
            "2": issue("LF dep closed", [READY, "priority:p1"], body="Depends on " + LF + "#2"),
        },
        {
            "1": issue("LF open dependency", ["status:in-review"]),
            "2": issue("LF closed dependency", ["status:done"], state="closed"),
        },
    )
    assert ids(w.lines()) == [F + "#2"]


def test_pick_limit_prints_the_top_items_only(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {str(n): issue("F" + str(n), [READY, "priority:p" + str(n % 4)]) for n in range(1, 7)},
        {},
    )
    everything = w.lines()
    assert len(everything) == 6
    assert w.lines("--limit", "2") == everything[:2]
    assert w.lines("--limit", "100") == everything


def test_pick_repo_flag_limits_the_scope_and_repeats(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {"1": issue("F", [READY, "priority:p1"])},
        {"1": issue("LF", [READY, "priority:p2"])},
    )
    assert ids(w.lines("--repo", LF)) == [LF + "#1"]
    assert ids(w.lines("--repo", F, "--repo", LF)) == [F + "#1", LF + "#1"]


def test_pick_reads_the_ready_label_name_from_the_profile(tmp_path: Path) -> None:
    w = make(
        tmp_path,
        {
            "1": issue("custom ready", ["go-ahead", "priority:p1"]),
            "2": issue("default ready", [READY, "priority:p0"]),
        },
        {},
    )
    profile = w.base / "profile.yaml"
    profile.write_text('methodology: {}\nlabels:\n  ready: "go-ahead"\n', encoding="utf-8")
    assert ids(w.lines("--profile", str(profile))) == [F + "#1"]
    # Without a profile the default name applies.
    assert ids(w.lines()) == [F + "#2"]


def test_pick_with_nothing_ready_prints_nothing_and_exits_zero(tmp_path: Path) -> None:
    w = make(tmp_path, {"1": issue("x", ["status:done"])}, {})
    r = w.pick()
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""


def test_pick_with_an_unreadable_repository_names_it_prints_the_rest_and_exits_one(
    tmp_path: Path,
) -> None:
    w = make(tmp_path, {"1": issue("F", [READY, "priority:p1"])}, {})
    (w.cwd / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: " + F + "\n- repo: Shashkist/nowhere\n", encoding="utf-8"
    )
    r = w.pick()
    assert r.returncode == 1
    assert ids(r.stdout.splitlines()) == [F + "#1"]
    assert "Shashkist/nowhere" in r.stderr


def test_pick_only_reads_it_never_writes_to_github(tmp_path: Path) -> None:
    w = make(tmp_path, {"1": issue("F", [READY])}, {"1": issue("LF", [READY])})
    assert w.pick().returncode == 0
    calls = w.calls()
    assert calls, "pick made no gh call"
    for call in calls:
        assert call[:2] in (["issue", "list"], ["issue", "view"]), call
        assert "-R" in call or "--repo" in call, call


# --- criteria 1 and 3: the skill text ---


def section(heading: str) -> str:
    assert SKILL.is_file(), "missing plugin/skills/factory/SKILL.md"
    text = SKILL.read_text(encoding="utf-8")
    m = re.search(rf"^## {heading}.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, f"no section starting '## {heading}' in the skill"
    return m.group(0)


STEPS = [("0", "0 -"), ("3", "3 -")]


@pytest.mark.parametrize("step,heading", STEPS)
def test_skill_says_new_claims_come_from_the_pick_order_only(step: str, heading: str) -> None:
    s = section(heading)
    assert re.search(r"factory-tools pick", s), f"step {step} does not name `factory-tools pick`"
    assert re.search(r"pick order", s, re.IGNORECASE), f"step {step} does not say 'pick order'"
    assert re.search(
        r"claims?[^.\n]{0,80}\bonly\b|\bonly\b[^.\n]{0,80}pick order",
        s,
        re.IGNORECASE,
    ), f"step {step} does not say that new claims come from the pick order only"


@pytest.mark.parametrize("step,heading", STEPS)
def test_skill_says_the_resume_list_holds_in_flight_work_only(step: str, heading: str) -> None:
    s = section(heading)
    assert re.search(r"resume list", s, re.IGNORECASE), f"step {step} does not name the resume list"
    assert re.search(r"in[- ]flight", s, re.IGNORECASE), f"step {step} lacks 'in flight'"
    assert re.search(
        r"resume list[^\n]{0,200}\bonly\b|\bonly\b[^\n]{0,200}resume list|"
        r"in[- ]flight[^\n]{0,40}\bonly\b|\bonly\b[^\n]{0,40}in[- ]flight",
        s,
        re.IGNORECASE,
    ), f"step {step} does not say the list holds in-flight work only"


def test_skill_defines_in_flight_as_an_open_pr_or_a_pushed_branch_with_a_claim_note() -> None:
    s = section("0 -")
    assert re.search(r"open (PR|pull request)", s, re.IGNORECASE)
    assert re.search(r"pushed branch", s, re.IGNORECASE)
    assert re.search(r"claim note", s, re.IGNORECASE)


def test_skill_lets_next_items_be_information_never_an_override() -> None:
    s = section("0 -") + section("3 -")
    assert re.search(r"\bnext\b[^\n]{0,200}\binformation\b", s, re.IGNORECASE), (
        "the skill does not say next items are information"
    )
    assert re.search(r"never[^\n]{0,40}override|not an override|no override", s, re.IGNORECASE), (
        "the skill does not say next items never override the pick order"
    )


def test_skill_orient_runs_pick_every_pass_and_puts_it_in_the_first_progress_event() -> None:
    s = section("0 -")
    assert re.search(r"every pass", s, re.IGNORECASE), "orient does not say 'every pass'"
    paragraphs = re.split(r"\n\s*\n|\n(?=[-*] )", s)
    hit = [
        p
        for p in paragraphs
        if re.search(r"factory-tools pick", p)
        and re.search(r"orient", p, re.IGNORECASE)
        and re.search(r"detail", p, re.IGNORECASE)
        and re.search(r"progress", p, re.IGNORECASE)
    ]
    assert hit, "orient does not put the pick result into the orient progress step's detail"
    assert any(re.search(r"skipp|visible|live page|missing", p, re.IGNORECASE) for p in hit), (
        "orient does not say a skipped pick shows on the live page"
    )
