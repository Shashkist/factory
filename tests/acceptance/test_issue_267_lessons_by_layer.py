"""Issue #267: lessons by layer (factory, project, role) with a conflict check (D126).

Everything runs through the real CLI (`python -m factory_tools ...`) on real files in tmp_path.

Contracts pinned here (D126):
1. An entry may carry a `layer:` line: factory, project, manager, exam-writer, implementer,
   reviewer, retro. No layer line means `project`. `lessons check` reports an unknown value.
   `lessons add --layer V` writes the line (default project) and refuses an unknown value
   (non-zero exit, nothing written). A recurrence keeps the existing entry's layer.
2. `lessons list --orient` also lists the factory lessons (layer factory) of the bundled ledger,
   or of `--factory-file PATH` (only entries whose layer is factory are taken from that file).
   Factory lines carry a `[factory]` marker.
3. `lessons list --orient --role R` adds the lessons of layer R; other roles never show; without
   `--role` no role lesson shows. All of it stays within `--cap`.
4. `lessons add` refuses (non-zero, ledger unchanged, the refusal names the other id) a new cause
   that conflicts with an overlapping open/enforced/verified entry of another cause, from the
   local ledger or the factory ledger: same `about` key, or exact opposite rules. Same cause is a
   recurrence. Retired entries never conflict. Two different roles never overlap.
5. `factory-tools retro report lessons --ledger P [--ledger P] --since D` lists the lessons dated
   on or after D, one heading line per layer in a fixed order, empty layers skipped.

Assumptions (flagged in the report): `lessons add` takes `--factory-file` too, so the conflict
check can be pointed at a tmp factory ledger; the retro group is the existing `retro report`.
"""

import re
from pathlib import Path

import pytest
from helpers import SRC, run_module

ROLES = ["manager", "exam-writer", "implementer", "reviewer", "retro"]
LAYER_ORDER = ["factory", "project", *ROLES]


def cli(tmp_path: Path, *args: str) -> tuple[int, str]:
    r = run_module("factory_tools", *args, cwd=tmp_path)
    return r.returncode, r.stdout + r.stderr


def entry(
    n: int,
    cause: str | None = None,
    *,
    layer: str | None = None,
    about: str | None = None,
    status: str = "enforced",
    rule: str | None = None,
    title: str | None = None,
    date: str = "2026-11-20",
    count: int = 1,
) -> str:
    """One ledger entry in the shape production has (see test_issue_260)."""
    extra = ""
    if layer is not None:
        extra += f"layer: {layer}\n"
    if about is not None:
        extra += f"about: {about}\n"
    return (
        f"## L{n} · {title or f'Lesson number {n}'}\ndate: {date}\ncause: {cause or f'slug-{n}'}\n"
        f"root cause: x\nwhat happened: y\nlinks: #1\nrule: {rule or f'Unique rule number {n}'}\n"
        f"enforced by: a pre-commit hook\nstatus: {status}\ncount: {count}\n{extra}"
    )


def ledger(tmp_path: Path, entries: list[str], name: str = "LESSONS.md") -> Path:
    f = tmp_path / name
    f.write_bytes(("# Lessons\n\n" + "\n".join(entries)).encode("utf-8"))
    return f


def valid_ledger(tmp_path: Path, entries: list[str], name: str = "LESSONS.md") -> Path:
    f = ledger(tmp_path, entries, name)
    rc, out = cli(tmp_path, "lessons", "check", "--file", str(f))
    assert rc == 0, f"fixture is not a valid ledger: {out}"
    return f


def add_args(cause: str, f: Path, **over: str | list[str]) -> list[str]:
    v: dict[str, str | list[str]] = {
        "title": "A new lesson",
        "what": "It happened",
        "root-cause": "Same thing",
        "rule": "Do the right thing",
        "enforced-by": "prose only",
        "date": "2026-12-01",
        "link": ["#99"],
    }
    v.update(over)
    args = ["lessons", "add", "--file", str(f), "--cause", cause]
    for k, val in v.items():
        for one in val if isinstance(val, list) else [val]:
            args += [f"--{k}", one]
    return args


def orient(tmp_path: Path, f: Path, *extra: str) -> tuple[int, list[str]]:
    rc, out = cli(tmp_path, "lessons", "list", "--orient", "--file", str(f), *extra)
    return rc, out.splitlines()


