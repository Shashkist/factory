import base64
from datetime import date
from typing import Any
from urllib.parse import unquote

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


BAD_DATE = "env:\n  D: 2026-13-45\n"  # GitHub reads a string; PyYAML raises ValueError


def test_a_scalar_pyyaml_cannot_build_is_an_unparsed_file_not_a_crash() -> None:
    assert flaky.graph_of(BAD_DATE + CALLER) is None
    assert flaky.uses_of(BAD_DATE + CALLER) == {}
    called = flaky.graph_of(BAD_DATE + CALLED)
    assert called is None
    g = flaky.graph_of(CALLER)
    both = [
        timed("acceptance / exam", "failure", "09:00", "09:10"),
        timed("acceptance / gate", "failure", "09:11", "09:12"),
    ]

    def bad(jid: str) -> tuple[bool, Any]:
        return (jid == "acceptance"), called

    assert flaky._repeats(both[1], both, lambda: g, bad)  # timing
    assert not flaky._repeats(both[0], both, lambda: g, bad)
    assert flaky._repeats(both[1], both, lambda: None, bad)  # the caller unparsed: timing too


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


def _flakes(
    local: dict[str, str],
    remote: dict[tuple[str, str, str], str],
    first: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], list[tuple[str, str, str, str]]]:
    """The scan over two SHAs (failing attempt, green rerun), with workflow files served per
    (repository, ref, path): ``local`` in the scanned repository at either SHA, ``remote`` as
    keyed. Returns the tests with a flake and every contents read (repo, ref as sent, path)."""
    runs = [run(1, "2026-11-22T10:00:00Z"), run(2, "2026-11-22T11:00:00Z")]
    runs += [run(3, "2026-11-23T10:00:00Z", "y"), run(4, "2026-11-23T11:00:00Z", "y")]
    green = [timed(str(j["name"]), "success", "11:00", "11:01") for j in first]
    files = {("o/n", sha, p): t for sha in ("x", "y") for p, t in local.items()} | remote
    reads: list[tuple[str, str, str, str]] = []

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
        left, _, ref = a[1].partition("?ref=")
        _, owner, name, _, path = left.split("/", 4)
        reads.append((f"{owner}/{name}", ref, path, a[1]))
        text = files.get((f"{owner}/{name}", unquote(ref), unquote(path)))
        if text is None:
            raise flaky.retro.NoVerdict("404")
        return {"content": base64.b64encode(text.encode()).decode()}

    monkeypatch.setattr(flaky.retro_collect, "_gh", gh)
    out = flaky.scan("o/n", date(2026, 11, 20), date(2026, 12, 1), None, True)
    assert len({(r[0], r[1], r[2]) for r in reads}) == len(reads)  # each file once
    return sorted(t["test"] for t in out["tests"]), reads


def test_inner_jobs_of_different_matrix_instances_are_never_a_repeat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = """
jobs:
  acceptance:
    strategy:
      matrix:
        py: ["3.11", "3.12"]
    uses: ./.github/workflows/gate.yml
"""
    first = [
        timed("acceptance (3.11) / exam", "failure", "09:00", "09:10"),
        timed("acceptance (3.11) / gate", "failure", "09:11", "09:12"),
        timed("acceptance (3.12) / gate", "failure", "09:05", "09:06"),
    ]
    files = {".github/workflows/ci.yml": caller, ".github/workflows/gate.yml": CALLED}
    got, _ = _flakes(files, {}, first, monkeypatch)
    assert got == ["CI / acceptance (3.11) / exam", "CI / acceptance (3.12) / gate"]


def test_nested_called_workflows_are_judged_by_the_needs_of_the_innermost_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = "jobs:\n  ci:\n    uses: ./.github/workflows/outer.yml\n"
    outer = "jobs:\n  acceptance:\n    uses: ./.github/workflows/gate.yml\n"
    first = [
        timed("ci / acceptance / exam", "failure", "09:00", "09:10"),
        timed("ci / acceptance / gate", "failure", "09:05", "09:12"),
    ]
    files = {
        ".github/workflows/ci.yml": caller,
        ".github/workflows/outer.yml": outer,
        ".github/workflows/gate.yml": CALLED,
    }
    got, _ = _flakes(files, {}, first, monkeypatch)
    assert got == ["CI / ci / acceptance / exam"]
    del files[".github/workflows/gate.yml"]  # unreadable inside: timing, they ran side by side
    got, _ = _flakes(files, {}, first, monkeypatch)
    assert got == ["CI / ci / acceptance / exam", "CI / ci / acceptance / gate"]


@pytest.mark.parametrize("uses", ["gate.yml", "5", "[a, b]", "o/r@v1", "o/r/x.yml", "o//x.yml@v"])
def test_a_malformed_uses_falls_back_to_timing_without_a_crash(
    uses: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    caller = f"jobs:\n  acceptance:\n    uses: {uses}\n"
    first = [
        timed("acceptance / exam", "failure", "09:00", "09:10"),
        timed("acceptance / gate", "failure", "09:11", "09:12"),
    ]
    got, _ = _flakes({".github/workflows/ci.yml": caller}, {}, first, monkeypatch)
    assert got == ["CI / acceptance / exam"]  # the gate started after the exam failed


def test_a_calling_job_name_containing_a_slash_stays_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = 'jobs:\n  acceptance:\n    name: "x / y"\n    uses: ./.github/workflows/gate.yml\n'
    first = [
        timed("x / y / exam", "failure", "09:00", "09:10"),
        timed("x / y / gate", "failure", "09:05", "09:12"),  # by the needs: a repeat
    ]
    files = {".github/workflows/ci.yml": caller, ".github/workflows/gate.yml": CALLED}
    got, _ = _flakes(files, {}, first, monkeypatch)
    assert got == ["CI / x / y / exam"]


def test_a_remote_called_file_and_its_local_calls_are_read_in_that_repository_at_its_ref(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caller = "jobs:\n  remote:\n    uses: other/repo/.github/workflows/x.yml@feature/v1\n"
    x = "jobs:\n  acceptance:\n    uses: ./.github/workflows/y.yml\n"
    first = [
        timed("remote / acceptance / exam", "failure", "09:00", "09:10"),
        timed("remote / acceptance / gate", "failure", "09:05", "09:12"),
    ]
    remote = {
        ("other/repo", "feature/v1", ".github/workflows/x.yml"): x,
        ("other/repo", "feature/v1", ".github/workflows/y.yml"): CALLED,
    }
    got, reads = _flakes({".github/workflows/ci.yml": caller}, remote, first, monkeypatch)
    assert got == ["CI / remote / acceptance / exam"]
    assert ("other/repo", "feature%2Fv1", ".github/workflows/y.yml") in [r[:3] for r in reads]
    assert sum(r[0] == "other/repo" for r in reads) == 2  # x.yml and y.yml, once
