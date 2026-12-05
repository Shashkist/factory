"""Exam for #417: the flaky scan and a gate inside a called (reusable) workflow.

Background: #286 (D130, amendments 4 to 6) judges a failed job as a repeat of another failed job
of the same attempt through the `needs` of the run's own workflow file (the caller's ci.yml), and
through the timing rule when that file cannot be read. Two inner jobs of one called workflow
(`acceptance / exam` and `acceptance / gate` of junit-gate.yml) both map to the calling job
`acceptance`, which needs nothing, so the pair was judged "not a repeat" and both counted: two
`flaky:` issues for one flake.

Contract fixed here (the issue leaves the details open; each one is a revertible decision of this
exam):

1. Two failed jobs of one attempt that map to the same calling job through the ` / ` suffix are
   judged by the called workflow's own `needs` when its file can be read (`gh api
   repos/<repo>/contents/<path>?ref=<sha>`; the exam serves it for whatever repository and ref the
   scan asks, so the scan may read it at the caller's SHA or at the pin of `uses:`), else by the
   timing rule: the later job is a repeat when the other failed and completed before it started.
2. The real shape: junit-gate.yml (copied from this repository's .github/workflows into
   tests/fixtures/issue_417) has `gate` with `needs: exam` and `if: always()`; the caller's ci.yml
   calls it as `acceptance` (the factory) or `manager-exam` (Learning_factory). `exam` fails,
   `gate` fails because of it, the rerun is green, on 2 SHAs: ONE flaky item, the exam, and one
   `flaky:` issue, not the gate. The fixtures are loaded with the real YAML loader of the scan.
3. Controls that stay as they were: matrix siblings, two inner jobs that do not need each other
   (they fail at the same time), the inner jobs of two DIFFERENT calling jobs.

The workflow files come from fake_gh_flaky_files.py (the #171 fake plus the two `gh api` reads).
Assertions are on the scan's own output: its `opened ...` lines, the result file and the issues
the fake gh stored, always the full test name (the workflow and the repository are in every line).
"""

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import ROOT
from test_issue_12_claims import SITECUSTOMIZE
from test_issue_171_flaky_scan import SINCE, TODAY, Hist, World
from test_issue_286_flaky_followups import job, rerun_jobs

FAKE = Path(__file__).resolve().parent / "fake_gh_flaky_files.py"
FIX = Path(__file__).resolve().parent.parent / "fixtures" / "issue_417"
FACTORY = "Shashkist/factory"
LF = "Shashkist/Learning_factory"
CI = ".github/workflows/ci.yml"
GATE = ".github/workflows/junit-gate.yml"
CHECKS = ".github/workflows/checks.yml"


def needs(source: str) -> dict[str, list[str]]:
    """job id -> the ids it needs, from a workflow file, loaded with the YAML loader."""
    out: dict[str, list[str]] = {}
    for jid, j in yaml.safe_load(source)["jobs"].items():
        n = j.get("needs") or []
        out[jid] = [n] if isinstance(n, str) else list(n)
    return out


def text(name: str) -> str:
    return (FIX / name).read_text("utf-8")


class Scan(World):
    """A #171 world, scanning `repo`, whose fake gh also serves workflow files."""

    def __init__(self, base: Path, repo: str = FACTORY) -> None:
        super().__init__(base)
        self.repo = repo
        (self.site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )

    def go(self, hist: Hist, rids: list[int], files: dict[str, str]) -> None:
        """Run the scan over `hist`; every run in `rids` belongs to ci.yml; `files` is readable."""
        repo = {
            "issues": [], "runs": hist.runs, "jobs": hist.jobs,
            "attempt_jobs": hist.attempt_jobs, "default_branch": "main",
        }  # fmt: skip
        self.state_path.write_text(
            json.dumps(
                {"calls": [], "next": 900, "honor_json_fields": True, "repos": {self.repo: repo}}
            ),
            encoding="utf-8",
        )
        table = {"run_paths": {str(r): CI for r in rids}, "contents": files}
        Path(str(self.state_path) + ".files.json").write_text(json.dumps(table), encoding="utf-8")
        self.proc = self.tool(
            "flaky", "scan", "--since", SINCE, "--repo", self.repo, "--today", TODAY,
            "--json", str(self.result_path),
        )  # fmt: skip
        assert self.proc.returncode == 0, self.proc.stdout + self.proc.stderr

    def lines(self) -> list[str]:
        assert self.proc is not None
        return self.proc.stdout.splitlines()

    def opened(self) -> list[str]:
        """The titles of the issues the scan reports it opened, from its own output lines."""
        return [ln.split(" ", 2)[2] for ln in self.lines() if ln.startswith("opened ")]

    def stored(self) -> list[str]:
        issues: list[dict[str, Any]] = self.state()["repos"][self.repo]["issues"]
        return [i["title"] for i in issues if i["title"].startswith("flaky:")]


