"""Exam for #174, review round 1: `factory-tools retro drift` where the first build fell short.

This file extends `test_issue_174_architecture_drift.py`, which stays in force unchanged. Same
command line, same exit codes, same offline and read-only rules. The additions below are the
contract; where they say more than the first exam, they win.

Import resolution. A dotted module name resolves to an indexed `*.py` file by path suffix, not
only by the path from the repository root:

  - The name's segments, joined by `/`, are matched at a segment boundary against the end of a
    file's path with `.py` removed (a trailing `/__init__` removed too). So `app.db.models` is
    `labs/manager/app/db/models.py`, whose source root `labs/manager` is the first ancestor
    directory without an `__init__.py` (walking up from the package `app`), and `ns.b.helper` is
    `src/ns/b/helper.py` in a PEP 420 namespace package (no `__init__.py` anywhere). The
    leading `src/` rule of the first contract is one case of this.
  - `from pkg import name`: when `pkg.name` resolves to a file (a module, or a package's
    `__init__.py`), that file is the target and `<module>` is `pkg.name`; the submodule wins over
    the package. When `pkg.name` does not resolve (`name` is a function or a class), the target
    is `pkg` and `<module>` is `pkg`. `import a.b` and `import a.b as c` name `a.b`.
  - Same-area imports, imports of the standard library and of unindexed names are not drift.

Reverse module map. A `*.py` file that is not named `__init__.py`, sits directly in a directory
that holds at least one file the module map lists, and is not itself in the map is one item:

  drift unmapped-module <path>

`<path>` is the repository-relative POSIX path. A file in a directory the map never names, in a
subdirectory of a mapped directory that holds no mapped file, or that is not a `*.py` file, is
not reported. Without a module map there is no such item.

Decisions. "In force" is read at the start of the status line only: the first non-empty line
after the `## D<n>` heading starts with `in force` (case-insensitive, leading whitespace and
Markdown emphasis marks ignored). `superseded · no longer in force` is not in force.

Report rewrite. `--report` keeps the file's own line ending. Everything outside section 3's
body is byte-identical afterwards: the bytes up to and including the heading line of section 3,
and from the heading of section 4 on. Section 3's body is everything between the two, blank
lines included, and its new lines end with the file's own line ending (`\\r\\n` in a CRLF
report, `\\n` in an LF report; never a mix). The heading of section 3 is the first match outside
a fenced code block (``` or ~~~): a `## 3. Architecture drift` line inside a fence in another
section is text and stays as it is.

Role text and docs. `plugin/agents/retro.md` item 3 and its OpenCode export say to run
`factory-tools retro drift --report`, and that each drift item becomes a spec update or a
refactor issue, recorded with a D-entry. `docs/tools.md` has a `retro drift` section that names
the `Subject:` line and the `Module map` heading, because no real decisions file or spec has
them until a team adds them.

Mutation checks (a wrong implementation each case must catch):
  - resolves `from pkg import sub` to `pkg` only
    (test_from_package_import_of_a_submodule_reports_the_submodule,
     test_from_package_import_of_a_subpackage_reports_the_subpackage);
  - assumes the repository root or `src/` is the source root
    (test_import_under_a_nested_source_root_is_reported,
     test_plain_import_under_a_nested_source_root_is_reported);
  - needs an `__init__.py` (test_namespace_package_import_is_reported);
  - reports every import or the standard library
    (test_same_area_and_stdlib_imports_are_not_reported);
  - checks the module map one way only, or reports every extra file
    (test_unmapped_module_next_to_mapped_files_is_reported,
     test_files_outside_mapped_directories_are_not_reported);
  - rewrites line endings, or the bytes around section 3
    (test_report_outside_section_3_is_byte_identical);
  - takes a fenced heading for section 3 (test_fenced_section_3_heading_is_not_the_heading);
  - matches `in force` anywhere in the status line
    (test_superseded_no_longer_in_force_is_not_reported).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env

PROFILE_AREAS = """\
methodology: "1.0"

areas:
{areas}
"""

PROFILE_FULL = """\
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


