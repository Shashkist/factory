from __future__ import annotations

from factory_tools import retro_drift as d

AREAS = {"core": ("src/acme/core/**",), "web": ("src/acme/web/*.py", "tools/**/x.py")}


def test_area_of_globs():
    assert d.area_of("src/acme/core/a/b.py", AREAS) == "core"
    assert d.area_of("src/acme/web/app.py", AREAS) == "web"
    assert d.area_of("src/acme/web/sub/app.py", AREAS) is None
    assert d.area_of("tools/x.py", AREAS) == "web"
    assert d.area_of("tools/a/b/x.py", AREAS) == "web"
    assert d.area_of("other.py", AREAS) is None


def test_imports_absolute_only():
    src = "import a.b, c\nfrom d.e import f\nfrom . import g\nfrom .h import i\n"
    assert d.imports(src) == [(1, "a.b", ()), (1, "c", ()), (2, "d.e", ("f",))]
    assert d.imports("def (:") == []


def test_module_map_first_block_after_heading():
    text = "```\nignored\n```\n## Module Map\ntext\n~~~text\n# c\na/b.py\n\nc.py\n~~~\n"
    assert d.module_map(text) == ["a/b.py", "c.py"]
    assert d.module_map("# Other\n```\nx\n```\n") == []


def test_decision_subjects_only_in_force():
    text = (
        "## D1 · a\n\nin force · x\nSubject: `a.py`\n"
        "## D2 · b\nsuperseded\nsubject: b.py\n"
        "## D10 · c\nIn Force\nSubject: c.py\nSubject: d.py\n## Other\nSubject: e.py\n"
    )
    assert d.decision_subjects(text) == [("D1", "a.py"), ("D10", "c.py"), ("D10", "d.py")]


def test_replace_section_keeps_the_rest():
    text = "# R\n\n## 2. A\n\nx\n\n### 3. architecture Drift\n\nold\n\n## 4. B\n\ny\n"
    assert d.replace_section(text, ["n"]) == (
        "# R\n\n## 2. A\n\nx\n\n### 3. architecture Drift\n\nn\n\n## 4. B\n\ny\n"
    )
    assert d.replace_section("# R\n## 3. Architecture drift\nold", ["n"]) == (
        "# R\n## 3. Architecture drift\n\nn\n"
    )
    assert d.replace_section("# R\n", ["n"]) is None


def test_suffix_index_resolves_nested_root_and_namespace():
    idx = d.suffix_candidates(["labs/manager/app/db/models.py", "labs/manager/app/db/__init__.py"])
    assert idx["app/db/models"] == ["labs/manager/app/db/models.py"]
    assert idx["app/db"] == ["labs/manager/app/db/__init__.py"]
    assert "pp/db" not in idx


def test_replace_section_keeps_crlf_and_skips_fenced_heading():
    fenced = "# R\r\n```\r\n## 3. Architecture drift\r\n```\r\n"
    text = fenced + "## 3. Architecture drift\r\nold\r\n## 4. B\r\nx"
    assert d.replace_section(text, ["n", "m"]) == (
        fenced + "## 3. Architecture drift\r\n\r\nn\r\nm\r\n\r\n## 4. B\r\nx"
    )


def test_safe_path_refuses_absolute_and_parent():
    assert d.safe_path("a/b.py")
    assert not d.safe_path("/etc/x") and not d.safe_path("../x") and not d.safe_path("C:/x")
    assert not d.safe_path("a/../x")


def test_in_force_only_at_start_of_status_line():
    text = (
        "## D1 · a\nsuperseded · no longer in force\nSubject: a.py\n"
        "## D2 · b\n**In force** · x\nSubject: b.py\n"
    )
    assert d.decision_subjects(text) == [("D2", "b.py")]


def _tree(tmp_path, files: dict[str, str]):
    for rel, body in files.items():
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")
    return tmp_path


def test_stdlib_names_are_not_shadowed_by_deep_repo_files(tmp_path):
    _tree(
        tmp_path,
        {
            "svc/types.py": "",
            "svc/http/__init__.py": "",
            "tools/scripts/logging.py": "",
            "cli/main.py": "import http, http.client, types, logging, json, typing\n",
        },
    )
    areas = {"svc": ("svc/**",), "tools": ("tools/**",), "cli": ("cli/**",)}
    assert d.area_imports(tmp_path, areas) == []


def test_stdlib_name_held_by_a_source_root_is_resolved(tmp_path):
    _tree(tmp_path, {"logging.py": "", "cli/main.py": "import logging\n"})
    areas = {"top": ("logging.py",), "cli": ("cli/**",)}
    assert d.area_imports(tmp_path, areas) == ["drift area-import cli/main.py:1 cli -> top logging"]


