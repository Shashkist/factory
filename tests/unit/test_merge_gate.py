"""Unit tests of the merge gate's pure parts and its gh call shapes."""

import json

import pytest

from factory_tools.pipeline import merge_gate

SHORT = "a1b2c3d"
EXAM = {"name": "exam-integrity", "conclusion": "SUCCESS"}


GATE = {"name": "acceptance / gate", "conclusion": "SUCCESS"}


def test_check_reasons_pass_and_hold():
    assert merge_gate._check_reasons([{"name": "u", "conclusion": "NEUTRAL"}, EXAM, GATE]) == []
    assert merge_gate._check_reasons([]) == ["no checks have run on this PR"]
    assert merge_gate._check_reasons([EXAM, GATE, {"name": "u", "status": "QUEUED"}]) == [
        "u is pending"
    ]
    skipped = [{"name": "exam-integrity", "conclusion": "SKIPPED"}, GATE]
    assert merge_gate._check_reasons(skipped) == ["exam-integrity ended in skipped"]


@pytest.mark.parametrize("state", ["SKIPPED", "NEUTRAL", "FAILURE"])
def test_exam_gate_must_succeed(state):
    gate = {"name": "acceptance / gate", "conclusion": state}
    expected = [f"acceptance / gate ended in {state.lower()}"]
    assert merge_gate._check_reasons([EXAM, gate]) == expected


def test_exam_gate_missing_holds_and_option_renames_it():
    assert merge_gate._check_reasons([EXAM]) == ["acceptance / gate has not run"]
    other = {"name": "ci / gate", "conclusion": "SUCCESS"}
    assert merge_gate._check_reasons([EXAM, other], "ci / gate") == []
    assert merge_gate._check_reasons([EXAM, GATE], "ci / gate") == ["ci / gate has not run"]


def test_verdicts_use_first_line_and_author_only():
    def c(who: str, body: str, at: str) -> dict:
        return {"author": {"login": who}, "body": body, "createdAt": at}

    comments = [
        c("a", f"Review round 2: APPROVE at {SHORT}\nmore", "2"),
        c("b", f"Review round 1: CHANGES at {SHORT}", "1"),
        c("a", f"see Review round 3: APPROVE at {SHORT}", "3"),
    ]
    assert merge_gate._verdicts(comments, "a") == [(2, "APPROVE", SHORT, "")]


def test_commit_files_names_the_repository_in_the_path_never_dash_r():
    calls: list[list[str]] = []

    def run(args: list[str]) -> str:
        calls.append(args)
        return json.dumps({"files": []})

    assert merge_gate._commit_files(run, "o/r", "abc") == {"files": []}
    assert merge_gate._commit_files(run, None, "abc") == {"files": []}
    assert calls == [
        ["api", "--paginate", "repos/o/r/commits/abc"],
        ["api", "--paginate", "repos/{owner}/{repo}/commits/abc"],
    ]


def test_commit_files_without_repo_raises_on_failure():
    def run(args: list[str]) -> str:
        raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        merge_gate._commit_files(run, None, "abc")


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"files": None},
        {"files": 0},
        {"files": {"filename": "a"}},
        {"files": "x"},
        {"files": [{"filename": ""}]},
        {"files": [{"filename": "a", "previous_filename": None}]},
        {"files": [{"filename": "a", "previous_filename": 3}]},
    ],
)
def test_commit_files_rejects_malformed_pages_and_entries(answer):
    with pytest.raises(ValueError):
        merge_gate._commit_files(lambda args: json.dumps(answer), "o/r", "abc")


def test_commit_files_bad_previous_filename_says_the_entry_is_malformed():
    answer = {"files": [{"filename": "a", "previous_filename": 3}]}
    with pytest.raises(ValueError, match="a file entry is malformed"):
        merge_gate._commit_files(lambda args: json.dumps(answer), "o/r", "abc")


@pytest.mark.parametrize("parents", ["", 0, {}, False, None])
def test_commit_files_falsy_non_list_parents_are_malformed(parents):
    answer = {"files": [{"filename": "a"}], "parents": parents}
    with pytest.raises(ValueError, match="the parents are not objects"):
        merge_gate._commit_files(lambda args: json.dumps(answer), "o/r", "abc")


def test_commit_files_empty_parents_list_is_kept():
    answer = {"files": [{"filename": "a"}], "parents": []}
    got = merge_gate._commit_files(lambda args: json.dumps(answer), "o/r", "abc")
    assert got["parents"] == []


@pytest.mark.parametrize(
    "entry",
    [
        {"filename": "a", "previous_filename": ""},
        {"filename": "a", "previous_filename": "  "},
        {"filename": " \t"},
    ],
)
def test_commit_files_blank_names_are_malformed(entry):
    answer = {"files": [entry]}
    with pytest.raises(ValueError, match="a file entry is malformed"):
        merge_gate._commit_files(lambda args: json.dumps(answer), "o/r", "abc")


def test_commit_files_rejects_a_second_page_without_files():
    text = json.dumps({"files": [{"filename": "a"}]}) + json.dumps({"sha": "x"})
    with pytest.raises(ValueError):
        merge_gate._commit_files(lambda args: text, "o/r", "abc")


