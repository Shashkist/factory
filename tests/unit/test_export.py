import fnmatch
import itertools
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from factory_tools import export
from factory_tools.ci.exam_integrity import _is_exam


def make_plugin(root: Path) -> Path:
    plugin = root / "plugin"
    (plugin / "agents").mkdir(parents=True)
    (plugin / "skills" / "factory").mkdir(parents=True)
    (plugin / "skills" / "run").mkdir(parents=True)
    (plugin / "agents" / "reviewer.md").write_bytes(
        b"---\r\nname: reviewer\r\ndescription: 'Reviews: a PR'\r\n---\r\nBody line.\r\n"
    )
    (plugin / "skills" / "factory" / "SKILL.md").write_text(
        "---\nname: factory\ndescription: d\n---\n# Factory\nstep\n", encoding="utf-8"
    )
    (plugin / "skills" / "run" / "SKILL.md").write_text(
        "---\nname: run\ndescription: r\n---\n# Run\n", encoding="utf-8"
    )
    return plugin


def test_build_is_sorted_lf_and_deterministic(tmp_path: Path) -> None:
    plugin = make_plugin(tmp_path)
    first = export.build(plugin)
    assert list(first) == sorted(first)
    assert first == export.build(plugin)
    assert all("\r" not in text for text in first.values())


def test_commands_exist_for_every_skill_except_the_entry_skill(tmp_path: Path) -> None:
    files = export.build(make_plugin(tmp_path))
    assert ".opencode/commands/factory-run.md" in files
    assert ".opencode/commands/factory-factory.md" not in files
    assert "agent: manager" in files[".opencode/commands/factory-run.md"]


def test_description_with_colon_survives_and_body_is_kept(tmp_path: Path) -> None:
    text = export.build(make_plugin(tmp_path))[".opencode/agents/reviewer.md"]
    meta, body = export._split(text)
    assert meta["description"] == "Reviews: a PR"
    assert "Body line." in body


def test_check_names_missing_and_changed_files_and_write_fixes_them(tmp_path: Path) -> None:
    files = export.build(make_plugin(tmp_path))
    out = tmp_path / "out"
    assert sorted(export.check(files, out)) == sorted(files)
    export.write(files, out)
    assert export.check(files, out) == []
    (out / "AGENTS.md").write_text("changed", encoding="utf-8")
    (out / "opencode.json").unlink()
    assert export.check(files, out) == ["AGENTS.md", "opencode.json"]


def test_split_refuses_a_file_without_frontmatter() -> None:
    with pytest.raises(ValueError):
        export._split("no frontmatter")


def test_edit_rights_follow_tools_and_disallowed_tools() -> None:
    exam = ("tests/*",)
    ro = {"tools": "Read, Grep", "disallowedTools": "Write, Edit"}
    rw = {"tools": "Read, Edit"}
    assert export._role_permission("reviewer", ro, exam)["edit"] == "deny"
    assert export._role_permission("other", rw, exam)["edit"] == "allow"
    assert export._role_permission("implementer", rw, exam)["edit"] == {"tests/*": "deny"}
    assert export._role_permission("exam-writer", rw, exam)["edit"] == {
        "*": "deny",
        "tests/*": "allow",
    }


def test_exam_rules_come_from_the_target_profile(tmp_path: Path) -> None:
    nested = export._exam_rules(None)[2]
    assert "*/tests/unit/conftest.py" in nested
    defaults = (export.DEFAULT_EXAM, export.DEFAULT_UNIT, nested, export.DEFAULT_HOOKS)
    assert export._exam_rules(None) == defaults
    assert export._exam_rules(tmp_path) == defaults
    (tmp_path / ".factory").mkdir()
    profile = tmp_path / ".factory" / "factory.yaml"
    profile.write_text("methodology: x\n", encoding="utf-8")
    assert export._exam_rules(tmp_path) == defaults
    profile.write_text("exam: [a/**, 'x?.py']\n", encoding="utf-8")
    first, unit, exam, hooks = export._exam_rules(tmp_path)
    assert first == ()
    assert exam[:2] == ("a/**", "x?.py")
    assert {"conftest.py", "*/pytest.ini", "tox.ini"} <= set(exam)
    assert unit == ()
    assert hooks == export.DEFAULT_HOOKS


