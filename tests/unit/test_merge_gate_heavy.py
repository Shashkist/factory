"""Unit tests for the heavy-check rule of the merge gate (#190)."""

import base64
import json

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


def b64(text):
    return json.dumps({"type": "file", "encoding": "base64",
                       "content": base64.encodebytes(text.encode()).decode()})


def serving(answer):
    calls = []

    def gh(args):
        calls.append(args)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return gh, calls


def test_the_base_branch_profile_is_read_with_an_encoded_ref():
    gh, calls = serving(b64("methodology: '0.1'\nheavy_check: d\nchanges_check: c\n"))
    assert merge_gate._profile_keys(None, gh, "rel/1 x") == ("d", "c", [])
    assert calls == [["api", "repos/{owner}/{repo}/contents/.factory/factory.yaml?ref=rel%2F1%20x"]]


def test_a_profile_not_found_is_no_rule():
    gh, _ = serving(RuntimeError("gh api failed: gh: Not Found (HTTP 404)"))
    assert merge_gate._profile_keys(None, gh, "main") == (None, None, [])


def test_other_profile_failures_hold_mentioning_the_profile():
    for answer in (RuntimeError("HTTP 500"), '{"type": "dir"}', '{"type": "file"}',
                   '{"type": "file", "content": "abcde"}', "nope", b64("a: [b\n"),
                   b64("methodology: '0.1'\nheavy_check: ''\n")):
        gh, _ = serving(answer)
        reasons = merge_gate._profile_keys(None, gh, "main")[2]
        assert reasons and "profile" in reasons[0], answer


def test_the_profile_flag_makes_no_remote_call(tmp_path):
    gh, calls = serving(RuntimeError("boom"))
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: d\n", encoding="utf-8")
    assert merge_gate._profile_keys(str(f), gh, "main") == ("d", None, [])
    assert not calls
    assert merge_gate._profile_keys(str(tmp_path / "none.yaml"), gh, "main")[2]


def test_a_broken_profile_gives_a_reason(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: ''\n", encoding="utf-8")
    assert merge_gate._profile_keys(str(f), None, "main")[2]


def test_the_profile_loads_both_keys(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: d\nchanges_check: c\n", encoding="utf-8")
    prof, problems = profile.load_profile(f)
    assert not problems and prof is not None
    assert (prof.heavy_check, prof.changes_check) == ("d", "c")
