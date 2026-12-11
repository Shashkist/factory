"""Issue #222: the merge gate reads every commit and every page of files of a PR.

Ports LF #611 criterion 2 (a workflow change in commit 103 of 105) and LF #608's second-page
case. `gh pr view --json commits` lists at most 100 commits and a commit's files come in pages of
300; a gate that reads only the first of either misses a workflow change or an exam file.

The gate is judged by what it says: a HOLD line, or MERGE only when everything was read. Two
ways to be right are accepted for the commit count (read every commit through a paginated
listing, or hold naming the count), one for the pages of a commit that cannot be read (hold).

Observable behaviour only: the real command against the fake gh of merge_gate_world, which pages
(see fake_gh_merge_gate: `file_page`, `pr_view_cap`, `page_errors`).
"""

from typing import Any

import pytest
from merge_gate_world import (
    CODE_FILE,
    EXAM_FILE,
    HEAD,
    Gate,
    check,
    ci_run,
    code_commits,
    holds,
)

WORKFLOW = ".github/workflows/ci.yml"
PROFILE = "methodology: '0.1'\nheavy_check: docker\nchanges_check: changes\n"


@pytest.fixture
def make(tmp_path):
    def build(profile=PROFILE, **over):
        gh = Gate(
            tmp_path,
            statusCheckRollup=[check("unit"), check("exam-integrity"), check("changes")],
            **over,
        )
        if profile is not None:
            gh.serve_profile(profile)
        return gh

    return build


def big_pr(make: Any, n: int, workflow_at: int | None, profile=PROFILE) -> tuple[Gate, list[str]]:
    """A PR of n code commits as GitHub lists it (capped at 100); commit `workflow_at` (1-based)
    also changes a workflow file. The gh knows the real count n."""
    oids, commits = code_commits(n)
    gh = make(profile=profile, commits=commits)
    gh.files = {o: [CODE_FILE] for o in oids}
    if workflow_at is not None:
        gh.files[oids[workflow_at - 1]] = [CODE_FILE, WORKFLOW]
    gh.pr_view_cap = 100
    gh.ci_runs = [ci_run(HEAD)]
    return gh, oids


def commit_reads(gh: Gate, oid: str) -> list[list[str]]:
    return [c for c in gh.calls() if any(f"/commits/{oid}" in a for a in c)]


def never_merges(result: tuple[int, list[str]]) -> list[str]:
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    assert holds(lines), result
    return holds(lines)


def assert_unreadable_commit(reasons: list[str], oid: str) -> None:
    """A HOLD line names the unreadable commit (D116): `commit <sha> files cannot be read`."""
    assert any(f"commit {oid[:7]} files cannot be read" in ln for ln in reasons), reasons


def names_any(lines: list[str], *words: str) -> bool:
    return any(w.lower() in ln.lower() for ln in lines for w in words)


# ---- criterion 1: 100 or more commits ------------------------------------------------------


def test_a_workflow_change_in_commit_103_of_105_never_merges_without_a_heavy_success(
    make: Any,
) -> None:
    # Port of LF #611 criterion 2. Kills: reading only the 100 listed commits and merging.
    # Held either for the count, or because the heavy rule saw the change (it names docker).
    gh, _ = big_pr(make, 105, 103)
    reasons = never_merges(gh.run())
    assert names_any(reasons, "105", "docker"), reasons


def test_the_hold_for_105_commits_names_the_count_or_the_heavy_check(make: Any) -> None:
    # Kills: a bare "cannot verify" hold that does not say why (the reader cannot act on it).
    gh, _ = big_pr(make, 105, 103)
    _, lines = gh.run()
    own = [ln for ln in holds(lines) if "105" in ln or "docker" in ln.lower()]
    assert own, lines


def test_a_workflow_change_in_commit_103_merges_with_a_heavy_success_only_if_read(
    make: Any,
) -> None:
    # With the heavy check green the change is allowed. Then the gate may merge, but only
    # after reading commit 103 (so it saw the change); holding for the count is also right.
    gh, oids = big_pr(make, 105, 103)
    gh.pr["statusCheckRollup"].append(check("docker"))
    code, lines = gh.run()
    if code == 0:
        assert "MERGE" in lines, (code, lines)
        assert commit_reads(gh, oids[102]), "merged without reading commit 103"
        assert all(commit_reads(gh, o) for o in oids), "merged without reading every commit"
    else:
        assert names_any(holds(lines), "105"), (code, lines)


def test_105_commits_without_a_workflow_change_do_not_merge_past_unread_commits(
    make: Any,
) -> None:
    # Accepts: hold naming 105, or MERGE after every commit's files were read.
    # Kills: merging the 100 listed commits and ignoring the other five.
    gh, oids = big_pr(make, 105, None, profile=None)
    code, lines = gh.run()
    if code == 0:
        assert "MERGE" in lines, (code, lines)
        unread = [o for o in oids if not commit_reads(gh, o)]
        assert not unread, f"merged with {len(unread)} commits never read"
    else:
        assert "MERGE" not in lines, lines
        assert names_any(holds(lines), "105"), lines