def test_commit_files_merges_concatenated_pages_and_gate_holds_on_page_two():
    page1 = {"files": [{"filename": f"src/f{i}.py"} for i in range(300)]}
    page2 = {"files": [{"filename": "tests/acceptance/test_x.py"}, {"filename": "src/g.py"}]}

    def run(args: list[str]) -> str:
        if "actions/runs" in args[-1]:
            return '{"workflow_runs": []}'
        return json.dumps(page1) + json.dumps(page2)

    assert len(merge_gate._commit_files(run, "o/r", "abc")["files"]) == 302
    pr = {"headRefName": "b", "commits": [{"oid": "abcdef0123"}]}
    reasons = merge_gate._commit_reasons(pr, run, "o/r")
    assert len(reasons) == 1 and "tests/acceptance" in reasons[0]


@pytest.mark.parametrize("name", ["exam-integrity", "exam-integrity / exam-integrity"])
def test_exam_integrity_names_count(name):
    assert merge_gate._check_reasons([{"name": name, "conclusion": "SUCCESS"}, GATE]) == []
    skipped = [{"name": name, "conclusion": "SKIPPED"}, GATE]
    assert merge_gate._check_reasons(skipped) == [f"{name} ended in skipped"]


@pytest.mark.parametrize(
    "name", ["exam-integrity-lint", "exam-integrity / other", "x / exam-integrity-2"]
)
def test_exam_integrity_lookalikes_do_not_count(name):
    reasons = merge_gate._check_reasons([{"name": name, "conclusion": "SUCCESS"}, GATE])
    assert reasons == ["exam-integrity has not run"]


# ---- D29 (#80): the exam checks are bound to the pinned reusable workflows ----------

HEAD = "a" * 40
PIN = "b" * 40
RUN = {
    "path": ".github/workflows/ci.yml",
    "head_sha": HEAD,
    "referenced_workflows": [
        {"path": f"Shashkist/factory/.github/workflows/junit-gate.yml@{PIN}", "sha": PIN},
    ],
}
CI = (
    "jobs:\n  acceptance:\n"
    f"    uses: Shashkist/factory/.github/workflows/junit-gate.yml@{PIN}\n"
)
BOUND = {
    "__typename": "CheckRun",
    "name": "acceptance / gate",
    "conclusion": "SUCCESS",
    "detailsUrl": "https://github.com/o/r/actions/runs/7/job/8",
}


def reads(repo: str | None = "o/r", run: dict | None = None, ci: str = CI, status: str = "behind"):
    calls: list[list[str]] = []

    def gh(args: list[str]) -> str:
        calls.append(args)
        path = args[-1]
        if "/actions/runs/" in path:
            return json.dumps(run or RUN)
        if "/actions/jobs/" in path:
            return json.dumps(_job())
        if "/contents/" in path:
            return ci
        if "/compare/main..." in path:
            return json.dumps({"status": status})
        raise RuntimeError("unexpected " + path)

    return merge_gate._Reads(gh, repo, "Shashkist/factory", HEAD), calls


def test_bound_gate_check_passes_and_each_read_is_made_once():
    r, calls = reads()
    twice = [BOUND, dict(BOUND, name="acceptance / gate")]
    assert merge_gate._binding_reasons(twice, "acceptance / gate", r) == []
    assert len(calls) == 4
    assert calls[2][:3] == ["api", "-H", merge_gate.RAW]
    assert calls[3][-1].endswith("/actions/jobs/8")
    assert calls[2][3].endswith(f"/contents/.github/workflows/ci.yml?ref={HEAD}")


def test_without_repo_the_run_is_also_read_under_the_url_repository():
    r, calls = reads(repo=None)
    assert merge_gate._binding_reason(BOUND, "junit-gate.yml", r) is None
    runs = [c[-1] for c in calls if "/actions/runs/" in c[-1]]
    assert runs == ["repos/{owner}/{repo}/actions/runs/7", "repos/o/r/actions/runs/7"]


def test_ci_yml_as_base64_json_is_not_read():
    import base64

    wrapped = json.dumps({"encoding": "base64", "content": base64.b64encode(CI.encode()).decode()})
    r, _ = reads(ci=wrapped)
    reason = merge_gate._binding_reason(BOUND, "junit-gate.yml", r)
    assert reason and "cannot read" in reason


def test_ci_yml_with_a_duplicate_key_holds_and_anchors_still_merge():
    r, _ = reads(ci=CI + "  acceptance:\n    runs-on: x\n")
    reason = merge_gate._binding_reason(BOUND, "junit-gate.yml", r)
    assert reason and "unique keys" in reason
    anchored = (
        "base: &b\n  runs-on: x\njobs:\n  acceptance:\n    <<: *b\n"
        f"    uses: Shashkist/factory/.github/workflows/junit-gate.yml@{PIN}\n"
    )
    r, _ = reads(ci=anchored)
    assert merge_gate._binding_reason(BOUND, "junit-gate.yml", r) is None


@pytest.mark.parametrize("value", ["{path: x}", "[x]", "1"])
def test_non_string_uses_holds_with_a_reason(value):
    r, _ = reads(ci="jobs:\n  acceptance:\n    uses: " + value + "\n")
    reason = merge_gate._binding_reason(BOUND, "junit-gate.yml", r)
    assert reason and "not a string" in reason


