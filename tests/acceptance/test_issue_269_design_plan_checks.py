"""Exam for #269: design and plan checks (source tags, confirmed assumptions, coverage, code map).

Exam decisions (formats the issue leaves open; the manager records them in DECISIONS.md):

  command   `factory-tools plan check [--design PATH] [--issues PATH]`. One deterministic, offline
            file check. `--design` defaults to `docs/design.md`; `--issues` names a JSON file, a
            list of `{"number": int, "title": str, "body": str}` (the shape of
            `gh issue list --json number,title,body`; the plan skill saves that list). The
            command never calls `gh`. Without `--issues` only the design is checked (the tags).
            Exit 0 with no gap lines when all is well, exit 1 with one line per gap, exit 2 with
            one message line and no traceback when the design file is missing. Run from the
            repository root (the exam sets cwd to the fixture).
  claim     a claim is a list item (`- `, `* ` or `1. `) outside fenced code blocks. Headings
            and plain prose are not claims.
  tag       a claim carries `[source: X]` anywhere in its line. X is one of `user`,
            `assumption`, `README`, `code map`, `spec §<n>` or `file <path>`. A claim with no
            tag, an empty tag or any other X is an untagged claim. Gap line (stdout or stderr):
            `<design path>:<line>: untagged claim: <the item's text>`; the exam asserts the line
            number and a fragment of the text on the same line.
  require   a requirement is a list item whose text starts with an id `R<n>:` (for example
            `- R2: Students can reset a lab. [source: user]`). Gap line:
            `uncovered requirement R<n>`.
  cite      an issue cites the design with one line `Design: R1, R3` in its body (ids of the
            requirements it covers). An issue with no such line (or no id on it) is reported as
            `issue #<n> cites no design section`; an id the design does not have is reported as
            `issue #<n> cites unknown requirement R<k>`. Coverage is the union of the ids cited.
  codemap   the code map is `docs/code-map.md`; the design skill has a numbered step `## <n>.`
            about the existing code that comes BEFORE the step that writes `docs/design.md`,
            applies only when the repository already has code, and names the map's parts
            (components, entry points, tests, build, deploy) and that the design cites it.
  confirm   the design skill has a step that lists every `assumption`, asks for confirmation in
            one message, runs before the design is accepted, and sends unconfirmed ones to
            `.factory/DECISIONS.md` as revertible.
  docs      `docs/methodology.md` (the design and plan sections together) describes source tags,
            confirmed assumptions, coverage / `factory-tools plan check` and the code map;
            `docs/tools.md` has a heading naming `factory-tools plan check`.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env

PLUGIN = ROOT / "plugin"
DESIGN_REL = "docs/design.md"


def run_check(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "plan", "check", *args],
        cwd=cwd, env=env(), capture_output=True, text=True, timeout=120,
    )  # fmt: skip


def out(r: subprocess.CompletedProcess[str]) -> list[str]:
    return (r.stdout + "\n" + r.stderr).splitlines()


def world(tmp_path: Path, design: str, issues: list[dict[str, object]] | None = None) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / DESIGN_REL).write_text(design, encoding="utf-8", newline="\n")
    if issues is not None:
        (tmp_path / "issues.json").write_text(json.dumps(issues), encoding="utf-8")
    return tmp_path


def check(root: Path, with_issues: bool = False) -> subprocess.CompletedProcess[str]:
    if with_issues:
        return run_check(root, "--design", DESIGN_REL, "--issues", "issues.json")
    return run_check(root, "--design", DESIGN_REL)


def no_traceback(r: subprocess.CompletedProcess[str]) -> None:
    assert "Traceback" not in r.stdout + r.stderr, r.stdout + r.stderr
    assert "invalid choice" not in r.stderr, r.stderr  # the command must exist


TAGGED = """# Design

## Intent
- A lab portal for students. [source: user]
- Runs on one small server. [source: assumption]

## Goals
- R1: Students can open a lab in the browser. [source: user]
- R2: A lab is cleaned up after the session. [source: spec §4]

