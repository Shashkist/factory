import argparse
from datetime import UTC, date, datetime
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


def _readme(tmp_path: Path, text: str) -> None:
    folder = tmp_path / ".factory" / "retros"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text(text, encoding="utf-8")


def test_folder_comes_from_the_given_root_not_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "other"
    _readme(root, "Started: 2026-11-30\n")
    monkeypatch.chdir(tmp_path)  # no retros folder here: it would be due at once
    monkeypatch.setattr(retro, "_closed_dates", lambda repo, since: [])
    due, why = retro.decide("o/r", None, date(2026, 12, 1), root)
    assert not due and "1 days" in why


def test_unreadable_readme_date_is_no_verdict(tmp_path: Path) -> None:
    _readme(tmp_path, "Started: 2026-13-45\n")
    with pytest.raises(retro.NoVerdict):
        retro.decide("o/r", None, date(2026, 12, 1), tmp_path)


def test_readme_without_a_date_is_no_verdict(tmp_path: Path) -> None:
    _readme(tmp_path, "# Retros\n")
    with pytest.raises(retro.NoVerdict):
        retro.decide("o/r", None, date(2026, 12, 1), tmp_path)


def test_readme_that_cannot_be_read_is_no_verdict(tmp_path: Path) -> None:
    folder = tmp_path / ".factory" / "retros"
    folder.mkdir(parents=True)
    (folder / "README.md").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(retro.NoVerdict):
        retro.decide("o/r", None, date(2026, 12, 1), tmp_path)


def test_issues_closed_on_the_retro_day_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _readme(tmp_path, "Started: 2026-11-30\n")
    monkeypatch.setattr(retro, "_closed_dates", lambda repo, since: [date(2026, 11, 30)] * 15)
    assert retro.decide("o/r", None, date(2026, 12, 1), tmp_path)[0]


def test_today_option_is_a_date_and_a_bad_one_is_a_usage_error() -> None:
    assert retro._iso_date("2026-12-01") == date(2026, 12, 1)
    with pytest.raises(argparse.ArgumentTypeError):
        retro._iso_date("tomorrow")


def test_the_default_today_is_the_utc_day(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[date] = []

    def fake(r: str, p: object, today: date, root: Path) -> tuple[bool, str]:
        seen.append(today)
        return True, "x"

    monkeypatch.setattr(retro, "decide", fake)
    args = argparse.Namespace(today=None, profile="nowhere/none.yaml", repo="o/r")
    assert retro.run_command(args) == 0
    assert seen == [datetime.now(UTC).date()]


def test_profile_path_is_resolved_before_the_factory_parent_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".factory").mkdir()
    monkeypatch.chdir(tmp_path / ".factory")
    _, root, _ = retro.load_context("factory.yaml")
    assert root == tmp_path.resolve()


