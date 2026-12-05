"""Unit tests of the #267 review round 1 fixes: orient order, opposite rules, retro report."""

import io
import sys
from pathlib import Path

import pytest

from factory_tools import cli, lessons


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Always run the gate", "Do not run the gate"),
        ("Always run the gate.", "Don't run the gate"),
        ("Always run the gate", "Don’t run the gate"),
        ("Always run the gate", "never run the gate"),
    ],
)
def test_always_is_the_opposite_of_every_negative_form(a: str, b: str) -> None:
    assert lessons.opposite(a, b)
    assert lessons.opposite(b, a)


def test_always_is_not_the_opposite_of_a_different_rule() -> None:
    assert not lessons.opposite("Always run the gate", "Do not run the tests")


def _entry(n: int, cause: str, layer: str, count: int = 1, status: str = "enforced") -> str:
    return (
        f"## L{n} · T{n}\ndate: 2026-12-01\ncause: {cause}\nroot cause: x\nwhat happened: y\n"
        f"links: #1\nrule: R{n}\nenforced by: hook\nstatus: {status}\ncount: {count}\n"
        f"layer: {layer}\n"
    )


def test_orient_puts_local_factory_entries_before_the_role_and_project_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "L.md"
    f.write_text(
        "# Lessons\n\n"
        + _entry(1, "p", "project", 9)
        + _entry(2, "r", "reviewer")
        + _entry(3, "f", "factory"),
        encoding="utf-8",
    )
    assert cli.main(["lessons", "list", "--orient", "--role", "reviewer", "--file", str(f)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [x.split()[0] for x in out] == ["L3", "L2", "L1"]


def test_role_without_orient_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["lessons", "list", "--role", "reviewer"]) == 2
    out = capsys.readouterr().out
    assert "--role needs --orient" in out
    assert len(out.splitlines()) == 1


def test_retro_report_lists_an_unknown_layer_under_unknown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    f = tmp_path / "L.md"
    f.write_text("# Lessons\n\n" + _entry(1, "p", "mystery"), encoding="utf-8")
    argv = ["retro", "report", "lessons", "--ledger", str(f), "--since", "2026-12-01"]
    assert cli.main(argv) == 0
    assert capsys.readouterr().out.splitlines() == ["## unknown", "L1 T1"]


def test_bundled_ledger_links_to_the_factory_repository() -> None:
    text = lessons.BUNDLED.read_text(encoding="utf-8")
    assert "links: Shashkist/factory#267" in text
    assert "links: D126" not in text


def test_main_reconfigures_stdout_so_any_title_can_be_printed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", errors="strict"))
    ledger = tmp_path / "L.md"
    ledger.write_text(
        "# L\n\n" + _entry(1, "c", "project").replace("T1", "日本語"),
        encoding="utf-8",
    )
    argv = ["retro", "report", "lessons", "--ledger", str(ledger), "--since", "2026-12-01"]
    code = cli.main(argv)
    sys.stdout.flush()
    assert code == 0
    assert "日本語" in raw.getvalue().decode("utf-8")