def test_sibling_module_beats_shorter_path_in_another_area(tmp_path):
    _tree(
        tmp_path,
        {
            "labs/manager/app/tasks.py": "",
            "labs/deploy/smoke/tasks.py": "",
            "labs/deploy/smoke/run.py": "import tasks\n",
        },
    )
    areas = {"manager": ("labs/manager/**",), "deploy": ("labs/deploy/**",)}
    assert d.area_imports(tmp_path, areas) == []


def test_own_area_candidate_beats_other_area(tmp_path):
    _tree(tmp_path, {"a/x/util.py": "", "b/util.py": "", "a/y/run.py": "import util\n"})
    assert d.area_imports(tmp_path, {"a": ("a/**",), "b": ("b/**",)}) == []


def test_cross_area_tie_reports_nothing_single_candidate_reports(tmp_path):
    _tree(
        tmp_path,
        {
            "a/util.py": "",
            "b/util.py": "",
            "c/only.py": "",
            "d/run.py": "import util\nimport only\n",
        },
    )
    areas = {k: (f"{k}/**",) for k in "abcd"}
    assert d.area_imports(tmp_path, areas) == ["drift area-import d/run.py:2 d -> c only"]


def test_dot_and_bare_folder_globs():
    assert d.area_of("a/b.py", {"all": (".",)}) == "all"
    assert d.area_of("labs/manager/app/x.py", {"m": ("labs/manager",)}) == "m"
    assert d.area_of("labs/manager2/x.py", {"m": ("labs/manager",)}) is None


def test_unclosed_fence_in_section_3_raises():
    import pytest

    with pytest.raises(ValueError):
        d.replace_section("# R\n## 3. Architecture drift\n```\nx\n## 4. Next\n", ["n"])


def test_report_with_unclosed_fence_exits_2_and_is_untouched(tmp_path, capsys):
    import argparse

    rep = tmp_path / "r.md"
    body = "# R\n## 3. Architecture drift\n```\nx\n## 4. Next\ny\n"
    rep.write_text(body, encoding="utf-8", newline="")
    args = argparse.Namespace(report=str(rep), profile=str(tmp_path / "none.yaml"))
    assert d.run_command(args) == 2
    assert rep.read_text(encoding="utf-8") == body
    assert "unclosed code fence" in capsys.readouterr().err



def test_from_import_name_is_a_submodule_only_inside_the_resolved_package(tmp_path):
    _tree(
        tmp_path,
        {
            "a/config.py": "settings = 1\n",
            "a/run.py": "from config import settings\n",
            "b/lib/config/__init__.py": "",
            "b/lib/config/settings.py": "",
        },
    )
    assert d.area_imports(tmp_path, {"a": ("a/**",), "b": ("b/**",)}) == []


def test_from_import_of_a_submodule_and_a_namespace_package_still_report(tmp_path):
    _tree(
        tmp_path,
        {
            "b/pkg/__init__.py": "",
            "b/pkg/sub.py": "",
            "c/ns/mod.py": "",
            "a/run.py": "from pkg import sub\nfrom ns import mod\n",
        },
    )
    areas = {k: (f"{k}/**",) for k in "abc"}
    assert d.area_imports(tmp_path, areas) == [
        "drift area-import a/run.py:1 a -> b pkg.sub",
        "drift area-import a/run.py:2 a -> c ns.mod",
    ]


def test_top_level_name_never_resolves_into_a_regular_package(tmp_path):
    _tree(
        tmp_path,
        {
            "labs/manager/app/__init__.py": "",
            "labs/manager/app/docker.py": "",
            "labs/manager/app/yaml.py": "",
            "labs/manager/app/tasks.py": "",
            "labs/deploy/smoke/run.py": "import docker\nimport yaml\nimport tasks\n",
        },
    )
    areas = {"manager": ("labs/manager/**",), "deploy": ("labs/deploy/**",)}
    assert d.area_imports(tmp_path, areas) == []


def test_files_outside_every_area_do_not_make_a_tie(tmp_path):
    _tree(tmp_path, {"a/util.py": "", "x/util.py": "", "b/run.py": "import util\n"})
    assert d.area_imports(tmp_path, {"a": ("a/**",), "b": ("b/**",)}) == [
        "drift area-import b/run.py:1 b -> a util"
    ]


def test_build_and_dist_folders_are_not_scanned(tmp_path):
    _tree(tmp_path, {"build/x.py": "", "dist/y.py": "", "z.py": ""})
    assert d.python_files(tmp_path) == ["z.py"]
