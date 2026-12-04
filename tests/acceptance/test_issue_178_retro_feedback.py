"""Exam for #178: feedback into the factory, retro actions and lessons that improve the methodology.

Spec: section 20 (Outputs: action items and their owner repository; Limits: the cap of 7 and the
Watched list; Privacy: an action filed in a public repository for a private client holds no name,
link or detail from that client), D68 items 4 and 5, D108 amendment 1.

The issue names no command shape. This exam pins the smallest one that fits the existing
`factory-tools retro actions` (#170) and adds one subcommand. Every `gh` call is the fake of
`fake_gh_retro_actions.py`; ledgers are written by the real `factory-tools lessons add`.

`factory-tools retro actions` (extended; everything pinned by #170 still holds)
    A candidate may carry `"kind": "methodology" | "code"`.
    - `methodology`: the issue is filed in `Shashkist/factory` (label `from:retro`, `priority:<p>`,
      a `Verify by:` line), whatever `--repo` is.
    - `code`: the issue is filed in `--repo`.
    - no `kind`: as before (`repo`, default `--repo`), except that privacy is decided by the
      target repository, not by `kind`: a candidate whose target (`repo`, any case) is
      `Shashkist/factory` while `--repo` is another repository counts as methodology for the
      public-text rule and the leak check below.
    - any other `kind`: exit 2, nothing posted, nothing written, stderr names the candidate.
    New flag `--visibility public|private`, the visibility of the client (`--repo`) repository.
    Default `private` (when in doubt, treat the client as private). Any other value: exit 2.
    - public client: a methodology issue takes the candidate's `title` and `body`, and the body
      holds the line `Retro: https://github.com/<client>/blob/<ref>/<report path>`, the link to
      the client's retro. The path in the link is the report path relative to the client
      repository root, with `/`. The root is the working directory the command runs in (the exam
      world is not a git checkout and has no profile; the rule is the git top level of the working
      directory, else the profile root, else the working directory). An absolute `--report` inside
      the root links the relative path; no drive letter, user folder or temp folder reaches the
      issue or any `gh` argument. A report path outside the root: exit 2, nothing posted or written.
    - private client: a methodology issue is built only from the candidate's `public_title` and
      `public_body` (the candidate's `title` and `body` are never sent to the factory repository),
      then the `Verify by:` line. A methodology candidate without a non-empty `public_title` and
      `public_body` stops everything (exit 2, stderr names the candidate by its `title`, nothing
      posted, nothing written). Public text that names the client (the `owner/name`, the name or
      the owner, any case) stops everything too (exit 2, stderr has the words `names the client`).
      The issue holds no link to the client, so no `Retro:` line. A `code` issue in the private
      client repository keeps its own title and body (the private repository is where its detail
      belongs). The report in the client repository lists the factory issue as
      `Shashkist/factory#<n>`.
    - `would open <repo> <title>` (dry run) and `opened <repo>#<n> <title>` use the title that is
      sent, so for a private client they never print the candidate's own title for a methodology
      issue.
    - the cap of 7 and the Watched list work over both repositories together, in rank order.

`factory-tools retro promote --ledger FILE [--ledger FILE ...]`
    Read-only: no `gh` call, no file written. Each FILE is a lessons ledger (#167). Entries are
    keyed by their `cause` slug. A cause is a promotion candidate when the sum of its `count`
    values over all given ledgers (entries with `status: retired` left out) is at least 2: it is
    in two ledgers, or it was seen twice in one (a `count` of 2). One line per candidate
    `promote <cause> seen <n>x in <k> ledger(s)`: n the sum, k the number of ledgers that hold the
    cause (`in 1 ledger`, `in 2 ledgers`); highest n first, then by cause. Nothing else of the
    entries (title, text, links, ledger path) is printed. No candidate: the line
    `no promotion candidates`. Exit 0. Exit 2: no `--ledger`, or a file that cannot be read.

Plugin and docs: `plugin/agents/retro.md` runs `retro promote`, tags candidates with `kind`, passes
`--visibility`, and says the factory's own retro (`Shashkist/factory`) reviews the promoted
lessons first. `docs/tools.md` documents `retro promote`.
"""

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env
from test_issue_170_retro_role import FACTORY, REPO, World, facts