@pytest.mark.parametrize(
    ("job", "words"),
    [
        ("  g:\n    name: \"${{ 'acceptance / gate' }}\"\n", "named by an expression"),
        ("  g:\n    name: x / y\n    uses: ./.github/workflows/l.yml\n", "shown as 'x / y'"),
        ("  x / y:\n    uses: ./.github/workflows/l.yml\n", "shown as 'x / y'"),
        # D29 amendment 2 (review round 2 of #84): GitHub may trim the shown name.
        ("  g:\n    name: \" acceptance\"\n    uses: ./.github/workflows/l.yml\n", "white space"),
        ("  g:\n    name: \"acceptance \"\n    uses: ./.github/workflows/l.yml\n", "white space"),
        ("  g:\n    name: \"accept  ance\"\n", "white space"),
    ],
)
def test_expression_or_slashed_job_names_hold_once_for_the_file(job, words):
    r, _ = reads(ci=CI + job)
    twice = [BOUND, dict(BOUND, name="acceptance / gate")]
    reasons = merge_gate._binding_reasons(twice, "acceptance / gate", r)
    assert len(reasons) == 1 and words in reasons[0], reasons


def test_expressions_outside_job_names_are_fine():
    ci = CI + "  docs:\n    if: ${{ true }}\n    steps:\n      - run: echo ${{ github.sha }}\n"
    r, _ = reads(ci=ci)
    assert merge_gate._binding_reasons([BOUND], "acceptance / gate", r) == []


def test_not_on_main_is_named_before_a_ci_yml_condition():
    r, calls = reads(ci=CI.replace(PIN, "c" * 40), status="ahead")
    reason = merge_gate._binding_reason(BOUND, "junit-gate.yml", r)
    assert reason and "not on main" in reason, reason
    assert not any("/contents/" in c[-1] for c in calls)


@pytest.mark.parametrize(
    ("check", "kw", "words"),
    [
        ({"__typename": "StatusContext", "context": "acceptance / gate"}, {}, "commit status"),
        ({"name": "gate"}, {}, "no caller job part"),
        ({"detailsUrl": "https://example.invalid/x"}, {}, "not a job of a workflow run"),
        ({"detailsUrl": "https://github.com/x/y/actions/runs/7/job/8"}, {}, "run of x/y"),
        ({}, {"run": dict(RUN, path=".github/workflows/x.yml")}, "is of .github/workflows/x.yml"),
        ({}, {"run": dict(RUN, head_sha="c" * 40)}, "not for head"),
        ({}, {"run": dict(RUN, referenced_workflows=[])}, "does not call"),
        ({}, {"ci": CI + "  other:\n    name: acceptance\n"}, "2 jobs named"),
        ({}, {"ci": CI + "  g:\n    name: acceptance / gate\n"}, "full check name"),
        ({}, {"ci": CI.replace(PIN, "c" * 40)}, "does not use"),
        ({}, {"status": "ahead"}, "not on main"),
    ],
)
def test_each_d29_condition_holds_with_a_reason(check, kw, words):
    r, _ = reads(**kw)
    c = {**BOUND, **check}
    if "context" in c:
        del c["name"]
    reason = merge_gate._binding_reason(c, "junit-gate.yml", r)
    assert reason and words in reason, reason


def test_unreadable_run_or_ci_yml_holds():
    def gh(args: list[str]) -> str:
        raise RuntimeError("404")

    r = merge_gate._Reads(gh, "o/r", "Shashkist/factory", HEAD)
    reason = merge_gate._binding_reason(BOUND, "junit-gate.yml", r)
    assert reason and "not a readable workflow run" in reason


def test_only_successful_protected_checks_are_bound():
    r, calls = reads()
    others = [
        {"name": "unit", "conclusion": "SUCCESS"},
        dict(BOUND, conclusion="FAILURE"),
        {"name": "exam-integrity", "conclusion": "SUCCESS", "__typename": "CheckRun"},
    ]
    assert merge_gate._binding_reasons(others, "acceptance / gate", r) == [
        "exam-integrity has no caller job part (`<caller> / <job>`)"
    ]
    assert calls == []


def _job(**over):
    job = {
        "run_id": 7,
        "head_sha": HEAD,
        "name": "acceptance / gate",
        "status": "completed",
        "conclusion": "success",
    }
    job.update(over)
    return job


def test_job_reason_genuine_job_passes():
    assert merge_gate.job_reason("acceptance / gate", "7", "9", _job(), HEAD) is None


@pytest.mark.parametrize(
    ("job", "words"),
    [
        (None, "not a readable"),
        (_job(run_id=8), "belongs to run 8"),
        (_job(run_id="7"), "no run_id"),
        (_job(run_id=None), "no run_id"),
        (_job(name=None), "has no name"),
        (_job(conclusion="failure"), "not completed with success"),
        (_job(conclusion=None), "not completed with success"),
        (_job(status="in_progress"), "not completed with success"),
        (_job(status=None), "not completed with success"),
        (_job(head_sha=None), "no head sha"),
        (_job(head_sha="b" * 40), "not for head"),
        (_job(name="gate"), "not the check name"),
    ],
)
def test_job_reason_holds(job, words):
    reason = merge_gate.job_reason("acceptance / gate", "7", "9", job, HEAD)
    assert reason and words in reason


def _commits_run(files_by_oid: dict[str, list[str]]):
    def run(args: list[str]) -> str:
        if "actions/runs" in args[-1]:
            return '{"workflow_runs": []}'
        oid = args[-1].split("/")[-1]
        # The commits are served as a linear history in the order of the dict.
        keys = list(files_by_oid)
        parent = keys[keys.index(oid) - 1] if keys.index(oid) else "root"
        files = files_by_oid[oid]
        return json.dumps({"files": [{"filename": f} for f in files], "parents": [{"sha": parent}]})

    return run


