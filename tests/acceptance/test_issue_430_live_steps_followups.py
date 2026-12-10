"""Issue #430 (follow-ups of #301, D132 amendment 2): live steps never reach the real `gh` in an exam,
one deadline bounds the visibility checks of a render, and the progress hook imports less.

WHAT IS PINNED (outcomes)

 1. Every acceptance module that renders live steps (found by search, not from a list: a module that
    calls `progress render`, `progress publish`, `render(` or `fp.render(`, other than the renderers of
    claims, issue locks and the methodology) is run
    in its own pytest subprocess with a recorder of started `gh` processes. The recorder is a
    `sitecustomize` (patched `subprocess.Popen`) that appends the argv of every `gh` process to a log and
    then starts a stand-in that exits 1 instead, so no real GitHub call happens. It is also handed to
    every Python child that gets an explicit environment without it (an exam that builds `PYTHONPATH`
    itself, as the #117 exam does), at the end of that path: a fake `gh` that the exam module installs
    first on the path (conftest's `PUBLIC_VISIBILITY_EXAMS`, or an exam's own `sitecustomize`) comes
    first and keeps working, and the recorder then sees only what would have reached the real `gh`. On a
    POSIX host a `gh` script first on PATH records too. Zero `gh repo view ... --json visibility`
    calls may be recorded, for each module. Each module is its own test case, so a failure names it.
 2. A render of three listed names whose `gh` answers each hang for far longer than the deadline ends
    within the deadline plus a margin, and all three names are redacted. A control with the same three
    names answered PUBLIC at once keeps every text (redacting always fails it).
 3. `progress hook` loads at most 4 `factory_tools` modules (the #117 exam allows 5): the package,
    `__main__`, `progress` and `hook_io`, and not `factory_tools.visibility`, which is imported when the
    first name is asked.

ASSUMPTIONS FOR THE MANAGER TO RECORD (the issue leaves them open)

 a. The deadline is one overall budget of 10 s for all visibility checks of one render (decided by the
    manager), not 10 s per name. Today `visibility.GH_TIMEOUT = 10` applies per name, in sequence: three
    hung names take 30 s, against the publish watchdog of `LF_PUBLISH_TIMEOUT_S` (30) + 15 = 45 s, and
    more names than four would exceed the watchdog. Names not answered by the deadline are private.
 b. The margin is 6 s for process start and writing on a loaded Windows or CI host. The case is red on
    code that waits 10 s per name (3 x 10 s = 30 s plus start is far above 16 s).
 c. "Hang" is a `gh` that sleeps 120 s and prints nothing. The tool's own warning lines are not pinned
    (a name never asked may print none).

All values are synthetic: fake repositories, titles that start with PRIV, no token of any kind.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from helpers import ROOT, SRC, env

# The timed and import-counting cases run in the process-trees worker (#352), apart from the heavy module runs.
process_trees = pytest.mark.xdist_group("process-trees")

ACCEPTANCE = ROOT / "tests" / "acceptance"
THIS_FILE = Path(__file__).resolve()

DEADLINE_S = 10  # the one overall budget for the visibility checks of a render (assumption a)
MARGIN_S = 6  # process start on a loaded host (assumption b)
HANG_S = 120  # how long a hung gh sleeps, far past the deadline
MAX_FACTORY_MODULES = 4  # #430 criterion 3 (the #117 exam allows 5)

# ---- the recorder of started gh processes ---------------------------------------------------------------

RECORDER = '''\
import json
import os
import subprocess
import sys

_LOG = {log!r}
_DIR = {folder!r}
_init = subprocess.Popen.__init__


def _argv(args):
    if isinstance(args, (list, tuple)):
        return [str(x) for x in args]
    return str(args).split()


def _patched(self, args, *a, **k):
    argv = _argv(args)
    if argv and os.path.basename(argv[0]).lower() in ("gh", "gh.exe", "gh.cmd"):
        with open(_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(" ".join(argv)) + "\\n")
        args = [sys.executable, "-c", "import sys; sys.exit(1)"]  # no real GitHub call
    env = k.get("env")
    if isinstance(env, dict):
        parts = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
        if _DIR not in parts:  # last: a fake gh the exam installs first keeps working
            k["env"] = {{**env, "PYTHONPATH": os.pathsep.join([*parts, _DIR])}}
    _init(self, args, *a, **k)


subprocess.Popen.__init__ = _patched

# keep any other sitecustomize on the path working (conftest's fake gh, an exam's own)
_here = os.path.normcase(os.path.abspath(_DIR))
for _p in sys.path:
    if not _p or os.path.normcase(os.path.abspath(_p)) == _here:
        continue
    _c = os.path.join(_p, "sitecustomize.py")
    if os.path.isfile(_c):
        with open(_c, encoding="utf-8") as _f:
            exec(compile(_f.read(), _c, "exec"), {{"__name__": "sitecustomize"}})
        break
'''

POSIX_SHIM = '#!/bin/sh\necho "gh $*" >> "{log}"\nexit 1\n'


def make_recorder(base: Path) -> tuple[Path, Path, Path]:
    """(folder for PYTHONPATH, folder for PATH, log file)."""
    folder = base / "recorder"
    folder.mkdir(parents=True)
    log = base / "gh_started.log"
    (folder / "sitecustomize.py").write_text(RECORDER.format(log=str(log), folder=str(folder)), encoding="utf-8")
    bin_dir = base / "recorder_bin"
    bin_dir.mkdir()
    if os.name != "nt":
        shim = bin_dir / "gh"
        shim.write_text(POSIX_SHIM.format(log=str(log)), encoding="utf-8")
        shim.chmod(0o755)
    return folder, bin_dir, log


def started(log: Path) -> list[str]:
    if not log.is_file():
        return []
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line) if line.startswith('"') else line)
    return out


def is_visibility_call(line: str) -> bool:
    return bool(re.search(r"\brepo\s+view\b", line)) and "--json" in line and "visibility" in line


def recorder_env(folder: Path, bin_dir: Path) -> dict[str, str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith(("LF_", "PYTEST_"))}
    e["PYTHONPATH"] = str(folder)
    e["PATH"] = str(bin_dir) + os.pathsep + e.get("PATH", "")
    e["PYTHONIOENCODING"] = "utf-8"
    return e


# ---- the modules that render live steps (found by search) -----------------------------------------------

_RENDERS = re.compile(r"progress render|progress publish|\.render\(|(?<![\w.])render\(|\"render\"|'render'|\"publish\"")
_OTHER_RENDERERS = re.compile(r"\b(?:claims|issue_lock|methodology)\.render\(")


def renderer_modules() -> list[Path]:
    found = []
    for p in sorted(ACCEPTANCE.rglob("test_*.py")):
        if p.resolve() == THIS_FILE:
            continue
        text = _OTHER_RENDERERS.sub("", p.read_text(encoding="utf-8"))
        # some exams reach the renderer through a shared base module and never say `progress` (#551, #68)
        if _RENDERS.search(text) and not re.search(r'"methodology",\s*"render"', text):
            found.append(p)
    return found


MODULES = renderer_modules()
# modules that must be among the ones found, or the search is broken (the four of #430 and the older ones)
KNOWN = (
    "test_issue_551_redaction_gaps", "test_issue_140_live", "test_issue_376_progress_repos_file",
    "test_issue_117_progress_hook_import_path", "test_issue_13_progress", "test_factory_progress",
    "test_factory_crew", "test_issue_22_redaction", "test_issue_301_live_steps_visibility",
)  # fmt: skip


def run_recorded(path: Path, base: Path) -> tuple[list[str], int, str]:
    """Run one acceptance module in its own pytest with the recorder; (gh processes started, exit code, tail)."""
    folder, bin_dir, log = make_recorder(base)
    rel = path.relative_to(ROOT).as_posix()
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-c", "pytest.ini", rel, "-q", "-o", "addopts=",
         "--confcutdir=tests", "-p", "no:cacheprovider", "--basetemp", str(base / "tmp")],
        cwd=ROOT, env=recorder_env(folder, bin_dir), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=2400,
    )  # fmt: skip
    return started(log), r.returncode, (r.stdout + r.stderr)[-600:]


def test_c1_the_search_finds_the_modules_that_render_live_steps() -> None:
    names = {p.stem for p in MODULES}
    missing = [k for k in KNOWN if k not in names]
    assert not missing, f"the search for renderer modules missed {missing}; found {sorted(names)}"


def test_c1_the_recorder_sees_a_gh_visibility_call_and_stops_it(tmp_path: Path) -> None:
    """Control: a child that asks `gh repo view ... --json visibility` is recorded (so a silent log means
    something) and gets a failing stand-in, with no real GitHub call."""
    folder, bin_dir, log = make_recorder(tmp_path)
    code = (
        "import subprocess;"
        "r = subprocess.run(['gh', 'repo', 'view', 'acme/probe', '--json', 'visibility'], capture_output=True);"
        "print(r.returncode)"
    )
    r = subprocess.run([sys.executable, "-c", code], env=recorder_env(folder, bin_dir), capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "1", r.stdout + r.stderr
    calls = started(log)
    assert len(calls) == 1 and is_visibility_call(calls[0]), f"recorded {calls}"


def test_c1_the_recorder_follows_a_child_that_builds_its_own_pythonpath(tmp_path: Path) -> None:
    """Control for the #117 shape: the parent gives its child an explicit PYTHONPATH without the recorder."""
    folder, bin_dir, log = make_recorder(tmp_path)
    inner = "import subprocess; subprocess.run(['gh', 'repo', 'view', 'acme/probe', '--json', 'visibility'], capture_output=True)"
    outer = (
        "import os, subprocess, sys;"
        f"e = dict(os.environ, PYTHONPATH={str(SRC)!r});"
        f"subprocess.run([sys.executable, '-c', {inner!r}], env=e)"
    )
    r = subprocess.run([sys.executable, "-c", outer], env=recorder_env(folder, bin_dir), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    calls = started(log)
    assert len(calls) == 1 and is_visibility_call(calls[0]), f"the grandchild's gh call was not recorded: {calls}"


@pytest.mark.parametrize("path", MODULES, ids=[p.stem for p in MODULES])
def test_c1_no_exam_module_that_renders_live_steps_reaches_the_real_gh_for_visibility(tmp_path: Path, path: Path) -> None:
    # not in the process-trees group: with `--dist loadgroup` these spread over the workers
    calls, code, tail = run_recorded(path, tmp_path)
    assert code in (0, 1), f"pytest did not run {path.name} (exit {code}): {tail}"
    visibility = [c for c in calls if is_visibility_call(c)]
    assert visibility == [], (
        f"{path.name} started {len(visibility)} `gh repo view ... --json visibility` process(es) that no fake answered, "
        f"for example: {visibility[:3]}; add it to PUBLIC_VISIBILITY_EXAMS (tests/acceptance/conftest.py) or give it its own fake"
    )


# ---- criterion 2: one deadline for the visibility checks of a render -----------------------------------

NAMES = ("acme/hang-a", "acme/hang-b", "acme/hang-c")
STEP_KINDS = ("TITLE", "DETAIL", "AGENT", "SUBSTEP")

HANGING_GH = f"import time\ntime.sleep({HANG_S})\n"
PUBLIC_GH = "import json\nprint(json.dumps({'visibility': 'PUBLIC'}))\n"

SITECUSTOMIZE = '''\
import shutil
import subprocess
import sys

_FAKE = {fake!r}
_init = subprocess.Popen.__init__
_which = shutil.which


def _patched(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and args and str(args[0]) in ("gh", "gh.exe"):
        args = [sys.executable, _FAKE, *args[1:]]
    _init(self, args, *a, **k)


def _which_gh(cmd, *a, **k):
    return _which(cmd, *a, **k) or ("gh" if str(cmd) in ("gh", "gh.exe") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_gh
'''


def text_of(repo: str, kind: str) -> str:
    return f"PRIV-{kind}-{repo.split('/')[1].upper()}-430"


class World:
    def __init__(self, base: Path, fake_source: str) -> None:
        self.base = base
        self.cwd = base / "work"
        self.cwd.mkdir()
        self.out = base / "live.json"
        repos = base / "repos.yaml"
        repos.write_text(
            "".join(f"- repo: {n}\n  default: {'true' if i == 0 else 'false'}\n" for i, n in enumerate(NAMES)),
            encoding="utf-8",
        )
        fake = base / "fake_gh.py"
        fake.write_text(fake_source, encoding="utf-8")
        site = base / "site_py"
        site.mkdir()
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
        self.env = env({
            "LF_PROGRESS_FILE": str(base / "progress.jsonl"),
            "LF_REPOS_FILE": str(repos),
            "HOME": str(base),
            "USERPROFILE": str(base),
            "LOCALAPPDATA": str(base),
            "XDG_CONFIG_HOME": str(base),
        })  # fmt: skip
        self.env.pop("LF_CREW_DIR", None)
        self.env["PYTHONPATH"] = str(site) + os.pathsep + self.env["PYTHONPATH"]

    def cli(self, *args: str, stdin: str = "", timeout: float = 150) -> tuple[subprocess.CompletedProcess[str], float]:
        t0 = time.monotonic()
        with open(self.base / "stdout.txt", "w", encoding="utf-8") as so, open(self.base / "stderr.txt", "w", encoding="utf-8") as se:
            r = subprocess.run(
                [sys.executable, "-m", "factory_tools", "progress", *args],
                cwd=self.cwd, env=self.env, input=stdin, stdout=so, stderr=se, text=True, encoding="utf-8", timeout=timeout,
            )  # fmt: skip
        took = time.monotonic() - t0
        r.stdout = (self.base / "stdout.txt").read_text(encoding="utf-8", errors="replace")
        r.stderr = (self.base / "stderr.txt").read_text(encoding="utf-8", errors="replace")
        return r, took

    def add_steps(self) -> None:
        r, _ = self.cli("pass-start", "--pass-no", "1")
        assert r.returncode == 0, r.stdout + r.stderr
        for n, repo in enumerate(NAMES):
            r, _ = self.cli(
                "add", "--repo", repo, "--issue", str(30 + n),
                "--title", text_of(repo, "TITLE"), "--agent", text_of(repo, "AGENT"),
                "--role", "implementer", "--station", "build", "--substep", text_of(repo, "SUBSTEP"),
                "--status", "start", "--detail-file", "-", stdin=text_of(repo, "DETAIL"),
            )  # fmt: skip
            assert r.returncode == 0, r.stdout + r.stderr

    def render(self) -> tuple[str, float, subprocess.CompletedProcess[str]]:
        r, took = self.cli("render", "--out", str(self.out))
        assert r.returncode == 0, r.stdout + r.stderr
        return self.out.read_text(encoding="utf-8"), took, r


def leaked(raw: str, repo: str) -> list[str]:
    return [k for k in STEP_KINDS if text_of(repo, k) in raw]


@process_trees
def test_c2_three_hung_visibility_answers_end_within_the_deadline_and_all_three_are_redacted(tmp_path: Path) -> None:
    w = World(tmp_path, HANGING_GH)
    w.add_steps()
    raw, took, r = w.render()
    assert took <= DEADLINE_S + MARGIN_S, (
        f"render took {took:.1f} s with three hung `gh` answers; the one deadline is {DEADLINE_S} s "
        f"(plus {MARGIN_S} s margin); 3 names x {DEADLINE_S} s in sequence is {3 * DEADLINE_S} s. stderr: {r.stderr[-400:]}"
    )
    for repo in NAMES:
        assert leaked(raw, repo) == [], f"{repo}: live.json holds {leaked(raw, repo)} although its visibility was never answered"
    assert json.loads(raw)["schema"] == 1


@process_trees
def test_c2_the_agents_of_the_unanswered_names_show_as_private_n(tmp_path: Path) -> None:
    w = World(tmp_path, HANGING_GH)
    w.add_steps()
    raw, took, _ = w.render()
    assert took <= DEADLINE_S + MARGIN_S, f"render took {took:.1f} s"
    assert len(set(re.findall(r"private-\d+", raw))) >= 3, "the three agents are not drawn as private-N"


@process_trees
def test_c2_control_three_names_answered_public_at_once_keep_every_text(tmp_path: Path) -> None:
    w = World(tmp_path, PUBLIC_GH)
    w.add_steps()
    raw, _, _ = w.render()
    for repo in NAMES:
        assert leaked(raw, repo) == list(STEP_KINDS), f"{repo}: the public repository lost {set(STEP_KINDS) - set(leaked(raw, repo))}"


# ---- criterion 3: the progress hook loads at most 4 factory_tools modules ---------------------------

_IMPORT_LINE = re.compile(r"^import time:\s+\d+ \|\s+\d+ \|(\s*)(\S+)\s*$")

HOOK_PAYLOAD = {
    "hook_event_name": "PreToolUse",
    "session_id": "sess430",
    "tool_name": "Bash",
    "tool_use_id": "toolu430",
    "tool_input": {"command": "echo hello"},
}


@pytest.fixture(scope="module")
def hook_run(tmp_path_factory: pytest.TempPathFactory):
    base = tmp_path_factory.mktemp("hook")
    events = base / "progress.jsonl"
    e = {k: v for k, v in os.environ.items() if not k.startswith("LF_")}
    e["PYTHONPATH"] = str(SRC)
    e["HOME"] = e["USERPROFILE"] = str(base)
    e.pop("PYTHONSTARTUP", None)
    e["LF_PROGRESS_FILE"] = str(events)
    r = subprocess.run(
        [sys.executable, "-P", "-X", "importtime", "-m", "factory_tools", "progress", "hook"],
        input=json.dumps(HOOK_PAYLOAD), capture_output=True, text=True, env=e, timeout=120, cwd=str(base),
    )  # fmt: skip
    return r, events


def loaded(stderr: str) -> set[str]:
    return {m.group(2) for line in stderr.splitlines() if (m := _IMPORT_LINE.match(line))}


@process_trees
def test_c3_the_probe_sees_the_hook_and_the_hook_still_writes_its_event(hook_run) -> None:
    r, events = hook_run
    assert r.returncode == 0, r.stderr[-500:]
    assert "factory_tools.progress" in loaded(r.stderr), "the import probe lists nothing of this run"
    assert len(events.read_text(encoding="utf-8").splitlines()) == 1


@process_trees
def test_c3_the_progress_hook_loads_at_most_four_factory_tools_modules(hook_run) -> None:
    r, _ = hook_run
    ours = sorted(m for m in loaded(r.stderr) if m.split(".")[0] == "factory_tools")
    assert len(ours) <= MAX_FACTORY_MODULES, f"{len(ours)} factory_tools modules: {ours}"


@process_trees
def test_c3_the_hook_does_not_import_the_visibility_check(hook_run) -> None:
    r, _ = hook_run
    assert "factory_tools.visibility" not in loaded(r.stderr), "the hook imports factory_tools.visibility before any name is asked"