CLIENT_TOKENS = ["acme", "client-app", "github.com/acme", "2026-12-01", "billing export"]
PRIVATE_TITLE = "Acme client-app: billing export leaks tokens in logs"
PRIVATE_BODY = (
    "Seen in Acme/client-app#41 and https://github.com/Acme/client-app/actions/runs/9: "
    "the billing export wrote a token to the log."
)
PUBLIC_TITLE = "Guard misses secrets that tools print"
PUBLIC_BODY = "A tool printed an unmasked value and the guard let it through. Evidence: #12"
REPORT = ".factory/retros/2026-12-01.md"
WRITES = {("issue", "create"), ("issue", "edit"), ("issue", "close"), ("label", "create")}


@pytest.fixture()
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def cand(title: str, kind: str | None, prio: str = "p1", **more: Any) -> dict[str, Any]:
    c: dict[str, Any] = {
        "title": title,
        "priority": prio,
        "verify_by": "prs.past_limit_merges <= 1",
        "body": f"Evidence for {title}: #12",
    }
    if kind:
        c["kind"] = kind
    c.update(more)
    return c


def private_methodology(**more: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"public_title": PUBLIC_TITLE, "public_body": PUBLIC_BODY, **more}
    return cand(PRIVATE_TITLE, "methodology", body=PRIVATE_BODY, **kwargs)


def run_actions(
    w: World,
    cands: list[dict[str, Any]],
    *extra: str,
    init: bool = True,
    report: str = REPORT,
) -> subprocess.CompletedProcess[str]:
    if init:
        f = w.write_json("facts.json", facts())
        r = w.tool("report", "init", "--repo", REPO, "--date", "2026-12-01", "--facts", str(f))
        assert r.returncode == 0, r.stderr
    c = w.write_json("cands.json", cands)
    return w.tool("actions", "--repo", REPO, "--candidates", str(c), "--report", report, *extra)


def report_text(w: World) -> str:
    return (w.retros / "2026-12-01.md").read_text(encoding="utf-8")


def nothing_happened(w: World, before: str) -> None:
    assert w.writes() == []
    assert report_text(w) == before


# ----------------------------------------------- criterion 1: where an action is filed


def test_methodology_action_goes_to_factory_and_code_action_to_the_client(w: World) -> None:
    cands = [cand("Fix the guard", "methodology"), cand("Fix the export", "code")]
    r = run_actions(w, cands, "--visibility", "public")
    assert r.returncode == 0, r.stderr
    meth, code = w.created(FACTORY), w.created(REPO)
    assert [i["title"] for i in meth] == ["Fix the guard"]
    assert [i["title"] for i in code] == ["Fix the export"]
    for i in (*meth, *code):
        assert "from:retro" in i["labels"] and "priority:p1" in i["labels"]
        assert re.search(r"^Verify by: prs\.past_limit_merges <= 1\s*$", i["body"], re.M)


def test_kind_overrides_repo_both_ways(w: World) -> None:
    cands = [
        cand("Fix the guard", "methodology", repo=REPO),
        cand("Fix the export", "code", repo=FACTORY),
    ]
    r = run_actions(w, cands, "--visibility", "public")
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in w.created(FACTORY)] == ["Fix the guard"]
    assert [i["title"] for i in w.created(REPO)] == ["Fix the export"]


def test_a_candidate_without_kind_still_follows_repo(w: World) -> None:
    # public clients keep the old routing; private ones are covered by the privacy cases below
    r = run_actions(
        w, [cand("Old style", None, repo=FACTORY), cand("Plain", None)], "--visibility", "public"
    )
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in w.created(FACTORY)] == ["Old style"]
    assert [i["title"] for i in w.created(REPO)] == ["Plain"]


