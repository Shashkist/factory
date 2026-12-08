"""Issue #352 (from #350, D117): CI runs the acceptance exam in parallel workers.

The serial exam took 17 to 25+ minutes on hosted runners. The goal is the same cases, the same
junit file and the same junit gate, run by several pytest-xdist workers. A local `-n 8` trial on
Windows lost a worker ("node down: Not properly terminated") because some exams start and stop
process trees. The exam pins, with no network and no GitHub:

  Command   the `acceptance` job of ci.yml (read as YAML) still calls the pinned junit-gate
            workflow, still writes acceptance.xml, and its `test-command`
              - loads pytest-xdist explicitly with `-p xdist` (the gate sets
                PYTEST_DISABLE_PLUGIN_AUTOLOAD=1, and #61 keeps that defence on),
              - runs more than one worker (`-n auto` or `-n <N>` with N >= 2),
              - distributes with `--dist loadgroup`, so tests of one xdist group share a worker,
              - does not drop cases (`-k`, `-m`, `--deselect`, `--ignore*`, `-x`, `--maxfail`,
                `--collect-only`).
  Dev dep   `pytest-xdist` is in the `dev` dependency group of pyproject.toml and pinned in
            uv.lock.
  Groups    every exam module that starts or stops process trees (see TREE_PATTERNS: child
            processes, process groups, signals, kill commands, or a helper module that does
            so), and every runner, standby and progress exam (by file name), carries a
            module-level `pytestmark = pytest.mark.xdist_group("<name>")`, all with the same
            name: one worker runs them all. A new such exam cannot slip in unmarked.
  Behaviour the command's own xdist options (`-p xdist`, workers, `--dist`) run a scratch suite
            with two grouped modules and one ungrouped module: the grouped tests share one
            worker, the ungrouped ones spread over several, the junit file lists every case
            once and has no skip.
  No loss   a serial and a parallel `--collect-only -q` of tests/acceptance give the same node
            ids, the same number of them, and every id once.

Older exams stay as strict as they are: #61 still pins the rest of the command word for word.
"""

import ast
import os
import re
import shlex
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import yaml
from helpers import ROOT, workflow_text

ACCEPTANCE = ROOT / "tests" / "acceptance"
JUNIT_USES = re.compile(r"^Shashkist/factory/\.github/workflows/junit-gate\.yml@[0-9a-f]{40}$")

# Patterns of exams that start or stop process trees. Written with a bracketed first letter so this
# file does not match its own patterns.
TREE_PATTERNS = re.compile(
    r"[P]open\(|[t]askkill|os\.[k]ill\(|[k]illpg|[C]REATE_NEW_PROCESS_GROUP|[s]tart_new_session"
    r"|\.[s]end_signal\(|\.[t]erminate\(\)|\.[k]ill\(\)|[s]etsid|[C]TRL_BREAK_EVENT"
)
# The #352 issue names these three families; they are grouped by file name as well.
TREE_FILE_NAMES = re.compile(r"runner|standby|progress")

# Exams that must be found by the rules above (a regression in the detector fails here).
KNOWN_TREE_EXAMS = {
    "test_issue_133_runner.py",
    "test_issue_140_runner.py",
    "test_issue_160_runner_followups.py",
    "test_issue_235_runner_followups_2.py",
    "test_issue_281_standby.py",
    "test_issue_13_progress.py",
    "test_issue_280_retro_actions_followups.py",
    "ported/test_factory_progress.py",
}


# ---------------------------------------------------------------- the real ci.yml


def acceptance_job() -> dict[str, Any]:
    data = yaml.safe_load(workflow_text("ci.yml"))
    job = data["jobs"]["acceptance"]
    assert isinstance(job, dict), job
    return job


def ci_command() -> list[str]:
    cmd = (acceptance_job().get("with") or {}).get("test-command")
    assert isinstance(cmd, str) and cmd.strip(), "the acceptance job has no test-command"
    return shlex.split(cmd)


def option_values(argv: list[str], *names: str) -> list[str]:
    """Every value of an option, in the forms `--opt v`, `--opt=v`, and (short) `-nV`."""
    found: list[str] = []
    for i, tok in enumerate(argv):
        for name in names:
            if tok == name and i + 1 < len(argv):
                found.append(argv[i + 1])
            elif tok.startswith(name + "=") and name.startswith("--"):
                found.append(tok[len(name) + 1 :])
            elif not name.startswith("--") and tok.startswith(name) and len(tok) > len(name):
                found.append(tok[len(name) :])
    return found


def workers_of(argv: list[str]) -> list[str]:
    return option_values(argv, "-n", "--numprocesses")


def test_the_acceptance_job_still_calls_the_pinned_junit_gate_with_the_same_junit_file() -> None:
    job = acceptance_job()
    assert JUNIT_USES.match(str(job.get("uses", ""))), job.get("uses")
    argv = ci_command()
    assert option_values(argv, "--junitxml") == ["acceptance.xml"], argv
    assert (job.get("with") or {}).get("junit-file", "acceptance.xml") == "acceptance.xml"
    assert "tests/acceptance" in argv, argv


