"""Issue #162, review round 1: a leftover remote `factory/setup` branch is never overwritten
when it holds somebody else's commits (D92 amendment 1).

THE CONTRACT (observable behaviour only; every case runs `factory-tools setup` against a fixture
repository, a bare remote and the fake `gh` of the #131 exam)
==============================================================================================

1. A leftover remote `factory/setup` (no open pull request has it as head) is replaced only when
   every commit on it that is not on the default branch carries one of setup's own commit
   messages (the starter commit message and "chore(factory): make the repository factory-ready").
   The case "leftover made by setup itself, closed PR" stays as in the #162 exam.
2. Otherwise setup stops with exit 2 and ONE line that names the branch `factory/setup` and says
   how to remove it (a delete). The remote branch tip is unchanged (the foreign commit is still
   there), no pull request is opened and no label is created. This holds when the branch holds
   only foreign commits and when a foreign commit sits on top of setup's own commits.
3. The replacement push is a lease, never a bare `--force`. A change made between the fetch and
   the push cannot be staged from outside, so the cases above pin the visible part.
"""

import re
from pathlib import Path

from helpers import env  # noqa: F401
from setup_world import PYTHON_FILES, World, git
from test_issue_131_setup import HEAD, lines, prs


def foreign_commit(w: World, name: str) -> None:
    (w.repo / name).write_text("mine\n", "utf-8")
    git(w.repo, "add", name)
    git(w.repo, "commit", "-m", f"add {name}")


def push_and_leave(w: World) -> str:
    git(w.repo, "push", "origin", HEAD)
    git(w.repo, "checkout", "main")
    git(w.repo, "branch", "-D", HEAD)
    return git(w.remote, "rev-parse", HEAD).strip()


def test_a_leftover_branch_with_a_foreign_commit_is_not_overwritten(tmp_path: Path) -> None:
    w = World(tmp_path, PYTHON_FILES)
    git(w.repo, "checkout", "-b", HEAD)
    foreign_commit(w, "MINE.md")
    tip = push_and_leave(w)

    r = w.run()
    out = r.stdout + r.stderr
    assert r.returncode == 2, out
    assert "Traceback" not in out
    assert len(lines(r)) == 1, out
    assert HEAD in lines(r)[0] and re.search(r"delete|remove", lines(r)[0], re.I), out
    assert git(w.remote, "rev-parse", HEAD).strip() == tip, "the remote branch was changed"
    assert "MINE.md" in git(w.remote, "ls-tree", "-r", "--name-only", HEAD)
    assert prs(w) == []
    assert [c for c in w.write_calls() if c[:2] == ["label", "create"]] == []
    assert w.state()["labels"] == []


def test_a_foreign_commit_on_top_of_setups_own_commits_is_not_overwritten(
    tmp_path: Path,
) -> None:
    w = World(tmp_path, PYTHON_FILES)
    r = w.run()
    assert r.returncode == 0, r.stdout + r.stderr
    closed = w.state()["prs"]
    closed[0]["state"] = "CLOSED"
    w.set_state(prs=closed, labels=[])
    w.clear_calls()
    git(w.repo, "fetch", "origin", HEAD)
    git(w.repo, "checkout", "-b", HEAD, f"origin/{HEAD}")
    foreign_commit(w, "MINE.md")
    tip = push_and_leave(w)

    r = w.run()
    out = r.stdout + r.stderr
    assert r.returncode == 2, out
    assert len(lines(r)) == 1 and HEAD in lines(r)[0], out
    assert git(w.remote, "rev-parse", HEAD).strip() == tip
    assert "MINE.md" in git(w.remote, "ls-tree", "-r", "--name-only", HEAD)
    assert [p for p in prs(w) if p["state"].upper() == "OPEN"] == []
    assert [c for c in w.write_calls() if c[:2] in (["label", "create"], ["pr", "create"])] == []