def test_commit_reasons_exam_paths_classify_nested_exam_and_code():
    pr = {"headRefName": "b", "commits": [{"oid": "a1"}]}
    run = _commits_run({"a1": ["labs/x/tests/acceptance/t.py", "labs/x/app.py"]})
    assert merge_gate._commit_reasons(pr, run, "o/r") == []
    reasons = merge_gate._commit_reasons(pr, run, "o/r", ["labs/*/tests/acceptance/**"])
    assert len(reasons) == 1 and "together" in reasons[0]


def test_commit_reasons_ci_surface_hold_only_when_a_glob_is_given():
    pr = {"headRefName": "b", "commits": [{"oid": "a1"}, {"oid": "b2"}]}
    run = _commits_run({"a1": ["tests/acceptance/t.py"], "b2": ["labs/ci/p.yml"]})
    assert merge_gate._commit_reasons(pr, run, "o/r") == []
    reasons = merge_gate._commit_reasons(pr, run, "o/r", ci_paths=["labs/ci/**"])
    assert len(reasons) == 1 and "exam" in reasons[0] and "CI surface" in reasons[0]


def _runs_gh(files_by_oid, runs, workflow="CI"):
    """`runs`: head SHAs of runs of `workflow`, an Exception to raise, or a raw answer text."""

    def run(args: list[str]) -> str:
        if "actions/runs" in args[-1]:
            assert args[:2] == ["api", "--paginate"]
            assert args[-1] == "repos/o/r/actions/runs?branch=f/1-x&per_page=100"
            if isinstance(runs, Exception):
                raise runs
            if isinstance(runs, str):
                return runs
            half = len(runs) // 2
            pages = [runs[:half], runs[half:]]
            other = {"name": "Deploy", "head_sha": "zz"}
            return "".join(
                json.dumps(
                    {"workflow_runs": [{"name": workflow, "head_sha": r} for r in page] + [other]}
                )
                for page in pages
            )
        return _commits_run(files_by_oid)(args)

    return run


def _pr(*oids):
    return {"headRefName": "f/1-x", "commits": [{"oid": o} for o in oids]}


def _reasons(pr, run):
    return merge_gate._commit_reasons(pr, run, "o/r", ci_workflow="CI")


def test_ci_rounds_are_distinct_run_shas_minus_exam_only_commits():
    files = {"a1": ["tests/acceptance/t.py"], "B2": ["x.py"], "c3": ["docs/d.md"]}
    # a1 is exam-only (case-insensitive sha), c3 has no run, b2 re-run twice: one round.
    pr = _pr("a1", "B2", "c3")
    assert _reasons(pr, _runs_gh(files, ["a1", "b2", "b2"])) == []
    oids = [f"s{i}" for i in range(6)]
    files = {o: ["x.py"] for o in oids}
    assert _reasons(_pr(*oids), _runs_gh(files, oids)) == ["ci round 6 is over the limit of 5"]


def test_decisions_only_push_with_its_own_run_is_no_round():
    oids = [f"s{i}" for i in range(6)]
    files = {o: ["x.py"] for o in oids[:5]} | {"s5": [merge_gate.DECISIONS]}
    assert _reasons(_pr(*oids), _runs_gh(files, oids)) == []


def test_decisions_commit_pushed_with_code_leaves_the_code_round():
    files = {"a": ["x.py"], "d": [merge_gate.DECISIONS], "c": ["y.py"]}
    assert _count_for(files, ["a", "d", "c"], {"c"}) == 1
    assert _count_for(files, ["a", "d", "c"], {"d", "c"}) == 2
    assert _count_for(files, ["a", "d", "c"], {"a", "d", "c"}) == 2


def test_the_decisions_path_is_the_gates_setting():
    pr = _pr("a")
    run = _runs_gh({"a": ["docs/other.md"]}, ["a"])
    reasons = merge_gate._commit_reasons(
        pr, run, "o/r", ci_workflow="CI", decisions="docs/other.md"
    )
    assert reasons == []


def test_code_before_an_exam_only_run_is_counted_by_the_next_run():
    files = {"c": ["x.py"], "e": ["tests/acceptance/t.py"]}
    assert _count_for(files, ["c", "e"], {"e"}) == 0
    assert _count_for(files, ["c", "e"], {"c", "e"}) == 1


def _count_for(files, oids, shas):
    kinds = [
        (
            o,
            all(n.startswith("tests/acceptance/") for n in files[o]),
            files[o] == [merge_gate.DECISIONS],
        )
        for o in oids
    ]
    return merge_gate._count_rounds(kinds, shas)


def test_unreadable_runs_hold_naming_ci_rounds_and_the_cause():
    err = RuntimeError("gh api repos/o/r/actions/runs failed: HTTP 502: bad gateway")
    reasons = _reasons(_pr(), _runs_gh({}, err))
    assert reasons == ["ci rounds cannot be read: HTTP 502: bad gateway"]


@pytest.mark.parametrize(
    "answer",
    ['{"workflow_runs": 5}', "[1, 2]", '{"x": 1}', "[]", "not json", '{"workflow_runs": [3]}'],
)
def test_odd_answers_hold_instead_of_raising(answer):
    reasons = _reasons(_pr(), _runs_gh({}, answer))
    assert len(reasons) == 1 and reasons[0].startswith("ci rounds cannot be read")


def test_an_empty_head_branch_holds_without_a_gh_call():
    def run(args: list[str]) -> str:
        raise AssertionError(args)

    pr = {"headRefName": "", "commits": []}
    assert _reasons(pr, run) == ["ci rounds cannot be read: no head branch"]