def test_a_pr_with_exactly_100_commits_is_still_judged_on_its_own_changes(make: Any) -> None:
    # Control: the count rule is not "100 or more always holds". With a workflow change at 100
    # the heavy rule holds it. Kills: reading only 99 commits.
    gh, _ = big_pr(make, 100, 100)
    assert names_any(never_merges(gh.run()), "docker"), "the change in commit 100 was missed"


def test_a_pr_with_exactly_100_clean_commits_merges(make: Any) -> None:
    # Control: 100 commits are all listed and read; the count rule does not hold them.
    gh, _ = big_pr(make, 100, None)
    code, lines = gh.run()
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)


# ---- criterion 2: a commit whose files span pages ------------------------------------------


def paged(make: Any, tail: str | list[str], first: str = CODE_FILE, profile=PROFILE) -> Gate:
    """Two commits; the head has 300 files on page 1 (code) and 5 on page 2 (`tail`)."""
    gh = make(profile=profile)
    page2 = [tail] if isinstance(tail, str) else list(tail)
    page2 += [f"docs/p2_{i}.md" for i in range(5 - len(page2))]
    gh.files[HEAD] = [f"src/factory_tools/mod_{i}.py" for i in range(299)] + [first] + page2
    gh.ci_runs = [ci_run(HEAD)]
    return gh


def test_a_workflow_file_on_page_2_of_a_commit_is_seen_by_the_heavy_rule(make: Any) -> None:
    # Port of LF #608. Kills: reading only the first page of a commit's files.
    gh = paged(make, WORKFLOW)
    assert len(gh.files[HEAD]) == 305
    reasons = never_merges(gh.run())
    assert names_any(reasons, "docker", HEAD[:7]), reasons


def test_an_exam_file_on_page_2_is_seen_by_the_exam_with_code_rule(make: Any) -> None:
    # The commit's code is on page 1, its exam file on page 2: mixing exam and code is held,
    # naming the commit or tests/acceptance. Kills: first page only (it shows code alone).
    gh = paged(make, EXAM_FILE, profile=None)
    reasons = never_merges(gh.run())
    assert names_any(reasons, HEAD[:7], "tests/acceptance"), reasons


def test_the_second_page_is_really_read_through_the_pagination(make: Any) -> None:
    # The gate asks for the pages (--paginate, or an explicit page): never one bare call.
    gh = paged(make, WORKFLOW)
    gh.run()
    reads = commit_reads(gh, HEAD)
    assert reads, "the head commit was never read"
    assert all("--paginate" in c or any("page=" in a for a in c) for c in reads), reads


def test_a_commit_with_many_files_and_nothing_special_on_page_2_merges(make: Any) -> None:
    # Control: 305 plain files do not hold by themselves; the fake's pages are not a trap.
    gh = paged(make, "docs/readme.md")
    code, lines = gh.run()
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)


def test_a_workflow_file_on_page_2_merges_with_a_heavy_success(make: Any) -> None:
    # Control: the heavy rule is satisfied, so the page-2 change may merge (it was read).
    gh = paged(make, WORKFLOW)
    gh.pr["statusCheckRollup"].append(check("docker"))
    code, lines = gh.run()
    assert code == 0 and lines[-1:] == ["MERGE"], (code, lines)


# ---- criterion 3: a page that cannot be read fails closed -----------------------------------


def test_a_page_that_cannot_be_read_holds_and_never_merges(make: Any) -> None:
    # Page 2 of the head commit fails. Kills: using the pages that were read and merging.
    gh = paged(make, "docs/readme.md")
    gh.page_errors = {HEAD: 2}
    assert_unreadable_commit(never_merges(gh.run()), HEAD)


def test_an_unreadable_page_holds_even_when_the_pages_read_are_clean(make: Any) -> None:
    # No profile rules, page 1 clean: the only reason to hold is the unreadable page.
    gh = paged(make, "docs/readme.md", profile=None)
    gh.page_errors = {HEAD: 2}
    reasons = never_merges(gh.run())
    assert_unreadable_commit(reasons, HEAD)


def test_an_unreadable_page_of_an_early_commit_holds_too(make: Any) -> None:
    # Kills: failing closed only for the head commit.
    gh = make(profile=None)
    old = next(iter(gh.files))
    gh.files[old] = [f"docs/a_{i}.md" for i in range(305)]
    gh.page_errors = {old: 2}
    gh.ci_runs = [ci_run(HEAD)]
    assert_unreadable_commit(never_merges(gh.run()), old)