def test_profile_globs_are_normalised_like_the_judge(tmp_path: Path) -> None:
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text("exam: [specs/, ./x/*]\n", encoding="utf-8")
    assert export._exam_rules(tmp_path)[2][:2] == ("specs/**", "x/*")


def test_profile_that_is_not_a_mapping_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text("- a\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a mapping"):
        export._exam_rules(tmp_path)


def test_siblings_deny_dot_entries_after_the_allow(tmp_path: Path) -> None:
    plugin = make_plugin(tmp_path)
    target = tmp_path / "work" / "project"
    target.mkdir(parents=True)
    ext = export._config(f"{(tmp_path / 'work').as_posix()}/*")["permission"]["external_directory"]
    keys = list(ext)
    assert ext[keys[-1]] == "deny" and keys[-1].endswith("/work/.*")
    assert keys[-2].endswith("/work/*")
    assert '/work/.*": "deny"' in export.build(plugin, target, siblings=True)["opencode.json"]


def test_siblings_refused_for_home_and_root_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = make_plugin(tmp_path)
    home = tmp_path / "home"
    (home / "repo").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    with pytest.raises(ValueError, match="--siblings"):
        export.build(plugin, home / "repo", siblings=True)
    export.build(plugin, home / "repo")
    root = Path(tmp_path.anchor)
    with pytest.raises(ValueError, match="--siblings"):
        export.build(plugin, root / "repo", siblings=True)


def test_siblings_refused_when_parent_contains_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = make_plugin(tmp_path)
    home = tmp_path / "work" / "home"
    (tmp_path / "work" / "repo").mkdir(parents=True)
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    with pytest.raises(ValueError, match="home"):
        export.build(plugin, tmp_path / "work" / "repo", siblings=True)


@pytest.mark.skipif(sys.platform != "win32", reason="needs the extended-length spelling")
def test_siblings_refused_for_an_extended_length_spelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = make_plugin(tmp_path)
    home = tmp_path / "work" / "home"
    (tmp_path / "work" / "repo").mkdir(parents=True)
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    out = Path("\\\\?\\" + str((tmp_path / "work" / "repo").resolve()))
    with pytest.raises(ValueError, match="home"):
        export.build(plugin, out, siblings=True)


def test_siblings_refused_when_home_is_a_link_held_by_the_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = make_plugin(tmp_path)
    real = tmp_path / "real" / "me"
    real.mkdir(parents=True)
    users = tmp_path / "users"
    users.mkdir()
    link = users / "me"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        mklink = ["cmd", "/c", "mklink", "/J", str(link), str(real)]
        made = subprocess.run(mklink, capture_output=True)
        if made.returncode != 0:
            pytest.skip("cannot create a directory link here")
    (users / "myrepo").mkdir()
    monkeypatch.setattr(Path, "home", lambda: link)
    with pytest.raises(ValueError, match="home"):
        export.build(plugin, users / "myrepo", siblings=True)


def test_siblings_refused_for_a_case_variant_spelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = make_plugin(tmp_path)
    home = tmp_path / "work" / "home"
    (tmp_path / "work" / "repo").mkdir(parents=True)
    home.mkdir()
    upper = Path(str(tmp_path).upper())
    if not upper.exists():
        pytest.skip("case-sensitive filesystem")
    monkeypatch.setattr(Path, "home", lambda: home)
    with pytest.raises(ValueError, match="home"):
        export.build(plugin, upper / "work" / "repo", siblings=True)