def having(lines: list[str], text: str) -> list[str]:
    return [x for x in lines if text in x]


def layer_line(f: Path, number: int) -> str | None:
    """The `layer:` line of entry L<number>, None when it has none."""
    text = f.read_text(encoding="utf-8")
    m = re.search(rf"^## L{number} ·.*?(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert m, f"no L{number} in:\n{text}"
    k = re.search(r"^layer:[ \t]*(.*)$", m.group(0), re.MULTILINE)
    return k.group(1).strip() if k else None


def count_of(f: Path, number: int) -> str:
    text = f.read_text(encoding="utf-8")
    m = re.search(rf"^## L{number} ·.*?^count:[ \t]*(\d+)", text, re.MULTILINE | re.DOTALL)
    assert m, text
    return m.group(1)


def assert_refused(rc: int, out: str, f: Path, before: bytes, other: str) -> None:
    assert rc != 0, f"the conflicting lesson was accepted: {out}"
    assert "unrecognized" not in out.lower(), f"refused for the wrong reason (usage): {out}"
    assert f.read_bytes() == before, "a refused lesson changed the ledger"
    assert re.search(rf"\b{other}\b", out), f"the refusal does not name {other}: {out}"
    assert " added" not in out


def assert_added(rc: int, out: str, f: Path, before: bytes) -> None:
    assert rc == 0, f"a lesson that does not conflict was refused: {out}"
    assert "added" in out
    assert f.read_bytes() != before


# ---- 1: the layer field, add and check --------------------------------------------------------


def test_add_layer_reviewer_writes_the_layer_line(tmp_path: Path) -> None:
    # Catches: the option ignored, the value written under another key, or not written at all.
    f = valid_ledger(tmp_path, [entry(1)])
    rc, out = cli(tmp_path, *add_args("brand-new", f, layer="reviewer"))
    assert rc == 0, out
    assert layer_line(f, 2) == "reviewer"
    assert cli(tmp_path, "lessons", "check", "--file", str(f))[0] == 0


def test_add_without_layer_writes_project(tmp_path: Path) -> None:
    # Catches: no default (entry without a layer line), or a default other than project.
    f = valid_ledger(tmp_path, [entry(1)])
    rc, out = cli(tmp_path, *add_args("brand-new", f))
    assert rc == 0, out
    assert layer_line(f, 2) == "project"


@pytest.mark.parametrize("layer", ["factory", "project", *ROLES])
def test_add_accepts_every_known_layer(tmp_path: Path, layer: str) -> None:
    # Catches: a value missing from the allowed set (a typo such as exam_writer).
    f = valid_ledger(tmp_path, [entry(1)])
    rc, out = cli(tmp_path, *add_args("brand-new", f, layer=layer))
    assert rc == 0, out
    assert layer_line(f, 2) == layer


@pytest.mark.parametrize("bad", ["reviwer", "Reviewer", "all", "role", ""])
def test_add_unknown_layer_is_refused_and_writes_nothing(tmp_path: Path, bad: str) -> None:
    # Catches: free text accepted, case-insensitive matching, the ledger written before validating.
    f = valid_ledger(tmp_path, [entry(1)])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("brand-new", f, layer=bad))
    assert rc != 0
    assert "unrecognized" not in out.lower(), f"--layer does not exist yet: {out}"
    assert "layer" in out.lower(), f"the refusal does not name the layer: {out}"
    assert f.read_bytes() == before


