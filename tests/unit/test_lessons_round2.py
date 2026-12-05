"""Unit tests of the #267 review round 2 fixes: the same-cause twin keeps its place."""
from pathlib import Path

import pytest

from factory_tools import cli


def _entry(n: int, cause: str, layer: str, count: int = 1) -> str:
    return (
        f"## L{n} · T{n}\ncause: {cause}\nlinks: #1\nrule: rule {n}\nenforced by: prose only\n"
        f"status: open\ncount: {count}\nlayer: {layer}\n\n"
    )


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return [x for x in capsys.readouterr().out.splitlines() if x.startswith("L")]


def test_twin_of_a_hidden_bundled_entry_is_listed_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fac = tmp_path / "fac.md"
    fac.write_text("# F\n\n" + _entry(1, "shared", "factory"), encoding="utf-8")
    led = tmp_path / "led.md"
    text = "# L\n\n" + "".join(_entry(n, f"c{n}", "project", 9) for n in range(1, 6))
    led.write_text(text + _entry(6, "shared", "project"), encoding="utf-8")
    argv = ["lessons", "list", "--orient", "--role", "reviewer", "--file", str(led),
            "--factory-file", str(fac), "--cap", "2"]
    assert cli.main(argv) == 0
    out = _lines(capsys)
    assert out[0].startswith("L6 [open]") and "[factory]" not in out[0]
    assert len(out) == 2


def test_local_factory_entry_hides_the_bundled_twin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fac = tmp_path / "fac.md"
    fac.write_text("# F\n\n" + _entry(1, "shared", "factory"), encoding="utf-8")
    led = tmp_path / "led.md"
    led.write_text("# L\n\n" + _entry(4, "shared", "factory"), encoding="utf-8")
    argv = ["lessons", "list", "--orient", "--file", str(led), "--factory-file", str(fac)]
    assert cli.main(argv) == 0
    assert [x.split()[0] for x in _lines(capsys)] == ["L4"]