def test_a_private_client_candidate_without_kind_and_without_repo_stays_in_the_client_repo(
    w: World,
) -> None:
    # refuses an implementation that treats every kind-less candidate as methodology
    c = cand(PRIVATE_TITLE, None, body=PRIVATE_BODY)
    r = run_actions(w, [c], "--visibility", "private")
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in w.created(REPO)] == [PRIVATE_TITLE]
    assert w.created(FACTORY) == []


def test_an_unknown_kind_stops_everything(w: World) -> None:
    run_actions(w, [])
    before = report_text(w)
    r = run_actions(w, [cand("Fine", "code"), cand("Odd one", "process")], init=False)
    assert r.returncode == 2
    assert "Odd one" in r.stderr
    nothing_happened(w, before)


def test_an_unknown_visibility_is_a_usage_error(w: World) -> None:
    r = run_actions(w, [cand("Fix the guard", "methodology")], "--visibility", "secret")
    assert r.returncode == 2
    assert "public" in r.stderr and "private" in r.stderr, r.stderr
    assert w.writes() == []


# ------------------------------------------------- public client: the factory issue links the retro


def test_public_client_methodology_issue_links_the_clients_retro(w: World) -> None:
    r = run_actions(w, [cand("Fix the guard", "methodology")], "--visibility", "public")
    assert r.returncode == 0, r.stderr
    body = w.created(FACTORY)[0]["body"]
    want = rf"^Retro: https://github\.com/{REPO}/blob/[^/\s]+/\.factory/retros/2026-12-01\.md\s*$"
    assert re.search(want, body, re.M), body


def test_public_client_methodology_issue_keeps_its_own_title_and_body(w: World) -> None:
    c = private_methodology()
    r = run_actions(w, [c], "--visibility", "public")
    assert r.returncode == 0, r.stderr
    issue = w.created(FACTORY)[0]
    assert issue["title"] == PRIVATE_TITLE
    assert PRIVATE_BODY in issue["body"]


def test_the_retro_link_of_an_absolute_report_path_is_relative_to_the_root(w: World) -> None:
    # refuses an implementation that links the --report argument as given
    run_actions(w, [])
    absolute = str((w.retros / "2026-12-01.md").resolve())
    r = run_actions(
        w, [cand("Fix the guard", "methodology")], "--visibility", "public", init=False,
        report=absolute,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    body = w.created(FACTORY)[0]["body"]
    want = rf"^Retro: https://github\.com/{REPO}/blob/[^/\s]+/\.factory/retros/2026-12-01\.md\s*$"
    assert re.search(want, body, re.M), body
    everything = body + " ".join(" ".join(c) for c in w.state()["calls"])
    drive = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]")
    assert not drive.search(everything), everything
    for fragment in ("Users", "pytest-of", w.base.name, "checkout", "\\", str(w.base)):
        assert fragment not in everything, (fragment, everything)
    assert str(w.base).replace("\\", "/") not in everything


def test_a_report_path_outside_the_root_stops_everything(w: World) -> None:
    # refuses an implementation that links whatever path it is given
    run_actions(w, [])
    before = report_text(w)
    elsewhere = w.base / "elsewhere"
    elsewhere.mkdir()
    outside = elsewhere / "2026-12-01.md"
    outside.write_text(before, encoding="utf-8")
    r = run_actions(
        w, [cand("Fix the guard", "methodology")], "--visibility", "public", init=False,
        report=str(outside),
    )  # fmt: skip
    assert r.returncode == 2
    assert "report" in r.stderr.lower(), r.stderr
    assert w.writes() == []
    assert report_text(w) == before
    assert outside.read_text(encoding="utf-8") == before


# ------------------------------------------------- private client: nothing from the client leaks


def leaks(text: str) -> list[str]:
    low = text.lower()
    return [t for t in CLIENT_TOKENS if t in low]