def test_profile_label_is_relative_to_the_root_when_under_it(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    assert retro.profile_label(root / ".factory" / "factory.yaml", root) == ".factory/factory.yaml"
    assert retro.profile_label(root / "sub" / "p.yaml", root) == "sub/p.yaml"


def test_profile_label_outside_the_root_is_the_file_name_only(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    assert retro.profile_label(tmp_path / "elsewhere" / "other.yaml", root) == "other.yaml"


def test_profile_problem_lines_never_echo_the_absolute_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".factory").mkdir()
    f = tmp_path / ".factory" / "factory.yaml"
    f.write_text('methodology: "0.1"\nbogus_key: 1\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    _, _, problems = retro.load_context(str(f))
    assert problems and all(p.startswith(".factory/factory.yaml: ") for p in problems)
    assert not any(str(tmp_path) in p or tmp_path.as_posix() in p for p in problems)


def test_an_unreadable_profile_never_echoes_the_absolute_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".factory").mkdir()
    f = tmp_path / ".factory" / "factory.yaml"
    f.write_bytes(b"\xff\xfe")
    monkeypatch.chdir(tmp_path)
    prof, _, problems = retro.load_context(str(f.resolve()))
    assert prof is None
    assert problems == [".factory/factory.yaml: (file): cannot read the file (UnicodeDecodeError)"]
    args = argparse.Namespace(today=None, profile=str(f.resolve()), repo="o/r")
    assert retro.run_command(args) == 4
    out = capsys.readouterr()
    for text in (out.out, out.err):
        for part in {str(tmp_path), tmp_path.as_posix(), str(tmp_path.resolve())}:
            assert part not in text


@pytest.mark.parametrize("method", ["is_file", "exists", "is_dir"])
def test_a_filesystem_error_is_no_verdict_without_a_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    method: str,
) -> None:
    (tmp_path / ".factory").mkdir()
    f = tmp_path / ".factory" / "factory.yaml"
    f.write_text('methodology: "0.1"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def denied(self: Path, *a: object, **k: object) -> bool:
        raise PermissionError(13, "Access is denied", str(self.resolve()))

    monkeypatch.setattr(Path, method, denied)
    args = argparse.Namespace(today=None, profile=str(f.resolve()), repo="o/r")
    assert retro.run_command(args) == 4
    out = capsys.readouterr()
    assert "cannot read the profile or the retros folder (PermissionError)" in out.err
    for text in (out.out, out.err):
        for part in {str(tmp_path), tmp_path.as_posix(), str(tmp_path.resolve())}:
            assert part not in text


def test_readme_label_drops_dot_dot_segments() -> None:
    assert retro.readme_label("docs/../docs/factory/DECISIONS.md") == (
        "docs/factory/retros/README.md"
    )
    assert retro.readme_label("./docs/factory/DECISIONS.md") == "docs/factory/retros/README.md"


@pytest.mark.parametrize(
    "reply",
    [
        "{}", '{"a": 1}', '"text"', "3", "[1, 2]", '[{"number": 1}]',
        '[{"number": 1, "closedAt": null}]',
        '[{"closedAt": "2026-01-02T00:00:00Z"}, {"number": 2}]',
    ],
)  # fmt: skip
def test_a_gh_reply_that_is_not_a_list_is_no_verdict(
    reply: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class R:
        returncode = 0
        stdout = reply
        stderr = ""

    monkeypatch.setattr(retro.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(retro.NoVerdict):
        retro._closed_dates("o/r", date(2026, 1, 1))


def test_closed_date_takes_the_utc_date_of_a_whole_timestamp() -> None:
    assert retro.closed_date("2026-12-01T23:30:00-05:00") == date(2026, 12, 2)
    assert retro.closed_date("2026-12-01T01:00:00+02:00") == date(2026, 11, 30)
    assert retro.closed_date("2026-12-01T10:00:00.123Z") == date(2026, 12, 1)


@pytest.mark.parametrize(
    "bad", ["", "2026-12-01", "2026-12-01garbage", "2026-12-01T25:00:00Z", "2026-12-01T10:00:00Zx"]
)
def test_closed_date_refuses_anything_but_a_whole_timestamp(bad: str) -> None:
    assert retro.closed_date(bad) is None


def _reason(monkeypatch: pytest.MonkeyPatch, code: int, out: str, err: str) -> str:
    class R:
        returncode = code
        stdout = out
        stderr = err

    monkeypatch.setattr(retro.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(retro.NoVerdict) as ei:
        retro._closed_dates("o/r", date(2026, 1, 1))
    return str(ei.value)


def test_gh_missing_names_the_class_only(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise FileNotFoundError(2, "no such file", "C:\\Users\\alice\\bin\\gh.exe")

    monkeypatch.setattr(retro.subprocess, "run", boom)
    with pytest.raises(retro.NoVerdict) as ei:
        retro._closed_dates("o/r", date(2026, 1, 1))
    assert str(ei.value) == "gh issue list failed: FileNotFoundError"


def test_a_reply_that_is_not_json_has_a_fixed_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    msg = _reason(monkeypatch, 0, "<html>secret-token</html>", "")
    assert msg == "gh issue list gave a reply that is not JSON"


def test_stderr_path_and_user_name_are_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    msg = _reason(monkeypatch, 1, "", "open C:\\Users\\alice\\.config\\gh\\hosts.yml: denied")
    assert msg.startswith("gh issue list failed with exit code 1")
    assert "alice" not in msg and "C:\\" not in msg
    assert "<path>" in msg


def test_stderr_unc_and_posix_paths_are_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    msg = _reason(monkeypatch, 1, "", "bad \\\\srv\\share\\bob\\x and /home/carol/.cfg")
    assert "bob" not in msg and "carol" not in msg and "srv" not in msg


def test_only_the_first_stderr_line_is_kept_and_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    msg = _reason(monkeypatch, 4, "", "first line " + "word " * 100 + "\nsecond line")
    assert "second" not in msg
    assert len(msg) < 140
    assert msg.startswith("gh issue list failed with exit code 4: first line")


def test_empty_stderr_gives_the_code_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _reason(monkeypatch, 2, "", "  \n") == "gh issue list failed with exit code 2"
