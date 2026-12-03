"""Exam for #174: `factory-tools retro drift`, the architecture drift check (spec section 20,
agenda item 3).

The issue leaves the command line open; this exam is the contract. It is deterministic and
offline: it reads the working tree, the profile, the design spec and the decisions log. It never
runs `git`, never starts `gh`, never touches the network and never reads the clock.

Command line (run in the checkout, cwd = repository root):

    factory-tools retro drift [--profile PATH] [--spec PATH] [--decisions PATH] [--report PATH]

  --profile    default `.factory/factory.yaml`. Loaded with the real profile loader. The
               repository root is the parent of `.factory/` when the profile sits there, else
               the working directory (as `retro due` and `retro collect`). `areas` declares
               the areas: name -> non-empty list of globs, matched against repository-relative
               POSIX paths.
  --spec       default: the profile's `planning.spec` when set, else no module-map check.
               The module map is the first fenced code block (``` or ~~~, any language tag)
               after a Markdown heading whose text is `Module map` (case-insensitive). Each
               non-empty line of the block is one repository-relative file path; a line
               starting with `#` is a comment. A declared path that does not exist in the
               tree is a `missing-module` drift item.
  --decisions  default: the profile's `owner_files.decisions` (default
               `.factory/DECISIONS.md`), resolved against the repository root. Entries start
               at a line matching `## D<n>` (word boundary) and end before the next line
               starting `## `. An entry is "in force" when its first non-empty line after the
               heading contains `in force` (case-insensitive). Each line matching
               `Subject: <path>` (case-insensitive, optional backticks) names a file subject.
               An in-force entry with a subject path missing from the tree is a `decision`
               drift item.
  --report     optional path to an existing retro report. The body under the
               `3. Architecture drift` heading (any level 1-6, title case-insensitive) is
               replaced by the drift lines (one per line) or by `No architecture drift.`
               when clean. Every byte outside that section is unchanged. Without `--report`
               the command writes no file.

Import graph. Every `*.py` file in the tree is parsed with `ast`. Absolute imports only:
`import a.b` and `from a.b import c` name the target module `a.b` (relative imports,
`level > 0`, are ignored). A file's module name is its repository-relative path with a
leading `src/` segment removed when present, `.py` removed, `/` replaced by `.`, and a
trailing `.__init__` removed (`src/acme/web/app.py` -> `acme.web.app`). The target file is
the indexed file with exactly that module name; an unresolved name is external and ignored.
An import whose source file and target file both match declared areas, and whose areas
differ, is an `area-import` drift item.

Output (stdout, UTF-8, one record per line; no other line starts with `drift `):

  drift area-import <file>:<line> <from-area> -> <to-area> <module>
  drift missing-module <path>
  drift decision <D<n>> <path>

  `<file>` is the repository-relative POSIX path of the importing file, `<line>` the
  1-based line of the import statement, `<module>` the dotted target module. `<path>` is
  the path exactly as declared in the module map or the `Subject:` line (POSIX slashes).
  Items are sorted by their rendered line. When there are no items stdout is exactly
  `no drift`.

Exit codes:
  0  scan ran, no drift item (`no drift` on stdout)
  1  scan ran, at least one drift item (the `drift ...` lines on stdout)
  2  usage error: bad arguments, or an unreadable `--report` file, or a report with no
     `3. Architecture drift` heading (stderr reason; no report write)
  4  no verdict: the profile or the spec cannot be read or is invalid (stderr reason)

Mutation checks (a wrong implementation each case must catch):
  - reports every import, not only cross-area ones (test_same_area_import_is_not_reported);
  - reports only a hardcoded missing path, or reports declared files that exist
    (test_declared_module_present_is_not_reported);
  - always reports something, so the clean fixture is not clean
    (test_clean_fixture_reports_no_drift);
  - reports a superseded D-entry, or an in-force entry whose subject exists
    (test_superseded_decision_with_deleted_subject_is_not_reported,
     test_in_force_decision_with_existing_subject_is_not_reported);
  - leaves section 3 as `Not yet automated` or rewrites other sections
    (test_report_section_3_holds_the_drift_items);
  - writes the report without `--report`, or calls `gh`
    (test_drift_is_read_only_without_report, test_no_gh_process_is_started).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import env

# Records every `gh` process the tool starts. Written to the child's sitecustomize so it also
# sees calls made by code the tool imports. A run that makes no call leaves the log missing.
RECORDER = """
import json, os, subprocess
_orig = subprocess.Popen.__init__
def _init(self, args, *a, **kw):
    first = args if isinstance(args, str) else (list(args) or [""])[0]
    if os.path.basename(str(first)).split(".")[0] == "gh":
        with open(os.environ["GH_CALL_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps(args if isinstance(args, str) else list(args)) + "\\n")
    _orig(self, args, *a, **kw)
subprocess.Popen.__init__ = _init
"""

PROFILE = """\
methodology: "1.0"

areas:
  core:
    - "src/acme/core/**"
  web:
    - "src/acme/web/**"

planning:
  spec: design/architecture.md

owner_files:
  decisions: governance/DECISIONS.md
"""

DRIFT_ENGINE = """\
from acme.core.util import helper
from acme.web.app import serve


def run():
    return helper(), serve()
"""

CLEAN_ENGINE = """\
from acme.core.util import helper


def run():
    return helper()
"""


def spec_text(drift: bool) -> str:
    """The design spec: a module map of files that must exist in the tree."""
    paths = [
        "src/acme/__init__.py",
        "src/acme/core/__init__.py",
        "src/acme/core/engine.py",
        "src/acme/core/util.py",
        "src/acme/web/__init__.py",
        "src/acme/web/app.py",
    ]
    if drift:
        paths.append("src/acme/core/missing.py")
    body = "\n".join(paths)
    return f"# Design\n\n## Module map\n\n```text\n{body}\n```\n"


def decisions_text(drift: bool) -> str:
    """D1 in force and present; D2 in force (missing subject only on the drift fixture);
    D3 superseded with a missing subject, which must never be reported."""
    second = "src/acme/core/gone.py" if drift else "src/acme/core/util.py"
    return f"""\
# Decisions

## D1 · core engine
in force · factory · 2026-12-01

**Decision.** The engine is the core area.
Subject: `src/acme/core/engine.py`

## D2 · old module
in force · factory · 2026-12-01

**Decision.** The old module is still promised.
Subject: `{second}`

## D3 · retired module
superseded · factory · 2026-12-01

**Decision.** The retired module is not checked.
Subject: `src/acme/core/also_gone.py`
"""


class World:
    """A fixture repository plus a recorder that sees every `gh` process."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.root = base / "repo"
        self.root.mkdir()
        self.site = base / "site"
        self.site.mkdir()
        (self.site / "sitecustomize.py").write_text(RECORDER, encoding="utf-8")
        self.gh_log = base / "gh.log"

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def tool(self, *argv: str) -> subprocess.CompletedProcess[str]:
        e = env(
            {
                "HOME": str(self.base),
                "USERPROFILE": str(self.base),
                "GH_CALL_LOG": str(self.gh_log),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", *argv],
            cwd=self.root,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def drift(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return self.tool(
            "retro", "drift", "--profile", ".factory/factory.yaml", *extra
        )

    def snapshot(self) -> dict[str, str]:
        out = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_file():
                out[str(path.relative_to(self.root))] = path.read_text(
                    encoding="utf-8", errors="replace"
                )
        return out

    def gh_calls(self) -> list[str]:
        return self.gh_log.read_text("utf-8").splitlines() if self.gh_log.exists() else []


def make_repo(w: World, drift: bool) -> World:
    w.write(".factory/factory.yaml", PROFILE)
    w.write("design/architecture.md", spec_text(drift))
    w.write("governance/DECISIONS.md", decisions_text(drift))
    w.write("src/acme/__init__.py", "")
    w.write("src/acme/core/__init__.py", "")
    w.write("src/acme/core/util.py", "def helper():\n    return 1\n")
    w.write("src/acme/web/__init__.py", "")
    w.write("src/acme/web/app.py", "def serve():\n    return 'ok'\n")
    w.write("src/acme/core/engine.py", DRIFT_ENGINE if drift else CLEAN_ENGINE)
    return w


@pytest.fixture()
def drift_repo(tmp_path: Path) -> World:
    return make_repo(World(tmp_path), drift=True)


@pytest.fixture()
def clean_repo(tmp_path: Path) -> World:
    return make_repo(World(tmp_path), drift=False)


def drift_lines(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in proc.stdout.splitlines() if line.startswith("drift ")]


def init_report(w: World) -> Path:
    """A real report skeleton from `retro report init`, as the retro role writes it."""
    facts = w.base / "facts.json"
    facts.write_text(
        json.dumps({"since": "2026-11-01", "until": "2026-12-01"}), encoding="utf-8"
    )
    proc = w.tool(
        "retro", "report", "init",
        "--repo", "Acme/client",
        "--date", "2026-12-01",
        "--facts", str(facts),
        "--profile", ".factory/factory.yaml",
    )  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    path = Path(proc.stdout.strip().splitlines()[-1])
    assert path.is_file(), proc.stdout
    return path


def section(text: str, n: int) -> str:
    """The body under agenda heading ``n`` (1-based), as `retro report init` writes them."""
    return re.split(r"^#{1,6}\s+\d\.\s.*$", text, flags=re.M)[n]


# ---------------------------------------------------- criterion 1: areas, imports and the tree


def test_cross_area_import_is_reported(drift_repo: World) -> None:
    """The core area imports the web area: one area-import line with file, line and areas."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    expected = "drift area-import src/acme/core/engine.py:2 core -> web acme.web.app"
    assert expected in drift_lines(proc), proc.stdout


def test_same_area_import_is_not_reported(drift_repo: World) -> None:
    """An import inside the same area is not drift: only the cross-area import is listed."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    area_lines = [x for x in drift_lines(proc) if x.startswith("drift area-import")]
    assert len(area_lines) == 1, proc.stdout
    assert "acme.core.util" not in area_lines[0], proc.stdout


def test_declared_module_missing_from_tree_is_reported(drift_repo: World) -> None:
    """A module map entry with no file in the tree is one missing-module item."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert "drift missing-module src/acme/core/missing.py" in drift_lines(proc), proc.stdout


def test_declared_module_present_is_not_reported(drift_repo: World) -> None:
    """Only the absent module is missing; a declared module that exists is not drift."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    missing = [x for x in drift_lines(proc) if x.startswith("drift missing-module")]
    assert missing == ["drift missing-module src/acme/core/missing.py"], proc.stdout


def test_clean_fixture_reports_no_drift(clean_repo: World) -> None:
    """Mutation positive: a tree that matches the design reports nothing and exits 0."""
    proc = clean_repo.drift()
    assert proc.returncode == 0, proc.stderr
    assert drift_lines(proc) == [], proc.stdout
    assert proc.stdout.strip() == "no drift", proc.stdout


# ------------------------------------------------------- criterion 2: in-force D-entries


def test_in_force_decision_with_deleted_subject_is_reported(drift_repo: World) -> None:
    """D2 is in force and names a file that is gone: one decision item with its id and path."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert "drift decision D2 src/acme/core/gone.py" in drift_lines(proc), proc.stdout


def test_superseded_decision_with_deleted_subject_is_not_reported(
    drift_repo: World,
) -> None:
    """D3 is superseded: its missing subject is not in force and must not be reported."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert not [x for x in drift_lines(proc) if x.startswith("drift decision D3")], proc.stdout


def test_in_force_decision_with_existing_subject_is_not_reported(
    drift_repo: World,
) -> None:
    """D1 is in force and its subject exists: no decision item for it."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert not [x for x in drift_lines(proc) if x.startswith("drift decision D1")], proc.stdout


# ------------------------------------------------ criterion 3: agenda section 3 holds results


def test_report_section_3_holds_the_drift_items(drift_repo: World) -> None:
    """`--report` replaces section 3 with the same items and leaves the other sections alone."""
    report = init_report(drift_repo)
    before = report.read_text(encoding="utf-8")
    proc = drift_repo.drift("--report", str(report))
    assert proc.returncode == 1, proc.stderr
    after = report.read_text(encoding="utf-8")
    body = section(after, 3)
    for line in (
        "drift area-import src/acme/core/engine.py:2 core -> web acme.web.app",
        "drift missing-module src/acme/core/missing.py",
        "drift decision D2 src/acme/core/gone.py",
    ):
        assert line in body, body
    assert "Not yet automated" not in body, body
    assert section(before, 2) == section(after, 2)
    assert section(before, 4) == section(after, 4)
    assert after.startswith("# Retro 2026-12-01")
    assert "status: unfinished" in after.splitlines()[:15]


def test_report_section_3_says_no_architecture_drift_when_clean(
    clean_repo: World,
) -> None:
    """A clean scan writes the clean sentence, never the `Not yet automated` placeholder."""
    report = init_report(clean_repo)
    proc = clean_repo.drift("--report", str(report))
    assert proc.returncode == 0, proc.stderr
    body = section(report.read_text(encoding="utf-8"), 3)
    assert "No architecture drift." in body, body
    assert "Not yet automated" not in body, body
    assert not [x for x in body.splitlines() if x.startswith("drift ")], body


# ------------------------------------------------------------- read-only and offline


def test_drift_is_read_only_without_report(drift_repo: World) -> None:
    """Without `--report` the scan changes no file, not even the decisions or the spec."""
    before = drift_repo.snapshot()
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert drift_repo.snapshot() == before


def test_no_gh_process_is_started(drift_repo: World) -> None:
    """The check is offline: it starts no `gh` process at all."""
    proc = drift_repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert drift_repo.gh_calls() == [], drift_repo.gh_calls()
