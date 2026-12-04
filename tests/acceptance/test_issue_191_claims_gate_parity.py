"""Issue #191: claims and merge gate parity with the retired scripts of Learning Factory.

Observable behaviour only: the `factory-tools` command line (run as `python -m factory_tools`)
against the fake `gh` of the claims exam (fake_gh_claims.py, through the World of the #12 exam)
and of the merge gate exam (fake_gh_merge_gate.py, through the Gate of merge_gate_world.py).
The cases are ported from LF's retired exams: #592 and #595 (claims on parked and reviewed
issues, unpark), #674 (newest run of a check) and #611 (more commits than the listing returns).

Contract pinned here (the choices the issue leaves open):

1. Claim visibility. `stale` and `status` read, besides `status:in-progress` and the issues
   updated in the last 15 minutes, the open issues labelled in-review, needs-owner or blocked.
   The label names come from the `labels` mapping of the profile, keys `in-progress`,
   `in-review`, `needs-owner`, `blocked` and `ready`; defaults `status:in-progress`,
   `status:in-review`, `status:needs-owner`, `status:blocked`, `status:ready`. `stale` and
   `status` take `--profile PATH` (default `.factory/factory.yaml` of the working directory,
   as `pick` does; a missing file means the defaults).
2. Newest run. Check runs are grouped by (`workflowName`, check name; a commit status by
   `context`); the newest is the one with the greatest `startedAt` (`completedAt` when there is
   no `startedAt`); only the newest of a group is judged. Equal, missing or half-missing
   timestamps cannot prove which run is later and hold.
3. Commit count. The gate reads the number of commits the PR has with `gh api
   repos/<owner>/<repo>/pulls/<n>` (JSON object, field `commits`). When it is greater than the
   number of commits `pr view` lists, or cannot be read, the gate holds with one `HOLD:` line
   that contains the word `commit` and the PR's commit count.
4. Unpark: `factory-tools unpark <n> --session <s> [--repo <r>] [--profile PATH] [--force]`.
   It releases every live claim of the issue (the comment names the branch, `un-parked; continue
   branch <branch>`, or `(no branch recorded)`) BEFORE it relabels, prints a line naming the
   branch, and relabels a needs-owner or blocked issue to ready (both parked labels removed,
   nothing else touched, no `in-progress` added). An issue that is not parked is refused with a
   line containing `not parked`, exit 1, nothing written. Another session's fresh claim is
   refused (exit 1, the holder named, nothing written) unless `--force`. Without a live claim it
   only relabels and says `no claim`. The branch stays reserved: a `claim` of another branch
   after an unpark is refused (the branch named, nothing written) unless `--steal --reason`.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import SRC
from merge_gate_world import (
    CODE_FILE,
    EXAM_GATE,
    HEAD,
    Gate,
    check,
    ci_run,
    code_commits,
    status_context,
)
from test_issue_12_claims import FACTORY, LF, World, claim_body, iso, status_rows

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from factory_tools import claims  # noqa: E402

BRANCH = "f/9-parked-work"
OLD = 300  # minutes since the last heartbeat: far past the 90 minute stale age
FRESH = 10


# ---------------------------------------------------------------------------------------------
# claims world
# ---------------------------------------------------------------------------------------------


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def comment(world: World, body: str) -> dict[str, Any]:
    s = world.state()
    cid = s["next_id"]
    s["next_id"] += 1
    world.state_path.write_text(json.dumps(s), encoding="utf-8")
    return {
        "id": cid,
        "body": body,
        "url": "https://github.com/o/r/issues/9#issuecomment-" + str(cid),
    }


def claim_of(session: str = "lf-old", branch: str | None = BRANCH, heartbeat: float = OLD) -> str:
    if branch is not None:
        return claim_body(session, branch, heartbeat)
    payload = {
        "session": session,
        "worktree": "",
        "claimed": iso(heartbeat + 5),
        "heartbeat": iso(heartbeat),
        "step": "working",
    }
    return claims.MARKER + "\n" + json.dumps(payload) + "\n" + claims.END + "\nClaimed"


def put(
    world: World,
    labels: list[str],
    bodies: list[str] | None = None,
    repo: str = FACTORY,
    number: int = 9,
    updated: float = OLD,
) -> None:
    """Issue `number` of `repo`, last updated `updated` minutes ago, with these claim comments."""
    items = [comment(world, b) for b in (bodies if bodies is not None else [claim_of()])]
    s = world.state()
    s["repos"][repo]["issues"][str(number)] = {
        "title": "Issue " + str(number),
        "labels": list(labels),
        "comments": items,
        "updatedAt": iso(updated),
    }
    world.state_path.write_text(json.dumps(s), encoding="utf-8")


def issue(world: World, repo: str = FACTORY, number: int = 9) -> dict[str, Any]:
    out: dict[str, Any] = world.state()["repos"][repo]["issues"][str(number)]
    return out


def labels_of(world: World, repo: str = FACTORY) -> set[str]:
    return set(issue(world, repo)["labels"])


def profile_file(world: World, names: dict[str, str]) -> str:
    """A profile whose `labels` rename the given keys; returns the path."""
    path = world.cwd / "renamed-profile.yaml"
    lines = ['methodology: "0.1"', "labels:"] + [f'  {k}: "{v}"' for k, v in names.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def parsed_claims(world: World, repo: str = FACTORY) -> list[tuple[dict[str, Any], str]]:
    out = []
    for c in issue(world, repo)["comments"]:
        parsed = claims.parse_claim(c["body"])
        if parsed is not None:
            out.append((parsed, c["body"]))
    return out


def live_claims(world: World, repo: str = FACTORY) -> list[dict[str, Any]]:
    return [c for c, _ in parsed_claims(world, repo) if "released" not in c]


def released_bodies(world: World, repo: str = FACTORY) -> list[str]:
    return [body for c, body in parsed_claims(world, repo) if "released" in c]


def write_calls(world: World) -> list[list[str]]:
    out = []
    for argv in world.state()["calls"]:
        if argv[:2] in (["issue", "edit"], ["issue", "comment"]) or argv[:1] == ["api"]:
            out.append(argv)
    return out


# ---------------------------------------------------------------------------------------------
# item 1: claims on in-review, needs-owner and blocked issues (LF #592, #595)
# ---------------------------------------------------------------------------------------------

PARKED = ["status:needs-owner", "status:blocked"]
HIDING = ["status:in-review", *PARKED]


@pytest.mark.parametrize("label", ["status:in-progress", *HIDING])
def test_stale_names_a_quiet_claim_on_an_issue_with_this_label(world: World, label: str) -> None:
    # Kills: reading only status:in-progress (the current behaviour), or one of the three
    # labels missing from the list.
    put(world, [label, "type:bug"])
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert "#9 Issue 9" in r.stdout and "lf-old" in r.stdout and BRANCH in r.stdout


@pytest.mark.parametrize("label", HIDING)
def test_stale_does_not_name_a_fresh_claim_on_an_issue_with_this_label(
    world: World, label: str
) -> None:
    # Kills: listing every claim on these labels whatever its heartbeat.
    put(world, [label], [claim_of(heartbeat=5)])
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert "#9" not in r.stdout and "lf-old" not in r.stdout


@pytest.mark.parametrize("label", HIDING)
def test_stale_does_not_name_a_released_claim_on_an_issue_with_this_label(
    world: World, label: str
) -> None:
    # Kills: treating a retraction comment as a claim.
    put(world, [label], [claims.retraction("lf-old", "shipped")])
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert "#9" not in r.stdout


@pytest.mark.parametrize("label", HIDING)
def test_status_shows_a_claim_on_an_issue_with_this_label(world: World, label: str) -> None:
    put(world, [label])
    r = world.run("status", "--json", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert [(x["repo"], x["number"]) for x in status_rows(r.stdout)] == [(FACTORY, 9)]


def test_a_quiet_claim_in_another_repository_on_an_in_review_issue_is_named_with_it(
    world: World,
) -> None:
    # Kills: handling the labels only for the default repository of the checkout.
    put(world, ["status:in-review"], repo=LF)
    r = world.run("stale", "--repo", LF)
    assert r.returncode == 0, r.stderr
    assert "#9 Issue 9" in r.stdout and LF in r.stdout and BRANCH in r.stdout


def test_an_old_issue_with_another_label_and_a_claim_stays_out(world: World) -> None:
    # Kills: reading the claims of every open issue (unbounded reads, LF #592).
    put(world, ["type:bug"])
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert "#9" not in r.stdout


def test_an_issue_with_two_listed_labels_is_named_once(world: World) -> None:
    # Kills: a union of the label queries that is not deduplicated by issue number.
    put(world, ["status:in-progress", "status:in-review"])
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert len(re.findall(r"^#9 Issue 9$", r.stdout, re.MULTILINE)) == 1, r.stdout


def test_an_old_claim_on_a_ready_issue_is_not_listed_by_label(world: World) -> None:
    # The gap unpark closes (LF #595): no listed label, nothing recent, so the claim is not read.
    put(world, ["status:ready"])
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert "#9" not in r.stdout


RENAMES = {
    "in-progress": "wip",
    "in-review": "in-review-x",
    "needs-owner": "parked",
    "blocked": "stuck",
    "ready": "go",
}


@pytest.mark.parametrize("label", ["wip", "in-review-x", "parked", "stuck"])
def test_a_profile_that_renames_the_labels_decides_which_issues_are_read(
    world: World, label: str
) -> None:
    # Kills: hard-coded status:* names.
    put(world, [label])
    r = world.run("stale", "--repo", FACTORY, "--profile", profile_file(world, RENAMES))
    assert r.returncode == 0, r.stderr
    assert "#9 Issue 9" in r.stdout and "lf-old" in r.stdout


@pytest.mark.parametrize("label", ["status:in-review", *PARKED])
def test_a_default_name_is_not_special_once_the_profile_renamed_it(
    world: World, label: str
) -> None:
    # Kills: reading both the profile's names and the hard-coded defaults.
    put(world, [label])
    r = world.run("stale", "--repo", FACTORY, "--profile", profile_file(world, RENAMES))
    assert r.returncode == 0, r.stderr
    assert "#9" not in r.stdout


LF_SHAPE = """methodology: "0.1"
labels:
  ready: "status:ready"
  in-progress: "status:in-progress"
  in-review: "review-x"
  needs-owner: "status:needs-owner"
  blocked: "status:blocked"