@pytest.mark.parametrize("flags", [("--visibility", "private"), ()])
def test_private_client_factory_issue_holds_nothing_from_the_client(
    w: World, flags: tuple[str, ...]
) -> None:
    cands = [private_methodology(), cand("Fix the export", "code")]
    r = run_actions(w, cands, *flags)
    assert r.returncode == 0, r.stderr
    issues = w.created(FACTORY)
    assert len(issues) == 1
    assert leaks(issues[0]["title"]) == [], issues[0]["title"]
    assert leaks(issues[0]["body"]) == [], issues[0]["body"]
    assert "Retro:" not in issues[0]["body"]
    assert not re.search(r"https?://", issues[0]["body"])
    # nothing in any call to the factory repository, and nothing printed that names the client
    for call in w.state()["calls"]:
        if "-R" in call and call[call.index("-R") + 1].lower() == FACTORY.lower():
            assert leaks(" ".join(call)) == [], call


def test_private_client_issue_is_built_from_the_public_text(w: World) -> None:
    r = run_actions(w, [private_methodology()], "--visibility", "private")
    assert r.returncode == 0, r.stderr
    issue = w.created(FACTORY)[0]
    assert issue["title"] == PUBLIC_TITLE
    assert PUBLIC_BODY in issue["body"]
    assert "from:retro" in issue["labels"] and "priority:p1" in issue["labels"]
    assert re.search(r"^Verify by: prs\.past_limit_merges <= 1\s*$", issue["body"], re.M)
    assert f"opened {FACTORY}#100 {PUBLIC_TITLE}" in r.stdout
    assert leaks(r.stdout) == [], r.stdout


def test_private_client_code_action_keeps_its_detail_in_the_client_repository(w: World) -> None:
    c = cand(PRIVATE_TITLE, "code", body=PRIVATE_BODY)
    r = run_actions(w, [c], "--visibility", "private")
    assert r.returncode == 0, r.stderr
    issue = w.created(REPO)[0]
    assert issue["title"] == PRIVATE_TITLE
    assert PRIVATE_BODY in issue["body"]
    assert w.created(FACTORY) == []


def test_private_client_report_lists_the_factory_issue_by_reference(w: World) -> None:
    r = run_actions(w, [private_methodology()], "--visibility", "private")
    assert r.returncode == 0, r.stderr
    text = report_text(w)
    assert re.search(rf"^- {re.escape(FACTORY)}#100 \(p1\) Verify by: ", text, re.M), text


@pytest.mark.parametrize("missing", ["public_title", "public_body"])
def test_private_client_methodology_candidate_without_public_text_stops_everything(
    w: World, missing: str
) -> None:
    run_actions(w, [])
    before = report_text(w)
    bad = private_methodology()
    del bad[missing]
    r = run_actions(w, [cand("Fix the export", "code"), bad], "--visibility", "private", init=False)
    assert r.returncode == 2
    assert PRIVATE_TITLE in r.stderr
    nothing_happened(w, before)


def test_private_client_empty_public_text_stops_everything(w: World) -> None:
    run_actions(w, [])
    before = report_text(w)
    r = run_actions(
        w, [private_methodology(public_body="  ")], "--visibility", "private", init=False
    )
    assert r.returncode == 2
    nothing_happened(w, before)


@pytest.mark.parametrize(
    "field,text",
    [
        ("public_title", "Guard misses secrets in client-app"),
        ("public_body", "Seen in Acme/client-app#41"),
        ("public_body", "the ACME team saw it"),
        ("public_title", "Guard misses CLIENT-APP secrets"),
    ],
)
def test_public_text_that_names_the_client_stops_everything(
    w: World, field: str, text: str
) -> None:
    run_actions(w, [])
    before = report_text(w)
    r = run_actions(
        w, [private_methodology(**{field: text})], "--visibility", "private", init=False
    )
    assert r.returncode == 2
    assert "names the client" in r.stderr
    nothing_happened(w, before)