def test_without_repo_the_api_path_keeps_the_placeholders():
    seen = []

    def run(args: list[str]) -> str:
        seen.append(args[-1])
        return '{"workflow_runs": []}'

    assert merge_gate._ci_run_shas(run, None, "b", "CI") == set()
    assert seen == ["repos/{owner}/{repo}/actions/runs?branch=b&per_page=100"]


def test_ci_workflow_defaults_to_ci_without_a_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert merge_gate._ci_workflow() == "CI"


# ---- D36 (#102): the decision log ----


def test_d_entries_run_to_the_next_level_two_heading(tmp_path):
    log = tmp_path / "D.md"
    log.write_text(
        "# Log\nPR #9 round 3\n\n## D1 a\nPR #9 round 3\n### sub\nmore\n"
        "## Other\nround 4\n## D2 b\nx\n",
        encoding="utf-8",
    )
    entries = merge_gate._d_entries(str(log))
    assert [n for n, _ in entries] == [1, 2]
    assert "more" in entries[0][1] and "round 4" not in entries[0][1]


def test_missing_log_has_no_entries(tmp_path):
    assert merge_gate._d_entries(str(tmp_path / "none.md")) == []


def test_only_a_decides_line_binds_a_round():
    entries = [
        (1, "## D1\nDecides: #9 round 3"),
        (2, "## D2\nPR #9 round 3 is mentioned in prose"),
        (3, "## D3\nDecides: #9 round 30\nDecides: #5 round 3. Why."),
        (4, "## D4\nDecides: #90 round 3\n  Decides: #9 round 3\nDecides: #9 round 3x"),
        (5, "## D5\nDecides: #9 round 3 and 4"),
    ]
    assert merge_gate._decided_rounds(entries, {9, 5}, [3]) == {3: [1, 3, 5]}


R_HEAD = "9" * 40
R_OLD = "8" * 40


def _decide_rounds(monkeypatch, tmp_path, rounds):
    """decide() on review verdicts only: every other rule passes; D1 decides rounds 3 and 4."""
    log = tmp_path / "DECISIONS.md"
    log.write_text("## D1\nDecides: #9 round 3\nDecides: #9 round 4\n", encoding="utf-8")
    for name in (
        "_check_reasons", "_binding_reasons", "_commit_reasons", "_claim_reasons", "_count_reasons"
    ):
        monkeypatch.setattr(merge_gate, name, lambda *a, **k: [])
    comments = [
        {"author": {"login": "me"}, "createdAt": f"2026-01-01T00:00:{i:02d}Z",
         "body": f"Review round {k}: {verdict} at {sha}"}
        for i, (k, verdict, sha) in enumerate(rounds)
    ]
    pr = {"number": 9, "author": {"login": "me"}, "body": "", "headRefOid": R_HEAD,
          "comments": comments, "closingIssuesReferences": []}

    def run(args):
        if args[:1] == ["api"] and "/contents/" in args[1]:
            raise RuntimeError("gh: Not Found (HTTP 404)")  # no profile, no rule (D83)
        return json.dumps(pr)

    return merge_gate.decide("9", "s", run=run, decisions=str(log))


@pytest.mark.parametrize("rounds", [
    # an APPROVE past the limit was followed by more verdicts, even one numbered within the limit
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (3, "APPROVE", R_OLD), (1, "APPROVE", R_HEAD)],
    # a number going back after the first round past the limit
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (3, "CHANGES", R_OLD), (2, "APPROVE", R_HEAD)],
    [(3, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (4, "APPROVE", R_HEAD)],
    # a verdict labelled below the limit just before the first extra round
    [(1, "APPROVE", R_OLD), (3, "APPROVE", R_HEAD)],
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (1, "APPROVE", R_OLD), (3, "APPROVE", R_HEAD)],
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (0, "APPROVE", R_OLD), (3, "APPROVE", R_HEAD)],
    # no verdict on this PR asked for the extra round
    [(3, "APPROVE", R_HEAD)],
    [(4, "APPROVE", R_HEAD)],
    [(3, "CHANGES", R_OLD), (4, "APPROVE", R_HEAD)],
    [(3, "CHANGES", R_HEAD), (4, "APPROVE", R_HEAD)],
    # four reviews with only round 3 decided
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (3, "APPROVE", R_HEAD)],
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (1, "CHANGES", R_OLD), (3, "APPROVE", R_HEAD)],
])
def test_rounds_past_the_limit_hold_on_a_late_approve_or_a_backward_number(
    monkeypatch, tmp_path, rounds
):
    assert _decide_rounds(monkeypatch, tmp_path, rounds) != []


@pytest.mark.parametrize("rounds", [
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (3, "APPROVE", R_HEAD)],
    [(1, "CHANGES", R_OLD), (2, "CHANGES", R_OLD), (3, "CHANGES", R_OLD), (4, "APPROVE", R_HEAD)],
    [(1, "CHANGES", R_OLD), (3, "APPROVE", R_HEAD)],
])
def test_decided_rounds_past_the_limit_merge(monkeypatch, tmp_path, rounds):
    assert _decide_rounds(monkeypatch, tmp_path, rounds) == []


def _matrix_job(name, matrix):
    return {"name": name, "strategy": {"matrix": matrix}}


