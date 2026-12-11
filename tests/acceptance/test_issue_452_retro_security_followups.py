"""Exam for #452: retro security follow-ups 2 (review of #304; D143 amendments 1 and 2).

Scope: the body of the issue and its two comments. Everything below is built in `tmp_path` with
real git; no case needs history that a shallow checkout lacks. Where the wording of a line is free,
a case pins the behaviour (exit code, one line, no traceback, no absolute path), not the prose.

Rules pinned here, and the change to the code each group of cases catches:

1. Tag messages (`retro security`). The target of an annotated tag is peeled all the way to a
   commit, and a tag object is scanned when it first appears, by its tagger date: at or after the
   start of the window (the committer date of the `--since` commit, or the date given), whatever
   the date of the commit it points at. A tag on a tag has its ref for the inner tag removed in
   these cases, so only the outer ref leads to the inner object.
   Catches: one level of peeling (test_tag_on_tag_*), a window that looks only at the commit the
   tag points at (test_tag_created_in_window_on_an_older_commit_*), a scan of every tag whatever
   its date (test_tag_made_before_the_window_*, test_a_tag_is_scanned_when_it_appears_not_again).
2. `retro report init --profile` writes the `head:` of the repository under the profile root, not
   of the working directory; `retro collect` copies the newest complete report's `head:` into the
   facts as `previous_retro.head`.
   Catches: `git rev-parse HEAD` run in the cwd (test_init_*_profile_root_*), a collect that does
   not carry the sha (test_collect_carries_*), one that reads an unfinished or older report.
3. A write into a place that cannot be written (`--facts`, `--candidates`): exit 2, exactly one
   stderr line that is the same whatever the path, no traceback, no absolute path, nothing created.
   Catches: the OSError traceback (exit 1) of the plain `write_text`.
4. A removed submodule (gitlink deleted, or replaced by a file or a directory) no longer ends the
   pass with `no verdict` (exit 4). Catches: only the new mode being checked for 160000.
5. `--facts` merge: an action of `previous_retro.actions` whose metric starts with `security.` and
   that has no `op`, no `value` or an unknown `op` is refused with one line, exit 2, the facts file
   unchanged (the rule of D143 for an unusable facts file); every operator `retro collect` knows
   is judged the same way; an action of another metric is left alone as before.
   Catches: the KeyError traceback, an operator table of its own that drifts from retro collect's.
6. `retro-facts.md` beside the merged `retro-facts.json` shows the `security.counts.*` rows, the
   other rows kept, no row twice after a second run. Catches: a merge that updates the JSON only.
7. Role order: the security command with `--facts` runs before `retro report init`; a report
   written after the merge says `not working` for a security action that missed its target (the
   control: written before the merge it says `unknown`, which is why the order matters).
8. Docs: the section of `retro security` in docs/tools.md no longer says "Offline and read-only"
   beside the files it writes, says the counts are distinct finding lines and names
   `retro-facts.md`; the module docstring no longer says "Writes no file."; the retro role, the
   skill and the OpenCode copies no longer say a dry run writes no file without naming the
   security command's two files; the agent makes the `--audit` file before the step 1 call.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env
from test_issue_169_retro_collect import REPORT as COLLECT_REPORT
from test_issue_169_retro_collect import RETROS, SINCE, UNFINISHED, World, full_world
from test_issue_173_retro_security import Repo, assert_no_value, ok, window_run
from test_issue_304_retro_security_followups import D1, D2, D3, D4, head_line
from test_issue_304_retro_security_followups_r2 import REPORT as SECURITY_REPORT
from test_issue_304_retro_security_followups_r2 import SECURITY_ISSUES, action

D5 = "2026-11-25T10:00:00+00:00"
D0 = "2026-11-05T10:00:00+00:00"
TOKEN_A = "gh" + "p_" + "A1b" * 12
TOKEN_B = "gh" + "p_" + "C2d" * 12
TOKEN_C = "gh" + "p_" + "E3f" * 12
TOKEN_D = "gh" + "p_" + "G4h" * 12
TAG_FINDING = "secret tag-message github-token"
LIB_SHA = "1234567890abcdef1234567890abcdef12345678"


def tag_findings(r) -> list[str]:  # type: ignore[no-untyped-def]
    return [x for x in r.lines if x == TAG_FINDING]


def three_commits(repo: Repo) -> tuple[str, str, str]:
    """c_a (D1) is older than the window, c_b (D2) is its base, c_c (D4) is HEAD."""
    a = repo.commit({"README.md": "a\n"}, D1)
    b = repo.commit({"README.md": "b\n"}, D2)
    c = repo.commit({"README.md": "c\n"}, D4)
    return a, b, c


# ---- criterion 1: a tag on a tag is peeled fully --------------------------------------------


def test_tag_on_tag_with_the_token_in_the_inner_message_is_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    _, b, c = three_commits(repo)
    repo.git("tag", "-a", "inner", "-m", f"notes {TOKEN_A}", c, date=D4)
    repo.git("tag", "-a", "outer", "-m", "clean outer note", "inner", date=D4)
    repo.git("tag", "-d", "inner")  # only `outer` leads to the inner tag object now
    assert repo.git("cat-file", "-t", "outer") == "tag"
    assert repo.git("cat-file", "-t", "outer^{tag}") == "tag"
    r = ok(window_run(repo, "--since", b))
    assert len(tag_findings(r)) == 1, r.lines
    assert_no_value(r, TOKEN_A)


def test_tag_on_tag_with_the_token_in_the_outer_message_is_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    _, b, c = three_commits(repo)
    repo.git("tag", "-a", "inner", "-m", "clean inner note", c, date=D4)
    repo.git("tag", "-a", "outer", "-m", f"notes {TOKEN_B}", "inner", date=D4)
    repo.git("tag", "-d", "inner")
    r = ok(window_run(repo, "--since", b))
    assert len(tag_findings(r)) == 1, r.lines
    assert_no_value(r, TOKEN_B)


def test_a_tag_three_levels_deep_is_peeled_to_the_commit(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    _, b, c = three_commits(repo)
    repo.git("tag", "-a", "t1", "-m", f"deep {TOKEN_C}", c, date=D4)
    repo.git("tag", "-a", "t2", "-m", "middle", "t1", date=D4)
    repo.git("tag", "-a", "t3", "-m", "outermost", "t2", date=D4)
    repo.git("tag", "-d", "t1")
    repo.git("tag", "-d", "t2")
    r = ok(window_run(repo, "--since", b))
    assert len(tag_findings(r)) == 1, r.lines
    assert_no_value(r, TOKEN_C)


def test_tag_on_tag_without_a_token_gives_no_finding(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    _, b, c = three_commits(repo)
    repo.git("tag", "-a", "inner", "-m", "clean", c, date=D4)
    repo.git("tag", "-a", "outer", "-m", "also clean", "inner", date=D4)
    repo.git("tag", "-d", "inner")
    r = ok(window_run(repo, "--since", b))
    assert tag_findings(r) == [] and not [x for x in r.lines if x.startswith("secret")], r.lines


# ---- criterion 2: a tag appears once, whatever the commit it points at ----------------------


def test_tag_created_in_window_on_an_older_commit_is_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    a, b, _ = three_commits(repo)
    repo.git("tag", "-a", "late", "-m", f"cut {TOKEN_A}", a, date=D3)  # D3 is inside the window
    r = ok(window_run(repo, "--since", b))
    assert len(tag_findings(r)) == 1, r.lines
    assert_no_value(r, TOKEN_A)


def test_tag_on_tag_created_in_window_on_an_older_commit_is_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    a, b, _ = three_commits(repo)
    repo.git("tag", "-a", "inner", "-m", f"cut {TOKEN_D}", a, date=D3)
    repo.git("tag", "-a", "outer", "-m", "wrap", "inner", date=D3)
    repo.git("tag", "-d", "inner")
    r = ok(window_run(repo, "--since", b))
    assert len(tag_findings(r)) == 1, r.lines
    assert_no_value(r, TOKEN_D)


def test_tag_made_before_the_window_on_an_older_commit_is_not_scanned(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    a, b, _ = three_commits(repo)
    repo.git("tag", "-a", "early", "-m", f"old {TOKEN_A}", a, date=D1)  # before D2, the start
    r = ok(window_run(repo, "--since", b))
    assert tag_findings(r) == [], r.lines


def test_a_tag_is_scanned_when_it_appears_not_again(tmp_path: Path) -> None:
    """Time passes: the same tag is in window 1 and not in window 2; a newer tag is in window 3."""
    repo = Repo(tmp_path)
    a, b, c = three_commits(repo)
    repo.git("tag", "-a", "t1", "-m", f"first {TOKEN_A}", a, date=D3)
    first = ok(window_run(repo, "--since", b))  # window 1: from c_b, the tag is dated D3
    assert len(tag_findings(first)) == 1, first.lines
    repo.commit({"README.md": "d\n"}, D5)  # time passes, the next retro starts from c_c (D4)
    second = ok(window_run(repo, "--since", c))
    assert tag_findings(second) == [], second.lines  # t1 was scanned in window 1
    repo.git("tag", "-a", "t2", "-m", f"second {TOKEN_B}", a, date=D5)
    third = ok(window_run(repo, "--since", c))
    assert len(tag_findings(third)) == 1, third.lines  # only t2 is new in window 3
    assert_no_value(third, TOKEN_A, TOKEN_B)


# ---- criterion 3: `head:` and `previous_retro.head` ------------------------------------------


def two_repos(base: Path) -> tuple[Repo, Repo]:
    """A is the client repository (the profile root), B is some other checkout (the cwd)."""
    a = Repo(base / "a")
    a.commit({"README.md": "client\n"}, D1)
    a.commit({"README.md": "client 2\n"}, D3)
    b = Repo(base / "b")
    b.commit({"README.md": "other\n"}, D2)
    assert a.git("rev-parse", "HEAD") != b.git("rev-parse", "HEAD")
    return a, b


def profile_in(root: Path) -> Path:
    path = root / ".factory" / "factory.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        'methodology: "0.1"\nowner_files:\n  decisions: docs/factory/DECISIONS.md\n'
        "  owner: docs/factory/OWNER.md\n",
        encoding="utf-8",
    )
    return path


def init_run(
    cwd: Path, home: Path, *extra: str
) -> subprocess.CompletedProcess[str]:
    facts = home / "retro-input.json"
    facts.write_text(
        json.dumps({"repo": "Acme/app", "since": "2026-11-01", "until": "2026-11-30"}),
        encoding="utf-8",
    )
    e = env({"HOME": str(home), "USERPROFILE": str(home), "PYTHONDONTWRITEBYTECODE": "1"})
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "report", "init", "--repo", "Acme/app",
         "--date", "2026-11-30", "--facts", str(facts), *extra],  # fmt: skip
        cwd=cwd,
        env=e,
        capture_output=True,
        text=True,
        timeout=120,
    )


def written_report(root: Path) -> str:
    found = sorted((root / RETROS).glob("*.md"))
    assert len(found) == 1, found
    return found[0].read_text(encoding="utf-8")


def test_init_takes_head_from_the_profile_root_not_the_working_directory(tmp_path: Path) -> None:
    a, b = two_repos(tmp_path)
    profile = profile_in(a.cwd)
    p = init_run(b.cwd, tmp_path, "--profile", str(profile))
    assert p.returncode == 0, p.stderr
    text = written_report(a.cwd)
    assert head_line(text) == a.git("rev-parse", "HEAD"), text[:300]
    assert not (b.cwd / RETROS).exists()  # nothing was written under the working directory


def test_init_dry_run_takes_head_from_the_profile_root_too(tmp_path: Path) -> None:
    a, b = two_repos(tmp_path)
    profile = profile_in(a.cwd)
    p = init_run(b.cwd, tmp_path, "--profile", str(profile), "--dry-run")
    assert p.returncode == 0, p.stderr
    assert head_line(p.stdout) == a.git("rev-parse", "HEAD"), p.stdout[:300]
    assert b.git("rev-parse", "HEAD") not in p.stdout


def test_init_with_a_profile_root_in_git_and_a_cwd_outside_git_writes_the_root_head(
    tmp_path: Path,
) -> None:
    a, _ = two_repos(tmp_path)
    profile = profile_in(a.cwd)
    plain = tmp_path / "plain"
    plain.mkdir()
    p = init_run(plain, tmp_path, "--profile", str(profile))
    assert p.returncode == 0, p.stderr
    assert head_line(written_report(a.cwd)) == a.git("rev-parse", "HEAD")


def test_init_never_writes_the_working_directorys_head_for_a_profile_root_outside_git(
    tmp_path: Path,
) -> None:
    _, b = two_repos(tmp_path)
    root = tmp_path / "not-a-checkout"
    profile = profile_in(root)
    p = init_run(b.cwd, tmp_path, "--profile", str(profile))
    assert p.returncode == 0, p.stderr
    text = written_report(root)
    assert head_line(text) is None, text[:300]
    assert b.git("rev-parse", "HEAD") not in text


def test_init_without_a_profile_still_records_the_head_of_the_checkout(tmp_path: Path) -> None:
    a, _ = two_repos(tmp_path)
    p = init_run(a.cwd, tmp_path)
    assert p.returncode == 0, p.stderr
    report = (a.cwd / p.stdout.strip()).read_text(encoding="utf-8")  # the printed path
    assert head_line(report) == a.git("rev-parse", "HEAD")


H0, H1, H2 = ("0a1b2c3d4e" * 4, "5f6a7b8c9d" * 4, "1e2d3c4b5a" * 4)


def head_world(base: Path, newest_head: bool = True) -> World:
    w = full_world(base)
    w.report("2026-11-10.md", f"# Retro\n\nstatus: complete\nhead: {H0}\n")
    if newest_head:
        w.report(
            "2026-11-20.md",
            COLLECT_REPORT.replace("status: complete\n", f"status: complete\nhead: {H1}\n", 1),
        )
    late = UNFINISHED.replace("status: unfinished\n", f"status: unfinished\nhead: {H2}\n")
    w.report("2026-11-30.md", late)
    return w


def test_collect_carries_the_head_of_the_newest_complete_report(tmp_path: Path) -> None:
    w = head_world(tmp_path)
    proc = w.collect(SINCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    prev = w.facts()["previous_retro"]
    assert prev["report"] == "2026-11-20.md", prev
    assert prev["head"] == H1, prev.get("head")  # not the older report's, not the unfinished one's


def test_collect_head_is_null_when_the_newest_complete_report_has_none(tmp_path: Path) -> None:
    w = head_world(tmp_path, newest_head=False)
    w.report("2026-11-20.md", COLLECT_REPORT)  # complete, no head line
    proc = w.collect(SINCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    prev = w.facts()["previous_retro"]
    assert prev["report"] == "2026-11-20.md"
    assert prev.get("head") is None, prev  # an older report's sha is not carried over


def test_collect_head_reaches_security_since_without_prose(tmp_path: Path) -> None:
    """The facts hold a sha that `retro security --since` accepts as it is."""
    w = head_world(tmp_path / "w")
    repo = Repo(tmp_path / "repo")
    base = repo.commit({"README.md": "base\n"}, D1)
    repo.commit({"README.md": "next\n"}, D4)
    w.report(
        "2026-11-20.md",
        COLLECT_REPORT.replace("status: complete\n", f"status: complete\nhead: {base}\n", 1),
    )
    proc = w.collect(SINCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    sha = w.facts()["previous_retro"]["head"]
    assert sha == base
    ok(window_run(repo, "--since", sha))


# ---- criterion 4: a write that cannot happen is one clean line -------------------------------


def unpinned_window(base: Path) -> tuple[Repo, str]:
    repo = Repo(base)
    start = repo.commit({"README.md": "base\n"}, D1)
    wf = "name: T\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n      - uses: acme/t@v1\n"
    repo.commit({".github/workflows/t.yml": wf}, D4)
    return repo, start


def unwritable(base: Path, how: str, name: str) -> Path:
    if how == "missing":
        return base / name / "out.json"
    if how == "parent-is-file":
        (base / name).write_text("x", encoding="utf-8")
        return base / name / "out.json"
    target = base / name
    target.mkdir()
    return target


def clean_refusal(r, base: Path, *words: str) -> list[str]:  # type: ignore[no-untyped-def]
    assert r.proc.returncode == 2, (r.proc.stdout, r.proc.stderr)
    out = r.proc.stdout + r.proc.stderr
    assert "Traceback" not in out and 'File "' not in out, out
    for piece in (str(base), base.as_posix(), str(base).replace("\\", "\\\\"), *words):
        assert piece not in out, out
    lines = [x for x in r.proc.stderr.splitlines() if x.strip()]
    assert len(lines) == 1, r.proc.stderr
    return lines


@pytest.mark.parametrize("flag", ["--facts", "--candidates"])
@pytest.mark.parametrize("how", ["missing", "parent-is-file", "target-is-a-directory"])
def test_an_unwritable_output_is_one_clean_line_and_exit_2(
    tmp_path: Path, flag: str, how: str
) -> None:
    repo, start = unpinned_window(tmp_path)
    target = unwritable(tmp_path, how, "nosuchplace")
    r = window_run(repo, "--since", start, flag, str(target))
    clean_refusal(r, tmp_path, "nosuchplace")
    if how == "missing":
        assert not target.parent.exists()  # the directory was not made up


@pytest.mark.parametrize("flag", ["--facts", "--candidates"])
@pytest.mark.parametrize("how", ["missing", "parent-is-file"])
def test_the_write_failure_line_is_fixed_whatever_the_path(
    tmp_path: Path, flag: str, how: str
) -> None:
    repo, start = unpinned_window(tmp_path)
    lines = []
    for name in ("first_place", "another_place_entirely"):
        r = window_run(repo, "--since", start, flag, str(unwritable(tmp_path, how, name)))
        lines.append(clean_refusal(r, tmp_path, name))
    assert lines[0] == lines[1], lines


def test_both_outputs_unwritable_is_still_one_clean_refusal(tmp_path: Path) -> None:
    repo, start = unpinned_window(tmp_path)
    r = window_run(
        repo, "--since", start,
        "--facts", str(tmp_path / "gone1" / "f.json"),
        "--candidates", str(tmp_path / "gone2" / "c.json"),
    )  # fmt: skip
    clean_refusal(r, tmp_path, "gone1", "gone2")


# ---- a removed submodule does not stop the pass ----------------------------------------------


def with_gitlink(repo: Repo, date: str) -> str:
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{LIB_SHA},vendor/lib")
    repo.git("commit", "-q", "-m", "add the submodule", date=date)
    return repo.git("rev-parse", "HEAD")


def drop_gitlink(repo: Repo, date: str) -> None:
    repo.git("rm", "--cached", "-q", "vendor/lib")


def test_a_gitlink_removed_in_the_window_does_not_stop_the_pass(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "base\n"}, D1)
    since = with_gitlink(repo, D2)
    drop_gitlink(repo, D3)
    repo.git("commit", "-q", "-m", "drop the submodule", date=D3)
    repo.commit({"notes.env": f"K={TOKEN_A}\n"}, D4)
    r = window_run(repo, "--since", since)
    assert r.proc.returncode == 0, r.proc.stderr
    assert "no verdict" not in r.proc.stderr and r.proc.stderr.strip() == ""
    assert [x for x in r.lines if x.startswith("secret notes.env")], r.lines  # the scan went on
    assert_no_value(r, TOKEN_A)


def test_a_gitlink_added_and_removed_in_the_window_does_not_stop_the_pass(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    since = repo.commit({"README.md": "base\n"}, D1)
    with_gitlink(repo, D2)
    drop_gitlink(repo, D3)
    repo.git("commit", "-q", "-m", "drop the submodule", date=D3)
    r = ok(window_run(repo, "--since", since))
    assert "no verdict" not in r.proc.stderr


def test_a_gitlink_turned_into_a_file_does_not_stop_the_pass(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "base\n"}, D1)
    since = with_gitlink(repo, D2)
    drop_gitlink(repo, D3)
    repo.commit({"vendor/lib": "now a plain file\n"}, D3)
    r = ok(window_run(repo, "--since", since))
    assert "no verdict" not in r.proc.stderr


def test_a_gitlink_turned_into_a_directory_does_not_stop_the_pass(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    repo.commit({"README.md": "base\n"}, D1)
    since = with_gitlink(repo, D2)
    drop_gitlink(repo, D3)
    repo.commit({"vendor/lib/readme.txt": "vendored\n"}, D3)
    r = ok(window_run(repo, "--since", since))
    assert "no verdict" not in r.proc.stderr


def test_a_kept_gitlink_still_reports_a_token_shaped_path_as_before(tmp_path: Path) -> None:
    """Control: an added gitlink keeps its #304 behaviour (path redacted, never the value)."""
    repo = Repo(tmp_path)
    since = repo.commit({"README.md": "base\n"}, D1)
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{LIB_SHA},vendor/{TOKEN_A}")
    repo.git("commit", "-q", "-m", "add", date=D2)
    r = ok(window_run(repo, "--since", since))
    assert "secret redacted-path github-token" in r.lines, r.lines
    assert_no_value(r, TOKEN_A)


