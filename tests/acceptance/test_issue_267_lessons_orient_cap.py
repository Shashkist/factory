"""Issue #267, review round 1: factory and role lessons survive the orient cap (D126).

On a real-size ledger the default cap (15) used to cut the factory lesson and a new role lesson
(seen once) below project lessons seen two or more times. Contract pinned here:

- `lessons list --orient` shows factory lines first, then the role lines (only with `--role`),
  then the project lines; the cap of 15 counts all of them together, the project lines are what
  gets cut, and they keep their order (open first, then count high to low, then number).
- A factory entry whose `cause:` equals a project entry's cause is shown once: the project entry.
"""

import re
from pathlib import Path

from helpers import run_module

CAP = 15
N_PROJECT = 22
FACTORY_RULE = "Factory rule zzfactory"
REVIEWER_RULE = "Reviewer rule zzreviewer"


def cli(tmp_path: Path, *args: str) -> tuple[int, str]:
    r = run_module("factory_tools", *args, cwd=tmp_path)
    return r.returncode, r.stdout + r.stderr


def block(
    n: int, cause: str, rule: str, *, status: str, count: int, layer: str | None = None
) -> str:
    """One entry in the real shape of docs/factory/LESSONS.md."""
    extra = f"layer: {layer}\n" if layer else ""
    return (
        f"## L{n} · Lesson number {n}\ndate: 2026-11-20\ncause: {cause}\n"
        f"root cause: x\nwhat happened: y\nlinks: #1\nrule: {rule}\n"
        f"enforced by: a pre-commit hook\nstatus: {status}\ncount: {count}\n{extra}"
    )


def valid(tmp_path: Path, blocks: list[str], name: str) -> Path:
    f = tmp_path / name
    f.write_bytes(("# Lessons\n\n" + "\n".join(blocks)).encode("utf-8"))
    rc, out = cli(tmp_path, "lessons", "check", "--file", str(f))
    assert rc == 0, f"fixture is not a valid ledger: {out}"
    return f


def project_spec() -> list[tuple[int, str, int]]:
    """(number, status, count): 22 project lessons, counts 2..6, open and enforced mixed."""
    return [(n, "open" if n % 3 == 0 else "enforced", 2 + n % 5) for n in range(1, N_PROJECT + 1)]


def project_rule(n: int) -> str:
    return f"Project rule p{n:02d}x"


def fixture(tmp_path: Path) -> tuple[Path, Path]:
    blocks = [
        block(n, f"proj-{n}", project_rule(n), status=s, count=c) for n, s, c in project_spec()
    ]
    blocks.append(
        block(N_PROJECT + 1, "rev-1", REVIEWER_RULE, status="enforced", count=1, layer="reviewer")
    )
    f = valid(tmp_path, blocks, "LESSONS.md")
    fac = valid(
        tmp_path,
        [block(1, "fac-1", FACTORY_RULE, status="enforced", count=1, layer="factory")],
        "factory.md",
    )
    return f, fac


def orient(tmp_path: Path, f: Path, fac: Path, *extra: str) -> tuple[list[str], list[str]]:
    """(entry lines, `... k more` lines) of the default-cap orient output."""
    rc, out = cli(
        tmp_path,
        "lessons",
        "list",
        "--orient",
        "--file",
        str(f),
        "--factory-file",
        str(fac),
        *extra,
    )
    assert rc == 0, out
    lines = out.splitlines()
    return [x for x in lines if re.match(r"^L\d+\b", x)], [x for x in lines if x.startswith("...")]


def expected_project_order() -> list[str]:
    spec = sorted(project_spec(), key=lambda t: (t[1] != "open", -t[2], t[0]))
    return [project_rule(n) for n, _, _ in spec]


def index_of(entry_lines: list[str], text: str) -> int:
    hits = [i for i, x in enumerate(entry_lines) if text in x]
    assert len(hits) == 1, f"{text!r} shown {len(hits)} times in:\n" + "\n".join(entry_lines)
    return hits[0]


def project_lines(entry_lines: list[str]) -> list[str]:
    return [x for x in entry_lines if "Project rule p" in x]