@pytest.mark.parametrize("target", [FACTORY, FACTORY.lower(), "shashkist/FACTORY"])
@pytest.mark.parametrize("flags", [("--visibility", "private"), ()])
def test_privacy_follows_the_target_repository_not_the_kind(
    w: World, target: str, flags: tuple[str, ...]
) -> None:
    # refuses an implementation that checks `kind` only: no kind + repo=factory would be filed
    # in the public repository with the client's own title and body
    run_actions(w, [])
    before = report_text(w)
    c = cand(PRIVATE_TITLE, None, body=PRIVATE_BODY, repo=target)
    r = run_actions(w, [cand("Fix the export", "code"), c], *flags, init=False)
    assert r.returncode == 2
    assert PRIVATE_TITLE in r.stderr, r.stderr
    assert w.writes() == []
    assert w.created(FACTORY) == [] and w.created(REPO) == []
    nothing_happened(w, before)


def test_a_candidate_without_kind_aimed_at_the_factory_is_filed_from_its_public_text(
    w: World,
) -> None:
    # refuses an implementation that refuses outright, or one that falls back to title/body/link
    c = cand(PRIVATE_TITLE, None, body=PRIVATE_BODY, repo=FACTORY)
    c.update(public_title=PUBLIC_TITLE, public_body=PUBLIC_BODY)
    r = run_actions(w, [c], "--visibility", "private")
    assert r.returncode == 0, r.stderr
    issues = w.created(FACTORY)
    assert [i["title"] for i in issues] == [PUBLIC_TITLE]
    assert PUBLIC_BODY in issues[0]["body"]
    assert leaks(issues[0]["title"]) == [] and leaks(issues[0]["body"]) == []
    assert "Retro:" not in issues[0]["body"]
    assert not re.search(r"https?://", issues[0]["body"])
    assert leaks(r.stdout) == [], r.stdout
    for call in w.state()["calls"]:
        if "-R" in call and call[call.index("-R") + 1].lower() == FACTORY.lower():
            assert leaks(" ".join(call)) == [], call


def test_a_candidate_without_kind_aimed_at_the_factory_gets_the_leak_check(w: World) -> None:
    # refuses an implementation that checks the public text only for kind=methodology
    run_actions(w, [])
    before = report_text(w)
    c = cand(PRIVATE_TITLE, None, body=PRIVATE_BODY, repo=FACTORY)
    c.update(public_title=PUBLIC_TITLE, public_body="Seen in Acme/client-app#41")
    r = run_actions(w, [c], "--visibility", "private", init=False)
    assert r.returncode == 2
    assert "names the client" in r.stderr
    nothing_happened(w, before)


def test_private_client_dry_run_prints_only_the_public_title_and_writes_nothing(
    w: World,
) -> None:
    run_actions(w, [])
    before = report_text(w)
    r = run_actions(w, [private_methodology()], "--visibility", "private", "--dry-run", init=False)
    assert r.returncode == 0, r.stderr
    assert f"would open {FACTORY} {PUBLIC_TITLE}" in r.stdout
    assert leaks(r.stdout) == [], r.stdout
    nothing_happened(w, before)


def test_private_client_methodology_issue_is_not_filed_twice_under_its_public_title(
    w: World,
) -> None:
    known = {
        "number": 7,
        "title": PUBLIC_TITLE,
        "state": "open",
        "labels": ["from:retro"],
        "body": "Verify by: prs.past_limit_merges <= 1",
    }
    w.set_repos({REPO: [], FACTORY: [known]})
    r = run_actions(w, [private_methodology()], "--visibility", "private")
    assert r.returncode == 0, r.stderr
    assert w.created(FACTORY) == []


# -------------------------------------------------------- the cap and the Watched list