## Constraints
- Python 3.12 only. [source: README]
- The API lives in the manager. [source: file labs/manager/app.py]
- Entry points are listed in the map. [source: code map]
"""

ISSUES_OK = [
    {"number": 10, "title": "Open a lab", "body": "**Goal.** x\n\nDesign: R1\n\nDepends on none"},
    {"number": 11, "title": "Cleanup", "body": "**Goal.** y\n\nDesign: R2\n\nDepends on #10"},
]


# --- criterion 1: untagged claims fail, tagged pass ---


def test_a_fully_tagged_design_passes(tmp_path: Path) -> None:
    r = check(world(tmp_path, TAGGED))
    no_traceback(r)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not [x for x in out(r) if "untagged" in x.lower()]


def test_an_untagged_claim_fails_and_is_named_with_its_line(tmp_path: Path) -> None:
    design = TAGGED.replace(
        "- Runs on one small server. [source: assumption]", "- Runs on one small server."
    )
    r = check(world(tmp_path, design))
    no_traceback(r)
    assert r.returncode == 1, r.stdout + r.stderr
    line_no = design.splitlines().index("- Runs on one small server.") + 1
    mine = [x for x in out(r) if "Runs on one small server" in x]
    assert mine, out(r)
    assert any(f":{line_no}:" in x and "untagged" in x.lower() for x in mine), mine
    # only the one gap is reported, the tagged claims are not
    assert len([x for x in out(r) if "untagged" in x.lower()]) == 1, out(r)


@pytest.mark.parametrize("bad", ["[source: ]", "[source: hunch]", "[source:]", "(source: user)"])
def test_an_empty_or_unknown_tag_counts_as_untagged(tmp_path: Path, bad: str) -> None:
    design = TAGGED.replace("[source: user]\n- R2", f"{bad}\n- R2", 1)
    r = check(world(tmp_path, design))
    no_traceback(r)
    assert r.returncode == 1, r.stdout + r.stderr
    assert any("Students can open a lab" in x and "untagged" in x.lower() for x in out(r)), out(r)


@pytest.mark.parametrize(
    "good",
    ["[source: user]", "[source: assumption]", "[source: spec §12]", "[source: README]",
     "[source: code map]", "[source: file src/app.py]"],
)  # fmt: skip
def test_every_documented_source_kind_is_accepted(tmp_path: Path, good: str) -> None:
    design = "# D\n\n## Goals\n- R1: Something. " + good + "\n"
    r = check(world(tmp_path, design))
    no_traceback(r)
    assert r.returncode == 0, r.stdout + r.stderr


def test_headings_prose_and_fenced_code_are_not_claims(tmp_path: Path) -> None:
    design = (
        "# Design\n\nSome plain prose without a tag.\n\n## Goals\n"
        "- R1: Something. [source: user]\n\n```\n- a list item in code\n```\n"
    )
    r = check(world(tmp_path, design))
    no_traceback(r)
    assert r.returncode == 0, r.stdout + r.stderr


def test_numbered_and_star_items_are_claims_too(tmp_path: Path) -> None:
    design = "# D\n\n## Goals\n* Star item\n1. Numbered item\n- Dash item [source: user]\n"
    r = check(world(tmp_path, design))
    no_traceback(r)
    assert r.returncode == 1
    text = "\n".join(out(r))
    assert "Star item" in text and "Numbered item" in text
    assert "Dash item" not in text


def test_a_missing_design_is_a_one_line_error_without_traceback(tmp_path: Path) -> None:
    r = run_check(tmp_path, "--design", DESIGN_REL)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "Traceback" not in r.stdout + r.stderr
    assert "invalid choice" not in r.stderr
    assert DESIGN_REL in r.stdout + r.stderr


def test_the_design_defaults_to_docs_design_md(tmp_path: Path) -> None:
    world(tmp_path, TAGGED)
    r = run_check(tmp_path)
    no_traceback(r)
    assert r.returncode == 0, r.stdout + r.stderr
    (tmp_path / DESIGN_REL).write_text(TAGGED + "- No tag here\n", encoding="utf-8")
    r = run_check(tmp_path)
    assert r.returncode == 1
    assert any("No tag here" in x for x in out(r))


# --- criterion 2: coverage reported both ways ---


def test_a_plan_that_covers_every_requirement_passes(tmp_path: Path) -> None:
    r = check(world(tmp_path, TAGGED, ISSUES_OK), with_issues=True)
    no_traceback(r)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not [x for x in out(r) if "uncovered" in x or "cites no" in x or "unknown" in x]


def test_an_uncovered_requirement_is_reported_by_id(tmp_path: Path) -> None:
    issues = [ISSUES_OK[0]]
    r = check(world(tmp_path, TAGGED, issues), with_issues=True)
    no_traceback(r)
    assert r.returncode == 1, r.stdout + r.stderr
    gaps = [x for x in out(r) if "uncovered requirement" in x]
    assert len(gaps) == 1, out(r)
    assert "R2" in gaps[0] and "R1" not in gaps[0], gaps
    # nothing else is wrong with this plan
    assert not [x for x in out(r) if "cites no design section" in x], out(r)


def test_an_issue_citing_no_section_is_reported_by_number(tmp_path: Path) -> None:
    extra = {"number": 12, "title": "Extra", "body": "**Goal.** z\n\nDepends on none"}
    issues = [*ISSUES_OK, extra]
    r = check(world(tmp_path, TAGGED, issues), with_issues=True)
    no_traceback(r)
    assert r.returncode == 1, r.stdout + r.stderr
    gaps = [x for x in out(r) if "cites no design section" in x]
    assert len(gaps) == 1, out(r)
    assert "#12" in gaps[0] and "#10" not in gaps[0] and "#11" not in gaps[0], gaps
    assert not [x for x in out(r) if "uncovered requirement" in x], out(r)


def test_both_gaps_are_reported_in_one_run(tmp_path: Path) -> None:
    issues = [
        {"number": 20, "title": "A", "body": "Design: R1\n\nDepends on none"},
        {"number": 21, "title": "B", "body": "No citation\n\nDepends on none"},
    ]
    r = check(world(tmp_path, TAGGED, issues), with_issues=True)
    assert r.returncode == 1
    text = "\n".join(out(r))
    assert re.search(r"uncovered requirement R2", text)
    assert re.search(r"issue #21 cites no design section", text)


def test_a_citation_of_a_requirement_the_design_lacks_is_reported(tmp_path: Path) -> None:
    issues = [*ISSUES_OK, {"number": 13, "title": "Ghost", "body": "Design: R9\n\nDepends on none"}]
    r = check(world(tmp_path, TAGGED, issues), with_issues=True)
    no_traceback(r)
    assert r.returncode == 1, r.stdout + r.stderr
    gaps = [x for x in out(r) if "unknown requirement" in x]
    assert len(gaps) == 1 and "#13" in gaps[0] and "R9" in gaps[0], out(r)


def test_one_issue_may_cover_several_requirements(tmp_path: Path) -> None:
    issues = [{"number": 30, "title": "All", "body": "Design: R1, R2\n\nDepends on none"}]
    r = check(world(tmp_path, TAGGED, issues), with_issues=True)
    no_traceback(r)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_mention_of_an_id_outside_the_design_line_is_not_a_citation(tmp_path: Path) -> None:
    issues = [
        {"number": 31, "title": "Prose", "body": "This is related to R1 and R2.\n\nDepends on none"}
    ]
    r = check(world(tmp_path, TAGGED, issues), with_issues=True)
    assert r.returncode == 1, r.stdout + r.stderr
    text = "\n".join(out(r))
    assert "issue #31 cites no design section" in text
    assert "uncovered requirement R1" in text and "uncovered requirement R2" in text


def test_untagged_claims_and_coverage_gaps_are_both_reported(tmp_path: Path) -> None:
    design = TAGGED + "- Late addition\n"
    r = check(world(tmp_path, design, [ISSUES_OK[0]]), with_issues=True)
    assert r.returncode == 1
    text = "\n".join(out(r))
    assert "Late addition" in text and "uncovered requirement R2" in text


# --- criterion 3: the design skill starts from the code map (text contract) ---


def design_skill() -> str:
    p = PLUGIN / "skills" / "design" / "SKILL.md"
    assert p.is_file()
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def steps(text: str) -> list[tuple[int, str, str]]:
    """(number, heading, body) of every `## <n>. heading` step, in file order."""
    parts = re.split(r"^(?=## \d+\.)", text, flags=re.MULTILINE)
    res = []
    for p in parts:
        m = re.match(r"## (\d+)\.\s*(.*)\n", p)
        if m:
            res.append((int(m.group(1)), m.group(2), p[m.end():]))
    return res


def step_where(pred: object) -> list[tuple[int, str, str]]:
    return [s for s in steps(design_skill()) if pred(s)]  # type: ignore[operator]


def map_step() -> tuple[int, str, str]:
    found = step_where(
        lambda s: re.search(r"code map|existing code|map of", s[1], re.IGNORECASE)
        and "docs/code-map.md" in s[2]
    )
    assert found, "no numbered step about the existing code that writes docs/code-map.md"
    return found[0]


def write_step() -> tuple[int, str, str]:
    found = step_where(lambda s: s[2].count("docs/design.md") >= 1 and re.search(
        r"\bwrite\b", s[1], re.IGNORECASE))  # fmt: skip
    assert found, "no numbered step that writes docs/design.md"
    return found[0]


def test_design_skill_has_a_code_map_step_before_the_design_is_written() -> None:
    assert map_step()[0] < write_step()[0]


def test_code_map_step_applies_only_when_the_repository_has_code() -> None:
    body = map_step()[2]
    assert re.search(r"already (has|have|contains?) (any )?(code|source)|has code|existing code",
                     body, re.IGNORECASE), body  # fmt: skip
    assert re.search(r"\bwhen\b|\bif\b", body, re.IGNORECASE)
    assert re.search(r"no code|empty|new project|skip", body, re.IGNORECASE), "no empty-repo case"


@pytest.mark.parametrize(
    "part", [r"components?", r"entry points?", r"tests?", r"build", r"deploy"]
)
def test_code_map_step_names_each_required_part(part: str) -> None:
    assert re.search(rf"\b({part})\b", map_step()[2], re.IGNORECASE), part


def test_design_skill_makes_the_design_cite_the_map_and_tag_sources() -> None:
    write = write_step()[2]
    assert re.search(r"cit(e|es|ing)[^.\n]{0,80}(code map|code-map)", write, re.IGNORECASE) or \
        re.search(r"(code map|code-map)[^.\n]{0,80}cit", write, re.IGNORECASE), write  # fmt: skip
    assert "[source:" in design_skill()
    for kind in ("user", "assumption", "spec §"):
        assert kind in design_skill()


def test_design_skill_reads_the_map_before_asking_questions() -> None:
    nums = {s[1]: s[0] for s in steps(design_skill())}
    ask = [n for h, n in nums.items() if re.search(r"\bask\b", h, re.IGNORECASE)]
    assert ask and map_step()[0] < min(ask)


# --- assumptions are confirmed (the design bullet of the issue) ---


def confirm_step() -> tuple[int, str, str]:
    found = step_where(
        lambda s: re.search(r"assumption|confirm", s[1], re.IGNORECASE)
        and re.search(r"confirm", s[2], re.IGNORECASE)
    )
    assert found, "no numbered step that has the user confirm the assumptions"
    return found[0]


def test_assumptions_are_listed_and_confirmed_in_one_message() -> None:
    body = confirm_step()[2]
    assert re.search(r"every (`?assumption`?|one)|all (the )?`?assumptions?`?", body, re.IGNORECASE)
    assert re.search(r"one message|single message|together, once|in one go", body, re.IGNORECASE)
    assert re.search(r"confirm\w*\s+or\s+correct|correct\w*\s+or\s+confirm", body, re.IGNORECASE)


def test_assumptions_are_confirmed_before_the_design_is_accepted() -> None:
    n = confirm_step()[0]
    final = [s for s in steps(design_skill()) if re.search(r"finish|accept", s[1], re.IGNORECASE)]
    assert final, "no finishing step"
    assert n < final[0][0]


def test_unconfirmed_assumptions_go_to_decisions_as_revertible() -> None:
    body = confirm_step()[2] + "".join(s[2] for s in steps(design_skill()) if "DECISIONS" in s[2])
    assert ".factory/DECISIONS.md" in body
    assert re.search(r"unconfirmed|not confirmed|no answer|unanswered", body, re.IGNORECASE)
    assert re.search(r"revert", body, re.IGNORECASE)


def test_plan_skill_cites_sections_and_runs_the_check() -> None:
    text = (PLUGIN / "skills" / "plan" / "SKILL.md").read_text(encoding="utf-8")
    assert "factory-tools plan check" in text
    assert re.search(r"^\s*Design:\s*R", text, re.MULTILINE), "no Design: R<n> template line"
    assert re.search(r"every requirement", text, re.IGNORECASE)


# --- criterion 4: the docs describe the checks ---


def sections(text: str) -> list[str]:
    return re.split(r"^(?=#{2,3} )", text, flags=re.MULTILINE)


def test_methodology_describes_the_checks_in_the_design_and_plan_sections() -> None:
    text = (ROOT / "docs" / "methodology.md").read_text(encoding="utf-8")
    mine = [
        p for p in sections(text)
        if re.search(r"\b(design|plan)\b", p.split("\n", 1)[0], re.IGNORECASE)
    ]  # fmt: skip
    body = "\n".join(mine)
    assert re.search(r"source tags?|\[source:", body, re.IGNORECASE), "source tags not described"
    assert re.search(r"assumptions?[^.\n]{0,80}confirm|confirm[^.\n]{0,80}assumptions?", body,
                     re.IGNORECASE), "confirmed assumptions not described"  # fmt: skip
    assert "factory-tools plan check" in body
    assert re.search(r"coverage|covers? every requirement|uncovered", body, re.IGNORECASE)
    assert re.search(r"code map", body, re.IGNORECASE), "code map not described"


def test_tools_doc_has_a_heading_for_plan_check() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    heads = re.findall(r"^#{2,3} .*$", text, flags=re.MULTILINE)
    assert any("factory-tools plan check" in h or "factory-tools plan" in h for h in heads), heads
    sec = [p for p in sections(text) if "plan check" in p.split("\n", 1)[0] or
           "factory-tools plan" in p.split("\n", 1)[0]]  # fmt: skip
    assert sec and "--issues" in "".join(sec) and "--design" in "".join(sec)