def test_add_unknown_layer_on_a_recurrence_is_refused_too(tmp_path: Path) -> None:
    # Catches: validation placed only on the new-entry path (count would be bumped).
    f = valid_ledger(tmp_path, [entry(1, "slug-a", layer="reviewer")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("slug-a", f, layer="bogus"))
    assert rc != 0
    assert "unrecognized" not in out.lower()
    assert f.read_bytes() == before


def test_check_reports_an_unknown_layer_value(tmp_path: Path) -> None:
    # Catches: check ignoring the layer line, or reporting the wrong entry.
    f = ledger(tmp_path, [entry(1, layer="project"), entry(2, layer="bogus-layer")])
    rc, out = cli(tmp_path, "lessons", "check", "--file", str(f))
    assert rc == 1, out
    bad = [x for x in out.splitlines() if re.match(r"^L2\b", x)]
    assert bad and "layer" in bad[0].lower(), out
    assert not [x for x in out.splitlines() if re.match(r"^L1\b", x)], out


def test_check_accepts_an_old_ledger_without_any_layer_line(tmp_path: Path) -> None:
    # Catches: layer made mandatory (old ledgers would break).
    f = ledger(tmp_path, [entry(1), entry(2)])
    rc, out = cli(tmp_path, "lessons", "check", "--file", str(f))
    assert rc == 0, out


def test_a_recurrence_keeps_the_layer_of_the_existing_entry(tmp_path: Path) -> None:
    # Catches: the recurrence overwriting the layer with the option or with the default project.
    f = valid_ledger(tmp_path, [entry(1, "slug-a", layer="reviewer")])
    rc, out = cli(tmp_path, *add_args("slug-a", f))  # default layer
    assert rc == 0 and "recurred" in out, out
    assert layer_line(f, 1) == "reviewer"
    rc, out = cli(tmp_path, *add_args("slug-a", f, layer="implementer"))
    assert rc == 0 and "recurred" in out, out
    assert layer_line(f, 1) == "reviewer"
    assert count_of(f, 1) == "3"


# ---- 2: factory lessons in orient -------------------------------------------------------------


def test_orient_lists_factory_lessons_of_the_factory_file_with_a_marker(tmp_path: Path) -> None:
    # Catches: the factory file ignored, factory lines not marked, the project lesson marked.
    f = valid_ledger(tmp_path, [entry(1, layer="project", rule="Project rule alpha")])
    fac = valid_ledger(
        tmp_path, [entry(7, layer="factory", rule="Factory rule beta")], "factory.md"
    )
    rc, lines = orient(tmp_path, f, "--factory-file", str(fac))
    assert rc == 0, lines
    f_lines = having(lines, "Factory rule beta")
    p_lines = having(lines, "Project rule alpha")
    assert len(f_lines) == 1 and "[factory]" in f_lines[0], lines
    assert len(p_lines) == 1 and "[factory]" not in p_lines[0], lines


def test_orient_takes_only_factory_layer_entries_from_the_factory_file(tmp_path: Path) -> None:
    # Catches: every entry of the factory file loaded (project, role, unlayered ones leak in).
    f = valid_ledger(tmp_path, [entry(1, rule="Local rule")])
    fac = valid_ledger(
        tmp_path,
        [
            entry(1, "f-a", layer="factory", rule="Keep factory a"),
            entry(2, "f-b", layer="project", rule="Leaky project b"),
            entry(3, "f-c", layer="reviewer", rule="Leaky reviewer c"),
            entry(4, "f-d", rule="Leaky unlayered d"),
        ],
        "factory.md",
    )
    for role in ([], ["--role", "reviewer"]):
        rc, lines = orient(tmp_path, f, "--factory-file", str(fac), *role)
        assert rc == 0
        assert having(lines, "Keep factory a")
        for leak in ("Leaky project b", "Leaky reviewer c", "Leaky unlayered d"):
            assert not having(lines, leak), (leak, lines)


def test_orient_leaves_out_retired_and_verified_factory_lessons(tmp_path: Path) -> None:
    # Catches: factory entries not filtered by status like local ones.
    f = valid_ledger(tmp_path, [entry(1)])
    fac = valid_ledger(
        tmp_path,
        [
            entry(1, "f-a", layer="factory", status="open", rule="Open factory rule"),
            entry(2, "f-b", layer="factory", status="retired", rule="Retired factory rule"),
            entry(3, "f-c", layer="factory", status="verified", rule="Verified factory rule"),
        ],
        "factory.md",
    )
    rc, lines = orient(tmp_path, f, "--factory-file", str(fac))
    assert rc == 0
    assert having(lines, "Open factory rule")
    assert not having(lines, "Retired factory rule")
    assert not having(lines, "Verified factory rule")


def test_orient_with_a_missing_factory_file_still_lists_local_lessons(tmp_path: Path) -> None:
    # Catches: a crash on an absent factory ledger, or dropping the local lessons.
    f = valid_ledger(tmp_path, [entry(1, rule="Local only rule")])
    rc, lines = orient(tmp_path, f, "--factory-file", str(tmp_path / "nope.md"))
    assert rc == 0, lines
    assert having(lines, "Local only rule")


def test_bundled_factory_ledger_exists_and_passes_check(tmp_path: Path) -> None:
    # Catches: the ledger not shipped as package data, or shipped broken. The bundled file is
    # found as a markdown file named like a ledger inside the installed package.
    root = SRC / "factory_tools"
    found = [p for p in root.rglob("*.md") if "lesson" in p.name.lower()]
    assert found, f"no bundled lessons ledger (*.md) inside {root}"
    for p in found:
        rc, out = cli(tmp_path, "lessons", "check", "--file", str(p))
        assert rc == 0, f"{p} fails lessons check: {out}"


def test_orient_without_factory_file_lists_the_bundled_factory_lessons(tmp_path: Path) -> None:
    # Catches: the default factory source missing (a client sees no factory lesson).
    repo = tmp_path / "client"
    repo.mkdir()
    rc, out = cli(repo, "lessons", "list", "--orient")
    assert rc == 0, out
    assert having(out.splitlines(), "[factory]"), f"no bundled factory lesson shown: {out}"


# ---- 3: role lessons in orient ----------------------------------------------------------------


def test_reviewer_lesson_shows_for_the_reviewer_and_not_for_the_implementer(
    tmp_path: Path,
) -> None:
    # Issue criterion 1. Catches: --role ignored, role filter inverted, role lessons for everyone.
    f = valid_ledger(
        tmp_path,
        [
            entry(1, "p", layer="project", rule="Project rule"),
            entry(2, "r", layer="reviewer", rule="Reviewer rule"),
            entry(3, "i", layer="implementer", rule="Implementer rule"),
        ],
    )
    _, as_reviewer = orient(tmp_path, f, "--role", "reviewer")
    _, as_implementer = orient(tmp_path, f, "--role", "implementer")
    assert having(as_reviewer, "Reviewer rule") and not having(as_reviewer, "Implementer rule")
    assert having(as_implementer, "Implementer rule") and not having(
        as_implementer, "Reviewer rule"
    )
    assert having(as_reviewer, "Project rule") and having(as_implementer, "Project rule")


def test_without_role_no_role_lesson_appears(tmp_path: Path) -> None:
    # Catches: a default role, or role lessons shown when no role is given.
    f = valid_ledger(
        tmp_path,
        [entry(1, "p", rule="Project rule")]
        + [entry(i + 2, f"c{i}", layer=r, rule=f"Rule for {r}") for i, r in enumerate(ROLES)],
    )
    rc, lines = orient(tmp_path, f)
    assert rc == 0
    assert having(lines, "Project rule")
    for r in ROLES:
        assert not having(lines, f"Rule for {r}"), (r, lines)


@pytest.mark.parametrize("role", ROLES)
def test_a_role_sees_exactly_its_own_layer(tmp_path: Path, role: str) -> None:
    # Catches: prefix matching (exam-writer vs retro), the role list missing one name.
    f = valid_ledger(
        tmp_path,
        [entry(1, "p", layer="project", rule="Project rule")]
        + [entry(i + 2, f"c{i}", layer=r, rule=f"Rule for {r}") for i, r in enumerate(ROLES)],
    )
    rc, lines = orient(tmp_path, f, "--role", role)
    assert rc == 0, lines
    for r in ROLES:
        assert bool(having(lines, f"Rule for {r}")) == (r == role), (role, r, lines)
    assert having(lines, "Project rule")


def test_role_lessons_of_a_retired_entry_do_not_show(tmp_path: Path) -> None:
    # Catches: the status filter skipped for role lessons.
    f = valid_ledger(
        tmp_path,
        [entry(1, layer="reviewer", status="retired", rule="Retired reviewer rule")],
    )
    _, lines = orient(tmp_path, f, "--role", "reviewer")
    assert not having(lines, "Retired reviewer rule")


def test_role_lessons_of_the_factory_file_do_not_show_for_that_role(tmp_path: Path) -> None:
    # Catches: --role also pulling role entries from the factory ledger.
    f = valid_ledger(tmp_path, [entry(1)])
    fac = valid_ledger(
        tmp_path, [entry(1, "x", layer="reviewer", rule="Factory-file reviewer rule")], "fac.md"
    )
    _, lines = orient(tmp_path, f, "--role", "reviewer", "--factory-file", str(fac))
    assert not having(lines, "Factory-file reviewer rule")


def test_unlayered_entries_count_as_project_for_every_role(tmp_path: Path) -> None:
    # Catches: unlayered entries dropped when --role is given.
    f = valid_ledger(tmp_path, [entry(1, rule="Old unlayered rule")])
    for role in ROLES:
        _, lines = orient(tmp_path, f, "--role", role)
        assert having(lines, "Old unlayered rule"), (role, lines)


def test_cap_counts_factory_project_and_role_lines_together(tmp_path: Path) -> None:
    # Catches: the cap applied per layer, role lessons added on top of the cap, a missing
    # `... N more` line.
    f = valid_ledger(
        tmp_path,
        [entry(1, "p1", layer="project", rule="P rule one")]
        + [entry(2, "p2", layer="project", rule="P rule two")]
        + [entry(3, "r1", layer="reviewer", rule="R rule one")]
        + [entry(4, "r2", layer="reviewer", rule="R rule two")],
    )
    fac = valid_ledger(
        tmp_path,
        [
            entry(1, "f1", layer="factory", rule="F rule one"),
            entry(2, "f2", layer="factory", rule="F rule two"),
        ],
        "fac.md",
    )
    rc, lines = orient(tmp_path, f, "--role", "reviewer", "--factory-file", str(fac), "--cap", "3")
    assert rc == 0
    shown = [x for x in lines if re.search(r"\b(P|R|F) rule (one|two)\b", x)]
    assert len(shown) == 3, lines
    more = [x for x in lines if x.startswith("... ")]
    assert len(more) == 1 and re.match(r"^\.\.\. 3 more\b", more[0]), lines
    # A cap that fits everything shows all six and no "more" line.
    rc, lines = orient(tmp_path, f, "--role", "reviewer", "--factory-file", str(fac), "--cap", "6")
    assert len([x for x in lines if re.search(r"\b(P|R|F) rule (one|two)\b", x)]) == 6
    assert not [x for x in lines if x.startswith("... ")]


# ---- 4: the conflict check --------------------------------------------------------------------


def test_same_about_in_the_same_layer_is_refused_and_names_the_other_entry(
    tmp_path: Path,
) -> None:
    # Issue criterion 3. Catches: no check, the refusal not naming the id, listing every id.
    f = valid_ledger(
        tmp_path,
        [entry(1, "a1"), entry(2, "a2", layer="project", about="branch-policy"), entry(3, "a3")],
    )
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("new-cause", f, about="branch-policy", rule="Other words"))
    assert_refused(rc, out, f, before, "L2")
    assert not re.search(r"\bL(1|3)\b", out), f"the refusal names unrelated entries: {out}"


