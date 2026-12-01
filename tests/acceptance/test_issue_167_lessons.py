"""Issue #167: the lessons ledger (`factory-tools lessons add|list|check`), first PR.

Contract is D73 of docs/factory/DECISIONS.md, exercised only through the CLI
(`python -m factory_tools lessons ...`) and the files it reads and writes:
  file    `<folder of the profile's decisions file>/LESSONS.md`; `.factory/LESSONS.md` without
          a profile; `--file PATH` overrides both.
  format  `## L<n> · <title>` headings, then one `key: value` line per field; unknown keys kept.
  check   exit 1 and one `L<n>: ...` line per faulty entry; a valid or missing ledger exits 0.
  list    `L<n> [<status>] <rule> (enforced by: <...>; seen <count>x)`; `--orient [--cap N]`.
  add     new cause appends `L<next>`; a known cause prints `L<n> recurred (count <k>)`.
The skill line is looked up inside the section of step 0 only.
"""

import re
from pathlib import Path

import pytest
from helpers import ROOT, run_module

SKILL = ROOT / "plugin" / "skills" / "factory" / "SKILL.md"
GOOD_LINKS = "#12, Shashkist/factory#7, D73, https://example.com/run/1"


def entry(
    n: int,
    cause: str | None = None,
    *,
    status: str = "open",
    count: str = "1",
    links: str = "#12",
    rule: str = "Run the pick order",
    enforced_by: str = "prose only",
    extra: str = "",
) -> str:
    slug = cause if cause is not None else f"cause-{n}"
    lines = [
        f"## L{n} · Lesson number {n}",
        "date: 2026-11-20",
        f"cause: {slug}",
        "root cause: something went wrong",
        "what happened: it happened",
        f"links: {links}",
        f"rule: {rule}",
        f"enforced by: {enforced_by}",
        f"status: {status}",
        f"count: {count}",
    ]
    if extra:
        lines.append(extra)
    return "\n".join(lines) + "\n"


def ledger(*entries: str) -> str:
    return "# Lessons\n\n" + "\n".join(entries)


def write(tmp_path: Path, *entries: str) -> Path:
    p = tmp_path / "ledger" / "LESSONS.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(ledger(*entries), encoding="utf-8")
    return p


def lessons(tmp_path: Path, *args: str, file: Path | None = None) -> tuple[int, str, str]:
    argv = ["lessons", *args]
    if file is not None:
        argv += ["--file", str(file)]
    r = run_module("factory_tools", *argv, cwd=tmp_path)
    return r.returncode, r.stdout, r.stderr


def check(tmp_path: Path, file: Path) -> tuple[int, str]:
    rc, out, err = lessons(tmp_path, "check", file=file)
    return rc, out + err


def parse(path: Path) -> dict[int, dict[str, str]]:
    """Entries of a ledger file by number, each a dict of its `key: value` lines."""
    out: dict[int, dict[str, str]] = {}
    cur: dict[str, str] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## L(\d+)\b", line)
        if m:
            cur = {}
            out[int(m.group(1))] = cur
        elif cur is not None and (kv := re.match(r"^([a-z][a-z ]*?):\s*(.*)$", line)):
            cur[kv.group(1)] = kv.group(2).strip()
    return out


def headings(path: Path) -> list[str]:
    return re.findall(r"^## L\d+\b", path.read_text(encoding="utf-8"), re.MULTILINE)


def named(output: str, n: int) -> bool:
    return re.search(rf"(^|\W)L{n}:", output) is not None


# ---- criterion 1: lessons check ----------------------------------------------------------


def test_check_passes_a_valid_ledger_with_every_link_form(tmp_path: Path) -> None:
    f = write(
        tmp_path,
        entry(1, links=GOOD_LINKS),
        entry(2, status="enforced", enforced_by="skill step 0"),
        entry(3, status="verified", count="4"),
        entry(4, status="retired"),
    )
    rc, out = check(tmp_path, f)
    assert rc == 0, out


def test_check_treats_a_missing_ledger_as_valid_and_says_so(tmp_path: Path) -> None:
    rc, out = check(tmp_path, tmp_path / "nowhere" / "LESSONS.md")
    assert rc == 0, out
    assert re.search(r"no lessons|no ledger|not (found|exist)|missing", out, re.IGNORECASE), out