def test_exam_rules_refuse_a_character_class(tmp_path: Path) -> None:
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text("exam: ['a/[!u]*']\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"a/\[!u\]\*"):
        export._exam_rules(tmp_path)


def test_unit_tests_open_to_the_implementer_only_and_hooks_stay_exam() -> None:
    meta = {"tools": "Edit"}
    exam, unit, hooks = ("t/*",), ("t/unit/*",), ("*.pth",)
    impl = export._role_permission("implementer", meta, exam, unit, hooks)["edit"]
    assert list(impl.items()) == [("t/*", "deny"), ("t/unit/*", "allow"), ("*.pth", "deny")]
    writer = export._role_permission("exam-writer", meta, exam, unit, hooks)["edit"]
    assert list(writer.items()) == [
        ("*", "deny"),
        ("t/*", "allow"),
        ("t/unit/*", "deny"),
        ("*.pth", "allow"),
    ]


def test_siblings_pattern_is_the_absolute_parent_of_the_target(tmp_path: Path) -> None:
    plugin = make_plugin(tmp_path)
    target = tmp_path / "work" / "project"
    target.mkdir(parents=True)
    plain = export.build(plugin, target)["opencode.json"]
    assert tmp_path.as_posix() not in plain
    flagged = export.build(plugin, target, siblings=True)["opencode.json"]
    assert f'"{(tmp_path / "work").resolve().as_posix()}/*": "allow"' in flagged


def test_check_reports_extra_files_and_write_removes_them(tmp_path: Path) -> None:
    files = export.build(make_plugin(tmp_path))
    out = tmp_path / "out"
    export.write(files, out)
    extra = out / ".opencode" / "skills" / "gone" / "SKILL.md"
    extra.parent.mkdir(parents=True)
    extra.write_text(f"<!-- {export.MARKER} -->", encoding="utf-8")
    assert export.check(files, out) == [".opencode/skills/gone/SKILL.md"]
    export.write(files, out)
    assert not extra.parent.exists()
    assert export.check(files, out) == []


def test_default_config_has_no_relative_allow() -> None:
    assert export._config()["permission"]["external_directory"] == {"*": "deny"}


@pytest.mark.parametrize(
    "text", ["/home", "/HOME/", "/Users", "/home/ilia", "C:/Users", "c:/users", "//?/C:/Users/bob"]
)
def test_folder_of_homes_text_is_recognised(
    text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "users" / "me")
    assert export._reaches_home(Path(text)) is True


def test_parent_beside_the_runners_home_is_refused_without_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "users" / "me"
    home.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    assert export._reaches_home(tmp_path / "users" / "other") is True
    assert export._reaches_home(tmp_path / "projects") is False


def test_a_home_that_cannot_be_determined_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> Path:
        raise RuntimeError("no home")

    monkeypatch.setattr(Path, "home", boom)
    with pytest.raises(ValueError, match="--siblings"):
        export._reaches_home(tmp_path)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("//localhost/C$/Users/Public", "c:/users/public"),
        ("//?/UNC/127.0.0.1/c$/Users/bob", "c:/users/bob"),
        ("//?/C:/Users/", "c:/users"),
        ("//server/share/x", "//server/share/x"),
    ],
)
def test_text_normalises_unc_and_admin_shares(text: str, want: str) -> None:
    assert export._text(Path(text)) == want


def test_a_home_parent_that_is_a_root_is_not_a_folder_of_homes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(tmp_path.anchor)
    monkeypatch.setattr(Path, "home", lambda: root / "me")
    assert export._reaches_home(tmp_path / "projects") is False


@pytest.mark.parametrize("bad", ["", "relative/me", "ROOT"])
def test_a_root_or_relative_home_is_undeterminable(
    bad: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        Path, "home", lambda: Path(tmp_path.anchor) if bad == "ROOT" else Path(bad)
    )
    with pytest.raises(ValueError, match="home folder"):
        export._reaches_home(tmp_path / "projects")


def test_an_unlistable_parent_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "real" / "me"
    home.mkdir(parents=True)
    up = tmp_path / "work"
    up.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)

    def boom(self: Path) -> list[Path]:
        raise PermissionError("no")

    monkeypatch.setattr(Path, "iterdir", boom)
    assert export._reaches_home(up) is True


def test_siblings_refused_when_the_parent_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "users" / "me"
    home.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    up = tmp_path / "work"
    real_exists = Path.exists

    def exists(self: Path, *a: object, **k: object) -> bool:
        if self == up:
            raise PermissionError("denied")
        return real_exists(self)

    monkeypatch.setattr(Path, "exists", exists)
    assert export._reaches_home(up) is True


def test_siblings_refused_when_a_link_in_the_parent_points_at_a_folder_of_homes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    homes = tmp_path / "users"
    home = homes / "me"
    home.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    up = tmp_path / "work"
    up.mkdir()
    link = up / "h"
    try:
        link.symlink_to(homes, target_is_directory=True)
    except OSError:
        import subprocess

        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(homes)], check=False)
        if made.returncode != 0:
            pytest.skip("cannot create a link here")
    assert export._reaches_home(up) is True


