"""Exam for #176: the tech-debt budget (inventory, aging, a share of the claims).

Spec: section 20 (retro, agenda item 7 "Tech debt"). The contract below is decision D118; the
exam checks exactly this and nothing else.

1. Debt issue. An open issue is a debt issue when it carries the debt label (profile
   `labels.debt`, default `type:debt`), or its title contains a follow-up marker `(review of #<n>)`
   or `(from #<n>)` (case-insensitive, `<n>` digits). A title such as "(from AI-DLC rule layers)"
   without `#<n>` is not a marker. The same test applies to closed issues when claims are counted.

2. Profile key `debt` (new, optional): a mapping with `every_nth_claim` (positive integer) and
   `max_age_days` (positive integer); both optional inside the mapping, defaults 5 and 21.
   Unknown keys inside `debt`, a non-mapping, a non-integer, a boolean or a value < 1 are profile
   errors (`factory-tools profile check` exits non-zero and names the path, e.g.
   `debt.every_nth_claim`). Without a `debt` key the pick budget is OFF and `pick` behaves exactly
   as before (no extra gh calls).

3. `factory-tools pick` with the budget on (the profile has `debt:`; profile path `--profile PATH`,
   read leniently like the labels: an unreadable or invalid `debt` block means budget off plus one
   `warning:` line on stderr):
   - K = claims since the last debt claim, counted across all the picked repositories: each
     repository's closed issues (`gh issue list -R <repo> --state closed --limit 50 --json ...`),
     only those with stateReason COMPLETED, all sorted newest `closedAt` first; count the
     non-debt ones until the first debt one; add the live claims (claim comments) on non-debt
     issues. If any live claim is on a debt issue, K = 0.
   - When K >= every_nth_claim - 1 the oldest (`createdAt`) ready, unclaimed, dependency-free
     debt issue moves to the front, but never before an incident p0 or a p0 issue. Everything else
     keeps the existing order (priority, then oldest).
   - When the budget puts a debt issue first, one stderr line starts `debt budget:` and names the
     issue (`owner/name#n`) and K. stdout is unchanged (`owner/name#n<TAB>pK<TAB>title`).
   - A repository whose closed list cannot be read: the budget is off for that run with a
     `warning:` on stderr; the open list is still printed and the exit code follows the existing
     rules.

4. `factory-tools retro collect`: the facts JSON gains a top-level key `debt`:
   `{"max_age_days": <profile value or 21>, "open": <count of open debt issues>,
   "over_age": [{"issue": n, "title": "...", "age_days": d}, ...]}`; `over_age` lists open debt
   issues whose age (`--today` minus the `createdAt` date, in days) is strictly greater than
   max_age_days, oldest first; titles are scrubbed like the other facts titles. This holds with
   or without a `debt` profile key.

Mutation check (wrong implementations this exam is built to catch, and the case that fails each):
  M1 counts per repository instead of across them          -> test_k_counts_across_repositories
  M2 counts every non-debt closed issue, not up to the first debt one
                                                            -> test_k_stops_at_the_last_debt_claim
  M3 counts not-planned closures / lets a not-planned debt one reset K
                                                            -> test_not_planned_closures_*
  M4 fires only at K == n-1, or hard-codes 5                -> test_budget_fires_*, test_every_nth_*
  M5 takes the debt issue that is not ready / blocked / newest
                                                            -> test_the_budget_takes_a_ready_*
  M6 puts the debt issue before the p0s                     -> test_p0_and_incident_p0_stay_ahead
  M7 ignores the title markers, or treats "(from AI-DLC ...)" as one
                                                -> test_title_marker_*, test_not_a_marker_*
  M8 ignores live claims, or a live debt claim does not reset K
                                                            -> test_live_claims_*
  M9 budget on without the key / without a valid block      -> test_budget_off_*, test_invalid_*
  M10 age with `>=`, or from timestamps instead of dates, or filtered by the retro window
                                                            -> test_retro_debt_age_*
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
from test_issue_169_retro_collect import SINCE as RETRO_SINCE
from test_issue_169_retro_collect import World as RetroWorld
from test_issue_169_retro_collect import issue as retro_issue

HERE = Path(__file__).resolve().parent
FAKE = HERE / "fake_gh_debt.py"
F = "Shashkist/factory"
LF = "Shashkist/Learning_factory"
READY = "status:ready"
DEBT = "type:debt"
PROFILE5 = 'methodology: "0.1"\ndebt:\n  every_nth_claim: 5\n  max_age_days: 21\n'


# --- builders ---


def op(title: str, labels: list[str], created: str, body: str = "") -> dict[str, Any]:
    return {"title": title, "labels": labels, "created": created, "body": body, "state": "open"}


KINDS = {
    "n": ("Shipped feature", ["status:done"], "COMPLETED"),
    "d": ("Shipped debt item", [DEBT, "status:done"], "COMPLETED"),
    "m": ("Shipped follow-ups (from #350)", ["status:done"], "COMPLETED"),
    "r": ("Shipped nits (review of #346)", ["status:done"], "COMPLETED"),
    "a": ("Shipped idea (from AI-DLC rule layers)", ["status:done"], "COMPLETED"),
    "x": ("Dropped feature", ["status:wontfix"], "NOT_PLANNED"),
    "xd": ("Dropped debt item", [DEBT, "status:wontfix"], "NOT_PLANNED"),
}


def done(kind: str, closed: str) -> dict[str, Any]:
    title, labels, reason = KINDS[kind]
    return {
        "title": title,
        "labels": labels,
        "created": "2026-10-01T00:00:00Z",
        "closed": closed,
        "reason": reason,
        "body": "",
        "state": "closed",
    }


def hist(kinds: str, start: int = 201) -> dict[str, dict[str, Any]]:
    """Closed issues, newest closed first as listed. Their numbers RISE with age, so the list a
    fake returns (newest number first) is the reverse of the closing order."""
    out = {}
    for i, k in enumerate(kinds.split()):
        out[str(start + i)] = done(k, f"2026-11-{28 - i:02d}T12:00:00Z")
    return out


def std(p0: bool = False) -> dict[str, dict[str, Any]]:
    d = {
        "13": op("Normal p1 older", [READY, "priority:p1"], "2026-11-03T00:00:00Z"),
        "14": op("Normal p1 newer", [READY, "priority:p1"], "2026-11-08T00:00:00Z"),
        "15": op("Normal p2", [READY, "priority:p2"], "2026-11-02T00:00:00Z"),
        "21": op("Oldest debt", [READY, DEBT, "priority:p3"], "2026-10-01T00:00:00Z"),
        "22": op("Second debt", [READY, DEBT, "priority:p1"], "2026-10-10T00:00:00Z"),
        "23": op("Marker debt (review of #346)", [READY, "priority:p2"], "2026-10-20T00:00:00Z"),
        "30": op("No priority", [READY], "2026-09-01T00:00:00Z"),
    }
    if p0:
        d["11"] = op("Incident", [READY, "priority:p0", "type:incident"], "2026-11-12T00:00:00Z")
        d["12"] = op("Plain p0", [READY, "priority:p0"], "2026-11-05T00:00:00Z")
    return d


NORMAL = ["22", "13", "14", "23", "15", "21", "30"]
FRONT = ["21"] + [n for n in NORMAL if n != "21"]


def live_claim(title: str, labels: list[str], n: int, repo: str = F) -> dict[str, Any]:
    return {
        "title": title,
        "labels": labels + ["status:in-progress"],
        "created": "2026-11-15T00:00:00Z",
        "body": "",
        "state": "open",
        "comments": [
            {
                "id": 900 + n,
                "body": claim_body("sess-" + str(n), f"f/{n}-x"),
                "url": f"https://github.com/{repo}/issues/{n}#issuecomment-{900 + n}",
            }
        ],
    }


class World:
    def __init__(self, base: Path, repos: dict[str, dict[str, dict[str, Any]]]) -> None:
        self.base = base
        base.mkdir(parents=True, exist_ok=True)
        self.state_path = base / "state.json"
        (base / "home").mkdir()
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

    def profile(self, text: str) -> str:
        p = self.base / "profile.yaml"
        p.write_text(text, encoding="utf-8")
        return str(p)

    def fail_closed(self, repo: str) -> None:
        s = json.loads(self.state_path.read_text(encoding="utf-8"))
        s["repos"][repo]["fail_closed"] = True
        self.state_path.write_text(json.dumps(s), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        calls: list[list[str]] = json.loads(self.state_path.read_text(encoding="utf-8"))["calls"]
        return calls

    def pick(self, *argv: str) -> subprocess.CompletedProcess[str]:
        home = str(self.base / "home")
        e = env({"FAKE_GH_STATE": str(self.state_path), "HOME": home, "USERPROFILE": home})
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        e.pop("LF_REPOS_FILE", None)
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "pick", *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def lines(self, profile: str | None, *argv: str) -> list[str]:
        extra = ["--profile", self.profile(profile)] if profile is not None else []
        r = self.pick(*extra, *argv)
        assert r.returncode == 0, r.stderr
        return r.stdout.splitlines()


def nums(lines: list[str], repo: str = F) -> list[str]:
    out = []
    for ln in lines:
        head = ln.split("\t")[0]
        assert head.startswith(repo + "#"), ln
        out.append(head.split("#")[1])
    return out


def budget_lines(stderr: str) -> list[str]:
    return [ln for ln in stderr.splitlines() if ln.startswith("debt budget:")]


def one(tmp_path: Path, open_: dict[str, dict[str, Any]], kinds: str) -> World:
    return World(tmp_path, {F: {**open_, **hist(kinds)}})


# --- criterion 1: every 5th claim is the oldest debt issue ---


def test_the_fifth_pick_is_the_oldest_debt_issue_and_the_rest_follow_priority(
    tmp_path: Path,
) -> None:
    w = one(tmp_path, std(), "n n n n d n n n")  # K = 4
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == FRONT
    # the oldest debt issue is a p3; the younger debt issue keeps its priority place
    assert r.stdout.splitlines()[0] == f"{F}#21\tp3\tOldest debt"
    assert r.stdout.count("#21\t") == 1


def test_after_three_claims_the_order_is_the_normal_priority_order(tmp_path: Path) -> None:
    w = one(tmp_path, std(), "n n n d n n n n n")  # K = 3
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == NORMAL
    assert budget_lines(r.stderr) == []


@pytest.mark.parametrize("kinds", ["n n n n n n n d", "n n n n n n n n n n"])
def test_budget_fires_above_the_threshold_too(tmp_path: Path, kinds: str) -> None:
    w = one(tmp_path, std(), kinds)  # K = 7 and K = 10 (no debt claim at all)
    assert nums(w.lines(PROFILE5)) == FRONT


@pytest.mark.parametrize(
    "kinds,first_is_debt",
    [("n n", True), ("n", False), ("n n n n", True)],
)
def test_every_nth_claim_comes_from_the_profile(
    tmp_path: Path, kinds: str, first_is_debt: bool
) -> None:
    w = one(tmp_path, std(), kinds)
    profile = 'methodology: "0.1"\ndebt:\n  every_nth_claim: 3\n'
    assert nums(w.lines(profile)) == (FRONT if first_is_debt else NORMAL)


@pytest.mark.parametrize(
    "block", ["debt: {}\n", "debt:\n  max_age_days: 30\n", "debt:\n  every_nth_claim: 5\n"]
)
def test_every_nth_claim_defaults_to_five(tmp_path: Path, block: str) -> None:
    w = one(tmp_path, std(), "n n n n n")
    assert nums(w.lines('methodology: "0.1"\n' + block)) == FRONT
    w2 = one(tmp_path / "b", std(), "n n n n")
    assert nums(w2.lines('methodology: "0.1"\n' + block)) == FRONT
    w3 = one(tmp_path / "c", std(), "n n n d n n")
    assert nums(w3.lines('methodology: "0.1"\n' + block)) == NORMAL


def test_the_budget_picks_the_oldest_debt_issue_whatever_its_priority(tmp_path: Path) -> None:
    open_ = {
        "1": op("Younger debt p1", [READY, DEBT, "priority:p1"], "2026-10-05T00:00:00Z"),
        "2": op("Oldest debt without priority", [READY, DEBT], "2026-09-01T00:00:00Z"),
        "3": op("Normal p1", [READY, "priority:p1"], "2026-10-01T00:00:00Z"),
    }
    w = one(tmp_path, open_, "n n n n")
    lines = w.lines(PROFILE5)
    assert lines[0] == f"{F}#2\t-\tOldest debt without priority"
    assert nums(lines) == ["2", "3", "1"]  # the younger debt issue keeps its priority place


def test_the_budget_takes_a_ready_unclaimed_dependency_free_debt_issue(tmp_path: Path) -> None:
    open_ = std()
    open_["20"] = op("Debt, not ready", [DEBT, "priority:p1"], "2026-08-01T00:00:00Z")
    open_["19"] = op(
        "Debt, blocked", [READY, DEBT, "priority:p1"], "2026-08-02T00:00:00Z", "Depends on #60\n"
    )
    open_["60"] = op("The blocker", ["status:in-review"], "2026-11-01T00:00:00Z")
    w = one(tmp_path, open_, "n n n n")
    assert nums(w.lines(PROFILE5)) == FRONT


def test_p0_and_incident_p0_stay_ahead_of_the_debt_issue(tmp_path: Path) -> None:
    w = one(tmp_path, std(p0=True), "n n n n")
    assert nums(w.lines(PROFILE5)) == ["11", "12"] + FRONT
    w2 = one(tmp_path / "b", std(p0=True), "n n n d")
    assert nums(w2.lines(PROFILE5)) == ["11", "12"] + NORMAL


def test_the_budget_line_names_the_issue_and_k_and_stdout_keeps_its_format(
    tmp_path: Path,
) -> None:
    w = one(tmp_path, std(), "n n n n n n d")  # K = 6
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    found = budget_lines(r.stderr)
    assert len(found) == 1, r.stderr
    assert f"{F}#21" in found[0]
    assert re.search(r"(?<![\d#])6(?!\d)", found[0]), found[0]
    for ln in r.stdout.splitlines():
        parts = ln.split("\t")
        assert len(parts) == 3 and re.fullmatch(re.escape(F) + r"#\d+", parts[0]), ln
        assert parts[1] in ("p0", "p1", "p2", "p3", "-"), ln
    assert len(r.stdout.splitlines()) == len(NORMAL)
    # the line is not printed when the budget does not fire, and --limit keeps the debt issue
    w2 = one(tmp_path / "b", std(), "n n n d")
    assert budget_lines(w2.pick("--profile", w2.profile(PROFILE5)).stderr) == []
    assert nums(w.lines(PROFILE5, "--limit", "1")) == ["21"]


def test_the_budget_line_reports_the_k_it_used(tmp_path: Path) -> None:
    w = one(tmp_path, std(), "n n n n")  # K = 4: exactly the threshold
    found = budget_lines(w.pick("--profile", w.profile(PROFILE5)).stderr)
    assert len(found) == 1 and re.search(r"(?<![\d#])4(?!\d)", found[0]), found


def test_the_budget_does_nothing_when_there_is_no_debt_issue_to_take(tmp_path: Path) -> None:
    open_ = {k: v for k, v in std().items() if k not in ("21", "22", "23")}
    w = one(tmp_path, open_, "n n n n n n")
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == ["13", "14", "15", "30"]
    assert budget_lines(r.stderr) == []


# --- K: what counts as a claim ---


def test_k_stops_at_the_last_debt_claim(tmp_path: Path) -> None:
    # one non-debt closure since the last debt one: K = 1, whatever came before it
    w = one(tmp_path, std(), "n d n n n n n n n n")
    assert nums(w.lines(PROFILE5)) == NORMAL


def test_not_planned_closures_are_not_claims(tmp_path: Path) -> None:
    # the dropped ones are skipped: K = 4, K = 5, and K = 3 (counting them would give 6)
    w = one(tmp_path, std(), "n x x n x n n")
    assert nums(w.lines(PROFILE5)) == FRONT  # n n n n = 4
    w2 = one(tmp_path / "b", std(), "n x x n x n x x x n n")
    assert nums(w2.lines(PROFILE5)) == FRONT  # n n n n n = 5
    w3 = one(tmp_path / "c", std(), "n x x n x n d n n n n")
    assert nums(w3.lines(PROFILE5)) == NORMAL  # n n n = 3


def test_a_not_planned_debt_closure_does_not_reset_k(tmp_path: Path) -> None:
    w = one(tmp_path, std(), "n n xd n n")
    assert nums(w.lines(PROFILE5)) == FRONT  # K = 4: the dropped debt one is skipped


def test_k_counts_across_repositories(tmp_path: Path) -> None:
    lf_open = {"5": op("LF oldest debt", [READY, DEBT, "priority:p2"], "2026-08-15T00:00:00Z")}
    lf_open["6"] = op("LF normal", [READY, "priority:p1"], "2026-11-01T00:00:00Z")
    lf_closed = {
        "201": done("n", "2026-12-04T10:00:00Z"),
        "202": done("n", "2026-12-03T10:00:00Z"),
        "203": done("n", "2026-12-02T10:00:00Z"),
    }
    f_closed = {"201": done("n", "2026-11-30T10:00:00Z")}
    f_open = {"7": op("F normal", [READY, "priority:p3"], "2026-11-01T00:00:00Z")}
    # 1 + 3 = 4 across the two repositories; per repository neither reaches 4
    w = World(tmp_path, {F: {**f_open, **f_closed}, LF: {**lf_open, **lf_closed}})
    assert w.lines(PROFILE5) == [
        f"{LF}#5\tp2\tLF oldest debt",
        f"{LF}#6\tp1\tLF normal",
        f"{F}#7\tp3\tF normal",
    ]
    # one fewer closure: normal order
    del lf_closed["203"]
    w2 = World(tmp_path / "b", {F: {**f_open, **f_closed}, LF: {**lf_open, **lf_closed}})
    assert [ln.split("\t")[0] for ln in w2.lines(PROFILE5)] == [
        f"{LF}#6",
        f"{LF}#5",
        f"{F}#7",
    ]


def test_k_sorts_the_closures_of_all_repositories_by_closing_time(tmp_path: Path) -> None:
    f_closed = {
        "201": done("n", "2026-12-03T10:00:00Z"),
        "202": done("d", "2026-12-02T10:00:00Z"),  # the last debt claim, in F
        "203": done("n", "2026-11-01T10:00:00Z"),
        "204": done("n", "2026-11-02T10:00:00Z"),
        "205": done("n", "2026-11-03T10:00:00Z"),
        "206": done("n", "2026-11-04T10:00:00Z"),
        "207": done("n", "2026-11-05T10:00:00Z"),
    }
    lf_closed = {str(300 + i): done("n", f"2026-11-{10 + i:02d}T10:00:00Z") for i in range(5)}
    lf_closed["399"] = done("n", "2026-12-04T10:00:00Z")
    f_open = std()
    # newest first: LF 12-04, F 12-03, then the debt claim: K = 2, in spite of 10 older ones
    w = World(tmp_path, {F: {**f_open, **f_closed}, LF: lf_closed})
    assert nums(w.lines(PROFILE5)) == NORMAL


@pytest.mark.parametrize("claimed", [1, 2, 3])
def test_live_claims_on_non_debt_issues_count(tmp_path: Path, claimed: int) -> None:
    open_ = std()
    for i in range(claimed):
        open_[str(40 + i)] = live_claim("In flight " + str(i), ["priority:p1"], 40 + i)
    w = one(tmp_path, open_, " ".join("n" * (4 - claimed)))
    # (4 - claimed) closures + claimed live claims = 4; claimed issues are not ready-listed
    assert nums(w.lines(PROFILE5)) == FRONT


def test_live_claims_do_not_count_when_there_are_too_few(tmp_path: Path) -> None:
    open_ = std()
    open_["40"] = live_claim("In flight", ["priority:p1"], 40)
    w = one(tmp_path, open_, "n n")  # 2 + 1 = 3
    assert nums(w.lines(PROFILE5)) == NORMAL


@pytest.mark.parametrize(
    "title,labels",
    [
        ("Claimed debt by label", [DEBT]),
        ("Claimed follow-ups (review of #346)", []),
        ("Claimed nits (from #350)", []),
    ],
)
def test_a_live_claim_on_a_debt_issue_resets_k(
    tmp_path: Path, title: str, labels: list[str]
) -> None:
    open_ = std()
    open_["41"] = live_claim(title, labels, 41)
    w = one(tmp_path, open_, "n n n n n n n n n")
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == NORMAL
    assert budget_lines(r.stderr) == []


def test_a_live_claim_on_a_debt_issue_wins_over_a_claim_on_another_issue(tmp_path: Path) -> None:
    open_ = std()
    open_["40"] = live_claim("In flight", ["priority:p1"], 40)
    open_["41"] = live_claim("Debt in flight", [DEBT], 41)
    w = one(tmp_path, open_, "n n n n n n")
    assert nums(w.lines(PROFILE5)) == NORMAL


# --- what is a debt issue ---


@pytest.mark.parametrize(
    "title,labels",
    [
        ("Labelled debt", [DEBT]),
        ("Merge gate follow-ups: three nits (review of #346)", []),
        ("CI: run the acceptance exam in parallel workers (from #350)", []),
        ("Upper case marker (FROM #12)", []),
        ("Mixed case (Review Of #7) in the middle", []),
    ],
)
def test_title_marker_and_label_make_a_debt_issue(
    tmp_path: Path, title: str, labels: list[str]
) -> None:
    open_ = {
        "1": op("Normal p1", [READY, "priority:p1"], "2026-10-01T00:00:00Z"),
        "2": op(title, [READY, "priority:p3", *labels], "2026-09-01T00:00:00Z"),
    }
    w = one(tmp_path, open_, "n n n n")
    assert nums(w.lines(PROFILE5)) == ["2", "1"]


@pytest.mark.parametrize(
    "title",
    [
        "Add layers (from AI-DLC rule layers)",
        "Follow-up from #5: a thing",
        "Maybe (from #)",
        "Nope (review of #abc)",
        "Broken (from #12",
        "Reviewed of #12",
    ],
)
def test_not_a_marker_is_not_a_debt_issue(tmp_path: Path, title: str) -> None:
    open_ = {
        "1": op("Normal p1", [READY, "priority:p1"], "2026-10-01T00:00:00Z"),
        "2": op(title, [READY], "2026-09-01T00:00:00Z"),
    }
    w = one(tmp_path, open_, "n n n n n n")
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == ["1", "2"]
    assert budget_lines(r.stderr) == []


def test_closed_issues_with_a_marker_title_are_debt_claims_and_other_titles_are_not(
    tmp_path: Path,
) -> None:
    for tag, kinds in [("m", "n n m n n n n"), ("r", "n n r n n n n")]:
        w = one(tmp_path / tag, std(), kinds)  # the marker one is a debt claim: K = 2
        assert nums(w.lines(PROFILE5)) == NORMAL
    w = one(tmp_path / "a", std(), "n a n n")  # "(from AI-DLC rule layers)" is a normal claim
    assert nums(w.lines(PROFILE5)) == FRONT


def test_the_debt_label_comes_from_the_profile(tmp_path: Path) -> None:
    open_ = {
        "1": op("Normal p1", [READY, "priority:p1"], "2026-10-01T00:00:00Z"),
        "2": op("Custom label", [READY, "tech-debt", "priority:p3"], "2026-09-01T00:00:00Z"),
        "3": op("Default label is not debt here", [READY, DEBT], "2026-08-01T00:00:00Z"),
    }
    profile = PROFILE5 + "labels:\n  debt: tech-debt\n"
    w = one(tmp_path, open_, "n n n n")
    assert nums(w.lines(profile)) == ["2", "1", "3"]
    # the closed ones are judged by the same label: K = 3 + the type:debt closure (a plain one
    # here) = 4, then the tech-debt closure stops the count
    closed = hist("n n n")
    closed["300"] = done("d", "2026-11-20T00:00:00Z")
    closed["301"] = {**done("n", "2026-11-19T00:00:00Z"), "labels": ["tech-debt"]}
    w2 = World(tmp_path / "b", {F: {**open_, **closed}})
    assert nums(w2.lines(profile)) == ["2", "1", "3"]


# --- the budget is off ---


def test_budget_off_without_a_debt_key_keeps_the_old_order_and_makes_no_extra_call(
    tmp_path: Path,
) -> None:
    w = one(tmp_path, std(p0=True), "n n n n n n n n n n")
    r = w.pick("--profile", w.profile('methodology: "0.1"\nlabels:\n  ready: "status:ready"\n'))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == ["11", "12", *NORMAL]
    assert budget_lines(r.stderr) == [] and "warning:" not in r.stderr
    for call in w.calls():
        assert call[:2] in (["issue", "list"], ["issue", "view"]), call
        assert "closed" not in call and "all" not in call, call


def test_budget_off_without_a_profile_file(tmp_path: Path) -> None:
    w = one(tmp_path, std(), "n n n n n n n n")
    r = w.pick()
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == NORMAL
    assert "warning:" not in r.stderr and budget_lines(r.stderr) == []
    assert all("closed" not in c for c in w.calls())


BAD_BLOCKS = [
    "debt: 5\n",
    "debt: [1, 2]\n",
    "debt: fast\n",
    "debt:\n  every_nth_claim: 0\n",
    "debt:\n  every_nth_claim: -3\n",
    "debt:\n  every_nth_claim: 2.5\n",
    'debt:\n  every_nth_claim: "5"\n',
    "debt:\n  every_nth_claim: true\n",
    "debt:\n  max_age_days: 0\n",
    "debt:\n  max_age_days: false\n",
    "debt:\n  every_nth_claim: 5\n  bogus: 1\n",
]


@pytest.mark.parametrize("block", BAD_BLOCKS)
def test_invalid_debt_block_means_budget_off_with_one_warning(tmp_path: Path, block: str) -> None:
    w = one(tmp_path, std(), "n n n n n n n n")
    r = w.pick("--profile", w.profile('methodology: "0.1"\n' + block))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == NORMAL
    warnings = [ln for ln in r.stderr.splitlines() if ln.startswith("warning:")]
    assert len(warnings) == 1 and "debt" in warnings[0].lower(), r.stderr
    assert budget_lines(r.stderr) == []


def test_an_unreadable_profile_file_is_budget_off_too(tmp_path: Path) -> None:
    w = one(tmp_path, std(), "n n n n n n n n")
    r = w.pick("--profile", w.profile("debt: [unclosed\n  - {\n"))
    assert r.returncode == 0, r.stderr
    assert nums(r.stdout.splitlines()) == NORMAL
    assert budget_lines(r.stderr) == []


def test_a_closed_list_that_cannot_be_read_turns_the_budget_off_with_a_warning(
    tmp_path: Path,
) -> None:
    f_open = std()
    lf_open = {"9": op("LF normal", [READY, "priority:p2"], "2026-11-01T00:00:00Z")}
    w = World(tmp_path, {F: {**f_open, **hist("n n n n n n")}, LF: {**lf_open, **hist("n n")}})
    w.fail_closed(LF)
    r = w.pick("--profile", w.profile(PROFILE5))
    assert r.returncode == 0, r.stderr  # the open lists were read
    assert r.stdout.splitlines() == [
        f"{F}#22\tp1\tSecond debt",
        f"{F}#13\tp1\tNormal p1 older",
        f"{F}#14\tp1\tNormal p1 newer",
        f"{F}#23\tp2\tMarker debt (review of #346)",
        f"{LF}#9\tp2\tLF normal",
        f"{F}#15\tp2\tNormal p2",
        f"{F}#21\tp3\tOldest debt",
        f"{F}#30\t-\tNo priority",
    ]
    warnings = [ln for ln in r.stderr.splitlines() if ln.startswith("warning:")]
    assert warnings and any(LF in ln for ln in warnings), r.stderr
    assert budget_lines(r.stderr) == []


def test_the_closed_lists_are_read_with_gh_issue_list_and_nothing_is_written(
    tmp_path: Path,
) -> None:
    w = World(tmp_path, {F: {**std(), **hist("n n n n")}, LF: {**hist("n n")}})
    assert w.pick("--profile", w.profile(PROFILE5)).returncode == 0
    closed_reads = []
    for call in w.calls():
        assert call[:2] in (["issue", "list"], ["issue", "view"]), call
        assert "-R" in call, call
        if call[:2] == ["issue", "list"] and "closed" in call:
            closed_reads.append(call[call.index("-R") + 1])
            assert call[call.index("--state") + 1] == "closed", call
            assert call[call.index("--limit") + 1] == "50", call
    assert sorted(closed_reads) == sorted([F, LF])


# --- criterion 2: the retro facts ---


TODAY = "2026-12-01"


def retro_world(base: Path, issues: list[dict[str, Any]], profile_extra: str = "") -> RetroWorld:
    w = RetroWorld(base)
    prof = w.cwd / ".factory" / "factory.yaml"
    prof.write_text(prof.read_text(encoding="utf-8") + profile_extra, encoding="utf-8")
    w.set_repo(issues, [], [], {})
    return w


def collect(w: RetroWorld, today: str = TODAY) -> dict[str, Any]:
    r = w.run("--since", RETRO_SINCE, "--today", today, "--out", str(w.out / today))
    assert r.returncode == 0, r.stdout + r.stderr
    data: dict[str, Any] = json.loads((w.out / today / "retro-facts.json").read_text("utf-8"))
    return data


def debt_issue(n: int, created: str, title: str | None = None, **kw: Any) -> dict[str, Any]:
    return retro_issue(n, state="open", created=created, labels=[DEBT], title=title, **kw)


def over(facts: dict[str, Any]) -> list[tuple[int, int]]:
    return [(i["issue"], i["age_days"]) for i in facts["debt"]["over_age"]]


def test_retro_facts_hold_the_debt_block_with_its_keys(tmp_path: Path) -> None:
    w = retro_world(tmp_path, [debt_issue(7, "2026-10-01T10:00:00Z", "Old nit")])
    facts = collect(w)
    assert set(facts["debt"]) == {"max_age_days", "open", "over_age"}
    assert facts["debt"]["max_age_days"] == 21 and facts["debt"]["open"] == 1
    assert facts["debt"]["over_age"] == [{"issue": 7, "title": "Old nit", "age_days": 61}]
    assert not isinstance(facts["debt"]["open"], bool)


def test_retro_debt_block_exists_and_is_empty_without_debt_issues(tmp_path: Path) -> None:
    issues = [retro_issue(1, state="open", created="2026-09-01T00:00:00Z", labels=["x"])]
    facts = collect(retro_world(tmp_path, issues))
    assert facts["debt"] == {"max_age_days": 21, "open": 0, "over_age": []}


def test_retro_debt_older_than_the_limit_is_listed_oldest_first(tmp_path: Path) -> None:
    issues = [
        debt_issue(3, "2026-10-20T00:00:00Z", "Middle"),
        debt_issue(2, "2026-11-25T00:00:00Z", "Fresh"),
        debt_issue(5, "2026-09-02T00:00:00Z", "Oldest (from #350)"),
        retro_issue(6, state="open", created="2026-08-01T00:00:00Z", title="Old but not debt"),
        retro_issue(
            8, state="closed", created="2026-08-01T00:00:00Z", closed="2026-11-25T00:00:00Z",
            labels=[DEBT], title="Old debt, closed",
        ),
        retro_issue(9, state="open", created="2026-08-02T00:00:00Z", title="X (from #12)"),
        retro_issue(
            10, state="open", created="2026-08-03T00:00:00Z", title="Layers (from AI-DLC rules)"
        ),
        retro_issue(11, state="open", created="2026-08-04T00:00:00Z", title="N (REVIEW OF #3)"),
    ]  # fmt: skip
    facts = collect(retro_world(tmp_path, issues))
    assert over(facts) == [(9, 121), (11, 119), (5, 90), (3, 42)]
    assert facts["debt"]["open"] == 5  # 9, 11, 5, 3, 2: open debt issues only
    assert {i["issue"]: i["title"] for i in facts["debt"]["over_age"]}[9] == "X (from #12)"


def test_retro_debt_age_is_strictly_greater_than_the_limit_and_time_passes(
    tmp_path: Path,
) -> None:
    # created 2026-11-10 23:59 UTC; "today" is 21 days later by date, then 22
    issues = [debt_issue(4, "2026-11-10T23:59:00Z", "Borderline")]
    w = retro_world(tmp_path, issues)
    assert collect(w, "2026-12-01")["debt"]["over_age"] == []
    assert collect(w, "2026-12-01")["debt"]["open"] == 1
    assert over(collect(w, "2026-12-02")) == [(4, 22)]
    assert over(collect(w, "2026-12-20")) == [(4, 40)]
    assert collect(w, "2026-11-30")["debt"]["over_age"] == []


def test_retro_debt_age_counts_calendar_days_not_elapsed_hours(tmp_path: Path) -> None:
    issues = [debt_issue(4, "2026-11-09T00:00:00Z"), debt_issue(5, "2026-11-09T23:59:59Z")]
    w = retro_world(tmp_path, issues)
    assert over(collect(w, "2026-12-01")) == [(4, 22), (5, 22)]
    assert over(collect(w, "2026-11-30")) == []  # 21 days for both


def test_retro_debt_max_age_days_comes_from_the_profile(tmp_path: Path) -> None:
    issues = [debt_issue(1, "2026-11-20T00:00:00Z"), debt_issue(2, "2026-11-28T00:00:00Z")]
    w = retro_world(tmp_path, issues, "debt:\n  every_nth_claim: 4\n  max_age_days: 7\n")
    facts = collect(w)
    assert facts["debt"]["max_age_days"] == 7
    assert over(facts) == [(1, 11)]  # 2 is 3 days old
    w2 = retro_world(tmp_path / "b", issues, "debt:\n  every_nth_claim: 4\n")
    facts2 = collect(w2)
    assert facts2["debt"]["max_age_days"] == 21 and facts2["debt"]["over_age"] == []
    w3 = retro_world(tmp_path / "c", issues, "debt:\n  max_age_days: 10\n")
    assert over(collect(w3)) == [(1, 11)]


def test_retro_debt_ignores_the_retro_window(tmp_path: Path) -> None:
    # created before `since` (2026-11-20) and still open: it is in the inventory
    issues = [debt_issue(1, "2026-06-01T00:00:00Z", "Ancient")]
    facts = collect(retro_world(tmp_path, issues))
    assert over(facts) == [(1, 183)] and facts["debt"]["open"] == 1


def test_retro_debt_label_comes_from_the_profile(tmp_path: Path) -> None:
    issues = [
        retro_issue(1, state="open", created="2026-09-01T00:00:00Z", labels=["tech-debt"]),
        retro_issue(2, state="open", created="2026-09-02T00:00:00Z", labels=[DEBT]),
    ]
    w = retro_world(tmp_path, issues, "labels:\n  debt: tech-debt\n")
    assert over(collect(w)) == [(1, 91)]
    assert collect(w)["debt"]["open"] == 1


def test_retro_debt_titles_are_scrubbed(tmp_path: Path) -> None:
    mail = "dev.person" + "@" + "example.com"
    token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
    issues = [debt_issue(1, "2026-09-01T00:00:00Z", f"Fix for {mail} with {token}")]
    w = retro_world(tmp_path, issues)
    facts = collect(w)
    text = (w.out / TODAY / "retro-facts.json").read_text("utf-8")
    assert mail not in text and token not in text
    assert len(facts["debt"]["over_age"]) == 1
    assert facts["debt"]["over_age"][0]["title"].startswith("Fix for ")


# --- the profile: `factory-tools profile check` ---


def check(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    p = tmp_path / "factory.yaml"
    p.write_text('methodology: "0.1"\n' + text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "profile", "check", str(p)],
        cwd=ROOT,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.parametrize(
    "block",
    [
        "debt:\n  every_nth_claim: 5\n  max_age_days: 21\n",
        "debt: {}\n",
        "debt:\n  every_nth_claim: 3\n",
        "debt:\n  max_age_days: 60\n",
    ],
)
def test_profile_check_accepts_a_debt_block(tmp_path: Path, block: str) -> None:
    r = check(tmp_path, block)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize(
    "block,path",
    [
        ("debt: 5\n", "debt"),
        ("debt: [1, 2]\n", "debt"),
        ("debt:\n  every_nth_claim: 0\n", "debt.every_nth_claim"),
        ("debt:\n  every_nth_claim: -1\n", "debt.every_nth_claim"),
        ("debt:\n  every_nth_claim: 2.5\n", "debt.every_nth_claim"),
        ('debt:\n  every_nth_claim: "5"\n', "debt.every_nth_claim"),
        ("debt:\n  every_nth_claim: true\n", "debt.every_nth_claim"),
        ("debt:\n  max_age_days: 0\n", "debt.max_age_days"),
        ("debt:\n  max_age_days: 1.5\n", "debt.max_age_days"),
        ("debt:\n  max_age_days: false\n", "debt.max_age_days"),
        ("debt:\n  every_nth_claim: 5\n  bogus: 1\n", "debt.bogus"),
    ],
)
def test_profile_check_rejects_a_bad_debt_block_and_names_the_path(
    tmp_path: Path, block: str, path: str
) -> None:
    r = check(tmp_path, block)
    assert r.returncode != 0, r.stdout + r.stderr
    lines = (r.stdout + r.stderr).splitlines()
    assert any(ln.startswith(path + ":") or ln.startswith(path + " ") for ln in lines), lines
    assert all(ln.startswith("debt") for ln in lines), lines  # nothing else is blamed
    if path == "debt":  # the block itself is wrong: it must say what the block has to be
        assert any("mapping" in ln.lower() for ln in lines), lines