@pytest.mark.parametrize(
    ("name", "matrix", "expected"),
    [
        ("s ${{ matrix.n }}", {"n": [1, 2]}, ["s 1", "s 2"]),
        ("s ${{matrix.n}}", {"n": ["a"]}, ["s a"]),
        ("s ${{ matrix.n }}", {"n": [0, -3]}, ["s 0", "s -3"]),
        ("${{ matrix.o }} ${{ matrix.p }}", {"o": ["a", "b"], "p": [1]}, ["a 1", "b 1"]),
        ("${{ matrix.o }}", {"o": ["a", "b"], "p": [1, 2]}, ["a", "a", "b", "b"]),
        (
            "${{ matrix.o }}${{ matrix.p }}",
            {"o": ["a", "b"], "p": [1, 2], "exclude": [{"o": "b", "p": 2}]},
            ["a1", "a2", "b1"],
        ),
        ("s ${{ matrix.n }}", {"n": [1], "exclude": [{"n": 1}]}, []),
        ("s ${{ matrix.n }}", {"n": [1, "1"], "exclude": [{"n": "1"}]}, ["s 1"]),
    ],
)
def test_matrix_names_expand_literal_lists(name, matrix, expected):
    assert merge_gate._matrix_names(name, _matrix_job(name, matrix)) == expected


@pytest.mark.parametrize(
    ("name", "matrix"),
    [
        ("s ${{ github.ref }}", {"n": [1]}),
        ("s ${{ matrix.n }} ${{ github.ref }}", {"n": [1]}),
        ("s ${{ matrix.m }}", {"n": [1]}),
        ("s ${{ matrix.n }}", "${{ fromJSON(x) }}"),
        ("s ${{ matrix.n }}", {"n": "${{ fromJSON(x) }}"}),
        ("s ${{ matrix.n }}", {"n": [True]}),
        ("s ${{ matrix.n }}", {"n": [1, 2], "exclude": [{"n": True}]}),
        ("s ${{ matrix.n }}", {"n": [1.5]}),
        ("s ${{ matrix.n }}", {"n": [[1]]}),
        ("s ${{ matrix.n }}", {"n": [1], "include": [{"n": 2}]}),
        ("s ${{ matrix.n }}", {"n": [1], "exclude": [{"n": "${{ x }}"}]}),
        ("s ${{ matrix.n }}", {"n": [1], "o": "${{ x }}", "exclude": [{"n": 1}]}),
        ("s ${{ matrix.n }}", {"include": [{"n": 1}]}),
    ],
)
def test_matrix_names_hold_when_not_literal(name, matrix):
    assert merge_gate._matrix_names(name, _matrix_job(name, matrix)) is None


def test_matrix_names_without_a_strategy_hold():
    assert merge_gate._matrix_names("s ${{ matrix.n }}", {"name": "s"}) is None


def test_matrix_job_with_uses_is_not_expanded():
    job = _matrix_job("s ${{ matrix.n }}", {"n": [1]})
    job["uses"] = "./.github/workflows/x.yml"
    assert merge_gate._matrix_names("s ${{ matrix.n }}", job) is None


def _load(text):
    return merge_gate.yaml.load(text, Loader=merge_gate._UniqueKeyLoader)


@pytest.mark.parametrize("value", ["on", "010", "1_000", "0x1F", "+5", "1:30", "0b1"])
def test_yaml_one_one_scalars_are_not_expanded(value):
    matrix = _load(f"n: [{value}, plain]")
    job = _matrix_job("s ${{ matrix.n }}", matrix)
    assert merge_gate._matrix_names("s ${{ matrix.n }}", job) is None


@pytest.mark.parametrize("value", ["0", "7", "-12", "1000"])
def test_plain_decimal_ints_are_expanded(value):
    matrix = _load(f"n: [{value}]")
    job = _matrix_job("s ${{ matrix.n }}", matrix)
    assert merge_gate._matrix_names("s ${{ matrix.n }}", job) == [f"s {value}"]


def _file_reads(jobs):
    text = merge_gate.yaml.dump({"jobs": jobs})
    reads = merge_gate._Reads(lambda a: text, "o/r", "Shashkist/factory", HEAD)
    assert reads.ci_jobs() is not None
    return reads


def _run(name, conclusion="SUCCESS", typename="CheckRun"):
    return {"__typename": typename, "name": name, "status": "COMPLETED", "conclusion": conclusion}


def test_caller_names_count_expanded_names_with_raw_ones():
    reads = _file_reads({"a": _matrix_job("${{ matrix.c }}", {"c": ["acceptance"]})})
    assert merge_gate._names_of("a", {}, reads) == ["acceptance"]


def test_skipped_raw_name_stands_for_all_legs():
    jobs = {"a": _matrix_job("s ${{ matrix.n }}", {"n": [1, 2]})}
    reads = _file_reads(jobs)
    raw = "s ${{ matrix.n }}"
    assert merge_gate._matrix_reasons([_run(raw, "SKIPPED")], reads) == []
    for conclusion in ("SUCCESS", "FAILURE", "CANCELLED"):
        assert merge_gate._matrix_reasons([_run(raw, conclusion)], reads) == [
            "s 1 has not run",
            "s 2 has not run",
        ]
    assert merge_gate._matrix_reasons([_run(raw, "SKIPPED", "StatusContext")], reads)


def test_commit_status_is_not_a_leg():
    reads = _file_reads({"a": _matrix_job("s ${{ matrix.n }}", {"n": [1]})})
    assert merge_gate._matrix_reasons([_run("s 1", typename="StatusContext")], reads) == [
        "s 1 has not run"
    ]
    assert merge_gate._matrix_reasons([_run("s 1")], reads) == []