class Repo:
    """A git-free fixture repository; files are written as bytes so line endings are exact."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.root = base / "repo"
        self.root.mkdir()

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def profile(self, areas: dict[str, str]) -> None:
        body = "\n".join(f'  {name}:\n    - "{glob}"' for name, glob in areas.items())
        self.write(".factory/factory.yaml", PROFILE_AREAS.format(areas=body))

    def tool(self, *argv: str) -> subprocess.CompletedProcess[str]:
        e = env({"HOME": str(self.base), "USERPROFILE": str(self.base)})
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
        return self.tool("retro", "drift", "--profile", ".factory/factory.yaml", *extra)


def drift_lines(proc: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in proc.stdout.splitlines() if line.startswith("drift ")]


def only(proc: subprocess.CompletedProcess[str], kind: str) -> list[str]:
    return [x for x in drift_lines(proc) if x.startswith(f"drift {kind} ")]


@pytest.fixture()
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


# ------------------------------------------------------------- import resolution


def test_from_package_import_of_a_submodule_reports_the_submodule(repo: Repo) -> None:
    """`from proj.b import sub` where `sub.py` exists: the submodule is the target."""
    repo.profile({"a": "src/proj/a/**", "b": "src/proj/b/**"})
    repo.write("src/proj/__init__.py", "")
    repo.write("src/proj/a/__init__.py", "")
    repo.write("src/proj/a/main.py", "from proj.b import sub\n\nsub.run()\n")
    repo.write("src/proj/b/__init__.py", "")
    repo.write("src/proj/b/sub.py", "def run():\n    return 1\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "area-import") == [
        "drift area-import src/proj/a/main.py:1 a -> b proj.b.sub"
    ], proc.stdout


def test_from_package_import_of_a_subpackage_reports_the_subpackage(repo: Repo) -> None:
    """`from proj import b` where `b` is a package: its `__init__.py` is the target, in area b."""
    repo.profile({"a": "src/proj/a/**", "b": "src/proj/b/**"})
    repo.write("src/proj/__init__.py", "")
    repo.write("src/proj/a/__init__.py", "")
    repo.write("src/proj/a/main.py", "import os\nfrom proj import b\n\nprint(b, os)\n")
    repo.write("src/proj/b/__init__.py", "VALUE = 1\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "area-import") == [
        "drift area-import src/proj/a/main.py:2 a -> b proj.b"
    ], proc.stdout


def test_from_package_import_of_a_name_reports_the_package(repo: Repo) -> None:
    """`from proj.b import VALUE`: `VALUE` is no module, so the target is the package itself."""
    repo.profile({"a": "src/proj/a/**", "b": "src/proj/b/**"})
    repo.write("src/proj/__init__.py", "")
    repo.write("src/proj/a/__init__.py", "")
    repo.write("src/proj/a/main.py", "from proj.b import VALUE\n")
    repo.write("src/proj/b/__init__.py", "VALUE = 1\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "area-import") == [
        "drift area-import src/proj/a/main.py:1 a -> b proj.b"
    ], proc.stdout


def test_plain_import_across_areas_is_reported(repo: Repo) -> None:
    """`import a.b` (and `import a.b as c`) across two areas are drift, one line each."""
    repo.profile({"a": "src/proj/a/**", "b": "src/proj/b/**"})
    repo.write("src/proj/__init__.py", "")
    repo.write("src/proj/a/__init__.py", "")
    repo.write(
        "src/proj/a/main.py",
        "import proj.b.sub\nimport proj.b.other as other\n\nprint(proj, other)\n",
    )
    repo.write("src/proj/b/__init__.py", "")
    repo.write("src/proj/b/sub.py", "X = 1\n")
    repo.write("src/proj/b/other.py", "Y = 2\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "area-import") == [
        "drift area-import src/proj/a/main.py:1 a -> b proj.b.sub",
        "drift area-import src/proj/a/main.py:2 a -> b proj.b.other",
    ], proc.stdout


def nested_root(repo: Repo, source: str) -> None:
    """`labs/manager` is the source root: `app` has an `__init__.py`, `labs/manager` has none."""
    repo.profile({"api": "labs/manager/app/api/**", "db": "labs/manager/app/db/**"})
    repo.write("labs/manager/app/__init__.py", "")
    repo.write("labs/manager/app/api/__init__.py", "")
    repo.write("labs/manager/app/api/routes.py", source)
    repo.write("labs/manager/app/db/__init__.py", "")
    repo.write("labs/manager/app/db/models.py", "class User:\n    pass\n")


def test_import_under_a_nested_source_root_is_reported(repo: Repo) -> None:
    """The source root is the first ancestor without `__init__.py`, not the repository root."""
    nested_root(repo, "from app.db.models import User\n\nprint(User)\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    expected = "drift area-import labs/manager/app/api/routes.py:1 api -> db app.db.models"
    assert only(proc, "area-import") == [expected], proc.stdout


def test_plain_import_under_a_nested_source_root_is_reported(repo: Repo) -> None:
    """The same root, with `import a.b` and `from pkg import submodule`."""
    nested_root(repo, "\nimport app.db.models\nfrom app.db import models\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "area-import") == [
        "drift area-import labs/manager/app/api/routes.py:2 api -> db app.db.models",
        "drift area-import labs/manager/app/api/routes.py:3 api -> db app.db.models",
    ], proc.stdout


def test_namespace_package_import_is_reported(repo: Repo) -> None:
    """A PEP 420 namespace package (no `__init__.py` anywhere) is still an import target."""
    repo.profile({"a": "src/ns/a/**", "b": "src/ns/b/**"})
    repo.write("src/ns/a/x.py", "from ns.b import helper\n\nprint(helper)\n")
    repo.write("src/ns/b/helper.py", "VALUE = 1\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "area-import") == [
        "drift area-import src/ns/a/x.py:1 a -> b ns.b.helper"
    ], proc.stdout


def test_same_area_and_stdlib_imports_are_not_reported(repo: Repo) -> None:
    """Same-area imports (all three styles), relative imports and the standard library are no
    drift, under the nested source root and in a namespace package."""
    nested_root(
        repo,
        "import os\nimport json\nimport collections.abc\nfrom pathlib import Path\n"
        "from app.api import schemas\nfrom app import api\nimport app.api.schemas\n"
        "from . import schemas as local\n",
    )
    repo.write("labs/manager/app/api/schemas.py", "SCHEMA = {}\n")
    repo.profile(
        {
            "api": "labs/manager/app/api/**",
            "db": "labs/manager/app/db/**",
            "a": "src/ns/a/**",
            "b": "src/ns/b/**",
        }
    )
    repo.write("src/ns/a/x.py", "import sys\nfrom ns.a import y\n")
    repo.write("src/ns/a/y.py", "import re\n")
    repo.write("src/ns/b/z.py", "import ns.b.w\n")
    repo.write("src/ns/b/w.py", "import typing\n")
    proc = repo.drift()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "no drift", proc.stdout


# ------------------------------------------------------------ reverse module map


def mapped_repo(repo: Repo) -> Repo:
    repo.write(
        ".factory/factory.yaml",
        'methodology: "1.0"\n\nareas:\n  core:\n    - "src/acme/core/**"\n'
        '  web:\n    - "src/acme/web/**"\n\nplanning:\n  spec: design/architecture.md\n',
    )
    mapped = [
        "src/acme/__init__.py",
        "src/acme/core/__init__.py",
        "src/acme/core/engine.py",
        "src/acme/core/util.py",
        "src/acme/web/app.py",
    ]
    repo.write(
        "design/architecture.md",
        "# Design\n\n## Module map\n\n```text\n" + "\n".join(mapped) + "\n```\n",
    )
    for rel in mapped:
        repo.write(rel, "")
    repo.write("src/acme/core/engine.py", "from acme.core.util import helper\n")
    repo.write("src/acme/core/util.py", "def helper():\n    return 1\n")
    return repo


def test_unmapped_module_next_to_mapped_files_is_reported(repo: Repo) -> None:
    """A `.py` file in a mapped directory that the map does not list is `unmapped-module`."""
    mapped_repo(repo)
    repo.write("src/acme/core/extra.py", "X = 1\n")
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert drift_lines(proc) == ["drift unmapped-module src/acme/core/extra.py"], proc.stdout


def test_files_outside_mapped_directories_are_not_reported(repo: Repo) -> None:
    """Not drift: a file in a directory the map never names, in a subdirectory of a mapped
    directory without a mapped file, an unmapped `__init__.py`, and a file that is not `.py`."""
    mapped_repo(repo)
    repo.write("src/acme/tools/helper.py", "X = 1\n")
    repo.write("src/acme/core/sub/deep.py", "X = 1\n")
    repo.write("src/acme/web/__init__.py", "")
    repo.write("src/acme/core/notes.txt", "not python\n")
    repo.write("tests/test_engine.py", "def test_x():\n    pass\n")
    proc = repo.drift()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "no drift", proc.stdout


# --------------------------------------------------------- the report, byte for byte


def drift_world(repo: Repo) -> Repo:
    """The first exam's drift fixture, reduced: one import, one missing module, one decision."""
    repo.write(".factory/factory.yaml", PROFILE_FULL)
    repo.write(
        "design/architecture.md",
        "# Design\n\n## Module map\n\n```text\nsrc/acme/core/engine.py\n"
        "src/acme/core/missing.py\n```\n",
    )
    repo.write(
        "governance/DECISIONS.md",
        "# Decisions\n\n## D1 · old module\nin force · factory · 2026-12-01\n\n"
        "Subject: `src/acme/core/gone.py`\n",
    )
    repo.write("src/acme/core/engine.py", "from acme.web.app import serve\n")
    repo.write("src/acme/web/app.py", "def serve():\n    return 1\n")
    return repo