def test_the_command_runs_the_exam_in_more_than_one_pytest_xdist_worker() -> None:
    values = workers_of(ci_command())
    assert len(values) == 1, f"expected one -n/--numprocesses option, got {values}"
    assert values[0] == "auto" or (values[0].isdigit() and int(values[0]) >= 2), values


def test_the_command_distributes_with_loadgroup_so_a_group_stays_in_one_worker() -> None:
    assert option_values(ci_command(), "--dist") == ["loadgroup"], ci_command()


def test_the_command_loads_pytest_xdist_explicitly_because_the_gate_disables_autoload() -> None:
    argv = ci_command()
    explicit = [argv[i + 1] for i, tok in enumerate(argv[:-1]) if tok == "-p"]
    explicit += [tok[2:] for tok in argv if tok.startswith("-p") and len(tok) > 2 and tok != "-p"]
    assert "xdist" in explicit, argv
    assert "no:xdist" not in explicit, argv
    with_ = acceptance_job().get("with") or {}
    assert with_.get("disable-pytest-plugin-autoload", True) is True, with_


def test_the_command_drops_no_case() -> None:
    argv = ci_command()
    banned = (
        "-k", "-m", "--deselect", "--ignore", "--ignore-glob", "-x", "--exitfirst", "--maxfail",
        "--collect-only", "--co", "--lf", "--last-failed", "--sw", "--stepwise", "--nf",
    )  # fmt: skip
    for tok in argv:
        bare = tok.split("=", 1)[0]
        assert bare not in banned, f"{tok!r} could drop cases from the exam: {argv}"
        assert not re.fullmatch(r"-[km]\S+", tok), f"{tok!r} could drop cases: {argv}"


# ---------------------------------------------------------------- the dev dependency


def test_pytest_xdist_is_a_dev_dependency_and_pinned_in_the_lock_file() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev = pyproject["dependency-groups"]["dev"]
    assert any(re.match(r"pytest-xdist\b", str(d)) for d in dev), dev
    for old in ("ruff", "mypy", "pytest", "types-PyYAML"):
        assert any(str(d).startswith(old) for d in dev), f"{old} left the dev group: {dev}"
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {p["name"]: p for p in lock["package"]}
    assert "pytest-xdist" in locked, "uv.lock does not pin pytest-xdist"
    assert re.fullmatch(r"\d+(\.\d+)*", locked["pytest-xdist"]["version"]), locked["pytest-xdist"]
    assert "execnet" in locked, "uv.lock does not pin execnet (pytest-xdist needs it)"
    assert any(
        d["name"] == "pytest-xdist"
        for d in lock["package"][[p["name"] for p in lock["package"]].index("factory-tools")][
            "dev-dependencies"
        ]["dev"]
    ), "uv.lock does not list pytest-xdist in the dev group of factory-tools"


# ---------------------------------------------------------------- the process-tree exams


def exam_sources() -> dict[str, str]:
    return {
        p.relative_to(ACCEPTANCE).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(ACCEPTANCE.rglob("*.py"))
        if "__pycache__" not in p.parts
    }


def tree_exams() -> set[str]:
    """Exam modules (test_*.py) that start or stop process trees, directly or by a helper."""
    sources = exam_sources()
    helpers = {
        Path(rel).stem
        for rel, text in sources.items()
        if not Path(rel).name.startswith("test_") and TREE_PATTERNS.search(text)
    }
    found: set[str] = set()
    for rel, text in sources.items():
        name = Path(rel).name
        if not name.startswith("test_"):
            continue
        if TREE_PATTERNS.search(text) or TREE_FILE_NAMES.search(name):
            found.add(rel)
        elif any(re.search(rf"\b{re.escape(h)}\b", text) for h in helpers):
            found.add(rel)
    return found


def group_names(text: str) -> list[str]:
    """Names of the xdist groups set by a module-level `pytestmark` (empty: not grouped)."""
    names: list[str] = []
    for node in ast.parse(text).body:
        is_mark = isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets
        )
        if not is_mark:
            continue
        for call in ast.walk(node.value):  # type: ignore[attr-defined]
            if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)):
                continue
            if call.func.attr != "xdist_group":
                continue
            args = list(call.args) + [k.value for k in call.keywords if k.arg == "name"]
            if args and isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
                names.append(args[0].value)
    return names


def test_the_detector_finds_the_runner_progress_and_standby_exams() -> None:
    assert KNOWN_TREE_EXAMS <= tree_exams(), sorted(KNOWN_TREE_EXAMS - tree_exams())


def test_every_exam_that_starts_or_stops_process_trees_is_in_an_xdist_group() -> None:
    sources = exam_sources()
    unmarked = [rel for rel in sorted(tree_exams()) if not group_names(sources[rel])]
    assert not unmarked, (
        "these exams start or stop process trees and need a module-level "
        f'pytestmark = pytest.mark.xdist_group("<name>"): {unmarked}'
    )