BAD_ENTRIES = {
    "no-link": entry(2, links="see above"),
    "empty-links": entry(2, links=""),
    "bare-number-link": entry(2, links="12"),
    "empty-rule": entry(2, rule=""),
    "empty-enforced-by": entry(2, enforced_by=""),
    "unknown-status": entry(2, status="fixed"),
    "count-zero": entry(2, count="0"),
    "count-negative": entry(2, count="-1"),
    "count-text": entry(2, count="many"),
    "count-empty": entry(2, count=""),
}


@pytest.mark.parametrize("label", sorted(BAD_ENTRIES))
def test_check_fails_and_names_the_entry_with_the_defect(tmp_path: Path, label: str) -> None:
    f = write(tmp_path, entry(1), BAD_ENTRIES[label], entry(3))
    rc, out = check(tmp_path, f)
    assert rc == 1, out
    assert named(out, 2), f"L2 is not named: {out!r}"
    assert not named(out, 1), f"clean L1 is named: {out!r}"
    assert not named(out, 3), f"clean L3 is named: {out!r}"


def test_check_names_a_duplicate_cause(tmp_path: Path) -> None:
    f = write(tmp_path, entry(1, "same-slug"), entry(2, "same-slug"), entry(3))
    rc, out = check(tmp_path, f)
    assert rc == 1, out
    assert named(out, 1) or named(out, 2), out
    assert not named(out, 3), out


def test_check_names_a_duplicate_number(tmp_path: Path) -> None:
    f = write(tmp_path, entry(1), entry(2, "first"), entry(2, "second"), entry(3))
    rc, out = check(tmp_path, f)
    assert rc == 1, out
    assert named(out, 2), out
    assert not named(out, 1) and not named(out, 3), out


def test_check_names_every_faulty_entry(tmp_path: Path) -> None:
    f = write(tmp_path, entry(1, rule=""), entry(2), entry(3, status="bogus"))
    rc, out = check(tmp_path, f)
    assert rc == 1, out
    assert named(out, 1) and named(out, 3), out
    assert not named(out, 2), out


# ---- criterion 2: lessons list and --orient ---------------------------------------------


def test_list_prints_one_line_per_entry_in_the_documented_shape(tmp_path: Path) -> None:
    f = write(
        tmp_path,
        entry(1, rule="Rule one", enforced_by="exam x", status="enforced", count="3"),
        entry(2, rule="Rule two", status="verified"),
    )
    rc, out, _ = lessons(tmp_path, "list", file=f)
    assert rc == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert lines == [
        "L1 [enforced] Rule one (enforced by: exam x; seen 3x)",
        "L2 [verified] Rule two (enforced by: prose only; seen 1x)",
    ]


def test_orient_shows_only_open_and_enforced_entries(tmp_path: Path) -> None:
    f = write(
        tmp_path,
        entry(1, status="open"),
        entry(2, status="enforced", enforced_by="guard"),
        entry(3, status="verified"),
        entry(4, status="retired"),
    )
    rc, out, _ = lessons(tmp_path, "list", "--orient", file=f)
    assert rc == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 2, out
    assert {ln.split()[0] for ln in lines} == {"L1", "L2"}
    assert not re.search(r"\[(verified|retired)\]", out)


def test_orient_orders_open_first_then_count_descending_then_number(tmp_path: Path) -> None:
    f = write(
        tmp_path,
        entry(1, status="enforced", count="9", enforced_by="guard"),
        entry(2, status="open", count="1"),
        entry(3, status="open", count="5"),
        entry(4, status="enforced", count="9", enforced_by="guard"),
        entry(5, status="open", count="5"),
        entry(6, status="enforced", count="2", enforced_by="guard"),
    )
    rc, out, _ = lessons(tmp_path, "list", "--orient", file=f)
    assert rc == 0
    got = [ln.split()[0] for ln in out.splitlines() if ln.strip()]
    assert got == ["L3", "L5", "L2", "L1", "L4", "L6"]


def many(n: int) -> list[str]:
    return [entry(i, status="open", count=str(100 - i)) for i in range(1, n + 1)]


def test_orient_default_cap_is_fifteen_with_a_more_line(tmp_path: Path) -> None:
    f = write(tmp_path, *many(20))
    rc, out, _ = lessons(tmp_path, "list", "--orient", file=f)
    assert rc == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 16, out
    assert [ln.split()[0] for ln in lines[:15]] == [f"L{i}" for i in range(1, 16)]
    assert lines[15] == "... 5 more: factory-tools lessons list"