"""


def test_a_profile_of_the_learning_factory_shape_is_honoured_by_stale_and_unpark(
    world: World,
) -> None:
    # Kills: reading other key spellings (in_review) than the Factory's hyphenated names.
    path = world.cwd / "lf-shape.yaml"
    path.write_text(LF_SHAPE, encoding="utf-8")
    put(world, ["review-x"])
    r = world.run("stale", "--repo", FACTORY, "--profile", str(path))
    assert r.returncode == 0, r.stderr
    assert "#9 Issue 9" in r.stdout and "lf-old" in r.stdout
    put(world, ["status:needs-owner", "review-x"])
    done = unpark(world, "--profile", str(path))
    assert done.returncode == 0, done.stdout + done.stderr
    assert labels_of(world) == {"status:ready", "review-x"}
    assert live_claims(world) == []


def test_the_profile_of_the_working_directory_is_the_default(world: World) -> None:
    # Kills: honouring --profile only; the default is .factory/factory.yaml of the cwd (as pick).
    put(world, ["parked"])
    (world.cwd / ".factory").mkdir()
    named = Path(profile_file(world, RENAMES))
    (world.cwd / ".factory" / "factory.yaml").write_text(
        named.read_text(encoding="utf-8"), encoding="utf-8"
    )
    r = world.run("stale", "--repo", FACTORY)
    assert r.returncode == 0, r.stderr
    assert "#9 Issue 9" in r.stdout


# ---------------------------------------------------------------------------------------------
# item 4: unpark (LF #595, round 1)
# ---------------------------------------------------------------------------------------------


def unpark(world: World, *extra: str, session: str = "lf-new") -> Any:
    return world.run("unpark", "9", "--session", session, "--repo", FACTORY, *extra)


def claim(world: World, branch: str, *extra: str, session: str = "lf-next") -> Any:
    return world.run(
        "claim", "9", "--session", session, "--branch", branch, "--repo", FACTORY, *extra
    )


def test_the_command_is_listed_and_takes_session_and_repo(world: World) -> None:
    listing = world.run("--help")
    assert listing.returncode == 0 and "unpark" in listing.stdout
    r = world.run("unpark", "--help")
    assert r.returncode == 0, r.stderr
    for word in ("--session", "--repo", "--profile", "--force"):
        assert word in r.stdout


@pytest.mark.parametrize("parked", PARKED)
def test_unpark_releases_the_claim_names_the_branch_and_relabels_to_ready(
    world: World, parked: str
) -> None:
    # Kills: no release, no branch in the output, the branch missing from the released
    # comment, no relabel, a relabel that drops or adds other labels (in-progress).
    put(world, [parked, "type:bug", "priority:p2"])
    r = unpark(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert BRANCH in r.stdout
    assert live_claims(world) == []
    released = released_bodies(world)
    assert len(released) == 1 and BRANCH in released[0]
    assert labels_of(world) == {"status:ready", "type:bug", "priority:p2"}


def test_unpark_removes_both_parked_labels_when_an_issue_has_both(world: World) -> None:
    # Kills: removing only the first parked label found.
    put(world, PARKED)
    assert unpark(world).returncode == 0
    assert labels_of(world) == {"status:ready"}


def test_unpark_uses_the_label_names_of_the_profile(world: World) -> None:
    # Kills: hard-coded status:* names in unpark.
    put(world, ["parked", "type:bug"])
    r = unpark(world, "--profile", profile_file(world, RENAMES))
    assert r.returncode == 0, r.stdout + r.stderr
    assert labels_of(world) == {"go", "type:bug"}
    assert live_claims(world) == []


def test_a_default_parked_label_is_not_parked_under_a_profile_that_renamed_it(
    world: World,
) -> None:
    # Kills: accepting the default names next to the profile's.
    put(world, ["status:needs-owner"])
    before = issue(world)
    r = unpark(world, "--profile", profile_file(world, RENAMES))
    assert r.returncode != 0
    assert issue(world) == before


@pytest.mark.parametrize(
    "labels",
    [["status:ready"], ["status:in-progress", "type:bug"], ["status:in-review"], []],
)
def test_unpark_refuses_an_issue_that_is_not_parked_and_writes_nothing(
    world: World, labels: list[str]
) -> None:
    # Kills: relabelling to ready whatever the issue says (it would release a live claim and
    # put an in-review issue back in the pool).
    put(world, labels, [claim_of(heartbeat=FRESH)])
    before = issue(world)
    r = unpark(world, session="lf-old")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "not parked" in (r.stdout + r.stderr).lower()
    assert issue(world) == before
    assert write_calls(world) == []


def test_unpark_without_a_claim_only_relabels_and_says_so(world: World) -> None:
    # Kills: failing, or inventing a release comment, when nobody holds the issue.
    put(world, ["status:needs-owner"], ["just a comment"])
    r = unpark(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no claim" in r.stdout.lower()
    assert labels_of(world) == {"status:ready"}
    assert [c["body"] for c in issue(world)["comments"]] == ["just a comment"]


def test_unpark_of_an_already_released_claim_only_relabels(world: World) -> None:
    # Kills: rewriting a retraction that is already there.
    done = claims.retraction("lf-old", "shipped")
    put(world, ["status:blocked"], [done])
    r = unpark(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert labels_of(world) == {"status:ready"}
    assert [c["body"] for c in issue(world)["comments"]] == [done]


def test_unpark_releases_every_live_claim(world: World) -> None:
    # Kills: releasing only the first claim comment found (two sessions can both write one).
    put(world, ["status:blocked"], [claim_of("lf-old", BRANCH), claim_of("lf-two", "f/9-second")])
    r = unpark(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert live_claims(world) == []
    text = "\n".join(released_bodies(world))
    assert BRANCH in text and "f/9-second" in text


def test_unpark_of_a_claim_without_a_branch_says_no_branch_recorded(world: World) -> None:
    # Kills: crashing on, or printing `None` for, a claim written without a branch.
    put(world, ["status:needs-owner"], [claim_of(branch=None)])
    r = unpark(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no branch recorded" in "\n".join(released_bodies(world)).lower()
    assert "None" not in r.stdout


def test_unpark_writes_the_release_before_the_relabel(world: World) -> None:
    # Kills: relabelling first (a failure in between would put a claimed issue back in the pool).
    put(world, ["status:needs-owner"])
    assert unpark(world).returncode == 0
    kinds = ["edit" if argv[:2] == ["issue", "edit"] else "release" for argv in write_calls(world)]
    assert kinds and kinds[0] == "release" and kinds[-1] == "edit", kinds


def test_unpark_acts_on_the_repository_named_and_on_no_other(world: World) -> None:
    # Kills: ignoring --repo (the same number exists in both repositories).
    put(world, ["status:needs-owner"], repo=FACTORY)
    put(world, ["status:needs-owner"], repo=LF)
    before = issue(world, FACTORY)
    r = world.run("unpark", "9", "--session", "lf-new", "--repo", LF)
    assert r.returncode == 0, r.stdout + r.stderr
    assert labels_of(world, LF) == {"status:ready"} and live_claims(world, LF) == []
    assert issue(world, FACTORY) == before


def test_unpark_of_anothers_fresh_claim_is_refused_naming_the_holder(world: World) -> None:
    # Kills: releasing a claim whose session is alive (two sessions on one branch).
    put(world, ["status:needs-owner"], [claim_of(heartbeat=FRESH)])
    before = issue(world)
    r = unpark(world)
    assert r.returncode == 1
    assert "lf-old" in r.stdout + r.stderr
    assert issue(world) == before


def test_unpark_of_anothers_fresh_claim_with_force_releases_it(world: World) -> None:
    # Kills: a --force that is accepted and ignored.
    put(world, ["status:needs-owner"], [claim_of(heartbeat=FRESH)])
    r = unpark(world, "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    assert live_claims(world) == [] and labels_of(world) == {"status:ready"}


def test_unpark_of_ones_own_fresh_claim_needs_no_force(world: World) -> None:
    # Kills: demanding --force from the holder itself.
    put(world, ["status:needs-owner"], [claim_of("lf-new", heartbeat=FRESH)])
    r = unpark(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert live_claims(world) == []


# the branch stays reserved for the next claim (issue comment, from LF #595 round 1)


def test_a_claim_of_another_branch_after_an_unpark_is_refused_naming_the_branch(
    world: World,
) -> None:
    # Kills: forgetting the branch the unpark named (work would start again from nothing).
    put(world, ["status:needs-owner"])
    assert unpark(world).returncode == 0
    before = issue(world)
    r = claim(world, "f/9-other")
    assert r.returncode != 0
    assert BRANCH in r.stdout + r.stderr
    assert issue(world) == before


def test_a_claim_of_the_branch_the_unpark_named_is_taken(world: World) -> None:
    # Kills: a reservation that refuses every claim.
    put(world, ["status:needs-owner"])
    assert unpark(world).returncode == 0
    r = claim(world, BRANCH)
    assert r.returncode == 0, r.stdout + r.stderr
    live = live_claims(world)
    assert [(c["session"], c["branch"]) for c in live] == [("lf-next", BRANCH)]
    assert "status:in-progress" in labels_of(world)


def test_a_steal_with_a_reason_overrides_the_reserved_branch(world: World) -> None:
    # Kills: a reservation that --steal cannot lift.
    put(world, ["status:needs-owner"])
    assert unpark(world).returncode == 0
    r = claim(world, "f/9-other", "--steal", "--reason", "the branch is unusable")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["branch"] for c in live_claims(world)] == ["f/9-other"]


def test_a_claim_after_an_ordinary_release_is_not_reserved(world: World) -> None:
    # Kills: reserving the branch of every release, not only of an unpark.
    put(world, ["status:in-progress"], [claim_of("lf-old", BRANCH, heartbeat=FRESH)])
    done = world.run(
        "release", "9", "--session", "lf-old", "--repo", FACTORY, "--reason", "shipped"
    )
    assert done.returncode == 0, done.stdout + done.stderr
    r = claim(world, "f/9-other")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [c["branch"] for c in live_claims(world)] == ["f/9-other"]


# ---------------------------------------------------------------------------------------------
# merge gate world
# ---------------------------------------------------------------------------------------------

T1, T2, T3 = "2026-11-27T10:00:00Z", "2026-11-27T10:10:00Z", "2026-11-27T10:20:00Z"
ZERO = "0001-01-01T00:00:00Z"  # completedAt gh prints for a run that is still going


@pytest.fixture
def make(tmp_path: Path):
    def build(**over: Any) -> Gate:
        return Gate(tmp_path, **over)

    return build


def run_of(
    name: str,
    conclusion: str = "SUCCESS",
    start: str | None = None,
    end: str | None = None,
    workflow: str | None = None,
    status: str = "COMPLETED",
) -> dict[str, str]:
    c = check(name, conclusion, status)
    if workflow:
        c["workflowName"] = workflow
    if start:
        c["startedAt"] = start
    if end:
        c["completedAt"] = end
    return c


def context_of(name: str, state: str, start: str | None = None) -> dict[str, str]:
    c = status_context(name, state)
    if start:
        c["startedAt"] = start
    return c


def judged(make: Any, *rollup: dict[str, str], integrity: bool = True) -> tuple[int, list[str]]:
    """The gate on a PR whose checks are these runs (plus exam-integrity, as the default world)."""
    checks = ([check("exam-integrity")] if integrity else []) + list(rollup)
    return make(statusCheckRollup=checks).run()


def merged(result: tuple[int, list[str]]) -> None:
    assert result == (0, ["MERGE"]), result


def held_naming(result: tuple[int, list[str]], name: str) -> None:
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    assert [ln for ln in lines if ln.startswith("HOLD: ") and name in ln], result


# ---------------------------------------------------------------------------------------------
# item 2: only the newest run of a check is judged (LF #674)
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("old", ["FAILURE", "CANCELLED", "TIMED_OUT"])
@pytest.mark.parametrize("reverse", [False, True])
def test_an_old_run_that_did_not_pass_before_a_newer_success_merges(
    make: Any, old: str, reverse: bool
) -> None:
    # Kills: judging every run (the current behaviour); and a "newest" taken from the order of
    # the rollup instead of the timestamps (reverse).
    pair = [run_of("unit", old, T1, T1), run_of("unit", "SUCCESS", T2, T2)]
    merged(judged(make, *(pair[::-1] if reverse else pair)))


@pytest.mark.parametrize("new", ["FAILURE", "CANCELLED", "TIMED_OUT"])
@pytest.mark.parametrize("reverse", [False, True])
def test_an_old_success_before_a_newer_run_that_did_not_pass_holds_naming_the_check(
    make: Any, new: str, reverse: bool
) -> None:
    # Kills: "any success wins" and "first run in the rollup wins".
    pair = [run_of("unit", "SUCCESS", T1, T1), run_of("unit", new, T2, T2)]
    held_naming(judged(make, *(pair[::-1] if reverse else pair)), "unit")


def test_an_old_success_before_a_newer_pending_run_holds(make: Any) -> None:
    # Kills: dropping a running check because an older run was green.
    rollup = [run_of("unit", "SUCCESS", T1, T1), run_of("unit", "", T2, ZERO, status="IN_PROGRESS")]
    held_naming(judged(make, *rollup), "unit")


def test_of_three_runs_only_the_newest_is_judged(make: Any) -> None:
    # Kills: judging only the first or only the last two runs.
    merged(
        judged(
            make,
            run_of("unit", "SUCCESS", T1, T1),
            run_of("unit", "FAILURE", T2, T2),
            run_of("unit", "SUCCESS", T3, T3),
        )
    )


def test_the_newest_run_is_found_by_completed_at_when_there_is_no_start(make: Any) -> None:
    # Kills: reading startedAt only.
    merged(judged(make, run_of("unit", "CANCELLED", None, T1), run_of("unit", "SUCCESS", None, T2)))


@pytest.mark.parametrize("reverse", [False, True])
def test_two_runs_without_timestamps_hold(make: Any, reverse: bool) -> None:
    # Kills: guessing the latest from the order when no timestamp proves it (fail closed).
    pair = [run_of("unit", "CANCELLED"), run_of("unit", "SUCCESS")]
    held_naming(judged(make, *(pair[::-1] if reverse else pair)), "unit")


@pytest.mark.parametrize("reverse", [False, True])
def test_two_runs_with_equal_timestamps_hold(make: Any, reverse: bool) -> None:
    # Kills: breaking a timestamp tie by position.
    pair = [run_of("unit", "CANCELLED", T1, T2), run_of("unit", "SUCCESS", T1, T2)]
    held_naming(judged(make, *(pair[::-1] if reverse else pair)), "unit")


def test_a_run_without_timestamps_next_to_a_stamped_success_holds(make: Any) -> None:
    # Kills: treating a missing timestamp as the oldest.
    held_naming(
        judged(make, run_of("unit", "CANCELLED"), run_of("unit", "SUCCESS", T2, T2)), "unit"
    )


def test_a_different_check_is_not_merged_into_the_same_group(make: Any) -> None:
    # Kills: taking the newest run of the whole rollup instead of per check name.
    held_naming(
        judged(make, run_of("unit", "FAILURE", T1, T1), run_of("lint", "SUCCESS", T3, T3)), "unit"
    )


def test_the_same_name_in_two_workflows_is_judged_separately(make: Any) -> None:
    # Kills: grouping by name alone: a newer success of another workflow hides a failing one.
    held_naming(
        judged(
            make,
            run_of("build", "FAILURE", T1, T1, "ci"),
            run_of("build", "SUCCESS", T3, T3, "other"),
        ),
        "build",
    )


def test_the_same_name_in_two_workflows_each_with_its_own_newest_merges(make: Any) -> None:
    # Kills: grouping by name alone the other way round (a failing newest of another workflow
    # must not be taken for this workflow's).
    merged(
        judged(
            make,
            run_of("build", "CANCELLED", T1, T1, "ci"),
            run_of("build", "SUCCESS", T2, T2, "ci"),
            run_of("build", "FAILURE", T1, T1, "other"),
            run_of("build", "SUCCESS", T3, T3, "other"),
        )
    )


def test_a_commit_status_old_failure_then_new_success_merges(make: Any) -> None:
    merged(
        judged(make, context_of("ci/legacy", "FAILURE", T1), context_of("ci/legacy", "SUCCESS", T2))
    )


def test_a_commit_status_old_success_then_new_failure_holds(make: Any) -> None:
    held_naming(
        judged(
            make, context_of("ci/legacy", "SUCCESS", T1), context_of("ci/legacy", "FAILURE", T2)
        ),
        "ci/legacy",
    )


@pytest.mark.parametrize("state", ["CANCELLED", "FAILURE", "TIMED_OUT", "ACTION_REQUIRED"])
def test_a_single_run_that_did_not_pass_still_holds(make: Any, state: str) -> None:
    # Kills: dropping a check that has one run only (the newest filter must not erase it).
    held_naming(judged(make, run_of("unit", state, T1, T1)), "unit")


def test_the_exam_gate_old_failure_then_new_success_merges(make: Any) -> None:
    merged(judged(make, run_of(EXAM_GATE, "FAILURE", T1, T1), run_of(EXAM_GATE, "SUCCESS", T2, T2)))


@pytest.mark.parametrize("new", ["FAILURE", "SKIPPED"])
def test_the_exam_gate_old_success_then_new_run_that_is_not_success_holds(
    make: Any, new: str
) -> None:
    # Kills: an older green exam gate covering a newer red or skipped one.
    held_naming(
        judged(make, run_of(EXAM_GATE, "SUCCESS", T1, T1), run_of(EXAM_GATE, new, T2, T2)),
        EXAM_GATE,
    )


def test_exam_integrity_old_failure_then_new_success_merges(make: Any) -> None:
    name = "exam-integrity / exam-integrity"
    merged(
        judged(
            make, run_of(name, "FAILURE", T1, T1), run_of(name, "SUCCESS", T2, T2), integrity=False
        )
    )


def test_exam_integrity_old_success_then_new_failure_holds(make: Any) -> None:
    name = "exam-integrity / exam-integrity"
    held_naming(
        judged(
            make, run_of(name, "SUCCESS", T1, T1), run_of(name, "FAILURE", T2, T2), integrity=False
        ),
        "exam-integrity",
    )


# ---------------------------------------------------------------------------------------------
# item 3: more commits than the listing returns (LF #611)
# ---------------------------------------------------------------------------------------------


def listed(make: Any, n: int, count: int | None, **over: Any) -> Gate:
    """A PR whose commit listing has n code commits and whose real commit count is `count`."""
    oids, commits = code_commits(n)
    gh = make(commits=commits)
    gh.files = {o: [CODE_FILE] for o in oids}
    gh.ci_runs = [ci_run(HEAD)]
    gh.commit_count = count
    for k, v in over.items():
        setattr(gh, k, v)
    return gh


def held_for_commits(result: tuple[int, list[str]], count: int) -> None:
    code, lines = result
    assert code == 1 and "MERGE" not in lines, result
    named = [ln for ln in lines if ln.startswith("HOLD: ") and "commit" in ln.lower()]
    assert [ln for ln in named if str(count) in ln], result


def test_a_pr_with_more_commits_than_the_listing_returns_is_held_naming_the_count(
    make: Any,
) -> None:
    # Kills: iterating the capped listing only (the current behaviour); a reason without count.
    held_for_commits(listed(make, 100, 105).run(), 105)


def test_one_commit_past_the_listing_is_held(make: Any) -> None:
    # Kills: a threshold above 101 (count > 100 + slack).
    held_for_commits(listed(make, 100, 101).run(), 101)


def test_a_listing_shorter_than_the_count_is_held_even_when_it_is_not_100(make: Any) -> None:
    # Kills: holding only when the listing sits exactly at the cap of 100.
    held_for_commits(listed(make, 2, 3).run(), 3)


def test_exactly_100_commits_with_a_count_of_100_is_not_held_for_commits(make: Any) -> None:
    # Kills: holding every PR whose listing is full (>= 100).
    merged(listed(make, 100, 100).run())


def test_a_listing_that_matches_the_count_merges(make: Any) -> None:
    # Control: the ordinary PR still merges, so the check is on the count, not on any PR.
    merged(listed(make, 2, 2).run())


def test_a_commit_count_that_cannot_be_read_holds_with_a_line_about_commits(make: Any) -> None:
    # Kills: passing silently when the count is unknown (fail closed).
    code, lines = listed(make, 2, None, pulls_error="gh: HTTP 502").run()
    assert code == 1 and "MERGE" not in lines, (code, lines)
    assert [ln for ln in lines if ln.startswith("HOLD: ") and "commit" in ln.lower()], lines