def test_the_cap_of_seven_counts_both_repositories_and_the_rest_is_watched(w: World) -> None:
    cands = [cand(f"Method {i}", "methodology", "p1") for i in (1, 2, 3)]
    cands += [cand(f"Code {i}", "code", "p2") for i in range(1, 7)]
    r = run_actions(w, cands, "--visibility", "public")
    assert r.returncode == 0, r.stderr
    assert len(w.created(FACTORY)) + len(w.created(REPO)) == 7
    assert [i["title"] for i in w.created(FACTORY)] == ["Method 1", "Method 2", "Method 3"]
    assert [i["title"] for i in w.created(REPO)] == [f"Code {i}" for i in (1, 2, 3, 4)]
    text = report_text(w)
    watched = text[text.rindex("Watched") :]
    assert "Code 5" in watched and "Code 6" in watched
    assert "Code 4" not in watched and "Method" not in watched
    assert not w.ledger.exists()


# ---------------------------------------- criterion 2: a cause seen twice is a promotion candidate


def lesson(w: World, ledger: Path, cause: str, n: int = 1) -> None:
    """Writes the ledger with the real `lessons add`: calling it again for a cause counts it."""
    for k in range(n):
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "factory_tools",
                "lessons",
                "add",
                "--file",
                str(ledger),
                "--cause",
                cause,
                "--title",
                f"Title of {cause} PRIVATE-TITLE",
                "--what",
                "PRIVATE-WHAT happened",
                "--root-cause",
                "PRIVATE-ROOT",
                "--rule",
                "A rule",
                "--enforced-by",
                "prose only",
                "--link",
                f"#{k + 1}",
                "--date",
                "2026-12-01",
            ],  # fmt: skip
            cwd=w.cwd,
            env=env({"HOME": str(w.base)}),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert r.returncode == 0, r.stdout + r.stderr


def ledgers(w: World, *spec: dict[str, int]) -> list[Path]:
    out = []
    for i, causes in enumerate(spec):
        p = w.base / f"ledger{i}.md"
        for cause, n in causes.items():
            lesson(w, p, cause, n)
        out.append(p)
    return out


def promote(w: World, files: list[Path]) -> subprocess.CompletedProcess[str]:
    argv = [a for f in files for a in ("--ledger", str(f))]
    return w.tool("promote", *argv)


