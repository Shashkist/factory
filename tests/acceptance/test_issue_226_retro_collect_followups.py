"""Exam for #226: `factory-tools retro collect`, the follow-ups of the review of #224 (#169).

Spec: section 20 (Inputs: "the collector's numbers"). The command line, the facts and the privacy
rule are those of the #169 exam (`test_issue_169_retro_collect.py`); this file pins what the review
found missing. Read only: `gh` reads and the repository.

1. Decisions. Amendment lines are counted in the forms the real decisions files use. A line counts
   as an amendment line when it STARTS (after an optional `> ` quote marker) with one of

       **D<n> amendment      **Amendment <k> (      **Amended after

   `decisions.amendments` counts the NEW such lines (against the baseline, as in #169);
   `decisions.reverts` still counts new `Reverts: D<n>` lines only. A `Decides: #<n>` followed by a
   space or the end of line INSIDE an amendment line counts for `prs.items[].decides_lines` of PR
   <n> (once per line), as a line that starts with `Decides: #<n>` does. A `Decides:` in the
   middle of any other line does not count. A phrase such as "D1 amendment 1" in the middle of a
   line is not an amendment line.
2. The token scrubber flags everything the #169 exam's `TOKEN_RX` flags (that regular expression is
   imported from there), wherever it sits in a text, also right after a letter or a hyphen. Job
   names are such a text. `risk-assessment` is one of them (`sk-assessment` is `sk-` and ten
   letters), so it is redacted. Words `TOKEN_RX` does not flag (`risk-free`) are kept.
3. A failing `git` call gives no verdict (exit 4, a reason on stderr, nothing on stdout, nothing
   written) instead of an empty baseline: a root that is not in a git checkout, a shallow clone
   that lacks the commit before `since`, a root below the top level of its checkout (the decisions
   file is tracked under a prefix), git itself missing. Only "the path is not in that commit"
   means an empty baseline (exit 0).
4. `prs.items[].past_limit` is `review_rounds > limits.review_rounds` of the profile (default 2);
   `ci.red_runs_on_main` counts the failed runs of the repository's DEFAULT branch, read with
   `gh repo view --json defaultBranchRef` or `gh api repos/<owner/name>` (see the fake).
5. `retro due` and `retro collect --since last` agree on the date of the last retro.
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
from test_issue_12_claims import SITECUSTOMIZE
from test_issue_169_retro_collect import (
    GH_TOKEN,
    MAIL_COMMIT,
    REPO,
    SINCE,
    SK_TOKEN,
    TODAY,
    TOKEN_RX,
    note,
    pr,
    run,
    z,
)

FAKE = Path(__file__).resolve().parent / "fake_gh_retro_collect_followups.py"
DECISIONS = "docs/factory/DECISIONS.md"
OWNER = "docs/factory/OWNER.md"
PROFILE = 'methodology: "0.1"\nowner_files:\n  decisions: {d}\n  owner: {o}\n'
BASE_DECISIONS = (
    "# Decisions\n\n## D1 · first\nin force · factory · 2026-11-01 · revertible\n\n"
    "**Decision.** one.\n**Revert.** undo it.\n"
)
OLD_AMENDMENTS = (
    "**D1 amendment 1 (2026-11-10, review of #9).** older change.\n"
    "**Amendment 1 (2026-11-11, review round 1 of #80).** older change.\n"
    "> **D1 amendment (factory, 2026-11-12, review of #20).** older change.\n"
    "**Amended after the review of #30 (round 1).** older change.\n"
)
# the four forms of the real decisions files, one new line each; {n} is the PR it decides
FORMS = {
    "d_amendment": "**D1 amendment 2 (2026-11-22, review of #{n}).** Changed. "
    "Decides: #{n} round 3\n",
    "amendment_k": "**Amendment 2 (2026-11-22, review round 2 of #{n}; manager decision).** "
    "Changed. Decides: #{n} round 2\n",
    "quoted": "> **D1 amendment (factory, 2026-11-22, review of #{n}).** Changed. "
    "Decides: #{n} round 1\n",
    "amended_after": "**Amended after the review of #{n} (round 1).** Changed. "
    "Decides: #{n} round 1\n",
}
PR_OF = {"d_amendment": 300, "amendment_k": 301, "quoted": 302, "amended_after": 303}


class Mini:
    """A work folder (optionally below the top level of its git checkout) with a fake gh."""

    def __init__(self, base: Path, top: str = "work", rel: str = "", limits: str = "") -> None:
        self.base = base
        self.top = base / top
        self.cwd = self.top / rel if rel else self.top
        self.limits = limits
        self.state_path = base / "state.json"
        self.out = base / "out"
        (base / "home").mkdir(exist_ok=True)
        site = base / "site"
        site.mkdir(exist_ok=True)
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site

    def profile_text(self) -> str:
        return PROFILE.format(d=DECISIONS, o=OWNER) + self.limits

    def file(self, name: str, text: str) -> None:
        p = self.cwd / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def write_profile(self) -> None:
        self.file(".factory/factory.yaml", self.profile_text())

    def set_repo(
        self,
        issues: list[dict[str, Any]] | None = None,
        prs: list[dict[str, Any]] | None = None,
        runs: list[dict[str, Any]] | None = None,
        jobs: dict[str, list[dict[str, Any]]] | None = None,
        branch: str = "main",
    ) -> None:
        rec = {"issues": issues or [], "prs": prs or [], "runs": runs or [], "jobs": jobs or {}}
        rec["default_branch"] = branch
        state = {"calls": [], "repos": {REPO: rec}}
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def git(self, *args: str, date: str | None = None, cwd: Path | None = None) -> None:
        e = env()
        if date:
            e["GIT_AUTHOR_DATE"] = e["GIT_COMMITTER_DATE"] = date
        cmd = ["git", "-c", "user.name=Dev One", "-c", f"user.email={MAIL_COMMIT}",
               "-c", "commit.gpgsign=false", *args]  # fmt: skip
        r = subprocess.run(cmd, cwd=cwd or self.cwd, env=e, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    def init(self) -> None:
        self.top.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", cwd=self.top)

    def commit(self, files: dict[str, str], date: str) -> None:
        for name, text in files.items():
            self.file(name, text)
        self.git("add", "--", *files)
        self.git("commit", "-q", "-m", "state update", date=date)

    def run(
        self, *argv: str, extra_env: dict[str, str] | None = None, cmd: str = "collect"
    ) -> subprocess.CompletedProcess[str]:
        home = str(self.base / "home")
        e = env(
            {
                "FAKE_GH_STATE": str(self.state_path),
                "HOME": home,
                "USERPROFILE": home,
                "LF_PROGRESS_FILE": str(self.base / "progress.jsonl"),
                # a git call never finds a repository above the scratch folder
                "GIT_CEILING_DIRECTORIES": str(self.base),
                **(extra_env or {}),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "retro", cmd, "--repo", REPO, *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def collect(
        self, since: str = SINCE, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        return self.run(
            "--since", since, "--today", TODAY, "--out", str(self.out), extra_env=extra_env
        )

    def facts(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads((self.out / "retro-facts.json").read_text("utf-8"))
        return data

    def texts(self, proc: subprocess.CompletedProcess[str]) -> list[str]:
        found = [proc.stdout, proc.stderr]
        for name in ("retro-facts.json", "retro-facts.md"):
            p = self.out / name
            if p.exists():
                found.append(p.read_text("utf-8"))
        return found


def merged_pr(n: int, rounds: int = 1) -> dict[str, Any]:
    comments = [
        note(f"Review round {k}: CHANGES at a{k}", z("11-24")) for k in range(1, rounds + 1)
    ]
    return pr(n, f"f/{n}-x", z("11-25"), comments)


def decisions_world(base: Path, new_text: str, prs: list[int]) -> Mini:
    """Baseline (before SINCE) holds the old lines; the working tree adds `new_text`."""
    w = Mini(base)
    w.set_repo(prs=[merged_pr(n) for n in prs])
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text()}, "2026-11-01T00:00:00+00:00")
    w.commit({DECISIONS: BASE_DECISIONS + OLD_AMENDMENTS}, "2026-11-15T10:00:00+00:00")
    w.file(DECISIONS, BASE_DECISIONS + OLD_AMENDMENTS + new_text)
    return w


def assert_no_verdict(w: Mini, r: subprocess.CompletedProcess[str]) -> None:
    assert r.returncode == 4, (r.returncode, r.stdout, r.stderr)
    assert r.stdout.strip() == ""
    assert "no verdict" in r.stderr.lower(), r.stderr
    assert not (w.out / "retro-facts.json").exists()
    assert not (w.out / "retro-facts.md").exists()


# --- 1. decisions: the real amendment forms ---


@pytest.fixture(scope="module", params=sorted(FORMS))
def form_world(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Any:
    form: str = request.param
    n = PR_OF[form]
    w = decisions_world(tmp_path_factory.mktemp(form), FORMS[form].format(n=n), [n])
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    return form, n, w.facts()


def test_a_new_amendment_line_is_counted_in_each_real_form(form_world: Any) -> None:
    form, _, facts = form_world
    assert facts["decisions"]["amendments"] == 1, form


def test_an_amendment_line_is_not_a_new_entry_or_a_revert(form_world: Any) -> None:
    form, _, facts = form_world
    assert facts["decisions"]["new_entries"] == 0, form
    assert facts["decisions"]["reverts"] == 0, form


def test_a_decides_inside_an_amendment_line_counts_for_that_pr(form_world: Any) -> None:
    form, n, facts = form_world
    item = next(i for i in facts["prs"]["items"] if i["number"] == n)
    assert item["decides_lines"] == 1, form


@pytest.fixture(scope="module")
def mixed(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    new = (
        "".join(FORMS[f].format(n=PR_OF[f]) for f in sorted(FORMS))
        + "Per D1 amendment 1 the exam is wide. Decides: #310 round 1\n"
        + "See **D1 amendment 1** and **Amendment 2 (x)** above, and Amended after the fact.\n"
        + "Reverts: D1\n"
        + "\n## D2 · second\nin force · factory · 2026-11-22 · revertible\n\n"
        + "**Decision.** two.\n**Revert.** undo it.\n"
    )
    w = decisions_world(tmp_path_factory.mktemp("mixed"), new, [*PR_OF.values(), 310])
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    return w.facts()


def test_all_four_forms_together_are_four_amendments(mixed: dict[str, Any]) -> None:
    assert mixed["decisions"]["amendments"] == 4


def test_old_amendment_lines_of_the_baseline_are_not_new(mixed: dict[str, Any]) -> None:
    # the baseline already holds one line of each form: they are in the 4 above only if new
    assert mixed["decisions"]["amendments"] < 8


def test_reverts_and_entries_are_still_counted_beside_amendments(mixed: dict[str, Any]) -> None:
    assert mixed["decisions"]["reverts"] == 1
    assert mixed["decisions"]["new_entries"] == 1


def test_each_form_decides_its_own_pr_once(mixed: dict[str, Any]) -> None:
    by = {i["number"]: i["decides_lines"] for i in mixed["prs"]["items"]}
    assert [by[n] for n in sorted(PR_OF.values())] == [1, 1, 1, 1]


def test_a_decides_in_the_middle_of_a_plain_line_does_not_count(mixed: dict[str, Any]) -> None:
    by = {i["number"]: i["decides_lines"] for i in mixed["prs"]["items"]}
    assert by[310] == 0


def test_a_phrase_in_the_middle_of_a_line_is_not_an_amendment(mixed: dict[str, Any]) -> None:
    assert mixed["decisions"]["amendments"] == 4  # the two prose lines add nothing


# --- 2. the token scrubber ---


def scrub_world(base: Path, names: list[str]) -> tuple[Mini, subprocess.CompletedProcess[str]]:
    w = Mini(base)
    jobs = []
    for k, name in enumerate(names):
        end = f"2026-11-25T01:{(50 - k) // 1:02d}:00Z"
        jobs.append({"name": name, "conclusion": "success",
                     "startedAt": "2026-11-25T00:00:00Z", "completedAt": end})  # fmt: skip
    w.set_repo(runs=[run(1, "sha-a", "main", "success", z("11-25", "10:00"))], jobs={"1": jobs})
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: "# Decisions\n"},
             "2026-11-01T00:00:00+00:00")  # fmt: skip
    return w, w.collect()


def test_a_token_after_a_letter_or_a_hyphen_is_redacted(tmp_path: Path) -> None:
    names = ["deploy-" + SK_TOKEN, "task-" + "Zx9Cv8Bn7Mq6", "risk-assessment",
             "build-" + SK_TOKEN, "x" + SK_TOKEN]  # fmt: skip
    w, r = scrub_world(tmp_path, names)
    assert r.returncode == 0, r.stdout + r.stderr
    for t in w.texts(r):
        assert not TOKEN_RX.search(t), TOKEN_RX.search(t)
        assert SK_TOKEN[3:] not in t
        assert "Zx9Cv8Bn7Mq6" not in t


def test_risk_assessment_is_flagged_by_token_rx_so_it_is_redacted(tmp_path: Path) -> None:
    assert TOKEN_RX.search("risk-assessment")  # the shared definition of a token
    w, r = scrub_world(tmp_path, ["risk-assessment", "build"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "assessment" not in w.texts(r)[2]
    assert '"build"' in w.texts(r)[2]


def test_the_other_token_shapes_after_a_letter_are_redacted(tmp_path: Path) -> None:
    tails = ["Q1w2E3r4T5y6U7i8O9p0", "AB12CD34EF56GH78"]
    names = ["a" + "ghp_" + tails[0], "b" + "gho_" + tails[0], "c" + "ghs_" + tails[0],
             "d" + "github_pat_" + tails[0], "e" + "AKIA" + tails[1]]  # fmt: skip
    w, r = scrub_world(tmp_path, names)
    assert r.returncode == 0, r.stdout + r.stderr
    for t in w.texts(r):
        assert not TOKEN_RX.search(t), TOKEN_RX.search(t)
        assert tails[0] not in t and tails[1] not in t


def test_the_slack_shapes_after_a_hyphen_are_redacted(tmp_path: Path) -> None:
    tail = "Q1w2E3r4T5y6U7i8O9p0"
    w, r = scrub_world(tmp_path, ["a-xoxb-" + tail, "b-xoxp-" + tail, "build"])
    assert r.returncode == 0, r.stdout + r.stderr
    for t in w.texts(r):
        assert not TOKEN_RX.search(t), TOKEN_RX.search(t)
        assert tail not in t


def test_words_token_rx_does_not_flag_are_kept(tmp_path: Path) -> None:
    for word in ("risk-free", "task-list"):
        assert not TOKEN_RX.search(word)
    w, r = scrub_world(tmp_path, ["risk-free", "task-list", "build"])
    assert r.returncode == 0, r.stdout + r.stderr
    facts = w.texts(r)[2]
    for word in ("risk-free", "task-list", "build"):
        assert f'"{word}"' in facts, word
    assert "[redacted]" not in facts


def test_a_github_token_in_a_job_name_is_still_redacted(tmp_path: Path) -> None:
    w, r = scrub_world(tmp_path, ["push " + GH_TOKEN, "build"])
    assert r.returncode == 0, r.stdout + r.stderr
    for t in w.texts(r):
        assert GH_TOKEN[4:] not in t


# --- 3. a failing git call is no verdict ---


def history_world(base: Path, **kw: Any) -> Mini:
    w = Mini(base, **kw)
    w.set_repo()
    return w


def test_a_root_that_is_not_a_git_checkout_gives_no_verdict(tmp_path: Path) -> None:
    w = history_world(tmp_path)
    w.write_profile()
    w.file(DECISIONS, BASE_DECISIONS)
    r = w.collect()
    assert_no_verdict(w, r)
    assert "git" in r.stderr.lower()


def test_a_shallow_clone_without_the_baseline_commit_gives_no_verdict(tmp_path: Path) -> None:
    origin = Mini(tmp_path, top="origin")
    origin.init()
    origin.commit({".factory/factory.yaml": origin.profile_text(), DECISIONS: BASE_DECISIONS},
                  "2026-11-15T10:00:00+00:00")  # fmt: skip
    origin.commit({DECISIONS: BASE_DECISIONS + OLD_AMENDMENTS}, "2026-11-22T09:00:00+00:00")
    origin.commit({DECISIONS: BASE_DECISIONS + OLD_AMENDMENTS + "\n## D2 · b\n"},
                  "2026-11-28T09:00:00+00:00")  # fmt: skip
    clone = tmp_path / "work"
    git = ["git", "clone", "-q", "--depth", "1", origin.top.as_uri(), str(clone)]
    done = subprocess.run(git, capture_output=True, text=True, env=env())
    assert done.returncode == 0, done.stderr
    assert (clone / ".git" / "shallow").exists()
    w = history_world(tmp_path)  # points at the clone
    r = w.collect()
    assert_no_verdict(w, r)


def test_a_root_below_the_top_level_gives_no_verdict(tmp_path: Path) -> None:
    w = history_world(tmp_path, rel="sub")
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: BASE_DECISIONS},
             "2026-11-15T10:00:00+00:00")  # fmt: skip
    w.file(DECISIONS, BASE_DECISIONS + OLD_AMENDMENTS)
    assert (w.top / "sub" / DECISIONS).exists()
    r = w.collect()
    assert_no_verdict(w, r)


def test_a_missing_git_program_gives_no_verdict(tmp_path: Path) -> None:
    w = history_world(tmp_path)
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: BASE_DECISIONS},
             "2026-11-15T10:00:00+00:00")  # fmt: skip
    empty = tmp_path / "nothing-on-path"
    empty.mkdir()
    r = w.collect(extra_env={"PATH": str(empty)})
    assert_no_verdict(w, r)


def test_a_file_that_is_not_in_the_baseline_commit_is_an_empty_baseline(tmp_path: Path) -> None:
    w = history_world(tmp_path)
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text()}, "2026-11-15T10:00:00+00:00")
    w.file(DECISIONS, BASE_DECISIONS + OLD_AMENDMENTS + "\n## D2 · b\nin force\n")
    w.file(OWNER, "# Owner\n\n- [ ] **O1 (#10): first.** do it.\n")
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    f = w.facts()
    assert f["decisions"]["new_entries"] == 2
    assert f["owner"]["added"] == 1


def test_no_commit_before_since_is_an_empty_baseline_in_a_full_checkout(tmp_path: Path) -> None:
    w = history_world(tmp_path)
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: BASE_DECISIONS},
             "2026-11-25T10:00:00+00:00")  # fmt: skip
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    assert w.facts()["decisions"]["new_entries"] == 1


# --- 4. the profile's review limit, the default branch ---


def limit_world(base: Path, limits: str) -> dict[str, Any]:
    w = Mini(base, limits=limits)
    w.set_repo(prs=[merged_pr(200 + k, rounds=k) for k in (1, 2, 3, 4)])
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: "# Decisions\n"},
             "2026-11-01T00:00:00+00:00")  # fmt: skip
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    return w.facts()


@pytest.mark.parametrize(
    ("limits", "limit"),
    [
        ("limits:\n  review_rounds: 1\n", 1),
        ("limits:\n  review_rounds: 3\n", 3),
        ("limits:\n  review_rounds: 5\n", 5),
        ("", 2),
        ("limits:\n  ci_rounds: 7\n", 2),
    ],
)
def test_past_limit_follows_the_profiles_review_rounds(
    tmp_path: Path, limits: str, limit: int
) -> None:
    facts = limit_world(tmp_path, limits)
    got = {i["review_rounds"]: i["past_limit"] for i in facts["prs"]["items"]}
    assert got == {k: k > limit for k in (1, 2, 3, 4)}
    assert facts["prs"]["past_limit_merges"] == sum(1 for k in (1, 2, 3, 4) if k > limit)


def default_branch_world(base: Path, branch: str) -> dict[str, Any]:
    w = Mini(base)
    runs = [
        run(1, "a", "trunk", "failure", z("11-25", "10:00")),
        run(2, "b", "trunk", "failure", z("11-26", "10:00")),
        run(3, "c", "trunk", "success", z("11-26", "11:00")),
        run(4, "d", "main", "failure", z("11-27", "10:00")),
        run(5, "e", "f/1-x", "failure", z("11-27", "11:00")),
        run(7, "g", "main", "failure", z("11-28", "10:00")),
        run(8, "h", "main", "failure", z("11-28", "11:00")),
        run(6, "f", "trunk", "failure", z("11-10", "10:00")),  # before the window
    ]
    w.set_repo(runs=runs, branch=branch)
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: "# Decisions\n"},
             "2026-11-01T00:00:00+00:00")  # fmt: skip
    r = w.collect()
    assert r.returncode == 0, r.stdout + r.stderr
    return w.facts()


def test_red_runs_are_counted_on_the_repositorys_default_branch(tmp_path: Path) -> None:
    facts = default_branch_world(tmp_path, "trunk")
    assert facts["ci"]["red_runs_on_main"] == 2
    assert facts["ci"]["runs"] == 7


def test_a_repository_whose_default_branch_is_main_counts_main(tmp_path: Path) -> None:
    facts = default_branch_world(tmp_path, "main")
    assert facts["ci"]["red_runs_on_main"] == 3


def test_another_default_branch_counts_that_branch_only(tmp_path: Path) -> None:
    facts = default_branch_world(tmp_path, "f/1-x")
    assert facts["ci"]["red_runs_on_main"] == 1


# --- 5. one last-retro lookup for `retro due` and `retro collect` ---


LAYOUTS = {
    "complete_with_suffix": (
        {
            "2026-11-10.md": "# Retro\n\nstatus: complete\n",
            "2026-11-15.md": "# Retro\n\nstatus: unfinished\n",
            "2026-11-20.md": "# Retro\n\nstatus: complete\n",
            "2026-11-20-2.md": "# Retro\n\nstatus: complete\n",
        },
        "2026-11-20",
    ),
    "readme_start_date": ({"README.md": "# Retros\n\nStarted 2026-11-12.\n"}, "2026-11-12"),
    "status_less_newest": (
        {
            "2026-11-10.md": "# Retro\n\nstatus: complete\n",
            "2026-11-18.md": "# Retro\n\nno status line here\n",
            "README.md": "# Retros\n\nStarted 2026-11-01.\n",
        },
        "2026-11-10",
    ),
}


@pytest.mark.parametrize("layout", sorted(LAYOUTS))
def test_due_and_collect_agree_on_the_last_retro_date(tmp_path: Path, layout: str) -> None:
    files, want = LAYOUTS[layout]
    w = Mini(tmp_path)
    w.set_repo()
    w.init()
    w.commit({".factory/factory.yaml": w.profile_text(), DECISIONS: "# Decisions\n"},
             "2026-11-01T00:00:00+00:00")  # fmt: skip
    for name, text in files.items():
        w.file("docs/factory/retros/" + name, text)
    due = w.run("--today", "2026-12-01", cmd="due")
    assert due.returncode in (0, 1), due.stdout + due.stderr
    found = re.search(r"since the last retro \((\d{4}-\d{2}-\d{2})\)", due.stdout)
    assert found, due.stdout
    r = w.run("--since", "last", "--today", "2026-12-01", "--out", str(w.out))
    assert r.returncode == 0, r.stdout + r.stderr
    assert found.group(1) == w.facts()["since"] == want
