"""Issue #256: setup follow-ups (review of #254; the #131 and #162 exams stay as they are).

THE CONTRACT (observable behaviour only; every case runs `factory-tools setup` against a fixture
repository, a bare remote and the fake `gh` of the #131 exam)
==============================================================================================

1. `.cjs` exams and exams only in subfolders (Node repositories: `package.json`, no
   `pyproject.toml`; the generated exam command is the `test-command` input of the `acceptance`
   job in `.github/workflows/ci.yml` on the setup branch).
   a. A repository whose only exam is `tests/acceptance/x.test.cjs`: setup exits 0 and the exam
      command runs that file. The command's file arguments are expanded as the gate's shell
      expands them (braces, then `*` within one path segment; a quoted glob is left to Node,
      which also understands `**`) in a checkout of the setup branch, and the `node --test`
      step is run for real when Node 22 or newer is installed: it exits 0 and `acceptance.xml`
      holds the passing test case of `x.test.cjs` (named in the file, so only that file can have
      produced it). No starter is needed: the exam exists.
   b. `.cjs` next to `.js` (both in `tests/acceptance/`): both files run, neither is left out.
   c. Exams only in a subfolder (`tests/acceptance/api/health.test.js`, none at the top level).
      The issue allows three outcomes; at least one must hold, and setup exits 0 with a PR:
        - the command runs the nested exam (as in a: real run, its test case is in the report);
        - a starter acceptance test is added and the command runs it;
        - setup prints a warning line (contains "warn") that names the gap: the folder
          `tests/acceptance/api` or the words nested / subfolder / subdirectory.
      What must not happen is silence: a command that matches nothing and no word about it.

2. An open pull request from a FORK whose head branch is `factory/setup` (the real
   `gh pr list --head factory/setup` returns it, with `isCrossRepository: true` and a
   `headRepositoryOwner` that is not the repository's owner) is not this repository's setup
   pull request. Setup does the work: exit 0, the branch `factory/setup` is pushed to the
   remote, a new pull request is created, its URL (not the fork's) is printed, and the output
   does not say "already set up". The fake `gh` of this exam answers `pr list` with only the
   `--json` fields asked for (state key `strict_json`, as the real gh does), so a setup that
   reads a field it did not request does not see it.
   Controls: an open pull request made from this repository with that head still means
   "already set up" (its URL printed, no push, no new pull request); with a fork's and an own
   pull request both open, the own one is the answer.
"""

import glob
import re
import shlex
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from setup_world import PYTHON_FILES, World, git, node_files
from test_issue_131_setup import (
    HEAD,
    gate_command,
    lines,
    passed_tests,
)

OWNER_URL = "https://github.com/acme/widget/pull"
FORK_URL = f"{OWNER_URL}/41"
CJS_TEST = "const test = require('node:test');\ntest('cjs-only-ran', () => {});\n"
CJS_MIXED = "const test = require('node:test');\ntest('cjs-mixed-ran', () => {});\n"
JS_MIXED = "const test = require('node:test');\ntest('js-mixed-ran', () => {});\n"
NESTED_TEST = "const test = require('node:test');\ntest('nested-ran', () => {});\n"


def run_ok(w: World, *extra: str) -> subprocess.CompletedProcess[str]:
    r = w.run(*extra)
    assert r.returncode == 0, f"setup failed: {r.stdout!r} {r.stderr!r}"
    return r


def node_world(tmp_path: Path, tests: dict[str, str]) -> World:
    return World(tmp_path, {**node_files({"test": "node --test"}), **tests})


def clone_branch(w: World, tmp_path: Path) -> Path:
    tree = tmp_path / "tree"
    git(tmp_path, "clone", "--quiet", "--branch", HEAD, str(w.remote), str(tree))
    return tree


def brace_expand(token: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", token)
    if not m:
        return [token]
    out: list[str] = []
    for alt in m.group(1).split(","):
        out += brace_expand(token[: m.start()] + alt + token[m.end() :])
    return out


def expand(tree: Path, token: str) -> list[str]:
    """One argument of the node step as it reaches Node: a shell glob (`**` is `*`) when
    unquoted, Node's own glob (with `**`) when quoted; a plain word stays as it is."""
    quoted = token[:1] in "'\""
    word = token.strip("'\"")
    if word.startswith("-") or not re.search(r"[*?\[{]", word):
        return [word]
    out: list[str] = []
    for pattern in [word] if quoted else brace_expand(word):
        if quoted:
            hits = tree.glob(pattern)
        else:
            hits = (tree / h for h in sorted(_shell_glob(tree, pattern)))
        out += sorted(Path(h).relative_to(tree).as_posix() for h in hits if Path(h).is_file())
    return out


def _shell_glob(tree: Path, pattern: str) -> list[str]:
    return glob.glob(str(tree / pattern), recursive=False)


def node_step(command: str) -> list[str]:
    steps = [s for s in command.split("&&") if s.strip()]
    tokens = shlex.split(steps[-1], posix=False)
    assert tokens and tokens[0] == "node", f"the last step is not a node step: {command!r}"
    return tokens


def node_version() -> int:
    if shutil.which("node") is None:
        return 0
    r = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30)
    return int(re.sub(r"\D.*", "", r.stdout.strip().lstrip("v") or "0"))


