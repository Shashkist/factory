"""Issue #376: `progress` finds the repository list the way `claims` does.

Acceptance criteria:
  1  The list is `$LF_REPOS_FILE`, else `docs/factory/repos.yaml` of the working directory; the
     built-in pair (Shashkist/Learning_factory, Shashkist/factory) only when neither exists.
  2  With no `LF_REPOS_FILE`, a working directory whose `docs/factory/repos.yaml` lists a third
     repository accepts `progress add --repo <third>`.

Observed through the command line: a refused event is the existing behaviour (exit 0, a line on
stderr, nothing stored, nothing rendered); an accepted event is stored and rendered as a lane.
Parity with claims is observed through its public loader `claims.read_repos`, run in the same
working directory and environment. No network, no git history, no real data.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import env

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

LF = "Shashkist/Learning_factory"
FACTORY = "Shashkist/factory"
THIRD = "Acme/third"
ENV_ONLY = "Acme/env-only"
CWD_ONLY = "Acme/cwd-only"
BUILTIN = (LF, FACTORY)


def listing(*names: str) -> str:
    rows = []
    for i, n in enumerate(names):
        rows.append(f"- repo: {n}\n  default: {'true' if i == 0 else 'false'}\n")
    return "".join(rows)


class Box:
    """A scratch working directory and progress store, with the repository variable cleared."""

    def __init__(self, base: Path) -> None:
        self.cwd = base / "work"
        self.cwd.mkdir()
        self.events = base / "progress.jsonl"
        self.base = base

    def cwd_list(self, text: str) -> None:
        path = self.cwd / "docs" / "factory" / "repos.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(text, encoding="utf-8")

    def env_list(self, text: str) -> Path:
        path = self.base / "elsewhere.yaml"
        path.write_text(text, encoding="utf-8")
        return path

    def env(self, repos_file: Path | None) -> dict[str, str]:
        e = env({"LF_PROGRESS_FILE": str(self.events)})
        for var in ("LF_REPOS_FILE", "LF_CREW_DIR"):
            e.pop(var, None)
        if repos_file is not None:
            e["LF_REPOS_FILE"] = str(repos_file)
        return e

    def add(self, repo: str, repos_file: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, "-m", "factory_tools", "progress", "add",
                "--repo", repo, "--issue", "7", "--agent", "impl-1", "--role", "implementer",
                "--station", "build", "--substep", "unit tests", "--status", "start",
            ],
            cwd=self.cwd,
            env=self.env(repos_file),
            capture_output=True,
            text=True,
            timeout=120,
        )

    def accepted(self, repo: str, repos_file: Path | None = None) -> bool:
        """Whether `progress add --repo` stored the event (the refusal exits 0 as well)."""
        before = self.events.read_text(encoding="utf-8") if self.events.exists() else ""
        r = self.add(repo, repos_file)
        assert r.returncode == 0, r.stderr
        after = self.events.read_text(encoding="utf-8") if self.events.exists() else ""
        stored = after != before and repo.lower() in after.lower()
        if not stored:
            assert r.stderr.strip() != "", "a refused event says why on stderr"
        return stored

    def lanes(self, repos_file: Path | None = None) -> list[str]:
        out = self.base / "live.json"
        r = subprocess.run(
            [sys.executable, "-m", "factory_tools", "progress", "render", "--out", str(out)],
            cwd=self.cwd,
            env=self.env(repos_file),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert r.returncode == 0, r.stderr
        text = out.read_text(encoding="utf-8")
        json.loads(text)
        return [n for n in (THIRD, ENV_ONLY, CWD_ONLY) if n.lower() in text.lower()]

    def claims_repos(self, repos_file: Path | None = None) -> set[str]:
        """The repositories claims reads from the same directory and environment."""
        code = (
            "import json; from factory_tools import claims; "
            "print(json.dumps(claims.read_repos(here='')[0]))"
        )
        r = subprocess.run(
            [sys.executable, "-c", code],
            cwd=self.cwd,
            env=self.env(repos_file),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert r.returncode == 0, r.stderr
        return {n.lower() for n in json.loads(r.stdout)}


def test_working_directory_list_is_used_when_the_variable_is_unset(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, THIRD))
    assert box.accepted(THIRD)
    assert box.lanes() == [THIRD]


def test_working_directory_list_still_accepts_its_other_entries(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, THIRD))
    assert box.accepted(LF)
    assert box.accepted(FACTORY)


def test_a_repository_missing_from_the_working_directory_list_is_refused(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, THIRD))
    assert not box.accepted("Acme/unlisted")
    assert not box.accepted("Acme/unlisted")
    assert "unlisted" not in " ".join(box.lanes())


def test_the_variable_wins_over_the_working_directory_list(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, CWD_ONLY))
    chosen = box.env_list(listing(LF, FACTORY, ENV_ONLY))
    assert box.accepted(ENV_ONLY, chosen)
    assert not box.accepted(CWD_ONLY, chosen)


def test_a_repository_only_in_the_working_directory_list_is_refused_with_the_variable_set(
    tmp_path: Path,
) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, CWD_ONLY))
    chosen = box.env_list(listing(LF, FACTORY, ENV_ONLY))
    assert not box.accepted(CWD_ONLY, chosen)
    assert box.lanes(chosen) == []


def test_builtin_pair_is_accepted_with_no_variable_and_no_list(tmp_path: Path) -> None:
    box = Box(tmp_path)
    assert box.accepted(LF)
    assert box.accepted(FACTORY)


def test_a_third_repository_is_refused_with_no_variable_and_no_list(tmp_path: Path) -> None:
    box = Box(tmp_path)
    assert not box.accepted(THIRD)
    assert box.lanes() == []


def test_progress_and_claims_read_the_same_set_from_the_working_directory(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, THIRD))
    known = box.claims_repos()
    assert THIRD.lower() in known
    for name in (LF, FACTORY, THIRD, "Acme/unlisted"):
        assert box.accepted(name) == (name.lower() in known), name


def test_progress_and_claims_read_the_same_set_from_the_variable(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(LF, FACTORY, CWD_ONLY))
    chosen = box.env_list(listing(LF, FACTORY, ENV_ONLY))
    known = box.claims_repos(chosen)
    assert ENV_ONLY.lower() in known and CWD_ONLY.lower() not in known
    for name in (LF, FACTORY, ENV_ONLY, CWD_ONLY):
        assert box.accepted(name, chosen) == (name.lower() in known), name


def test_a_list_without_the_builtin_pair_is_exactly_what_both_read(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.cwd_list(listing(THIRD))
    known = box.claims_repos()
    assert known == {THIRD.lower()}
    assert box.accepted(THIRD)
    assert not box.accepted(FACTORY)