def test_orient_cap_option_changes_the_cap(tmp_path: Path) -> None:
    f = write(tmp_path, *many(6))
    rc, out, _ = lessons(tmp_path, "list", "--orient", "--cap", "2", file=f)
    assert rc == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert [ln.split()[0] for ln in lines[:2]] == ["L1", "L2"]
    assert lines[2] == "... 4 more: factory-tools lessons list"
    assert len(lines) == 3


def test_orient_within_the_cap_has_no_more_line(tmp_path: Path) -> None:
    f = write(tmp_path, *many(15))
    rc, out, _ = lessons(tmp_path, "list", "--orient", file=f)
    assert rc == 0
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lines) == 15
    assert "more" not in out


def test_orient_counts_only_open_and_enforced_toward_the_cap(tmp_path: Path) -> None:
    f = write(
        tmp_path,
        entry(1),
        entry(2),
        entry(3, status="verified"),
        entry(4, status="retired"),
        entry(5),
    )
    rc, out, _ = lessons(tmp_path, "list", "--orient", "--cap", "2", file=f)
    assert rc == 0
    assert out.strip().splitlines()[-1] == "... 1 more: factory-tools lessons list"


# ---- criterion 3: lessons add ------------------------------------------------------------


def add_args(cause: str, *links: str, enforced_by: str = "prose only") -> list[str]:
    args = [
        "add",
        "--cause",
        cause,
        "--title",
        "A new lesson",
        "--what",
        "It happened again",
        "--root-cause",
        "Same thing",
        "--rule",
        "Do the right thing",
        "--enforced-by",
        enforced_by,
        "--date",
        "2026-12-01",
    ]
    for ln in links or ("#99",):
        args += ["--link", ln]
    return args


@pytest.mark.parametrize("old_status", ["verified", "retired"])
def test_add_with_a_known_cause_increments_reopens_and_adds_no_entry(
    tmp_path: Path, old_status: str
) -> None:
    f = write(
        tmp_path,
        entry(1, "other"),
        entry(2, "stall-misread", status=old_status, count="2", links="#12, D5"),
    )
    rc, out, err = lessons(tmp_path, *add_args("stall-misread", "#99", "D80"), file=f)
    assert rc == 0, out + err
    assert "L2 recurred (count 3)" in out, out
    assert headings(f) == ["## L1", "## L2"]
    e = parse(f)[2]
    assert e["count"] == "3"
    assert e["status"] == "open"
    for link in ("#12", "D5", "#99", "D80"):
        assert re.search(rf"(^|[,\s]){re.escape(link)}($|[,\s])", e["links"]), e["links"]
    assert parse(f)[1]["count"] == "1"
    assert check(tmp_path, f)[0] == 0


@pytest.mark.parametrize("old_status", ["open", "enforced"])
def test_add_with_a_known_open_or_enforced_cause_keeps_the_status(
    tmp_path: Path, old_status: str
) -> None:
    by = "guard rule" if old_status == "enforced" else "prose only"
    f = write(tmp_path, entry(1, "slug-a", status=old_status, enforced_by=by, count="1"))
    rc, out, err = lessons(tmp_path, *add_args("slug-a"), file=f)
    assert rc == 0, out + err
    assert "L1 recurred (count 2)" in out, out
    assert headings(f) == ["## L1"]
    assert parse(f)[1]["status"] == old_status
    assert parse(f)[1]["count"] == "2"


def test_add_twice_with_one_cause_counts_up_without_duplicating(tmp_path: Path) -> None:
    f = write(tmp_path, entry(1, "slug-a"))
    lessons(tmp_path, *add_args("slug-a", "#50"), file=f)
    rc, out, _ = lessons(tmp_path, *add_args("slug-a", "#51"), file=f)
    assert rc == 0
    assert "L1 recurred (count 3)" in out
    assert headings(f) == ["## L1"]