def lines_of(r: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def test_a_cause_in_two_ledgers_is_a_promotion_candidate(w: World) -> None:
    files = ledgers(w, {"red-main-after-merge": 1, "only-here": 1}, {"red-main-after-merge": 1})
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    assert lines_of(r) == ["promote red-main-after-merge seen 2x in 2 ledgers"]


def test_a_cause_seen_twice_in_one_ledger_is_a_promotion_candidate(w: World) -> None:
    files = ledgers(w, {"stale-claim": 2, "single": 1})
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    assert lines_of(r) == ["promote stale-claim seen 2x in 1 ledger"]


def test_counts_are_summed_over_ledgers(w: World) -> None:
    files = ledgers(w, {"stale-claim": 2}, {"stale-claim": 1})
    r = promote(w, files)
    assert lines_of(r) == ["promote stale-claim seen 3x in 2 ledgers"]


def test_causes_seen_once_are_not_candidates(w: World) -> None:
    files = ledgers(w, {"alpha": 1, "beta": 1}, {"gamma": 1, "delta": 1})
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    assert lines_of(r) == ["no promotion candidates"]


def test_a_single_ledger_alone_is_accepted(w: World) -> None:
    files = ledgers(w, {"alpha": 1})
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    assert lines_of(r) == ["no promotion candidates"]


def test_candidates_are_ordered_by_count_then_cause(w: World) -> None:
    files = ledgers(w, {"zeta": 2, "mid": 2, "top": 3}, {"top": 1, "zeta": 1})
    r = promote(w, files)
    assert lines_of(r) == [
        "promote top seen 4x in 2 ledgers",
        "promote zeta seen 3x in 2 ledgers",
        "promote mid seen 2x in 1 ledger",
    ]


def test_a_retired_entry_does_not_count(w: World) -> None:
    files = ledgers(w, {"old-cause": 1}, {"old-cause": 1})
    text = files[0].read_text(encoding="utf-8")
    assert "status: open" in text
    files[0].write_text(text.replace("status: open", "status: retired"), encoding="utf-8")
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    assert lines_of(r) == ["no promotion candidates"]


def test_promote_prints_nothing_but_the_cause_and_the_counts(w: World) -> None:
    files = ledgers(w, {"red-main": 1}, {"red-main": 1})
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    out = r.stdout + r.stderr
    for secret in ("PRIVATE-TITLE", "PRIVATE-WHAT", "PRIVATE-ROOT", "ledger0", "ledger1"):
        assert secret not in out, out


def test_promote_is_read_only(w: World) -> None:
    files = ledgers(w, {"red-main": 2})
    before = files[0].read_bytes()
    r = promote(w, files)
    assert r.returncode == 0, r.stderr
    assert files[0].read_bytes() == before
    assert w.state()["calls"] == []
    assert not w.retros.exists()


def test_promote_without_a_ledger_is_a_usage_error(w: World) -> None:
    r = w.tool("promote")
    assert r.returncode == 2
    assert "--ledger" in r.stderr, r.stderr


def test_promote_with_an_unreadable_ledger_is_a_usage_error(w: World) -> None:
    good = ledgers(w, {"alpha": 2})
    r = promote(w, [*good, w.base / "missing.md"])
    assert r.returncode == 2
    assert "missing.md" in r.stderr
    assert "promote" not in r.stdout


def test_the_same_ledger_given_twice_counts_once(w: World) -> None:
    # refuses an implementation that sums the file with itself
    files = ledgers(w, {"red-main": 1, "stale-claim": 2})
    r = promote(w, [files[0], files[0]])
    assert r.returncode == 0, r.stderr
    assert lines_of(r) == ["promote stale-claim seen 2x in 1 ledger"]


def test_the_same_ledger_in_another_spelling_counts_once(w: World) -> None:
    # refuses an implementation that compares the path strings
    files = ledgers(w, {"red-main": 1, "stale-claim": 2})
    (w.base / "sub").mkdir()
    spellings = [
        str(files[0]),
        str(w.base / "sub" / ".." / "ledger0.md"),
        "../ledger0.md",
        str(files[0]).replace("\\", "/"),
    ]
    for spelling in spellings[1:]:
        argv = ["--ledger", spellings[0], "--ledger", spelling]
        r = w.tool("promote", *argv)
        assert r.returncode == 0, (spelling, r.stderr)
        assert lines_of(r) == ["promote stale-claim seen 2x in 1 ledger"], spelling


def test_a_repeated_ledger_does_not_add_to_the_other_ledgers_count(w: World) -> None:
    # two distinct ledgers still sum: 1 + 1 over two files, not 1 + 1 + 1
    files = ledgers(w, {"red-main": 1}, {"red-main": 1})
    r = promote(w, [files[0], files[1], files[0]])
    assert lines_of(r) == ["promote red-main seen 2x in 2 ledgers"]


# ------------------------------------------------------------- the role, the docs


def read(*parts: str) -> str:
    p = ROOT.joinpath(*parts)
    assert p.is_file(), f"missing {p.relative_to(ROOT).as_posix()}"
    return p.read_text(encoding="utf-8")


def test_the_retro_role_runs_promote_and_tags_actions_with_a_kind() -> None:
    body = read("plugin", "agents", "retro.md")
    assert "factory-tools retro promote" in body
    assert re.search(r"\"kind\"|`kind`", body)
    assert "methodology" in body and "--visibility" in body
    assert "public_title" in body and "public_body" in body


def test_the_factorys_own_retro_reviews_promoted_lessons_first() -> None:
    body = read("plugin", "agents", "retro.md")
    lines = [ln for ln in body.splitlines() if re.search(r"promoted lessons?", ln, re.I)]
    assert any(FACTORY in ln and re.search(r"\bfirst\b", ln, re.I) for ln in lines), lines


def test_the_tools_docs_document_promote_and_the_kind_field() -> None:
    text = read("docs", "tools.md")
    assert "retro promote" in text
    assert "--visibility" in text and "public_title" in text