def test_all_process_tree_exams_share_one_group_so_one_worker_runs_them() -> None:
    sources = exam_sources()
    names = {n for rel in tree_exams() for n in group_names(sources[rel])}
    assert len(names) == 1, f"expected one group name for all of them, got {sorted(names)}"
    only_one = sum(
        1 for rel in tree_exams() if len(group_names(sources[rel])) == 1
    )
    assert only_one == len(tree_exams()), "an exam sets more than one group"


# ---------------------------------------------------------------- behaviour of the options


SCRATCH_TESTS = '''
import os, time
from pathlib import Path
import pytest
{mark}
OUT = Path(os.environ["SCRATCH_OUT"])

@pytest.mark.parametrize("i", range(12))
def test_case(i):
    time.sleep(0.25)
    (OUT / f"{{__name__}}.{{i}}").write_text(os.environ.get("PYTEST_XDIST_WORKER", "none"))
'''


def xdist_options_of_ci(workers: str = "3") -> list[str]:
    """The command's own `-p xdist`, worker count (capped to a fixed one) and `--dist` mode."""
    argv = ci_command()
    dist = option_values(argv, "--dist")
    assert dist, f"no --dist in {argv}"
    assert workers_of(argv), f"no -n in {argv}"
    return ["-p", "xdist", "-n", workers, "--dist", dist[0]]


def scratch_env(out: Path) -> dict[str, str]:
    e = dict(os.environ)
    with_ = acceptance_job().get("with") or {}
    # The gate's default: plugins are not auto-loaded unless the caller turns that off.
    if with_.get("disable-pytest-plugin-autoload", True):
        e["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    else:
        e.pop("PYTEST_DISABLE_PLUGIN_AUTOLOAD", None)
    e["SCRATCH_OUT"] = str(out)
    return e


def test_groups_share_a_worker_others_spread_and_the_junit_file_lists_every_case_once(
    tmp_path: Path,
) -> None:
    suite = tmp_path / "suite"
    suite.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    group = 'pytestmark = pytest.mark.xdist_group("trees")'
    (suite / "test_a.py").write_text(SCRATCH_TESTS.format(mark=group), encoding="utf-8")
    (suite / "test_b.py").write_text(SCRATCH_TESTS.format(mark=group), encoding="utf-8")
    (suite / "test_c.py").write_text(SCRATCH_TESTS.format(mark=""), encoding="utf-8")
    report = tmp_path / "scratch.xml"
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(suite), "-q", "-p", "no:cacheprovider",
         f"--junitxml={report}", *xdist_options_of_ci()],  # fmt: skip
        cwd=tmp_path,
        env=scratch_env(out),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    ran = {p.name: p.read_text(encoding="utf-8") for p in out.iterdir()}
    assert len(ran) == 36, f"every case must run once: {len(ran)} results"
    grouped = {w for name, w in ran.items() if name.startswith(("test_a", "test_b"))}
    assert len(grouped) == 1 and "none" not in grouped, (
        f"a group was split over {grouped}: --dist loadgroup is not honoured "
        "(pytest 9.2 with pytest-xdist 3.8.0 ignores xdist_group; pin pytest below 9.2)"
    )
    spread = {w for name, w in ran.items() if name.startswith("test_c")}
    assert len(spread) >= 2 and "none" not in spread, f"no parallelism: ungrouped ran on {spread}"
    cases = list(ET.parse(report).getroot().iter("testcase"))
    assert len(cases) == 36, f"the junit file lists {len(cases)} cases, expected 36"
    assert len({(c.get("classname"), c.get("name")) for c in cases}) == 36
    assert not [c for c in cases if c.find("skipped") is not None], "a case was skipped"
    assert not [c for c in cases if c.find("failure") is not None or c.find("error") is not None]


# ---------------------------------------------------------------- no case lost


def collect_ids(extra: list[str]) -> list[str]:
    argv = [
        sys.executable, "-m", "pytest", "-c", "pytest.ini", "tests/acceptance", "-q",
        "-o", "addopts=", "--confcutdir=tests", "--collect-only", "-p", "no:cacheprovider",
        *extra,
    ]  # fmt: skip
    proc = subprocess.run(
        argv, cwd=ROOT, env=scratch_env(ROOT), capture_output=True, text=True, timeout=900
    )
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.startswith("tests/") and "::" in ln]


def test_a_serial_and_a_parallel_collection_give_the_same_node_ids() -> None:
    serial = collect_ids([])
    parallel = collect_ids(xdist_options_of_ci("2"))
    assert len(serial) > 1000, f"the serial collection looks wrong: {len(serial)} ids"
    assert len(parallel) == len(serial), f"{len(parallel)} parallel ids, {len(serial)} serial"
    assert len(set(parallel)) == len(parallel), "a node id is collected twice in parallel"
    assert sorted(parallel) == sorted(serial), "the parallel run collects other cases"