def history(attempts: list[list[dict[str, Any]]]) -> tuple[Hist, list[int]]:
    """The same two-attempt run (failures, then all green) on 2 SHAs."""
    h = Hist()
    rerun_jobs(h, 401, "CI", "s1", "11-22", *attempts)
    rerun_jobs(h, 403, "CI", "s2", "11-24", *attempts)
    return h, [401, 403]


def exam_then_gate(call: str, other: str, gate_start: str = "09:11") -> list[list[dict[str, Any]]]:
    """Attempt 1: `<call> / exam` fails, `<call> / gate` fails because of it; attempt 2 is green."""
    return [
        [
            job(other, "success", "09:00", "09:08"),
            job(f"{call} / exam", "failure", "09:00", "09:10"),
            job(f"{call} / gate", "failure", gate_start, "09:12"),
        ],
        [
            job(other, "success", "10:00", "10:08"),
            job(f"{call} / exam", "success", "10:00", "10:10"),
            job(f"{call} / gate", "success", "10:11", "10:12"),
        ],
    ]


# --- the fixtures are the real shape, checked with the real loader (L2) ---


def test_the_fixture_gate_workflow_is_the_real_one_and_its_gate_needs_the_exam() -> None:
    graph = needs(text("junit-gate.yml"))
    assert graph["gate"] == ["exam"] and graph["exam"] == []
    real = needs((ROOT / ".github" / "workflows" / "junit-gate.yml").read_text("utf-8"))
    assert graph == real
    gate = yaml.safe_load(text("junit-gate.yml"))["jobs"]["gate"]
    assert gate["if"] == "${{ always() }}"


@pytest.mark.parametrize(
    ("name", "calls"),
    [("caller_factory.yml", "acceptance"), ("caller_learning_factory.yml", "manager-exam")],
)
def test_the_fixture_callers_call_the_gate_workflow_under_the_names_of_the_two_repositories(
    name: str, calls: str
) -> None:
    jobs = yaml.safe_load(text(name))["jobs"]
    assert jobs[calls]["uses"].split("@")[0].endswith("/.github/workflows/junit-gate.yml")
    assert needs(text(name))[calls] == []


# --- 1 and 2: the real shape reports the exam only, on 2 SHAs ---

CASES = [
    # (id, caller fixture, calling job, other job, scanned repository)
    ("factory", "caller_factory.yml", "acceptance", "tooling", FACTORY),
    ("learning-factory", "caller_learning_factory.yml", "manager-exam", "manager", LF),
]