def test_add_with_a_new_cause_appends_the_next_number_open_for_prose_only(
    tmp_path: Path,
) -> None:
    f = write(tmp_path, entry(1), entry(2))
    rc, out, err = lessons(tmp_path, *add_args("brand-new", "#99", "D81"), file=f)
    assert rc == 0, out + err
    assert "recurred" not in out
    assert headings(f) == ["## L1", "## L2", "## L3"]
    e = parse(f)[3]
    assert e["cause"] == "brand-new"
    assert e["status"] == "open"
    assert e["count"] == "1"
    assert e["rule"] == "Do the right thing"
    assert e["enforced by"] == "prose only"
    assert e["date"] == "2026-12-01"
    assert "#99" in e["links"] and "D81" in e["links"]
    assert "A new lesson" in f.read_text(encoding="utf-8")
    assert check(tmp_path, f)[0] == 0


def test_add_with_a_new_cause_is_enforced_when_enforced_by_names_a_mechanism(
    tmp_path: Path,
) -> None:
    f = write(tmp_path, entry(1))
    rc, out, err = lessons(
        tmp_path, *add_args("guarded", enforced_by="exam test_issue_167"), file=f
    )
    assert rc == 0, out + err
    e = parse(f)[2]
    assert e["status"] == "enforced"
    assert e["enforced by"] == "exam test_issue_167"
    assert e["count"] == "1"


def test_add_keeps_unknown_keys_of_every_entry(tmp_path: Path) -> None:
    f = write(
        tmp_path,
        entry(1, "slug-a", extra="reviewer: someone"),
        entry(2, "slug-b", extra="note: keep me"),
    )
    assert lessons(tmp_path, *add_args("slug-a"), file=f)[0] == 0  # recurrence
    assert lessons(tmp_path, *add_args("slug-c"), file=f)[0] == 0  # new entry
    assert len(headings(f)) == 3
    text = f.read_text(encoding="utf-8")
    assert "reviewer: someone" in text
    assert "note: keep me" in text
    assert parse(f)[1]["reviewer"] == "someone"
    assert parse(f)[2]["note"] == "keep me"


# ---- file location -----------------------------------------------------------------------


def test_without_a_profile_the_ledger_is_dot_factory_lessons_md(tmp_path: Path) -> None:
    (tmp_path / ".factory").mkdir()
    rc, out, err = lessons(tmp_path, *add_args("slug-a"))
    assert rc == 0, out + err
    target = tmp_path / ".factory" / "LESSONS.md"
    assert target.is_file()
    assert headings(target) == ["## L1"]
    rc, out, err = lessons(tmp_path, "list")
    assert rc == 0 and "L1 [open]" in out, out + err
    assert lessons(tmp_path, "check")[0] == 0


@pytest.mark.parametrize("decisions", ["docs/factory/DECISIONS.md", "notes/D.md"])
def test_the_ledger_sits_beside_the_profiles_decisions_file(tmp_path: Path, decisions: str) -> None:
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text(
        f'methodology: "0.1"\nowner_files:\n  decisions: {decisions}\n', encoding="utf-8"
    )
    folder = tmp_path / Path(decisions).parent
    folder.mkdir(parents=True)
    rc, out, err = lessons(tmp_path, *add_args("slug-a"))
    assert rc == 0, out + err
    assert (folder / "LESSONS.md").is_file()
    assert not (tmp_path / ".factory" / "LESSONS.md").exists()
    rc, out, err = lessons(tmp_path, "list")
    assert rc == 0 and "L1 [open]" in out, out + err


def test_file_option_overrides_the_profile_location(tmp_path: Path) -> None:
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text(
        'methodology: "0.1"\nowner_files:\n  decisions: docs/factory/DECISIONS.md\n',
        encoding="utf-8",
    )
    (tmp_path / "docs" / "factory").mkdir(parents=True)
    other = tmp_path / "elsewhere.md"
    rc, out, err = lessons(tmp_path, *add_args("slug-a"), file=other)
    assert rc == 0, out + err
    assert other.is_file()
    assert not (tmp_path / "docs" / "factory" / "LESSONS.md").exists()


# ---- the skill ---------------------------------------------------------------------------


def section(heading: str) -> str:
    assert SKILL.is_file(), "missing plugin/skills/factory/SKILL.md"
    text = SKILL.read_text(encoding="utf-8")
    m = re.search(rf"^## {heading}.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, f"no section starting '## {heading}' in the skill"
    return m.group(0)


def test_skill_step_0_runs_lessons_list_orient() -> None:
    s = section("0 -")
    assert re.search(r"factory-tools\s+lessons\s+list\s+--orient", s), (
        "step 0 does not name `factory-tools lessons list --orient`"
    )
