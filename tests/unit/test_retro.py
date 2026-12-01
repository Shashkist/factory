from datetime import date
from pathlib import Path

import pytest

from factory_tools import profile, retro


def test_reports_sort_by_date_then_suffix(tmp_path: Path) -> None:
    for n in ("2026-11-02.md", "2026-11-02-2.md", "2026-11-01.md", "notes.md"):
        (tmp_path / n).write_text("x", encoding="utf-8")
    assert [r[2].name for r in retro._reports(tmp_path)] == [
        "2026-11-01.md",
        "2026-11-02.md",
        "2026-11-02-2.md",
    ]


def test_status_only_in_the_first_15_lines(tmp_path: Path) -> None:
    f = tmp_path / "a.md"
    f.write_text("\n" * 15 + "status: complete\n", encoding="utf-8")
    assert retro._status(f) is None
    f.write_text("# r\nstatus: Complete\n", encoding="utf-8")
    assert retro._status(f) == "complete"


def test_off_is_never_due() -> None:
    p = profile.ShippingProfile(methodology="0.1", retro=profile.Retro(off=True))
    due, why = retro.decide("o/r", p, date(2026, 12, 1))
    assert not due and "off" in why


def test_no_report_is_due_without_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert retro.decide("o/r", None, date(2026, 12, 1))[0]


def test_gh_failure_is_no_verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / ".factory" / "retros"
    folder.mkdir(parents=True)
    (folder / "2026-11-30.md").write_text("status: complete\n", encoding="utf-8")

    def boom(*a: object, **k: object) -> None:
        raise OSError("x")

    monkeypatch.setattr(retro.subprocess, "run", boom)
    with pytest.raises(retro.NoVerdict):
        retro.decide("o/r", None, date(2026, 12, 1))