def test_orient_for_the_reviewer_shows_the_factory_and_the_reviewer_lesson_on_a_big_ledger(
    tmp_path: Path,
) -> None:
    # Catches: factory and role lessons (seen once) sorted below project lessons and cut by the cap.
    f, fac = fixture(tmp_path)
    entry_lines, _ = orient(tmp_path, f, fac, "--role", "reviewer")
    f_line = entry_lines[index_of(entry_lines, FACTORY_RULE)]
    r_line = entry_lines[index_of(entry_lines, REVIEWER_RULE)]
    assert "[factory]" in f_line, f_line
    assert "[factory]" not in r_line, r_line


def test_orient_orders_factory_then_reviewer_then_project_lines(tmp_path: Path) -> None:
    # Catches: layers mixed together, or the role lesson ahead of the factory lesson.
    f, fac = fixture(tmp_path)
    entry_lines, _ = orient(tmp_path, f, fac, "--role", "reviewer")
    assert index_of(entry_lines, FACTORY_RULE) == 0, entry_lines
    assert index_of(entry_lines, REVIEWER_RULE) == 1, entry_lines
    assert all("Project rule p" in x for x in entry_lines[2:]), entry_lines


def test_orient_total_stays_within_the_default_cap_with_a_more_line(tmp_path: Path) -> None:
    # Catches: role and factory lines added on top of the cap, or a wrong `... k more` count.
    f, fac = fixture(tmp_path)
    entry_lines, more = orient(tmp_path, f, fac, "--role", "reviewer")
    assert len(entry_lines) == CAP, "\n".join(entry_lines)
    assert len(more) == 1, more
    hidden = N_PROJECT + 2 - CAP
    assert re.match(rf"^\.\.\. {hidden} more\b", more[0]), more


def test_orient_project_lines_keep_open_first_then_count_then_number(tmp_path: Path) -> None:
    # Catches: the project order changed by the layering (the cut takes the tail of this order).
    f, fac = fixture(tmp_path)
    entry_lines, _ = orient(tmp_path, f, fac, "--role", "reviewer")
    shown = project_lines(entry_lines)
    assert len(shown) == CAP - 2, shown
    want = expected_project_order()[: CAP - 2]
    got = [m.group(0) for x in shown if (m := re.search(r"Project rule p\d\dx", x))]
    assert got == want, "\n".join(shown)


def test_orient_without_role_shows_the_factory_lesson_first_and_no_reviewer_lesson(
    tmp_path: Path,
) -> None:
    # Catches: the factory lesson cut by project lessons; a role lesson shown without --role.
    f, fac = fixture(tmp_path)
    entry_lines, more = orient(tmp_path, f, fac)
    assert index_of(entry_lines, FACTORY_RULE) == 0, entry_lines
    assert not [x for x in entry_lines if REVIEWER_RULE in x], entry_lines
    assert len(entry_lines) == CAP, "\n".join(entry_lines)
    assert len(more) == 1 and re.match(rf"^\.\.\. {N_PROJECT + 1 - CAP} more\b", more[0]), more
    got = [m.group(0) for x in entry_lines if (m := re.search(r"Project rule p\d\dx", x))]
    assert got == expected_project_order()[: CAP - 1], entry_lines


def test_a_factory_entry_with_a_project_cause_is_shown_once_as_the_project_entry(
    tmp_path: Path,
) -> None:
    # Catches: the same lesson listed twice, once as project and once as [factory]; or the
    # factory copy winning over the project entry.
    f = valid(
        tmp_path,
        [block(1, "shared-cause", "Project wording of the rule", status="open", count=2)],
        "LESSONS.md",
    )
    fac = valid(
        tmp_path,
        [
            block(
                5,
                "shared-cause",
                "Factory wording of the rule",
                status="open",
                count=1,
                layer="factory",
            ),
            block(
                6, "other-cause", "Another factory rule", status="open", count=1, layer="factory"
            ),
        ],
        "factory.md",
    )
    entry_lines, _ = orient(tmp_path, f, fac)
    assert len([x for x in entry_lines if "Project wording of the rule" in x]) == 1, entry_lines
    shown = [x for x in entry_lines if "Project wording of the rule" in x][0]
    assert "[factory]" not in shown, shown
    assert not [x for x in entry_lines if "Factory wording of the rule" in x], entry_lines
    assert len([x for x in entry_lines if "Another factory rule" in x]) == 1, entry_lines
