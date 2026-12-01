"""Unit tests for the heavy-check rule of the merge gate (#190)."""

from factory_tools import profile
from factory_tools.pipeline import merge_gate


def chk(name, conclusion):
    return {"name": name, "status": "COMPLETED", "conclusion": conclusion}


WF = [".github/workflows/ci.yml"]


def test_a_workflow_change_needs_every_leg_to_succeed():
    ok = [chk("docker (a)", "SUCCESS"), chk("docker (b)", "SUCCESS")]
    assert merge_gate._heavy_reasons(ok, WF, "docker", "changes") == []
    bad = [chk("docker (a)", "SUCCESS"), chk("docker (b)", "SKIPPED")]
    assert merge_gate._heavy_reasons(bad, WF, "docker", "changes")


def test_a_workflow_change_without_the_check_holds():
    assert merge_gate._heavy_reasons([chk("docker-image", "SUCCESS")], WF, "docker", None)


def test_a_skipped_check_needs_the_path_filter_without_a_workflow_change():
    skipped = [chk("docker", "SKIPPED")]
    assert merge_gate._heavy_reasons(skipped, ["a.py"], "docker", "changes")
    assert not merge_gate._heavy_reasons(
        [*skipped, chk("changes", "SUCCESS")], ["a.py"], "docker", "changes"
    )
    assert merge_gate._heavy_reasons(skipped, ["a.py"], "docker", None)


def test_no_default_profile_file_is_no_rule(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert merge_gate._profile_keys(None) == (None, None, [])


def test_a_broken_profile_gives_a_reason(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: ''\n", encoding="utf-8")
    assert merge_gate._profile_keys(str(f))[2]


def test_the_profile_loads_both_keys(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: d\nchanges_check: c\n", encoding="utf-8")
    prof, problems = profile.load_profile(f)
    assert not problems and prof is not None
    assert (prof.heavy_check, prof.changes_check) == ("d", "c")
