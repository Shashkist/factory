import base64
from datetime import date
from typing import Any

import pytest

from factory_tools import flaky

CALLER = """
jobs:
  acceptance:
    uses: ./.github/workflows/gate.yml
  remote:
    uses: other/repo/.github/workflows/x.yml@v1
  plain:
    runs-on: ubuntu-latest
"""

CALLED = """
jobs:
  exam:
    runs-on: ubuntu-latest
  gate:
    needs: exam
"""


def timed(name: str, concl: str, start: str, end: str) -> dict[str, Any]:
    return {"name": name, "conclusion": concl, "startedAt": f"2026-11-22T{start}:00Z",
            "completedAt": f"2026-11-22T{end}:00Z"}  # fmt: skip


def run(rid: int, at: str, sha: str = "x") -> dict[str, Any]:
    return {"databaseId": rid, "workflowName": "CI", "headSha": sha, "headBranch": "f/x",
            "createdAt": at, "conclusion": "failure", "event": "push"}  # fmt: skip


def test_two_inner_jobs_of_a_called_workflow_are_judged_by_the_called_needs() -> None:
    g = flaky.graph_of(CALLER)
    c = flaky.graph_of(CALLED)
    assert g is not None
    both = [
        timed("acceptance / exam", "failure", "09:00", "09:10"),
        timed("acceptance / gate", "failure", "09:05", "09:12"),
    ]

    def has(jid: str) -> tuple[bool, Any]:
        return (jid == "acceptance"), c

    assert flaky._repeats(both[1], both, lambda: g, has)  # needs exam, though it started early
    assert not flaky._repeats(both[0], both, lambda: g, has)
    assert not flaky._repeats(both[1], both, lambda: g)  # the caller's needs alone: none


def test_an_unreadable_called_file_falls_back_to_timing_not_to_no_needs() -> None:
    g = flaky.graph_of(CALLER)
    both = [
        timed("acceptance / exam", "failure", "09:00", "09:10"),
        timed("acceptance / gate", "failure", "09:11", "09:12"),
    ]

    def unread(jid: str) -> tuple[bool, Any]:
        return True, None

    assert flaky._repeats(both[1], both, lambda: g, unread)
    assert not flaky._repeats(both[0], both, lambda: g, unread)


def test_uses_of_lists_the_calling_jobs_only() -> None:
    assert flaky.uses_of(CALLER) == {
        "acceptance": "./.github/workflows/gate.yml",
        "remote": "other/repo/.github/workflows/x.yml@v1",
    }
    assert flaky.uses_of(": not yaml: [") == {}


def test_the_scan_reads_a_called_file_locally_and_remotely_once_and_an_error_is_unread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runs = [run(1, "2026-11-22T10:00:00Z"), run(2, "2026-11-22T11:00:00Z")]
    runs += [run(3, "2026-11-23T10:00:00Z", "y"), run(4, "2026-11-23T11:00:00Z", "y")]
    first = [
        timed("acceptance / exam", "failure", "09:00", "09:10"),
        timed("acceptance / gate", "failure", "09:05", "09:12"),
        timed("remote / exam", "failure", "09:00", "09:10"),
        timed("remote / gate", "failure", "09:05", "09:12"),
    ]
    green = [timed(str(j["name"]), "success", "11:00", "11:01") for j in first]
    reads: list[str] = []

    def gh(*a: str) -> Any:
        if a[:2] == ("repo", "view"):
            return {"defaultBranchRef": {"name": "main"}}
        if a[:2] == ("run", "list"):
            return runs
        if a[:2] == ("run", "view"):
            return {"jobs": first if a[2] in ("1", "3") else green}
        if a[0] == "api" and "/actions/runs/" in a[1]:
            return {"path": ".github/workflows/ci.yml"}
        if a[0] != "api":
            return []
        reads.append(a[1])
        files = {
            "contents/.github/workflows/ci.yml": CALLER,
            "contents/.github/workflows/gate.yml": CALLED,
            "contents/.github/workflows/x.yml": None,
        }
        text = files[a[1].split("?")[0].split("/", 3)[3] if "other" not in a[1] else
                     "contents/.github/workflows/x.yml"]
        if text is None:
            raise flaky.retro.NoVerdict("404")
        return {"content": base64.b64encode(text.encode()).decode()}

    monkeypatch.setattr(flaky.retro_collect, "_gh", gh)
    out = flaky.scan("o/n", date(2026, 11, 20), date(2026, 12, 1), None, True)
    # local: the called needs make the gate a repeat of the exam (it started before the exam
    # ended); remote file unreadable: timing, the same pair is not a repeat, so both count
    assert sorted(t["test"] for t in out["tests"]) == [
        "CI / acceptance / exam", "CI / remote / exam", "CI / remote / gate"
    ]
    assert len(reads) == len(set(reads)) == 5  # per SHA: caller, gate.yml; the remote file once