def test_same_about_with_the_same_cause_is_a_recurrence_not_a_conflict(tmp_path: Path) -> None:
    # Catches: the conflict check running before the recurrence check.
    f = valid_ledger(tmp_path, [entry(1, "slug-a", layer="project", about="branch-policy")])
    rc, out = cli(tmp_path, *add_args("slug-a", f, about="branch-policy"))
    assert rc == 0 and "L1 recurred (count 2)" in out, out
    assert count_of(f, 1) == "2"


def test_add_about_writes_an_about_line(tmp_path: Path) -> None:
    # Catches: --about accepted but not stored (the next add would not see it).
    f = valid_ledger(tmp_path, [entry(1)])
    rc, out = cli(tmp_path, *add_args("brand-new", f, about="branch-policy"))
    assert rc == 0, out
    assert re.search(r"^about:[ \t]*branch-policy$", f.read_text(encoding="utf-8"), re.MULTILINE)


def test_project_vs_reviewer_with_the_same_about_is_refused_both_ways(tmp_path: Path) -> None:
    # Catches: overlap computed only for equal layers (project and role must overlap).
    f = valid_ledger(tmp_path, [entry(1, "a1", layer="project", about="k")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", layer="reviewer"))
    assert_refused(rc, out, f, before, "L1")
    g = valid_ledger(tmp_path, [entry(1, "a1", layer="reviewer", about="k")], "g.md")
    before = g.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", g, about="k", layer="project"))
    assert_refused(rc, out, g, before, "L1")


def test_an_unlayered_entry_is_project_for_the_conflict_check(tmp_path: Path) -> None:
    # Catches: unlayered entries treated as overlapping nothing.
    f = valid_ledger(tmp_path, [entry(1, "a1", about="k")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", layer="reviewer"))
    assert_refused(rc, out, f, before, "L1")


def test_two_different_roles_with_the_same_about_are_accepted(tmp_path: Path) -> None:
    # Catches: overlap defined as "any two layers", so the roles would collide.
    f = valid_ledger(tmp_path, [entry(1, "a1", layer="reviewer", about="k")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", layer="implementer"))
    assert_added(rc, out, f, before)


def test_the_same_role_with_the_same_about_is_refused(tmp_path: Path) -> None:
    # Catches: equal layers not counted as overlapping when both are roles.
    f = valid_ledger(tmp_path, [entry(1, "a1", layer="reviewer", about="k")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", layer="reviewer"))
    assert_refused(rc, out, f, before, "L1")


def test_a_retired_entry_with_the_same_about_is_accepted(tmp_path: Path) -> None:
    # Catches: the status of the other entry ignored.
    f = valid_ledger(tmp_path, [entry(1, "a1", about="k", status="retired")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k"))
    assert_added(rc, out, f, before)


@pytest.mark.parametrize("status", ["open", "enforced", "verified"])
def test_open_enforced_and_verified_entries_conflict(tmp_path: Path, status: str) -> None:
    # Catches: only `open` considered, or `verified` forgotten.
    f = valid_ledger(tmp_path, [entry(1, "a1", about="k", status=status)])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k"))
    assert_refused(rc, out, f, before, "L1")


def test_different_about_keys_and_no_about_do_not_conflict(tmp_path: Path) -> None:
    # Catches: a missing about treated as equal to a missing about, or a prefix match on keys.
    f = valid_ledger(
        tmp_path,
        [entry(1, "a1", about="branch"), entry(2, "a2"), entry(3, "a3", about="branch-policy")],
    )
    for i, kw in enumerate([{"about": "branch-naming"}, {}]):
        before = f.read_bytes()
        rc, out = cli(tmp_path, *add_args(f"n{i}", f, rule=f"Fresh rule {i}", **kw))
        assert_added(rc, out, f, before)


def test_a_factory_file_entry_conflicts_with_a_local_add(tmp_path: Path) -> None:
    # Catches: the check reading only the local ledger. The factory id is one the local
    # ledger does not have, so the refusal must come from the factory entry.
    f = valid_ledger(tmp_path, [entry(1, "a1")])
    fac = valid_ledger(tmp_path, [entry(41, "fx", layer="factory", about="k")], "fac.md")
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", **{"factory-file": str(fac)}))
    assert_refused(rc, out, f, before, "L41")
    # Layer factory overlaps with a role too.
    rc, out = cli(
        tmp_path, *add_args("n2", f, about="k", layer="reviewer", **{"factory-file": str(fac)})
    )
    assert_refused(rc, out, f, before, "L41")


def test_a_retired_factory_entry_does_not_conflict(tmp_path: Path) -> None:
    # Catches: status filter applied to local entries only.
    f = valid_ledger(tmp_path, [entry(1, "a1")])
    fac = valid_ledger(
        tmp_path, [entry(41, "fx", layer="factory", about="k", status="retired")], "fac.md"
    )
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", **{"factory-file": str(fac)}))
    assert_added(rc, out, f, before)


def test_a_non_factory_entry_of_the_factory_file_does_not_conflict(tmp_path: Path) -> None:
    # Catches: every entry of the factory file used, not only the factory-layer ones.
    f = valid_ledger(tmp_path, [entry(1, "a1")])
    fac = valid_ledger(tmp_path, [entry(41, "fx", layer="project", about="k")], "fac.md")
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", **{"factory-file": str(fac)}))
    assert_added(rc, out, f, before)


def test_a_new_factory_lesson_conflicts_with_a_local_role_lesson(tmp_path: Path) -> None:
    # Catches: factory overlapping only with project.
    f = valid_ledger(tmp_path, [entry(1, "a1", layer="implementer", about="k")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, about="k", layer="factory"))
    assert_refused(rc, out, f, before, "L1")


OPPOSITES = [
    ("Always rebase before review.", "never rebase before review"),
    ("never rebase before review", "Always rebase before review."),
    ("Run the full suite.", "Do not run the full suite"),
    ("Do not run the full suite", "Run the full suite."),
    ("Run the full suite", "Don't run the full suite!"),
    ("Don't  push   to main.", "push to main"),
    ("Never   Squash\tmerge.", "always squash merge"),
]


@pytest.mark.parametrize("old,new", OPPOSITES)
def test_exact_opposite_rules_conflict(tmp_path: Path, old: str, new: str) -> None:
    # Catches: no normalisation (case, whitespace, trailing punctuation), one prefix form missing,
    # one direction only.
    f = valid_ledger(tmp_path, [entry(1, "a1", rule=old)])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, rule=new))
    assert_refused(rc, out, f, before, "L1")


@pytest.mark.parametrize(
    "old,new",
    [
        ("Never rebase before review", "Never rebase before merge"),
        ("Always rebase", "Always rebase before review"),
        ("Rebase before review", "Rebase before review"),  # equal, not opposite
        ("Never rebase before review", "Never rebase before review"),
        ("Always rebase before review", "Never rebase after review"),
        ("Never do X", "Always do Y"),
    ],
)
def test_rules_that_are_not_exact_opposites_do_not_conflict(
    tmp_path: Path, old: str, new: str
) -> None:
    # Catches: a fuzzy or substring comparison, equal rules read as opposites.
    f = valid_ledger(tmp_path, [entry(1, "a1", rule=old)])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, rule=new))
    assert_added(rc, out, f, before)


def test_opposite_rules_with_the_same_cause_are_a_recurrence(tmp_path: Path) -> None:
    # Catches: the opposite-rule check running on a recurrence.
    f = valid_ledger(tmp_path, [entry(1, "slug-a", rule="Always rebase before review")])
    rc, out = cli(tmp_path, *add_args("slug-a", f, rule="Never rebase before review"))
    assert rc == 0 and "recurred" in out, out
    assert count_of(f, 1) == "2"


def test_opposite_rules_obey_the_layer_overlap(tmp_path: Path) -> None:
    # Catches: layers ignored by the opposite-rule check (in both directions).
    old = "Always rebase before review"
    new = "Never rebase before review"
    f = valid_ledger(tmp_path, [entry(1, "a1", layer="reviewer", rule=old)])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, rule=new, layer="implementer"))
    assert_added(rc, out, f, before)
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n2", f, rule=new, layer="project"))
    assert_refused(rc, out, f, before, "L1")


def test_opposite_of_a_retired_rule_is_accepted(tmp_path: Path) -> None:
    # Catches: the status filter applied to the about check only.
    f = valid_ledger(tmp_path, [entry(1, "a1", rule="Always rebase", status="retired")])
    before = f.read_bytes()
    rc, out = cli(tmp_path, *add_args("n1", f, rule="Never rebase"))
    assert_added(rc, out, f, before)


def test_opposite_of_a_factory_file_rule_is_refused(tmp_path: Path) -> None:
    # Catches: the factory ledger consulted for `about` only.
    f = valid_ledger(tmp_path, [entry(1, "a1")])
    fac = valid_ledger(
        tmp_path, [entry(41, "fx", layer="factory", rule="Always rebase before review")], "fac.md"
    )
    before = f.read_bytes()
    rc, out = cli(
        tmp_path,
        *add_args("n1", f, rule="Never rebase before review", **{"factory-file": str(fac)}),
    )
    assert_refused(rc, out, f, before, "L41")


# ---- 5: the retro report lists lessons by layer -----------------------------------------------


def retro_lessons(tmp_path: Path, since: str, *ledgers: Path) -> tuple[int, str]:
    args = ["retro", "report", "lessons", "--since", since]
    for p in ledgers:
        args += ["--ledger", str(p)]
    return cli(tmp_path, *args)


def sections(out: str) -> dict[str, list[str]]:
    """Heading line (layer name) to the lines below it, in output order."""
    found: dict[str, list[str]] = {}
    current: str | None = None
    for line in out.splitlines():
        name = line.strip().lstrip("#").strip().rstrip(":").lower()
        if name in LAYER_ORDER:
            current = name
            found[current] = []
        elif current is not None and line.strip():
            found[current].append(line)
    return found


def test_retro_lists_new_lessons_grouped_by_layer_in_fixed_order(tmp_path: Path) -> None:
    # Issue criterion 4. Catches: no grouping, alphabetical or ledger order, a lesson under the
    # wrong heading, an id or title missing from its line.
    a = valid_ledger(
        tmp_path,
        [
            entry(1, "c1", layer="retro", title="Title retro", date="2026-12-02"),
            entry(2, "c2", layer="reviewer", title="Title reviewer", date="2026-12-03"),
            entry(3, "c3", layer="project", title="Title project", date="2026-12-04"),
            entry(4, "c4", layer="exam-writer", title="Title exam", date="2026-12-04"),
        ],
        "a.md",
    )
    b = valid_ledger(
        tmp_path,
        [
            entry(1, "d1", layer="factory", title="Title factory", date="2026-12-05"),
            entry(2, "d2", layer="manager", title="Title manager", date="2026-12-05"),
            entry(3, "d3", layer="implementer", title="Title implementer", date="2026-12-01"),
        ],
        "b.md",
    )
    rc, out = retro_lessons(tmp_path, "2026-12-01", a, b)
    assert rc == 0, out
    got = sections(out)
    assert list(got) == [
        "factory", "project", "manager", "exam-writer", "implementer", "reviewer", "retro",
    ], out  # fmt: skip
    expected = {
        "factory": ("L1", "Title factory"),
        "project": ("L3", "Title project"),
        "manager": ("L2", "Title manager"),
        "exam-writer": ("L4", "Title exam"),
        "implementer": ("L3", "Title implementer"),
        "reviewer": ("L2", "Title reviewer"),
        "retro": ("L1", "Title retro"),
    }
    for layer, (lid, title) in expected.items():
        mine = having(got[layer], title)
        assert len(mine) == 1, (layer, got)
        assert re.search(rf"\b{lid}\b", mine[0]), (layer, mine)
        assert len(got[layer]) == 1, (layer, got)


def test_retro_leaves_out_lessons_before_since_and_keeps_the_boundary_day(
    tmp_path: Path,
) -> None:
    # Catches: an off-by-one on the date (exclusive boundary), no filter at all, string vs date
    # comparison problems.
    a = valid_ledger(
        tmp_path,
        [
            entry(1, "c1", layer="project", title="Day before", date="2026-11-30"),
            entry(2, "c2", layer="project", title="Boundary day", date="2026-12-01"),
            entry(3, "c3", layer="project", title="Day after", date="2026-12-02"),
        ],
        "a.md",
    )
    rc, out = retro_lessons(tmp_path, "2026-12-01", a)
    assert rc == 0, out
    assert "Day before" not in out
    assert "Boundary day" in out and "Day after" in out


def test_retro_skips_empty_layers_and_counts_an_unlayered_entry_as_project(
    tmp_path: Path,
) -> None:
    # Catches: headings printed for layers with no lesson, unlayered entries dropped.
    a = valid_ledger(
        tmp_path,
        [
            entry(1, "c1", title="Old shape entry", date="2026-12-02"),
            entry(2, "c2", layer="reviewer", title="Old reviewer", date="2026-10-02"),
        ],
        "a.md",
    )
    rc, out = retro_lessons(tmp_path, "2026-12-01", a)
    assert rc == 0, out
    got = sections(out)
    assert list(got) == ["project"], out
    assert having(got["project"], "Old shape entry")


def test_retro_lessons_without_since_or_ledger_is_a_usage_error(tmp_path: Path) -> None:
    # Catches: a default window or a default ledger silently used.
    a = valid_ledger(tmp_path, [entry(1, layer="project")], "a.md")
    rc, out = cli(tmp_path, "retro", "report", "lessons", "--ledger", str(a))
    assert rc != 0 and "unrecognized" not in out.lower() and "since" in out.lower(), out
    rc, out = cli(tmp_path, "retro", "report", "lessons", "--since", "2026-12-01")
    assert rc != 0 and "unrecognized" not in out.lower() and "ledger" in out.lower(), out