def init_report(repo: Repo) -> Path:
    facts = repo.base / "facts.json"
    facts.write_text(json.dumps({"since": "2026-11-01", "until": "2026-12-01"}), encoding="utf-8")
    proc = repo.tool(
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


HEAD3 = re.compile(rb"^#{1,6}[ \t]+3\.[ \t]+Architecture drift[ \t]*\r?\n", re.M | re.I)
HEAD4 = re.compile(rb"^#{1,6}[ \t]+4\.", re.M)


def cut_section_3(data: bytes) -> tuple[bytes, bytes]:
    """(everything outside section 3's body, section 3's body); the real heading is the last
    match, which is the one outside any fence in these fixtures."""
    heads = list(HEAD3.finditer(data))
    assert heads, "no section 3 heading"
    head = heads[-1]
    nxt = HEAD4.search(data, head.end())
    assert nxt is not None, "no section 4 heading"
    return data[: head.end()] + data[nxt.start() :], data[head.end() : nxt.start()]


@pytest.mark.parametrize("eol", [b"\n", b"\r\n"], ids=["lf", "crlf"])
def test_report_outside_section_3_is_byte_identical(repo: Repo, eol: bytes) -> None:
    """Sections 1, 2 and 4 to 9 and the header come back byte for byte, in an LF report and in
    a CRLF one; the new lines of section 3 use the report's own line ending."""
    drift_world(repo)
    report = init_report(repo)
    original = report.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", eol)
    report.write_bytes(original)
    proc = repo.drift("--report", str(report))
    assert proc.returncode == 1, proc.stderr
    after = report.read_bytes()
    outside_before, _ = cut_section_3(original)
    outside_after, body = cut_section_3(after)
    assert outside_after == outside_before
    assert b"drift area-import src/acme/core/engine.py:1 core -> web acme.web.app" in body, body
    assert b"drift missing-module src/acme/core/missing.py" in body, body
    assert b"drift decision D1 src/acme/core/gone.py" in body, body
    if eol == b"\r\n":
        assert body.count(b"\n") == body.count(b"\r\n"), body
    else:
        assert b"\r" not in after


def test_fenced_section_3_heading_is_not_the_heading(repo: Repo) -> None:
    """A `## 3. Architecture drift` line inside a fenced block of section 2 is text: the real
    heading is rewritten and the fenced lines stay as they were."""
    drift_world(repo)
    report = init_report(repo)
    text = report.read_bytes().replace(b"\r\n", b"\n")
    fence = b"```text\n## 3. Architecture drift\nsample line\n```\n\n"
    real = list(HEAD3.finditer(text))[-1]
    original = text[: real.start()] + fence + text[real.start() :]
    report.write_bytes(original)
    proc = repo.drift("--report", str(report))
    assert proc.returncode == 1, proc.stderr
    after = report.read_bytes()
    outside_before, _ = cut_section_3(original)
    outside_after, body = cut_section_3(after)
    assert outside_after == outside_before
    assert fence in after
    assert b"drift missing-module src/acme/core/missing.py" in body, body


# ----------------------------------------------------------------- "in force" reading


def test_superseded_no_longer_in_force_is_not_reported(repo: Repo) -> None:
    """Only a status line that starts with `in force` counts: `superseded · no longer in
    force` and `not in force` name deleted files and are not drift; `In force` is."""
    repo.write(
        ".factory/factory.yaml",
        'methodology: "1.0"\n\nareas:\n  core:\n    - "src/acme/core/**"\n\n'
        "owner_files:\n  decisions: governance/DECISIONS.md\n",
    )
    repo.write("src/acme/core/engine.py", "X = 1\n")
    repo.write(
        "governance/DECISIONS.md",
        "# Decisions\n\n"
        "## D1 · retired\nsuperseded · no longer in force · factory · 2026-12-01\n\n"
        "Subject: `src/acme/core/a_gone.py`\n\n"
        "## D2 · never adopted\nnot in force · factory · 2026-12-01\n\n"
        "Subject: `src/acme/core/b_gone.py`\n\n"
        "## D3 · live\nIn force · factory · 2026-12-01\n\n"
        "Subject: `src/acme/core/c_gone.py`\n",
    )
    proc = repo.drift()
    assert proc.returncode == 1, proc.stderr
    assert only(proc, "decision") == ["drift decision D3 src/acme/core/c_gone.py"], proc.stdout


# ------------------------------------------------------------- role text and the docs


ITEM_3 = re.compile(r"^\s*3\.\s+Architecture drift", re.M)
NEXT_ITEM = re.compile(r"^\s*[4-9]\.\s", re.M)


def item_3(text: str) -> str:
    start = ITEM_3.search(text)
    assert start is not None, "no agenda item 3 in the role text"
    nxt = NEXT_ITEM.search(text, start.end())
    return text[start.start() : nxt.start() if nxt else len(text)]


@pytest.mark.parametrize(
    "rel",
    ["plugin/agents/retro.md", "plugin/opencode/.opencode/agents/retro.md"],
    ids=["plugin", "opencode"],
)
def test_retro_role_item_3_runs_the_check_and_routes_each_item(rel: str) -> None:
    """Item 3 runs `retro drift --report`; each item becomes a spec update or a refactor issue,
    recorded with a D-entry."""
    text = item_3((ROOT / rel).read_text(encoding="utf-8")).lower()
    assert "factory-tools retro drift --report" in text, text
    assert "spec update" in text, text
    assert "refactor issue" in text, text
    assert "d-entry" in text, text


def test_tools_doc_has_a_retro_drift_section_naming_the_formats() -> None:
    """`docs/tools.md` documents `retro drift`, with the `Subject:` line and `Module map`."""
    lines = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8").splitlines()
    start = next(
        (i for i, ln in enumerate(lines) if re.match(r"^#{2,6}\s.*retro drift", ln)), None
    )
    assert start is not None, "no `retro drift` heading in docs/tools.md"
    level = len(lines[start]) - len(lines[start].lstrip("#"))
    end = len(lines)
    for i in range(start + 1, len(lines)):
        m = re.match(r"^(#{1,6})\s", lines[i])
        if m and len(m.group(1)) <= level:
            end = i
            break
    body = "\n".join(lines[start:end])
    assert "Subject:" in body, body
    assert "Module map" in body, body