def test_check_runs_must_cover_the_legs_of_a_name():
    reads = _file_reads({"a": _matrix_job("s ${{ matrix.o }}", {"o": ["a"], "p": [1, 2]})})
    assert merge_gate._matrix_reasons([_run("s a")], reads) == ["s a: 1 of 2 legs ran"]
    assert merge_gate._matrix_reasons([_run("s a"), _run("s a")], reads) == []


def test_expanded_name_equal_to_another_jobs_name_holds():
    reads = _file_reads(
        {
            "lint": {"runs-on": "x"},
            "tt": _matrix_job("${{ matrix.t }}", {"t": ["lint", "types"]}),
        }
    )
    assert any("'lint', 'tt'" in r for r in reads.file_reasons), reads.file_reasons


def test_two_matrix_jobs_expanding_to_one_name_hold():
    reads = _file_reads(
        {
            "a": _matrix_job("${{ matrix.t }}", {"t": ["x"]}),
            "b": _matrix_job("${{ matrix.u }}", {"u": ["x"]}),
        }
    )
    assert any("'a', 'b'" in r for r in reads.file_reasons), reads.file_reasons


OLD = "a" * 7
NEW = "b" * 40


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (f"Review round 3: APPROVE at {NEW} (rebase of {OLD})", (3, "APPROVE", NEW, OLD)),
        (f"Review round 3: APPROVE at {NEW} (rebase of {OLD.upper()}) ", (3, "APPROVE", NEW, OLD)),
        (f"Review round 3: CHANGES at {NEW} (rebase of {OLD})", None),
        (f"Review round 3: APPROVE at {NEW}  (rebase of {OLD})", None),
        (f"Review round 3: APPROVE at {NEW} (rebase of abc)", None),
        (f"Review round 3: APPROVE at {NEW} (rebase of {OLD}) x", None),
    ],
)
def test_rebase_marker_only_on_approve(line, expected):
    c = {"author": {"login": "a"}, "body": line, "createdAt": "1"}
    assert merge_gate._verdicts([c], "a") == ([expected] if expected else [])


@pytest.mark.parametrize(
    ("old", "marker", "ok"),
    [
        ("a" * 40, "a" * 7, True),
        ("a" * 7, "a" * 40, True),
        ("a" * 40, "c" * 7, False),
    ],
)
def test_reapproves_same_commit_prefix_either_way(old, marker, ok):
    first = (2, "APPROVE", old, "")
    assert merge_gate._reapproves(first, (3, "APPROVE", NEW, marker)) is ok


def test_reapproves_needs_approve_pair_and_marker():
    assert not merge_gate._reapproves((2, "CHANGES", OLD, ""), (3, "APPROVE", NEW, OLD))
    assert not merge_gate._reapproves((2, "APPROVE", OLD, ""), (3, "CHANGES", NEW, ""))
    assert not merge_gate._reapproves((2, "APPROVE", OLD, ""), (3, "APPROVE", NEW, ""))


def _covering_run(commits):
    """gh fake: oid -> (files, parent shas or None for an answer without `parents`)."""

    def run(args: list[str]) -> str:
        files, parents = commits[args[-1].rsplit("/", 1)[1]]
        page: dict = {"files": [{"filename": f} for f in files]}
        if parents is not None:
            page["parents"] = [{"sha": p} for p in parents]
        return json.dumps(page)

    return run


def _covered(commits, oids):
    pr = {"headRefOid": oids[-1], "commits": [{"oid": o} for o in oids]}
    return merge_gate._covering(pr, _covering_run(commits), "o/r", merge_gate.DECISIONS)


def test_a_merge_commit_is_never_decisions_only():
    d = [merge_gate.DECISIONS]
    commits = {
        "a": (["tests/acceptance/t.py"], []),
        "y": (["y.py"], ["a"]),
        "b": (["x.py"], ["a"]),
        "m": (d, ["y", "b"]),
    }
    assert _covered(commits, ["a", "y", "b", "m"]) == ["m"]


def test_a_first_parent_that_is_not_the_previous_commit_stops_the_walk():
    d = [merge_gate.DECISIONS]
    commits = {"b": (["x.py"], ["z"]), "m": (d, ["elsewhere"])}
    assert _covered(commits, ["b", "m"]) == ["m"]


def test_a_linear_decisions_only_commit_is_covered():
    d = [merge_gate.DECISIONS]
    commits = {"b": (["x.py"], []), "m": (d, ["b"])}
    assert _covered(commits, ["b", "m"]) == ["m", "b"]
    commits = {"b": (["x.py"], None), "m": (d, None)}
    assert _covered(commits, ["b", "m"]) == ["m"]  # an answer with no `parents` key (D131)


def _unreadable_run(bad: str, text: str | None = None):
    def run(args: list[str]) -> str:
        if "actions/runs" in args[-1]:
            return '{"workflow_runs": []}'
        if args[-1].endswith(bad):
            if text is not None:
                return text
            raise RuntimeError("gh api failed: HTTP 502")
        return json.dumps({"files": [{"filename": "src/a.py"}]})

    return run


@pytest.mark.parametrize("text", [None, '{"files": [', "[1]"])
def test_unreadable_commit_files_hold_naming_the_commit(text):
    pr = {"headRefName": "b", "commits": [{"oid": "a1b2c3d4e5"}, {"oid": "f6a7b8c9d0"}]}
    reasons = merge_gate._commit_reasons(pr, _unreadable_run("f6a7b8c9d0", text), "o/r")
    assert len(reasons) == 1
    assert reasons[0].startswith("commit f6a7b8c files cannot be read: ")