# ---- `--facts` merge: refused actions, one operator table, retro-facts.md --------------------

METRIC = "security.counts.unpinned_action"


def facts_with(verify_by: dict[str, object]) -> dict[str, object]:
    return {
        "repo": "Shashkist/factory",
        "since": "2026-11-01",
        "previous_retro": {
            "report": "2026-11-20.md",
            "actions": [
                {"issue": 60, "repo": "Shashkist/factory", "state": "open", "verify_by": verify_by}
            ],
        },
    }


BROKEN = {
    "no-op": {"metric": METRIC, "value": 0, "current": None, "met": None},
    "no-value": {"metric": METRIC, "op": "==", "current": None, "met": None},
    "unknown-op": {"metric": METRIC, "op": "=~", "value": 0, "current": None, "met": None},
    "word-op": {"metric": METRIC, "op": "equals", "value": 0, "current": None, "met": None},
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_a_security_action_without_op_or_value_is_refused_with_one_line(
    tmp_path: Path, name: str
) -> None:
    repo, start = unpinned_window(tmp_path)
    facts = tmp_path / "retro-facts.json"
    facts.write_text(json.dumps(facts_with(BROKEN[name]), indent=2) + "\n", encoding="utf-8")
    before = facts.read_bytes()
    r = window_run(repo, "--since", start, "--facts", str(facts))
    clean_refusal(r, tmp_path)
    assert facts.read_bytes() == before  # nothing half merged


def test_a_broken_action_beside_a_good_one_still_refuses_the_whole_merge(tmp_path: Path) -> None:
    repo, start = unpinned_window(tmp_path)
    data = facts_with(BROKEN["no-op"])
    good = {"metric": METRIC, "op": "==", "value": 0, "current": None, "met": None}
    data["previous_retro"]["actions"].insert(  # type: ignore[index]
        0, {"issue": 59, "repo": "Shashkist/factory", "state": "open", "verify_by": good}
    )
    facts = tmp_path / "retro-facts.json"
    facts.write_text(json.dumps(data), encoding="utf-8")
    before = facts.read_bytes()
    clean_refusal(window_run(repo, "--since", start, "--facts", str(facts)), tmp_path)
    assert facts.read_bytes() == before


def test_a_broken_action_of_another_metric_is_left_alone(tmp_path: Path) -> None:
    """Control: only the security metrics are re-judged, so only they can be refused."""
    repo, start = unpinned_window(tmp_path)
    other = {"metric": "ci.runs", "value": 0, "current": 7, "met": True}  # no op: not re-judged
    facts = tmp_path / "retro-facts.json"
    facts.write_text(json.dumps(facts_with(other)), encoding="utf-8")
    ok(window_run(repo, "--since", start, "--facts", str(facts)))
    data = json.loads(facts.read_text(encoding="utf-8"))
    assert data["previous_retro"]["actions"][0]["verify_by"] == other
    assert data["security"]["counts"]["unpinned_action"] == 1


@pytest.mark.parametrize(
    ("op", "met"),
    [("<", False), ("<=", True), (">", False), (">=", True), ("==", True), ("!=", False)],
)
def test_every_operator_of_retro_collect_judges_the_merged_count(
    tmp_path: Path, op: str, met: bool
) -> None:
    repo, start = unpinned_window(tmp_path)
    repo.commit({".github/workflows/u.yml": WORKFLOW_TWO}, D5)
    verify = {"metric": METRIC, "op": op, "value": 2, "current": None, "met": None}
    facts = tmp_path / "retro-facts.json"
    facts.write_text(json.dumps(facts_with(verify)), encoding="utf-8")
    ok(window_run(repo, "--since", start, "--facts", str(facts)))
    data = json.loads(facts.read_text(encoding="utf-8"))
    v = data["previous_retro"]["actions"][0]["verify_by"]
    assert data["security"]["counts"]["unpinned_action"] == 2
    assert v["current"] == 2 and v["met"] is met, v


WORKFLOW_TWO = (
    "name: U\non: push\njobs:\n  u:\n    runs-on: x\n    steps:\n      - uses: acme/u@v1\n"
)


def collected(base: Path) -> World:
    w = full_world(base)
    w.report("2026-11-20.md", SECURITY_REPORT)
    proc = w.collect(SINCE)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return w


KEYS = (
    "secret",
    "workflow_permissions",
    "unpinned_action",
    "pull_request_target",
    "new_secret_ref",
    "dependency",
)


def md_row(text: str, key: str, value: int) -> list[str]:
    rx = re.compile(rf"^\|\s*security\.counts\.{key}\s*\|\s*{value}\s*\|\s*$", re.M)
    return rx.findall(text)


def test_retro_facts_md_shows_the_merged_security_counts(tmp_path: Path) -> None:
    w = collected(tmp_path / "w")
    md = w.out / "retro-facts.md"
    before = md.read_text(encoding="utf-8")
    assert "security.counts" not in before
    repo, start = unpinned_window(tmp_path / "repo")
    ok(window_run(repo, "--since", start, "--facts", str(w.out / "retro-facts.json")))
    after = md.read_text(encoding="utf-8")
    assert len(md_row(after, "unpinned_action", 1)) == 1, after
    for key in KEYS:
        if key != "unpinned_action":
            assert len(md_row(after, key, 0)) == 1, (key, after)
    for line in before.splitlines():
        assert line in after.splitlines(), line  # the other rows are kept
    ok(window_run(repo, "--since", start, "--facts", str(w.out / "retro-facts.json")))
    again = md.read_text(encoding="utf-8")
    assert again == after  # a second run adds no row twice


def test_the_merge_into_a_facts_file_with_no_table_beside_it_still_works(tmp_path: Path) -> None:
    repo, start = unpinned_window(tmp_path / "repo")
    facts = tmp_path / "somewhere" / "retro-facts.json"
    facts.parent.mkdir()
    facts.write_text("{}", encoding="utf-8")
    ok(window_run(repo, "--since", start, "--facts", str(facts)))
    assert json.loads(facts.read_text(encoding="utf-8"))["security"]["counts"]["unpinned_action"]


# ---- role order: security --facts before the report skeleton ---------------------------------


def item1_lines(base: Path, steps: int, merge_first: bool) -> dict[int, str]:
    w = collected(base / "w")
    facts = w.out / "retro-facts.json"
    for n in SECURITY_ISSUES:
        v = action(json.loads(facts.read_text(encoding="utf-8")), n)["verify_by"]
        assert v["current"] is None and v["met"] is None, v  # collect cannot judge them
    repo = Repo(base / "repo")
    start = repo.commit({"README.md": "base\n"}, D1)
    flow = "".join(f"      - uses: acme/tool{n}@v1\n" for n in range(steps))
    wf = f"name: T\non: push\njobs:\n  t:\n    runs-on: x\n    steps:\n{flow}"
    repo.commit({".github/workflows/t.yml": wf} if steps else {"README.md": "next\n"}, D4)
    if merge_first:
        ok(window_run(repo, "--since", start, "--facts", str(facts)))
    e = env({"HOME": str(base), "USERPROFILE": str(base), "PYTHONDONTWRITEBYTECODE": "1"})
    p = subprocess.run(
        [sys.executable, "-m", "factory_tools", "retro", "report", "init",
         "--repo", "Shashkist/factory", "--date", "2026-12-01", "--facts", str(facts),
         "--dry-run"],  # fmt: skip
        cwd=w.cwd,
        env=e,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert p.returncode == 0, p.stderr
    out = {}
    for n in SECURITY_ISSUES:
        found = [x for x in p.stdout.splitlines() if x.startswith(f"- #{n} ")]
        assert len(found) == 1, p.stdout
        out[n] = found[0]
    return out


def test_a_report_written_after_the_merge_says_not_working_for_a_missed_target(
    tmp_path: Path,
) -> None:
    lines = item1_lines(tmp_path, steps=2, merge_first=True)
    assert lines[60].endswith(": not working"), lines[60]  # unpinned_action == 0 is missed
    assert lines[61].endswith(": working"), lines[61]  # secret < 1 holds
    assert not any(x.endswith("unknown") for x in lines.values()), lines


def test_a_report_written_after_the_merge_says_working_for_a_met_target(tmp_path: Path) -> None:
    lines = item1_lines(tmp_path, steps=0, merge_first=True)
    assert lines[60].endswith(": working") and lines[61].endswith(": working"), lines


def test_a_report_written_before_the_merge_says_unknown_which_is_why_the_order_matters(
    tmp_path: Path,
) -> None:
    lines = item1_lines(tmp_path, steps=2, merge_first=False)
    assert lines[60].endswith(": unknown") and lines[61].endswith(": unknown"), lines


# ---- docs ------------------------------------------------------------------------------------

TOOLS = ROOT / "docs" / "tools.md"
MODULE = ROOT / "src" / "factory_tools" / "retro_security.py"
AGENT = ROOT / "plugin" / "agents" / "retro.md"
SKILL = ROOT / "plugin" / "skills" / "retro" / "SKILL.md"
OC_AGENT = ROOT / "plugin" / "opencode" / ".opencode" / "agents" / "retro.md"
OC_SKILL = ROOT / "plugin" / "opencode" / ".opencode" / "skills" / "retro" / "SKILL.md"
ROLE_FILES = [pytest.param(p, id=p.parent.parent.name + "-" + p.parent.name) for p in
              (AGENT, SKILL, OC_AGENT, OC_SKILL)]  # fmt: skip
AGENT_FILES = [pytest.param(p, id=p.parent.parent.name) for p in (AGENT, OC_AGENT)]


def squash(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert not [c for c in text if ord(c) < 32 and c not in "\n\t"], "control byte"
    return " ".join(text.split())


def security_section() -> str:
    text = TOOLS.read_text(encoding="utf-8")
    start = text.index("### `factory-tools retro security`")
    end = text.index("\n## ", start)
    return " ".join(text[start:end].split())


def test_tools_md_no_longer_says_offline_and_read_only_beside_the_files_it_writes() -> None:
    section = security_section()
    assert "Offline and read-only" not in section
    assert "--facts" in section and "--candidates" in section and "writes" in section


def test_tools_md_says_the_counts_are_distinct_finding_lines() -> None:
    section = security_section()
    assert re.search(r"\bdistinct\b[^.;]{0,80}\bfinding lines?\b", section) or re.search(
        r"\bfinding lines?\b[^.;]{0,60}\bdistinct\b", section
    ), section[:1500]


def test_tools_md_says_retro_facts_md_shows_the_security_counts() -> None:
    assert "retro-facts.md" in security_section()


def test_the_module_docstring_no_longer_says_it_writes_no_file() -> None:
    doc = ast.get_docstring(ast.parse(MODULE.read_text(encoding="utf-8"))) or ""
    flat = " ".join(doc.lower().split())
    assert flat, "no module docstring"
    assert "writes no file" not in flat and "no file is written" not in flat, flat
    assert "--facts" in flat or "--candidates" in flat, flat  # it says when a file is written


@pytest.mark.parametrize("path", ROLE_FILES)
def test_a_dry_run_claim_of_no_file_names_the_security_commands_files(path: Path) -> None:
    sentences = re.split(r"(?<=[.;])\s+", squash(path))
    flat = [s for s in sentences if re.search(r"dry[- ]run", s) and re.search(r"\bno file\b", s)]
    for s in flat:  # a sentence that says "no file" about a dry run has to name the exception
        assert re.search(r"security|retro-facts\.json|candidates", s), s
    naming = [
        s for s in sentences
        if re.search(r"dry[- ]run", s) and re.search(r"retro security|security command", s)
        and re.search(r"\bwrit(e|es|ten)\b", s) and re.search(r"retro-facts\.json|candidates", s)
    ]  # fmt: skip
    assert naming, "no sentence says a dry run still has the security command write its files"


@pytest.mark.parametrize("path", AGENT_FILES)
def test_the_audit_file_is_made_before_the_step_1_security_call(path: Path) -> None:
    text = squash(path)
    assert "pip-audit -f json -o" in text
    assert text.index("pip-audit -f json -o") < text.index("retro security"), (
        "the --audit file is first explained after the first retro security call"
    )


@pytest.mark.parametrize("path", AGENT_FILES)
def test_the_security_command_comes_before_the_report_skeleton_in_step_1(path: Path) -> None:
    step = next(x for x in path.read_text(encoding="utf-8").splitlines()
                if x.startswith("1. If the newest report"))  # fmt: skip
    assert step.index("retro security") < step.index("retro report init")
    assert "--facts" in step[: step.index("retro report init")]


# ---- D164: the tag window ends at HEAD, and the writes are all-or-nothing ---------------------

D_TAG_AFTER_HEAD = "2026-11-22T10:00:00+00:00"  # after c (D4), before d (D5)


def test_a_tag_made_after_the_last_commit_is_reported_once_by_the_next_retro(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    _, b, c = three_commits(repo)
    repo.git("tag", "-a", "late", "-m", f"cut {TOKEN_A}", c, date=D_TAG_AFTER_HEAD)
    first = ok(window_run(repo, "--since", b))  # head is c, the tag is dated after it
    assert tag_findings(first) == [], first.lines
    assert_no_value(first, TOKEN_A)
    repo.commit({"README.md": "d\n"}, D5)  # the next window ends after the tag
    second = ok(window_run(repo, "--since", c))
    assert len(tag_findings(second)) == 1, second.lines
    assert_no_value(second, TOKEN_A)


def test_a_tag_dated_at_the_head_commit_is_in_that_window_and_not_the_next(
    tmp_path: Path,
) -> None:
    repo = Repo(tmp_path)
    _, b, c = three_commits(repo)
    repo.git("tag", "-a", "edge", "-m", f"cut {TOKEN_B}", c, date=D4)  # D4 is c's committer time
    first = ok(window_run(repo, "--since", b))
    assert len(tag_findings(first)) == 1, first.lines
    repo.commit({"README.md": "d\n"}, D5)
    second = ok(window_run(repo, "--since", c))
    assert tag_findings(second) == [], second.lines
    assert_no_value(first, TOKEN_B)
    assert_no_value(second, TOKEN_B)


def test_a_failing_candidates_target_leaves_the_facts_files_unchanged(tmp_path: Path) -> None:
    repo, start = unpinned_window(tmp_path / "repo")
    out = tmp_path / "out"
    out.mkdir()
    facts = out / "retro-facts.json"
    md = out / "retro-facts.md"
    good = {"metric": METRIC, "op": "==", "value": 0, "current": None, "met": None}
    facts.write_text(json.dumps(facts_with(good), indent=2) + "\n", encoding="utf-8")
    md.write_text("# Retro facts\n\n| metric | value |\n|---|---|\n| ci.runs | 7 |\n", "utf-8")
    facts_before, md_before = facts.read_bytes(), md.read_bytes()
    tree_before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    missing = tmp_path / "no-such-dir" / "c.json"
    r = window_run(
        repo, "--since", start, "--facts", str(facts), "--candidates", str(missing)
    )
    clean_refusal(r, tmp_path, "no-such-dir")
    assert facts.read_bytes() == facts_before  # the merge was not written
    assert md.read_bytes() == md_before
    tree_after = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    assert tree_after == tree_before  # no file or directory was created