CHAIN = ("[!u]*", "u[!n]*", "un[!i]*", "uni[!t]*", "unit[!/]*")
LF_EXAM = [
    "labs/**/tests/acceptance/**",
    "labs/**/conftest.py",
    "labs/**/pytest.ini",
    "labs/**/tox.ini",
    "labs/**/setup.cfg",
    *(f"labs/*/tests/{c}" for c in CHAIN),
]


def _rules(tmp_path: Path, exam: list[str]) -> Any:
    (tmp_path / ".factory").mkdir(exist_ok=True)
    (tmp_path / ".factory" / "factory.yaml").write_text(
        yaml.safe_dump({"exam": exam}), encoding="utf-8"
    )
    return export._exam_rules(tmp_path)


def _edit(role: str, rules: Any) -> dict[str, Any]:
    first, unit, after, hooks = rules
    return export._role_permission(role, {"tools": "Edit"}, first, unit, hooks, after)["edit"]


def _last(edit: dict[str, Any], path: str) -> str:
    verdict = "allow"
    for glob, value in edit.items():
        if fnmatch.fnmatchcase(path, glob):
            verdict = value
    return verdict


def test_chain_in_a_folder_with_a_wildcard_name_is_refused(tmp_path: Path) -> None:
    exam = [f"labs/*/test*/{c}" for c in CHAIN]
    with pytest.raises(ValueError, match=r"wildcard name: labs/\*/test\*/unit\[!/\]\*"):
        _rules(tmp_path, exam)


@pytest.mark.parametrize(
    "extra, message",
    [
        (["labs/*/tests/*"], r"equal to one .*: labs/\*/tests/\*"),
        (["labs/*/tests/unit/*"], r"equal to one .*: labs/\*/tests/unit/\*"),
        (["labs/*/tests/*/tests/*"], r"equal to one .*: labs/\*/tests/\*/tests/\*"),
        (["labs/*/tests/tests/*"], r"equal to one .*: labs/\*/tests/tests/\*"),
        ([f"labs/*/tests/unit/{c}" for c in CHAIN], r"lies inside the folder of"),
        ([f"labs/*/tests/tests/{c}" for c in CHAIN], r"lies inside the folder of"),
    ],
)
def test_overlapping_chains_and_duplicate_globs_are_refused(
    tmp_path: Path, extra: list[str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _rules(tmp_path, LF_EXAM + extra)


def test_a_repeated_deny_never_stays_before_the_unit_allow() -> None:
    edit = _edit("implementer", (("t/*",), ("t/u/*",), ("t/*", "t/x/*"), ("t/*",)))
    assert list(edit.items()) == [("t/u/*", "allow"), ("t/x/*", "deny"), ("t/*", "deny")]


def test_exam_writer_reaches_exam_paths_below_the_unit_folder(tmp_path: Path) -> None:
    writer = _edit("exam-writer", _rules(tmp_path, LF_EXAM))
    for path in (
        "labs/manager/tests/unit/conftest.py",
        "labs/manager/tests/acceptance/fixtures/tests/unit/helper.py",
    ):
        assert _last(writer, path) == "allow"
    assert _last(writer, "labs/manager/tests/unit/test_x.py") == "deny"


def test_implementer_rules_for_a_chain_profile_are_the_documented_ones(tmp_path: Path) -> None:
    impl = list(_edit("implementer", _rules(tmp_path, LF_EXAM)).items())
    head = [
        ("labs/*/tests/*", "deny"),
        ("labs/*/tests/unit/*", "allow"),
        ("labs/*/tests/*/tests/*", "deny"),
        ("labs/*/tests/tests/*", "deny"),
        ("labs/**/tests/acceptance/**", "deny"),
        ("labs/**/conftest.py", "deny"),
    ]
    assert impl[:6] == head
    assert all(v == "deny" for _, v in impl[6:])


def test_sweep_exam_paths_are_denied_to_the_implementer_and_open_to_the_writer(
    tmp_path: Path,
) -> None:
    rules = _rules(tmp_path, LF_EXAM)
    impl, writer = _edit("implementer", rules), _edit("exam-writer", rules)
    words = ("labs", "manager", "tests", "acceptance", "unit", "units", "x", "conftest.py")
    bad = []
    for depth in range(1, 6):
        for tail in itertools.product(words, repeat=depth):
            path = "labs/" + "/".join(tail)
            if _is_exam(path, LF_EXAM):
                if _last(impl, path) != "deny" or _last(writer, path) != "allow":
                    bad.append(path)
    assert bad == []