def matched_files(tree: Path, command: str) -> list[str]:
    out: list[str] = []
    for token in node_step(command)[1:]:
        out += [w for w in expand(tree, token) if (tree / w).is_file()]
    return out


def run_node_step(tree: Path, command: str) -> set[str] | None:
    """Run the node step for real; the names of the passing test cases, or None (no Node 22)."""
    if node_version() < 22:
        return None
    argv = ["node"]
    for token in node_step(command)[1:]:
        argv += expand(tree, token)
    (tree / "acceptance.xml").unlink(missing_ok=True)
    r = subprocess.run(argv, cwd=tree, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, f"{argv}: {r.stdout} {r.stderr}"
    assert passed_tests(tree / "acceptance.xml") >= 1
    root = ET.parse(tree / "acceptance.xml").getroot()
    return {str(c.get("name")) for c in root.iter("testcase")}


# --- 1a. only x.test.cjs ---


def test_a_repository_with_only_a_cjs_exam_gets_a_command_that_runs_it(tmp_path: Path) -> None:
    w = node_world(tmp_path, {"tests/acceptance/x.test.cjs": CJS_TEST})
    run_ok(w)
    tree = clone_branch(w, tmp_path)
    cmd = gate_command(w)
    assert "tests/acceptance/x.test.cjs" in matched_files(tree, cmd), (
        f"the exam command does not run x.test.cjs: {cmd!r}"
    )


def test_the_cjs_exam_command_really_runs_and_reports_the_cjs_test(tmp_path: Path) -> None:
    w = node_world(tmp_path, {"tests/acceptance/x.test.cjs": CJS_TEST})
    run_ok(w)
    tree = clone_branch(w, tmp_path)
    names = run_node_step(tree, gate_command(w))
    if names is None:  # no Node 22: the command shape is asserted in the case above
        assert "tests/acceptance/x.test.cjs" in matched_files(tree, gate_command(w))
        return
    assert "cjs-only-ran" in names, f"x.test.cjs did not run: {sorted(names)}"


def test_a_cjs_exam_needs_no_starter_and_setup_adds_only_the_kit(tmp_path: Path) -> None:
    w = node_world(tmp_path, {"tests/acceptance/x.test.cjs": CJS_TEST})
    run_ok(w)
    new_tests = [f for f in w.pr_files(HEAD) if f.startswith("tests/")]
    assert new_tests == [], f"an exam exists, no starter is needed: {new_tests}"


# --- 1b. .cjs next to .js ---


def test_cjs_and_js_exams_side_by_side_both_run(tmp_path: Path) -> None:
    w = node_world(
        tmp_path,
        {"tests/acceptance/a.test.cjs": CJS_MIXED, "tests/acceptance/b.test.js": JS_MIXED},
    )
    run_ok(w)
    tree = clone_branch(w, tmp_path)
    cmd = gate_command(w)
    got = matched_files(tree, cmd)
    for f in ("tests/acceptance/a.test.cjs", "tests/acceptance/b.test.js"):
        assert f in got, f"{f} is left out of {cmd!r}"
    names = run_node_step(tree, cmd)
    if names is not None:
        assert {"cjs-mixed-ran", "js-mixed-ran"} <= names, sorted(names)


# --- 1c. exams only in a subfolder ---


def gap_warnings(r: subprocess.CompletedProcess[str]) -> list[str]:
    words = ("tests/acceptance/api", "nested", "subfolder", "subdirector")
    return [ln for ln in lines(r) if "warn" in ln.lower() and any(x in ln.lower() for x in words)]


def test_exams_only_in_a_subfolder_are_run_or_replaced_by_a_starter_or_named_in_a_warning(
    tmp_path: Path,
) -> None:
    w = node_world(tmp_path, {"tests/acceptance/api/health.test.js": NESTED_TEST})
    r = run_ok(w)
    tree = clone_branch(w, tmp_path)
    cmd = gate_command(w)
    got = matched_files(tree, cmd)
    runs_nested = "tests/acceptance/api/health.test.js" in got
    starters = [f for f in w.pr_files(HEAD) if f.startswith("tests/acceptance/")]
    runs_starter = bool(starters) and all(s in got for s in starters)
    warned = bool(gap_warnings(r))
    assert runs_nested or runs_starter or warned, (
        "the nested exam is never run, no starter runs, and no warning names the gap: "
        f"command {cmd!r}, matched {got}, output {r.stdout!r} {r.stderr!r}"
    )


def test_when_the_command_claims_to_run_the_nested_exam_it_does_run_and_pass(
    tmp_path: Path,
) -> None:
    w = node_world(tmp_path, {"tests/acceptance/api/health.test.js": NESTED_TEST})
    run_ok(w)
    tree = clone_branch(w, tmp_path)
    cmd = gate_command(w)
    if "tests/acceptance/api/health.test.js" not in matched_files(tree, cmd):
        return  # another allowed outcome; the case above holds setup to one of them
    names = run_node_step(tree, cmd)
    if names is not None:
        assert "nested-ran" in names, sorted(names)


def test_a_subfolder_only_repository_still_gets_a_pr_and_the_kit(tmp_path: Path) -> None:
    w = node_world(tmp_path, {"tests/acceptance/api/health.test.js": NESTED_TEST})
    run_ok(w)
    assert w.has_branch(HEAD)
    assert ".github/workflows/ci.yml" in w.pr_files(HEAD)
    assert any(c[:2] == ["pr", "create"] for c in w.write_calls())


# --- 2. fork pull requests named factory/setup ---


def fork_pr(number: int = 41) -> dict[str, Any]:
    return {
        "number": number,
        "url": f"{OWNER_URL}/{number}",
        "headRefName": HEAD,
        "baseRefName": "main",
        "state": "OPEN",
        "title": "someone else's setup",
        "body": "",
        "isCrossRepository": True,
        "headRepositoryOwner": {"login": "stranger"},
    }


def own_pr(number: int = 7) -> dict[str, Any]:
    return {
        **fork_pr(number),
        "title": "Make the repository factory-ready",
        "isCrossRepository": False,
        "headRepositoryOwner": {"login": "acme"},
    }


def py_world(tmp_path: Path, prs: list[dict[str, Any]]) -> World:
    w = World(tmp_path, PYTHON_FILES)
    w.set_state(prs=prs, strict_json=True)
    return w


def test_an_open_fork_pr_named_factory_setup_is_not_this_repositorys_setup_pr(
    tmp_path: Path,
) -> None:
    w = py_world(tmp_path, [fork_pr()])
    r = run_ok(w)
    out = r.stdout + r.stderr
    assert "already set up" not in out.lower(), out
    assert w.has_branch(HEAD), "setup did not push factory/setup"
    assert any(c[:2] == ["pr", "create"] for c in w.write_calls()), w.write_calls()


def test_with_a_fork_pr_open_setup_prints_its_own_new_pr_url_not_the_forks(
    tmp_path: Path,
) -> None:
    w = py_world(tmp_path, [fork_pr()])
    r = run_ok(w)
    assert FORK_URL not in r.stdout + r.stderr
    last = lines(r)[-1]
    assert re.fullmatch(re.escape(OWNER_URL) + r"/\d+", last), r.stdout
    assert last != FORK_URL


def test_an_own_open_setup_pr_still_means_already_set_up_and_nothing_is_pushed(
    tmp_path: Path,
) -> None:
    w = py_world(tmp_path, [own_pr()])
    before = w.refs()
    r = run_ok(w)
    assert f"{OWNER_URL}/7" in r.stdout or "already set up" in r.stdout.lower(), r.stdout
    assert not w.has_branch(HEAD)
    assert w.refs() == before
    assert not any(c[:2] == ["pr", "create"] for c in w.write_calls())


def test_with_a_fork_pr_and_an_own_pr_open_the_own_one_is_the_answer(tmp_path: Path) -> None:
    w = py_world(tmp_path, [fork_pr(41), own_pr(7)])
    r = run_ok(w)
    assert f"{OWNER_URL}/7" in r.stdout, r.stdout
    assert FORK_URL not in r.stdout
    assert not w.has_branch(HEAD)
    assert not any(c[:2] == ["pr", "create"] for c in w.write_calls())
