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
    assert merge_gate._profile_rules(None, gh, "rel/1 x")[:4] == ("d", "c", "CI", [])
    assert calls == [["api", "repos/{owner}/{repo}/contents/.factory/factory.yaml?ref=rel%2F1%20x"]]


def test_a_profile_not_found_is_no_rule():
    gh, _ = serving(RuntimeError("gh api failed: gh: Not Found (HTTP 404)"))
    assert merge_gate._profile_rules(None, gh, "main")[:4] == (None, None, "CI", [])


def test_other_profile_failures_hold_mentioning_the_profile():
    for answer in (RuntimeError("HTTP 500"), '{"type": "dir"}', '{"type": "file"}',
                   '{"type": "file", "content": "abcde"}', "nope", b64("a: [b\n"),
                   b64("methodology: '0.1'\nheavy_check: ''\n")):
        gh, _ = serving(answer)
        reasons = merge_gate._profile_rules(None, gh, "main")[3]
        assert reasons and "profile" in reasons[0], answer


def test_the_profile_flag_makes_no_remote_call(tmp_path):
    gh, calls = serving(RuntimeError("boom"))
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: d\n", encoding="utf-8")
    assert merge_gate._profile_rules(str(f), gh, "main")[:4] == ("d", None, "CI", [])
    assert not calls
    assert merge_gate._profile_rules(str(tmp_path / "none.yaml"), gh, "main")[3]


