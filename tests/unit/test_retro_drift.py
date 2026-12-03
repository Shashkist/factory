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
    idx = d.suffix_index(["labs/manager/app/db/models.py", "labs/manager/app/db/__init__.py"])
    assert idx["app/db/models"] == "labs/manager/app/db/models.py"
    assert idx["app/db"] == "labs/manager/app/db/__init__.py"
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