@pytest.mark.parametrize(
    ("caller", "call", "other", "repo"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
)
def test_the_called_workflow_file_is_readable_and_only_the_exam_is_reported(
    tmp_path: Path, caller: str, call: str, other: str, repo: str
) -> None:
    h, rids = history(exam_then_gate(call, other))
    w = Scan(tmp_path, repo)
    w.go(h, rids, {CI: text(caller), GATE: text("junit-gate.yml")})
    title = f"flaky: CI / {call} / exam"
    assert w.by_test()[f"CI / {call} / exam"]["flakes"] == 2
    assert f"CI / {call} / gate" not in w.by_test()
    assert w.opened() == [title], w.lines()
    assert w.stored() == [title]
    assert [t["test"] for t in w.result()["tests"]] == [f"CI / {call} / exam"]


@pytest.mark.parametrize(
    ("caller", "call", "other", "repo"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
)
def test_the_called_workflow_file_is_not_readable_and_the_timing_reports_only_the_exam(
    tmp_path: Path, caller: str, call: str, other: str, repo: str
) -> None:
    h, rids = history(exam_then_gate(call, other))
    w = Scan(tmp_path, repo)
    w.go(h, rids, {CI: text(caller)})  # junit-gate.yml answers 404
    title = f"flaky: CI / {call} / exam"
    assert w.by_test()[f"CI / {call} / exam"]["flakes"] == 2
    assert f"CI / {call} / gate" not in w.by_test()
    assert w.opened() == [title], w.lines()
    assert w.stored() == [title]


def test_no_workflow_file_is_readable_at_all_and_the_timing_reports_only_the_exam(
    tmp_path: Path,
) -> None:
    h, rids = history(exam_then_gate("acceptance", "tooling"))
    w = Scan(tmp_path)
    w.go(h, rids, {})
    assert w.opened() == ["flaky: CI / acceptance / exam"], w.lines()
    assert w.stored() == ["flaky: CI / acceptance / exam"]


def test_a_readable_called_file_decides_by_needs_when_the_timing_would_not(
    tmp_path: Path,
) -> None:
    # the gate started before the exam completed (so the timing alone is no repeat), but the
    # called file says the gate needs the exam: a repeat
    h, rids = history(exam_then_gate("acceptance", "tooling", gate_start="09:05"))
    w = Scan(tmp_path)
    w.go(h, rids, {CI: text("caller_factory.yml"), GATE: text("junit-gate.yml")})
    assert w.opened() == ["flaky: CI / acceptance / exam"], w.lines()
    assert "CI / acceptance / gate" not in w.by_test()


def test_the_gate_failing_alone_is_still_reported_when_the_file_is_readable(
    tmp_path: Path,
) -> None:
    alone = [
        [job("acceptance / exam", "success", "09:00", "09:10"),
         job("acceptance / gate", "failure", "09:11", "09:12")],
        [job("acceptance / exam", "success", "10:00", "10:10"),
         job("acceptance / gate", "success", "10:11", "10:12")],
    ]  # fmt: skip
    h, rids = history(alone)
    w = Scan(tmp_path)
    w.go(h, rids, {CI: text("caller_factory.yml"), GATE: text("junit-gate.yml")})
    assert w.by_test()["CI / acceptance / gate"]["flakes"] == 2
    assert w.opened() == ["flaky: CI / acceptance / gate"], w.lines()


# --- 3: controls ---


def together(a: str, b: str, end_b: str) -> list[list[dict[str, Any]]]:
    """Two jobs that fail side by side (same start) in attempt 1, both green in attempt 2."""
    return [
        [job(a, "failure", "09:00", "09:10"), job(b, "failure", "09:00", end_b)],
        [job(a, "success", "10:00", "10:10"), job(b, "success", "10:00", "10:12")],
    ]


MATRIX = together("test (3.11)", "test (3.12)", "09:10")


@pytest.mark.parametrize("readable", [True, False], ids=["file-readable", "file-unreadable"])
def test_matrix_siblings_are_not_a_repeat_and_both_count(tmp_path: Path, readable: bool) -> None:
    h, rids = history(MATRIX)
    w = Scan(tmp_path)
    w.go(h, rids, {CI: text("caller_matrix.yml")} if readable else {})
    assert w.by_test()["CI / test (3.11)"]["flakes"] == 2
    assert w.by_test()["CI / test (3.12)"]["flakes"] == 2
    assert sorted(w.opened()) == ["flaky: CI / test (3.11)", "flaky: CI / test (3.12)"]


INDEPENDENT = together("checks / lint", "checks / unit", "09:12")


@pytest.mark.parametrize("readable", [True, False], ids=["file-readable", "file-unreadable"])
def test_two_inner_jobs_that_do_not_need_each_other_and_fail_together_both_count(
    tmp_path: Path, readable: bool
) -> None:
    h, rids = history(INDEPENDENT)
    w = Scan(tmp_path)
    files = {CI: text("caller_checks.yml")}
    if readable:
        files[CHECKS] = text("checks.yml")
    w.go(h, rids, files)
    assert w.by_test()["CI / checks / lint"]["flakes"] == 2
    assert w.by_test()["CI / checks / unit"]["flakes"] == 2
    assert sorted(w.opened()) == ["flaky: CI / checks / lint", "flaky: CI / checks / unit"]


@pytest.mark.parametrize("readable", [True, False], ids=["file-readable", "file-unreadable"])
def test_an_inner_job_of_another_calling_job_is_not_collapsed_into_the_first(
    tmp_path: Path, readable: bool
) -> None:
    other_calls = [
        [job("acceptance / exam", "failure", "09:00", "09:10"),
         job("manager-exam / gate", "failure", "09:11", "09:12")],
        [job("acceptance / exam", "success", "10:00", "10:10"),
         job("manager-exam / gate", "success", "10:11", "10:12")],
    ]  # fmt: skip
    h, rids = history(other_calls)
    w = Scan(tmp_path)
    files = {CI: text("caller_two_calls.yml")}
    if readable:
        files[GATE] = text("junit-gate.yml")
    w.go(h, rids, files)
    assert w.by_test()["CI / acceptance / exam"]["flakes"] == 2
    assert w.by_test()["CI / manager-exam / gate"]["flakes"] == 2
    assert sorted(w.opened()) == [
        "flaky: CI / acceptance / exam",
        "flaky: CI / manager-exam / gate",
    ]