def test_a_broken_profile_gives_a_reason(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: ''\n", encoding="utf-8")
    assert merge_gate._profile_rules(str(f), None, "main")[3]


def test_the_profile_loads_both_keys(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("methodology: '0.1'\nheavy_check: d\nchanges_check: c\n", encoding="utf-8")
    prof, problems = profile.load_profile(f)
    assert not problems and prof is not None
    assert (prof.heavy_check, prof.changes_check) == ("d", "c")


# ---- #223: the heavy check counts only from the ship.ci workflow ----


def run_of(name, conclusion, workflow):
    return {**chk(name, conclusion), "workflowName": workflow}


def listing(*files):
    return json.dumps([{"type": "file", "path": ".github/workflows/" + f} for f in files])


def base_gh(files):
    """A gh that serves the base branch's workflow directory; `files` maps file name to text."""
    calls = []

    def gh(args):
        calls.append(args)
        path = args[1].split("/contents/", 1)[1].split("?", 1)[0]
        if path == ".github/workflows":
            return listing(*files)
        return b64(files[path.rsplit("/", 1)[1]])

    return gh, calls


def test_a_leg_of_another_workflow_does_not_count_and_is_named():
    reasons = merge_gate._heavy_reasons([run_of("docker", "SUCCESS", "Probe")], WF, "docker", None)
    assert reasons and "Probe" in reasons[0] and "docker" in reasons[0]


def test_a_leg_of_the_ship_ci_workflow_counts_when_the_base_has_it():
    ok = [run_of("docker (a)", "SUCCESS", "CI"), run_of("docker", "SUCCESS", "Probe")]
    assert merge_gate._heavy_reasons(ok, WF, "docker", None, "CI", lambda: (set(), None)) == []


def test_an_empty_or_different_workflow_name_does_not_count():
    for wf in ("", "ci", "CI 2"):
        assert merge_gate._heavy_reasons([run_of("docker", "SUCCESS", wf)], WF, "docker", None)


def test_a_leg_without_the_workflow_key_counts_as_before():
    assert merge_gate._heavy_reasons([chk("docker", "SUCCESS")], WF, "docker", None, "CI") == []


def test_a_missing_base_workflow_holds():
    reasons = merge_gate._heavy_reasons(
        [run_of("docker", "SUCCESS", "CI")], WF, "docker", None, "CI",
        lambda: (set(), "no such workflow"),
    )
    assert reasons and "no such workflow" in reasons[0]


def test_the_base_workflow_is_found_by_its_name_at_the_base_ref():
    gh, calls = base_gh({"build.yml": "name: CI\non: push\n"})
    assert merge_gate._base_workflow(gh, "rel/1", "CI") == ({".github/workflows/build.yml"}, None)
    assert calls[0] == ["api", "repos/{owner}/{repo}/contents/.github/workflows?ref=rel%2F1"]
    assert all(c[1].endswith("?ref=rel%2F1") for c in calls)


def test_a_workflow_without_a_name_is_named_by_its_path():
    gh, _ = base_gh({"ci.yml": "on: push\n"})
    assert merge_gate._base_workflow(gh, "main", ".github/workflows/ci.yml")[1] is None
    assert merge_gate._base_workflow(gh, "main", "CI")[1]


def test_no_workflow_of_that_name_on_the_base_gives_a_reason():
    gh, _ = base_gh({"a.yml": "name: Other\n"})
    assert "CI" in merge_gate._base_workflow(gh, "main", "CI")[1]


def test_a_read_failure_of_the_workflows_fails_closed():
    for answer in (RuntimeError("HTTP 500"), "nope", '{"a": 1}'):
        gh, _ = serving(answer)
        assert "cannot be read" in merge_gate._base_workflow(gh, "main", "CI")[1], answer
    gh, _ = serving(RuntimeError("gh: Not Found (HTTP 404)"))
    assert "no workflow" in merge_gate._base_workflow(gh, "main", "CI")[1]


def test_a_commit_status_never_counts_and_is_named():
    status = {"__typename": "StatusContext", "context": "docker", "state": "SUCCESS"}
    reasons = merge_gate._heavy_reasons([status], WF, "docker", None, "CI")
    assert reasons and "commit status" in reasons[0]


def test_a_leg_with_a_details_url_counts_only_when_its_run_is_a_base_file_of_the_head():
    leg = {**run_of("docker", "SUCCESS", "CI"), "detailsUrl": "https://github.com/o/r/actions/runs/1/job/2"}
    base = lambda: ({".github/workflows/ci.yml"}, None)  # noqa: E731

    job = {"run_id": 1, "head_sha": "a" * 40, "name": "docker", "status": "completed",
           "conclusion": "success"}

    def reasons(run, the_job=job):
        return merge_gate._heavy_reasons(
            [leg], WF, "docker", None, "CI", base, lambda c: run, "a" * 40, lambda c: the_job
        )

    assert reasons({"path": ".github/workflows/ci.yml", "head_sha": "A" * 40}) == []
    assert reasons({"path": ".github/workflows/evil.yml", "head_sha": "a" * 40})
    assert "another head" in reasons({"path": ".github/workflows/ci.yml", "head_sha": "b" * 40})[0]
    assert "cannot be read" in reasons(None)[0]


def test_a_leg_whose_job_is_not_its_own_holds():
    leg = {**run_of("docker", "SUCCESS", "CI"), "detailsUrl": "https://github.com/o/r/actions/runs/1/job/2"}
    base = lambda: ({".github/workflows/ci.yml"}, None)  # noqa: E731
    run = {"path": ".github/workflows/ci.yml", "head_sha": "a" * 40}
    job = {"run_id": 1, "head_sha": "a" * 40, "name": "docker", "status": "completed",
           "conclusion": "failure"}
    for the_job in (None, job):
        reasons = merge_gate._heavy_reasons(
            [leg], WF, "docker", None, "CI", base, lambda c: run, "a" * 40,
            lambda c, j=the_job: j,
        )
        assert reasons and "job 2" in reasons[0]


def test_author_controlled_names_are_cleaned_in_a_hold_line():
    name = "x" + chr(27) + "[31m" + chr(10) + "y" * 200
    reasons = merge_gate._heavy_reasons([run_of("docker", "SUCCESS", name)], WF, "docker", None)
    assert chr(27) not in reasons[0] and chr(10) not in reasons[0] and len(reasons[0]) < 200


def test_a_404_counts_only_after_the_failed_marker():
    nf = merge_gate._is_not_found
    assert nf(RuntimeError("gh api repos/acme/web404/contents/x failed: gh: Not Found (HTTP 404)"))
    assert nf(RuntimeError("gh api x failed: HTTP 404: Not Found"))
    assert not nf(RuntimeError("gh api repos/acme/web404/contents/x failed: HTTP 500"))
    assert not nf(RuntimeError("gh api x?ref=hotfix/404-page failed: boom"))
    assert not nf(RuntimeError("gh api x?ref=a%404 failed: boom"))
    assert nf(RuntimeError("gh: Not Found (HTTP 404)"))


def test_the_hold_line_without_a_changes_check_names_the_missing_key():
    reasons = merge_gate._heavy_reasons([chk("docker", "SKIPPED")], ["a.py"], "docker", None)
    assert reasons == ["docker was skipped and the profile names no path-filter check"]


def test_a_404_is_decided_by_the_status_only():
    nf = merge_gate._is_not_found
    assert not nf(RuntimeError("gh api x failed: gh: Branch not found (HTTP 422)"))
    assert not nf(RuntimeError("gh api x failed: gh: Not Found (HTTP 403)"))
    assert not nf(RuntimeError("gh: Not Found"))
    assert nf(RuntimeError("gh api x failed: HTTP 404: Not Found"))


def test_a_file_that_cannot_be_read_after_the_listing_is_not_a_missing_workflow():
    errors = (
        RuntimeError("gh api x failed: HTTP 500"),
        RuntimeError("gh api x failed: (HTTP 404)"),
    )
    for error in errors:
        def gh(args, error=error):
            if args[1].split("/contents/", 1)[1].startswith(".github/workflows?"):
                return listing("ci.yml")
            raise error

        reason = merge_gate._base_workflow(gh, "main", "CI")[1]
        assert "cannot be read" in reason and "no workflow" not in reason


def test_a_nameless_rollup_entry_does_not_excuse_a_skip_without_a_changes_check():
    nameless = {"status": "COMPLETED", "conclusion": "SUCCESS", "name": "", "context": None}
    reasons = merge_gate._heavy_reasons(
        [chk("docker", "SKIPPED"), nameless], ["a.py"], "docker", None
    )
    assert reasons == ["docker was skipped and the profile names no path-filter check"]


def test_one_gate_run_counts_ci_rounds_with_the_base_branch_ship_ci(tmp_path, monkeypatch):
    (tmp_path / ".factory").mkdir()
    (tmp_path / ".factory" / "factory.yaml").write_text(
        "methodology: '0.1'\nship:\n  ci: CI\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    asked = []
    monkeypatch.setattr(
        merge_gate, "_ci_run_shas", lambda run, repo, branch, wf: asked.append(wf) or set()
    )
    pr = {"number": 9, "author": {"login": "me"}, "body": "", "headRefOid": "9" * 40,
          "headRefName": "f/9-x", "comments": [], "closingIssuesReferences": []}

    def gh(args):
        if args[0] == "api" and "/contents/.factory/factory.yaml" in args[1]:
            return b64("methodology: '0.1'\nship:\n  ci: Build\n")
        return json.dumps(pr)

    merge_gate.decide("9", "s", run=gh)
    assert asked == ["Build"]