def _pages(n_files: int, last: str = "src/x.py") -> str:
    """`gh api --paginate` output: pages of 300 files, the last file named `last`."""
    names = [f"src/f{i}.py" for i in range(n_files - 1)] + [last]
    return "".join(
        json.dumps({"files": [{"filename": n} for n in names[i : i + 300]], "parents": []})
        for i in range(0, len(names), 300)
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "  \n",
        '{"files": [{"status": "added"}]}',
        '{"files": "ab"}',
        '{"files": [1]}',
        '{"files": [{"filename": 3}]}',
        '{"files": [{"filename": "a.py", "previous_filename": 4}]}',
        '{"files": [{"filename": "a.py"}], "parents": ["abc"]}',
        '{"files": [{"filename": "a.py"}], "parents": "abc"}',
    ],
)
def test_malformed_or_empty_commit_files_hold_naming_the_commit(text):
    pr = {"headRefName": "b", "commits": [{"oid": "a1b2c3d4e5"}, {"oid": "f6a7b8c9d0"}]}
    reasons = merge_gate._commit_reasons(pr, _unreadable_run("f6a7b8c9d0", text), "o/r")
    assert len(reasons) == 1, reasons
    assert reasons[0].startswith("commit f6a7b8c files cannot be read: ")


@pytest.mark.parametrize("n", [3000, 3300])
def test_a_commit_at_githubs_3000_file_limit_holds(n):
    """GitHub lists at most 3000 files; the 3001st (a workflow here) is never seen."""
    pr = {"headRefName": "b", "commits": [{"oid": "f6a7b8c9d0"}]}
    text = _pages(n, ".github/workflows/ci.yml")
    reasons = merge_gate._commit_reasons(pr, _unreadable_run("f6a7b8c9d0", text), "o/r")
    assert len(reasons) == 1, reasons
    assert reasons[0].startswith("commit f6a7b8c files cannot be read: ")
    assert "3000" in reasons[0]


def test_a_commit_below_the_file_limit_is_read_in_full():
    pr = {"headRefName": "b", "commits": [{"oid": "f6a7b8c9d0"}]}
    text = _pages(2999)
    assert merge_gate._commit_reasons(pr, _unreadable_run("f6a7b8c9d0", text), "o/r") == []


@pytest.mark.parametrize(
    "text",
    ['{"files": [{"filename": "docs/factory/DECISIONS.md"}], "parents": ["a1"]}', ""],
)
def test_malformed_commit_files_stop_decisions_only_coverage(text):
    pr = {"commits": [{"oid": "a1"}, {"oid": "b2"}], "headRefOid": "b2"}
    run = _unreadable_run("b2", text)
    assert merge_gate._covering(pr, run, "o/r", "docs/factory/DECISIONS.md") == ["b2"]


def test_unreadable_commit_files_stop_decisions_only_coverage():
    pr = {"commits": [{"oid": "a1"}, {"oid": "b2"}], "headRefOid": "b2"}
    run = _unreadable_run("b2")
    assert merge_gate._covering(pr, run, "o/r", "docs/factory/DECISIONS.md") == ["b2"]


def _v(kind, sha, base=""):
    return (3, kind, sha, base)


def test_re_approved_unlisted_pair_needs_following_rebase_of_second():
    a, b, c = "1" * 40, "2" * 40, "3" * 40
    base = "9" * 40
    first, second = _v("APPROVE", a, base), _v("APPROVE", b, base)
    assert merge_gate._re_approved(first, second, [], _v("APPROVE", c, b))
    assert merge_gate._re_approved(first, second, [], _v("APPROVE", c, b[:12]))
    assert not merge_gate._re_approved(first, second, [], None)
    assert not merge_gate._re_approved(first, second, [], _v("APPROVE", c, a))
    assert not merge_gate._re_approved(first, second, [], _v("CHANGES", c))
    assert not merge_gate._re_approved(first, second, [], _v("APPROVE", c))


def test_re_approved_one_sha_listed_keeps_position_rule():
    a, b, c = "1" * 40, "2" * 40, "3" * 40
    base = "9" * 40
    first, second = _v("APPROVE", a, base), _v("APPROVE", b, base)
    after = _v("APPROVE", c, b)
    assert merge_gate._re_approved(first, second, [a, b], None)
    assert not merge_gate._re_approved(first, second, [b], after)
    assert not merge_gate._re_approved(first, second, [a], after)


def test_re_approved_needs_two_different_shas_listed_or_not():
    a, b = "1" * 40, "2" * 40
    base = "9" * 40
    same = _v("APPROVE", a, base)
    assert not merge_gate._re_approved(same, same, [a])
    assert not merge_gate._re_approved(same, same, [], _v("APPROVE", b, a))
    prefix = _v("APPROVE", a[:7], base)
    assert not merge_gate._re_approved(same, prefix, [])
    assert not merge_gate._re_approved(prefix, same, [a])
    assert not merge_gate._reapproves(same, _v("APPROVE", a[:7], a))
    assert merge_gate._re_approved(same, _v("APPROVE", b, base), [a, b])


def test_re_approved_pair_must_come_from_one_pr():
    a, b = "1" * 40, "2" * 40
    base = "9" * 40
    first, second = _v("APPROVE", a, base), _v("APPROVE", b, base)
    assert merge_gate._re_approved(first, second, [a, b], None, True)
    assert not merge_gate._re_approved(first, second, [a, b], None, False)
    assert merge_gate._reapproves(first, _v("APPROVE", b, a))
