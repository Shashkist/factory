"""Exam for #233: retro actions in another repository (review of #230).

Spec: section 20 (agenda item 1: the next retro checks every action it opened). D86 amendment 1
made `retro collect` read only bare `#n` action lines, so an action opened in another repository
(`Acme/client-app#12`) was never checked. This exam pins the fix.

1. `retro collect` reads `<owner>/<name>#<n> (<p>) Verify by: <metric> <op> <value>` lines under
   `## Actions` of the previous complete report and resolves the issue state in THAT repository
   (a `gh` read that names it). The action in `previous_retro.actions` carries `repo` (the
   repository as written, compared case-insensitively) next to `issue` and `state`. A bare `#n`
   action is still resolved in the repository of the report (`--repo`); its `repo` is that
   repository or absent.
2. A failed read of another repository (unknown repository, issue not found) makes that action
   `unknown`; the collect still exits 0 and the other actions are resolved.
3. `retro report init` writes an action of another repository under item 1 as
   `<owner>/<name>#<n>`, a bare action as `#<n>`. Facts: an action dict with `repo` set.
4. DECISIONS.md holds a "D86 amendment" line naming #233 that supersedes the "skip".

Read only: `gh` reads and the repository. The malformed forms `owner#5`, `/name#5`, `owner/#5`
are not cross-repository references: no `gh` call names anything but the report's repository
for them.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import env
from test_issue_169_retro_collect import REPO, SINCE, TODAY, issue
from test_issue_170_retro_role import TITLES
from test_issue_226_retro_collect_followups import DECISIONS, FAKE, OWNER, Mini

RETROS = "docs/factory/retros"
ROOT = Path(__file__).resolve().parents[2]
OTHER = "Acme/client-app"
ODD = "my-org.x/repo.name_v2"
ODD2 = "o_1/a.b-c_d"

REPORT_HEAD = (
    "# Retro 2026-11-20\n\nstatus: complete\n\n## 1. Previous retro actions\n\n## Actions\n"
)


def report(*lines: str) -> str:
    return REPORT_HEAD + "".join(line + "\n" for line in lines)


def repo_rec(*issues: dict[str, Any]) -> dict[str, Any]:
    return {"issues": list(issues), "prs": [], "runs": [], "jobs": {}, "default_branch": "main"}


def build(base: Path, text: str, repos: dict[str, dict[str, Any]]) -> Mini:
    base.mkdir(parents=True, exist_ok=True)
    w = Mini(base)
    w.state_path.write_text(json.dumps({"calls": [], "repos": repos}), encoding="utf-8")
    w.init()
    w.commit(
        {
            ".factory/factory.yaml": w.profile_text(),
            DECISIONS: "# Decisions\n",
            OWNER: "# Owner\n",
        },
        "2026-11-15T10:00:00+00:00",
    )
    w.file(f"{RETROS}/2026-11-20.md", text)
    return w


def collected(base: Path, text: str, repos: dict[str, dict[str, Any]]) -> tuple[Mini, Any]:
    w = build(base, text, repos)
    r = w.collect()
    return w, r


def acts(w: Mini) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = w.facts()["previous_retro"]["actions"]
    return out


def of(w: Mini, repo: str, n: int) -> list[dict[str, Any]]:
    """The actions of issue n whose repository is `repo` (an absent repo is the report's)."""
    return [
        a for a in acts(w) if a["issue"] == n and str(a.get("repo") or REPO).lower() == repo.lower()
    ]


def repos_called(w: Mini) -> set[str]:
    """The repository named by every recorded gh call (-R / --repo / an api path)."""
    out: set[str] = set()
    state = json.loads(w.state_path.read_text("utf-8"))
    for c in state["calls"]:
        for i, a in enumerate(c):
            if a in ("-R", "--repo") and i + 1 < len(c):
                out.add(c[i + 1].lower())
            elif a.startswith("--repo="):
                out.add(a.split("=", 1)[1].lower())
            elif a.startswith("repos/"):
                out.add("/".join(a.split("/")[1:3]).lower())
    return out


MIXED = report(
    f"- {OTHER}#12 (p1) Verify by: ci.runs >= 0",
    "- #12 (p2) Verify by: ci.runs >= 0",
    f"- {ODD}#7 (p2) Verify by: ci.runs >= 0",
    f"- {ODD2}#8 (p3) Verify by: ci.runs >= 0",
    "- #5 (p2) Verify by: ci.runs >= 0",
)


def mixed_repos() -> dict[str, dict[str, Any]]:
    return {
        REPO: repo_rec(issue(12, state="open"), issue(5, state="closed")),
        OTHER: repo_rec(issue(12, state="closed", closed="2026-11-25T10:00:00Z")),
        ODD: repo_rec(issue(7, state="open")),
        ODD2: repo_rec(issue(8, state="closed", closed="2026-11-25T10:00:00Z")),
    }


@pytest.fixture(scope="module")
def mixed(tmp_path_factory: pytest.TempPathFactory) -> Mini:
    w, r = collected(tmp_path_factory.mktemp("mixed"), MIXED, mixed_repos())
    assert r.returncode == 0, r.stdout + r.stderr
    return w


# --- criterion 1: the action is resolved in its own repository ---


def test_an_action_of_another_repository_is_read_and_resolved_there(mixed: Mini) -> None:
    got = of(mixed, OTHER, 12)
    assert len(got) == 1, acts(mixed)
    assert str(got[0]["repo"]).lower() == OTHER.lower()
    assert got[0]["state"] == "closed"
    assert got[0]["verify_by"]["metric"] == "ci.runs"


def test_the_other_repository_is_read_with_gh(mixed: Mini) -> None:
    assert OTHER.lower() in repos_called(mixed)


def test_a_bare_action_is_still_resolved_in_the_report_repository(mixed: Mini) -> None:
    got = of(mixed, REPO, 12)
    assert len(got) == 1, acts(mixed)
    assert got[0]["state"] == "open"
    assert of(mixed, REPO, 5)[0]["state"] == "closed"


def test_the_same_number_in_two_repositories_gets_two_states(mixed: Mini) -> None:
    states = {
        (str(a.get("repo") or REPO).lower(), a["state"]) for a in acts(mixed) if a["issue"] == 12
    }
    assert states == {(REPO.lower(), "open"), (OTHER.lower(), "closed")}


def test_a_mixed_list_resolves_every_action(mixed: Mini) -> None:
    assert len(acts(mixed)) == 5
    p = mixed.facts()["previous_retro"]
    assert p["actions_open"] == 2  # REPO#12 and ODD#7
    assert p["actions_closed"] == 3  # OTHER#12, ODD2#8 and REPO#5


def test_names_with_dots_dashes_and_underscores_are_cross_repository(mixed: Mini) -> None:
    a = of(mixed, ODD, 7)
    b = of(mixed, ODD2, 8)
    assert len(a) == 1 and a[0]["state"] == "open", acts(mixed)
    assert len(b) == 1 and b[0]["state"] == "closed", acts(mixed)
    assert {ODD.lower(), ODD2.lower()} <= repos_called(mixed)


# --- criterion 2: a failed read is unknown, not a failed collect ---


def test_an_unreadable_repository_makes_its_action_unknown(tmp_path: Path) -> None:
    text = report(
        "- ghost/nowhere#3 (p1) Verify by: ci.runs >= 0",
        f"- {OTHER}#12 (p1) Verify by: ci.runs >= 0",
        "- #5 (p2) Verify by: ci.runs >= 0",
    )
    repos = {
        REPO: repo_rec(issue(5, state="closed")),
        OTHER: repo_rec(issue(12, state="closed")),
    }
    w, r = collected(tmp_path, text, repos)
    assert r.returncode == 0, r.stdout + r.stderr
    gone = of(w, "ghost/nowhere", 3)
    assert len(gone) == 1 and gone[0]["state"] == "unknown", acts(w)
    assert of(w, OTHER, 12)[0]["state"] == "closed"
    assert of(w, REPO, 5)[0]["state"] == "closed"
    p = w.facts()["previous_retro"]
    assert p["actions_open"] == 0 and p["actions_closed"] == 2


def test_an_issue_missing_in_the_other_repository_is_unknown(tmp_path: Path) -> None:
    text = report(f"- {OTHER}#99 (p1) Verify by: ci.runs >= 0", "- #5 (p2) Verify by: ci.runs >= 0")
    repos = {REPO: repo_rec(issue(5, state="open")), OTHER: repo_rec(issue(12, state="closed"))}
    w, r = collected(tmp_path, text, repos)
    assert r.returncode == 0, r.stdout + r.stderr
    assert of(w, OTHER, 99)[0]["state"] == "unknown"
    assert of(w, REPO, 5)[0]["state"] == "open"


def test_a_failed_other_repository_gives_the_same_exit_code_as_a_normal_collect(
    tmp_path: Path,
) -> None:
    ok_repos = {REPO: repo_rec(issue(5, state="open"))}
    normal, rn = collected(tmp_path / "a", report("- #5 (p2) Verify by: ci.runs >= 0"), ok_repos)
    broken, rb = collected(
        tmp_path / "b",
        report(
            "- #5 (p2) Verify by: ci.runs >= 0", "- ghost/nowhere#3 (p1) Verify by: ci.runs >= 0"
        ),
        ok_repos,
    )
    assert rn.returncode == rb.returncode == 0, (rn.stderr, rb.stderr)
    assert (broken.out / "retro-facts.json").exists()
    assert (broken.out / "retro-facts.md").exists()


# --- malformed repository forms are not cross-repository ---


@pytest.mark.parametrize("bad", ["owner#5", "/name#5", "owner/#5", "a/b/c#5"])
def test_a_malformed_repository_form_is_not_cross_repository(tmp_path: Path, bad: str) -> None:
    text = report(f"- {bad} (p1) Verify by: ci.runs >= 0", "- #6 (p2) Verify by: ci.runs >= 0")
    repos = {REPO: repo_rec(issue(5, state="open"), issue(6, state="closed"))}
    w, r = collected(tmp_path, text, repos)
    assert r.returncode == 0, r.stdout + r.stderr
    assert repos_called(w) <= {REPO.lower()}, repos_called(w)
    for a in acts(w):
        assert str(a.get("repo") or REPO).lower() == REPO.lower(), a
    assert of(w, REPO, 6)[0]["state"] == "closed"


# --- no regression: a report with bare actions only ---


def test_bare_actions_only_behave_as_before(tmp_path: Path) -> None:
    text = report("- #1 (p1) Verify by: ci.runs >= 0", "- #2 (p1) Verify by: ci.runs >= 0")
    repos = {REPO: repo_rec(issue(1, state="closed"), issue(2, state="open"))}
    w, r = collected(tmp_path, text, repos)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted((a["issue"], a["state"]) for a in acts(w)) == [(1, "closed"), (2, "open")]
    assert repos_called(w) <= {REPO.lower()}


# --- criterion 3: item 1 of the next report names the repository ---


class Init:
    """A scratch folder to run `retro report init` with a facts file."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.cwd = base / "checkout"
        self.cwd.mkdir(parents=True)
        site = base / "site"
        site.mkdir()
        from test_issue_12_claims import SITECUSTOMIZE

        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        (base / "state.json").write_text(json.dumps({"calls": [], "repos": {}}), "utf-8")

    def init(self, actions: list[dict[str, Any]]) -> tuple[subprocess.CompletedProcess[str], str]:
        data = {
            "repo": REPO,
            "since": SINCE,
            "until": TODAY,
            "previous_retro": {
                "report": "2026-11-20.md",
                "actions_open": 0,
                "actions_closed": 0,
                "actions": actions,
            },
        }
        f = self.base / "facts.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        e = env(
            {
                "FAKE_GH_STATE": str(self.base / "state.json"),
                "HOME": str(self.base),
                "USERPROFILE": str(self.base),
                "LF_PROGRESS_FILE": str(self.base / "progress.jsonl"),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "factory_tools",
                "retro",
                "report",
                "init",
                "--repo",
                REPO,
                "--date",
                "2026-12-01",
                "--facts",
                str(f),
                "--dry-run",
            ],  # fmt: skip
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )
        return r, r.stdout


def act(n: int, state: str, repo: str | None = None, met: bool = False) -> dict[str, Any]:
    vb = {"metric": "ci.runs", "op": ">=", "value": 0, "current": 0, "met": met}
    a: dict[str, Any] = {"issue": n, "state": state, "verify_by": vb}
    if repo:
        a["repo"] = repo
    return a


def item1(text: str) -> list[str]:
    parts = re.split(r"^#{1,6}\s+\d\.\s.*$", text, flags=re.M)
    heads = re.findall(r"^#{1,6}\s+(\d)\.\s+(.*?)\s*$", text, flags=re.M)
    assert [h[1] for h in heads][:2] == TITLES[:2], heads
    return [ln for ln in parts[1].splitlines() if ln.strip()]


def own(lines: list[str], ref: str) -> list[str]:
    """The lines that carry the reference `ref` (not as part of a longer one)."""
    rx = re.compile(r"(?<![\w./-])" + re.escape(ref) + r"(?!\d)")
    return [ln for ln in lines if rx.search(ln)]


def test_item_1_writes_the_action_with_its_repository(tmp_path: Path) -> None:
    r, text = Init(tmp_path).init([act(12, "closed", OTHER)])
    assert r.returncode == 0, r.stderr
    lines = item1(text)
    mine = own(lines, f"{OTHER}#12")
    assert len(mine) == 1, lines
    assert "ci.runs" in mine[0] and "target:" in mine[0] and "Verify by" not in mine[0]
    # the line does not also point at the bare issue of this repository
    assert not own(lines, "#12"), lines


def test_a_bare_action_keeps_its_current_form(tmp_path: Path) -> None:
    r, text = Init(tmp_path).init([act(7, "open")])
    assert r.returncode == 0, r.stderr
    lines = item1(text)
    mine = own(lines, "#7")
    assert len(mine) == 1, lines
    assert "ci.runs" in mine[0] and "target:" in mine[0]
    assert not re.search(r"\w+/[\w.-]+#7", mine[0])


def test_a_mixed_item_1_keeps_each_line_on_its_own_issue(tmp_path: Path) -> None:
    r, text = Init(tmp_path).init(
        [act(12, "closed", OTHER), act(12, "open"), act(8, "closed", ODD2, met=True)]
    )
    assert r.returncode == 0, r.stderr
    lines = item1(text)
    assert len(own(lines, f"{OTHER}#12")) == 1, lines
    assert len(own(lines, f"{ODD2}#8")) == 1, lines
    bare = own(lines, "#12")
    assert len(bare) == 1 and OTHER not in bare[0], lines
    assert len(lines) == 3, lines


# --- criterion 4: the decision record ---


def test_decisions_hold_an_amendment_of_d86_that_names_233_and_the_skip() -> None:
    text = (ROOT / "docs" / "factory" / "DECISIONS.md").read_text(encoding="utf-8")
    hits = [
        ln for ln in text.splitlines() if re.search(r"D86 amendment", ln, re.I) and "#233" in ln
    ]
    assert hits, "no 'D86 amendment' line names #233"
    assert any(re.search(r"supersed|replac", ln, re.I) and "skip" in ln.lower() for ln in hits), (
        hits
    )
