"""Issue #152: `factory-tools repos connect|disconnect` follow-ups (review of #150). Same fixtures as #129
(local bare repositories, a fake `gh`); the fake here, fake_gh_connect_followups.py, only adds the `comments`
field to `gh issue view --json`.

CONTRACT THE IMPLEMENTER MEETS (the issue leaves these open; the exam fixes them)

Item 1, partial failure after the list PR (acceptance criterion 2: a re-run finishes the request, no duplicate PR)
* The factory's OWN open list PR (same repository, head `f/connect-<name>`, title naming the slug: what
  `already_requested` accepts today) is no longer a reason to close the request as "Already requested" when the
  request is not finished. The run carries on: the profile branch and PR on the new repository (unless the
  default branch has a profile), the labels, then the closing comment. That comment holds the existing list PR's
  URL and the profile PR's URL, and does not say "Already requested". No second list PR, no second profile PR.
* A list branch `f/connect-<name>` that an earlier run pushed but whose `pr create` failed is the factory's own
  and is reused: the next run opens the PR from the existing branch (not forced, not rewritten) and carries on.
  A branch a person pushed (an unrelated commit, as in #129) is still refused and left alone.
* Likewise a profile branch `f/factory-profile` an earlier run pushed (its PR failed) is reused: the PR is
  opened from it. A foreign one is still refused (#129).
* A request whose list PR and profile PR are both open already (everything done, only the closing comment
  missing) is closed with the same comment (both URLs) and opens nothing.

Item 2, repeated comments. Pinned option: SKIP A COMMENT EQUAL TO THE NEWEST ONE on the issue (no owner step).
The tool reads the issue's comments with `gh issue view <n> -R <repo> --json ...,comments` (the real gh shape:
`comments: [{body, author: {login}, createdAt}]`, oldest first). When the text it is about to post equals (after
strip) the body of the newest comment, whoever wrote it, it posts nothing (it still prints the outcome and exits
0, the issue stays open). A different text, or a person's comment after the last one, is posted as before.

Item 3, members without triage rights. Pinned: MATCH THE TITLE PREFIX TOO. GitHub drops `labels=` from the new
issue URL for them. The dashboard's URL (app.js) titles the issue "Connect repository <owner/name>", so an
open issue is a connect request when it carries the label `connect-repo` OR its title starts with
"Connect repository " (case-insensitive); a disconnect request when it carries `disconnect-repo` OR its title
starts with "Disconnect repository ". The same requester rules apply (a stranger is closed with a comment).
A title that merely contains the words, or the other verb's prefix, is left alone.

Item 4 (cheap nits only): `default: yes` marks the default entry like `claims.read_repos` reads it (a
disconnect of it is refused with a comment, issue open, no PR); an entry of repos.yaml whose first key is not
`repo` is not rewritten by a disconnect: refused with a comment, issue open, no PR.
"""
# ruff: noqa: E501
from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_issue_129_connect_repo import FACTORY, LABELS, LF, NEW, SITECUSTOMIZE, World, git  # noqa: F401

FAKE2 = Path(__file__).resolve().parent / "fake_gh_connect_followups.py"
LIST_BRANCH = "f/connect-app"
PROFILE_BRANCH = "f/factory-profile"


class W(World):
    """The #129 world with the fake that also answers `comments`."""

    def __init__(self, base: Path, **kw) -> None:
        super().__init__(base, **kw)
        (self.site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(FAKE2)), encoding="utf-8")

    def raw_issue(self, n: int, author: str, title: str, body: str, labels: list[str]) -> None:
        self.update(lambda s: s["issues"].update({str(n): {"title": title, "state": "open", "author": author,
                                                           "body": body, "labels": labels}}))

    def comments(self, n: int) -> list[str]:
        return self.load()["comments"].get(str(n), [])

    def reopen(self, n: int) -> None:
        self.update(lambda s: (s["issues"][str(n)].update(state="open"), s.update(comments={}, closes={})))

    def rewrite_list(self, fn) -> None:
        new = fn(self.repos_text(self.work))
        (self.work / "docs" / "factory" / "repos.yaml").write_bytes(new.encode("utf-8"))
        git(self.work, "add", "docs/factory/repos.yaml")
        git(self.work, "commit", "-q", "-m", "list")
        git(self.work, "push", "-q", "origin", "main")
        self.repos_before = new
        self.main_before = self.rev(self.origin, "main")

    def bare_visible(self, slug: str, on: bool, bare: Path) -> None:
        """Make `pr create` on `slug` work (on) or fail (off) without touching anything else."""
        def f(s):
            if on:
                s["bares"][slug] = str(bare)
            else:
                s["bares"].pop(slug, None)
        self.update(f)


def reject_pushes(bare: Path, on: bool) -> None:
    hook = bare / "hooks" / "pre-receive"
    if on:
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\necho 'rejected by the exam' >&2\nexit 1\n")
        hook.chmod(0o755)
    elif hook.exists():
        hook.unlink()


def prs(w: W, repo: str, head: str) -> list[dict]:
    return [p for p in w.load()["prs"] if p["repo"] == repo and p["head"] == head]


def assert_finished(w: W, n: int, list_url: str) -> None:
    """The request is done: closed with both PR URLs, one list PR, one profile PR, the labels, no duplicate."""
    s = w.load()
    assert s["issues"][str(n)]["state"] == "closed", "the request was not finished: " + "\n".join(w.comments(n))
    text = w.closing_text(n)
    assert "already requested" not in text.lower(), "closed as already requested:\n" + text
    lists, profs = prs(w, LF, LIST_BRANCH), prs(w, NEW, PROFILE_BRANCH)
    assert len(lists) == 1 and lists[0]["url"] == list_url, f"list PRs: {lists}"
    assert len(profs) == 1, f"profile PRs: {profs}"
    assert len(s["prs"]) == 2, s["prs"]
    assert list_url in text and profs[0]["url"] in text, text
    assert set(LABELS) <= set(s["labels"].get(NEW, [])), s["labels"]
    assert w.show(w.origin, LIST_BRANCH, "docs/factory/repos.yaml").count(f"repo: {NEW}") == 1
    w.assert_checkout_untouched()


# ---------------------------------------------------------------- item 1: partial failures

def test_c1_list_pr_open_profile_push_failed_the_next_run_carries_on_to_profile_and_labels(tmp_path):
    w = W(tmp_path)
    bare = w.remote(NEW)
    w.issue(10, "Shashkist", NEW)
    reject_pushes(bare, True)
    w.cmd("connect", 10)
    first = prs(w, LF, LIST_BRANCH)
    assert len(first) == 1 and w.load()["issues"]["10"]["state"] == "open", "the setup did not reach the half-done state"
    reject_pushes(bare, False)
    p = w.cmd("connect", 10)
    assert p.returncode == 0, p.stdout + p.stderr
    assert_finished(w, 10, first[0]["url"])


def test_c1_list_pr_open_profile_pr_failed_the_next_run_opens_the_profile_pr_from_the_pushed_branch(tmp_path):
    w = W(tmp_path)
    bare = w.remote(NEW)
    w.issue(11, "Shashkist", NEW)
    w.bare_visible(NEW, False, bare)
    w.cmd("connect", 11)
    first = prs(w, LF, LIST_BRANCH)
    assert len(first) == 1 and PROFILE_BRANCH in w.heads(bare) and not prs(w, NEW, PROFILE_BRANCH), "setup"
    tip = w.rev(bare, PROFILE_BRANCH)
    w.bare_visible(NEW, True, bare)
    p = w.cmd("connect", 11)
    assert p.returncode == 0, p.stdout + p.stderr
    assert_finished(w, 11, first[0]["url"])
    assert w.rev(bare, PROFILE_BRANCH) == tip, "the pushed profile branch was rewritten"


def test_c1_list_branch_pushed_but_pr_create_failed_the_next_run_opens_the_pr_from_that_branch(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(12, "Shashkist", NEW)
    w.bare_visible(LF, False, w.origin)
    w.cmd("connect", 12)
    assert LIST_BRANCH in w.heads(w.origin) and w.load()["prs"] == [], "setup: branch pushed, no PR"
    tip = w.rev(w.origin, LIST_BRANCH)
    w.bare_visible(LF, True, w.origin)
    p = w.cmd("connect", 12)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.rev(w.origin, LIST_BRANCH) == tip, "the existing list branch was rewritten"
    assert w.load()["issues"]["12"]["state"] == "closed", "stuck on 'branch exists': " + "\n".join(w.comments(12))
    assert_finished(w, 12, prs(w, LF, LIST_BRANCH)[0]["url"])


def test_c1_a_person_pushed_list_branch_is_still_refused_not_adopted(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(13, "Shashkist", NEW)
    w.upstream(LIST_BRANCH, {"note.txt": "a person's branch\n"})
    theirs = w.rev(w.origin, LIST_BRANCH)
    p = w.cmd("connect", 13)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(13)
    assert w.rev(w.origin, LIST_BRANCH) == theirs and w.load()["prs"] == []


def test_c2_two_failures_in_a_row_then_success_leave_one_list_pr_and_one_profile_pr(tmp_path):
    w = W(tmp_path)
    bare = w.remote(NEW)
    w.issue(14, "Shashkist", NEW)
    reject_pushes(bare, True)
    w.cmd("connect", 14)
    first = prs(w, LF, LIST_BRANCH)
    assert len(first) == 1, "setup"
    w.cmd("connect", 14)
    assert prs(w, LF, LIST_BRANCH) == first, "a second pass opened another list PR or changed it"
    assert w.load()["issues"]["14"]["state"] == "open"
    reject_pushes(bare, False)
    p = w.cmd("connect", 14)
    assert p.returncode == 0, p.stdout + p.stderr
    assert_finished(w, 14, first[0]["url"])


def test_c2_a_request_whose_both_prs_are_open_is_closed_with_both_urls_and_nothing_new_opens(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(15, "Shashkist", NEW)
    assert w.cmd("connect", 15).returncode == 0
    before = w.load()["prs"]
    assert len(before) == 2, "setup"
    w.reopen(15)
    p = w.cmd("connect", 15)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["prs"] == before, "a PR was added or changed"
    assert_finished(w, 15, prs(w, LF, LIST_BRANCH)[0]["url"])


# ---------------------------------------------------------------- item 2: repeated comments

def _not_pushable(w):
    w.remote(NEW, perm="READ")


def _missing(w):
    pass


def _foreign_folder(w):
    w.remote(NEW)
    (w.clones / "app").mkdir()


def _taken_list_branch(w):
    w.remote(NEW)
    w.upstream(LIST_BRANCH, {"note.txt": "a person's branch\n"})


def _taken_profile_branch(w):
    w.remote(NEW, side=(PROFILE_BRANCH, False))


REFUSALS = {"not_pushable": _not_pushable, "missing": _missing, "foreign_folder": _foreign_folder,
            "taken_list_branch": _taken_list_branch, "taken_profile_branch": _taken_profile_branch}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_c3_an_open_request_that_is_refused_again_gets_the_comment_once(tmp_path, case):
    w = W(tmp_path)
    REFUSALS[case](w)
    w.issue(20, "Shashkist", NEW)
    assert w.cmd("connect", 20).returncode == 0
    first = w.comments(20)
    assert len(first) == 1 and first[0].strip(), "setup: the first pass must comment once"
    for _ in range(2):
        p = w.cmd("connect", 20)
        assert p.returncode == 0, p.stdout + p.stderr
    assert w.comments(20) == first, "the same comment was posted again:\n" + "\n---\n".join(w.comments(20))
    assert w.load()["issues"]["20"]["state"] == "open"


def test_c3_a_malformed_body_gets_its_comment_once(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(21, "Shashkist", NEW, body=f"repo: {NEW}\nrepo: other/thing\n")
    for _ in range(3):
        assert w.cmd("connect", 21).returncode == 0
    assert len(w.comments(21)) == 1, w.comments(21)


def test_c3_a_clone_path_already_in_the_list_gets_its_comment_once(tmp_path):
    w = W(tmp_path, ghost=("other/app",))
    w.remote(NEW)
    w.issue(22, "Shashkist", NEW)
    for _ in range(3):
        assert w.cmd("connect", 22).returncode == 0
    assert len(w.comments(22)) == 1, w.comments(22)


def test_c3_the_default_repository_disconnect_refusal_is_said_once(tmp_path):
    w = W(tmp_path)
    w.issue(23, "Shashkist", LF, label="disconnect-repo")
    for _ in range(3):
        assert w.cmd("disconnect", 23).returncode == 0
    assert len(w.comments(23)) == 1, w.comments(23)
    assert w.load()["prs"] == []


def test_c3_a_comment_after_the_refusal_makes_the_next_pass_say_it_again(tmp_path):
    w = W(tmp_path)
    w.remote(NEW, perm="READ")
    w.issue(24, "Shashkist", NEW)
    w.cmd("connect", 24)
    refusal = w.comments(24)[0]
    w.update(lambda s: s["comments"]["24"].append("Added the account as a collaborator."))
    assert w.cmd("connect", 24).returncode == 0
    assert w.comments(24)[-1] == refusal and len(w.comments(24)) == 3, w.comments(24)


def test_c3_a_different_reason_is_a_different_comment_and_is_posted(tmp_path):
    w = W(tmp_path)
    w.remote(NEW, perm="READ")
    w.issue(25, "Shashkist", NEW, body=f"repo: {NEW}\nrepo: other/thing\n")
    w.cmd("connect", 25)
    w.update(lambda s: s["issues"]["25"].update(body=f"repo: {NEW}\nship: main-ci\n"))
    assert w.cmd("connect", 25).returncode == 0
    said = w.comments(25)
    assert len(said) == 2 and said[0] != said[1], said
    assert "collaborator" in said[1].lower()


def test_c3_once_the_cause_is_fixed_the_request_is_connected_and_closed(tmp_path):
    w = W(tmp_path)
    w.remote(NEW, perm="READ")
    w.issue(26, "Shashkist", NEW)
    w.cmd("connect", 26)
    w.cmd("connect", 26)
    w.update(lambda s: s["repos"].update({NEW: "WRITE"}))
    p = w.cmd("connect", 26)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["26"]["state"] == "closed"
    assert len(prs(w, LF, LIST_BRANCH)) == 1


# ---------------------------------------------------------------- item 3: no label, title prefix

def test_c4_a_connect_request_without_the_label_but_with_the_dashboards_title_is_handled(tmp_path):
    w = W(tmp_path, members=("friend",))
    w.remote(NEW)
    w.raw_issue(30, "friend", f"Connect repository {NEW}", f"repo: {NEW}\nship: main-ci\n", [])
    p = w.cmd("connect", 30)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["30"]["state"] == "closed", "an unlabelled request was ignored"
    assert len(prs(w, LF, LIST_BRANCH)) == 1


def test_c4_the_title_prefix_is_case_insensitive(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.raw_issue(31, "Shashkist", f"connect repository {NEW}", f"repo: {NEW}\n", [])
    assert w.cmd("connect", 31).returncode == 0
    assert w.load()["issues"]["31"]["state"] == "closed"


def test_c4_a_disconnect_request_without_the_label_but_titled_disconnect_repository_is_handled(tmp_path):
    w = W(tmp_path, connected=(NEW,))
    w.remote(NEW)
    w.raw_issue(32, "Shashkist", f"Disconnect repository {NEW}", f"repo: {NEW}\n", [])
    p = w.cmd("disconnect", 32)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["32"]["state"] == "closed"
    assert prs(w, LF, "f/disconnect-app"), "no disconnect PR"


def test_c4_an_unlabelled_request_from_a_stranger_is_closed_with_a_comment_and_nothing_else_happens(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.raw_issue(33, "stranger", f"Connect repository {NEW}", f"repo: {NEW}\n", [])
    assert w.cmd("connect", 33).returncode == 0
    s = w.load()
    assert s["issues"]["33"]["state"] == "closed" and w.comments(33), "a stranger's request was not answered"
    assert s["prs"] == [] and w.heads(w.origin) == {"main"}


@pytest.mark.parametrize("title", ["Fix: connect repository page", "Please Connect repository acme/app",
                                   "Disconnect repository acme/app", "Reconnect repository acme/app"])
def test_c4_an_unlabelled_issue_that_is_not_a_connect_request_is_left_alone(tmp_path, title):
    w = W(tmp_path)
    w.remote(NEW)
    w.raw_issue(34, "Shashkist", title, f"repo: {NEW}\n", [])
    assert w.cmd("connect", 34).returncode == 0
    w.assert_nothing_done(34, "open")


def test_c4_an_unlabelled_connect_titled_issue_is_not_a_disconnect_request(tmp_path):
    w = W(tmp_path, connected=(NEW,))
    w.raw_issue(35, "Shashkist", f"Connect repository {NEW}", f"repo: {NEW}\n", [])
    assert w.cmd("disconnect", 35).returncode == 0
    s = w.load()
    assert s["issues"]["35"]["state"] == "open" and s["comments"] == {} and s["prs"] == []


def test_c4_a_closed_issue_with_the_prefix_is_left_alone(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.raw_issue(36, "Shashkist", f"Connect repository {NEW}", f"repo: {NEW}\n", [])
    w.update(lambda s: s["issues"]["36"].update(state="closed"))
    assert w.cmd("connect", 36).returncode == 0
    w.assert_nothing_done(36, "closed")


# ---------------------------------------------------------------- item 4: cheap nits

def test_c5_default_yes_marks_the_default_entry_so_it_is_not_disconnected(tmp_path):
    w = W(tmp_path)
    w.rewrite_list(lambda t: re.sub(r"default: true", "default: yes", t, count=1))
    w.issue(40, "Shashkist", LF, label="disconnect-repo")
    p = w.cmd("disconnect", 40)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(40)
    assert w.load()["prs"] == [] and w.heads(w.origin) == {"main"}


def test_c5_an_entry_whose_first_key_is_not_repo_is_refused_with_a_comment_by_disconnect(tmp_path):
    w = W(tmp_path)
    clone = w.clones / "app"
    w.rewrite_list(lambda t: t + f"- clone: {clone}\n  repo: {NEW}\n  ship: main-ci\n  default: false\n")
    w.issue(41, "Shashkist", NEW, label="disconnect-repo")
    p = w.cmd("disconnect", 41)
    assert p.returncode == 0, p.stdout + p.stderr
    w.assert_refused(41)
    assert w.load()["prs"] == [] and w.heads(w.origin) == {"main"}
    assert git(w.work, "status", "--porcelain").strip() == ""


# ---------------------------------------------------------------- an open PR is the factory's own only by its author
# D88 amendment: an open list, disconnect or profile PR counts as the factory's own only when its title matches
# AND its author login equals the account running the command (`gh api user`). The fake records the author of
# every PR it creates (the api-user login, lf-bot) and returns `author` from `pr list --json`.

def _set_author(w: W, repo: str, head: str, login: str) -> None:
    def f(s):
        for p in s["prs"]:
            if p["repo"] == repo and p["head"] == head:
                p["author"] = {"login": login}
    w.update(f)


def _finished_once(w: W, n: int) -> list[dict]:
    assert w.cmd("connect", n).returncode == 0
    both = w.load()["prs"]
    assert len(both) == 2 and all(p["author"] == {"login": "lf-bot"} for p in both), "setup: the fake must record the author"
    w.reopen(n)
    return both


def _taken_comment(w: W, n: int) -> None:
    said = "\n".join(w.comments(n))
    assert said.strip(), "no comment was posted"
    assert re.search(r"taken|already exists|another account|not (?:ours|the factory)", said, re.I), said


def test_c6_the_fake_records_the_account_that_created_a_pr_and_the_resume_cases_use_it(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(50, "Shashkist", NEW)
    assert w.cmd("connect", 50).returncode == 0
    for p in w.load()["prs"]:
        assert p["author"] == {"login": "lf-bot"}, p


def test_c6_an_open_list_pr_with_the_factorys_title_by_another_account_is_not_the_factorys_own(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(51, "Shashkist", NEW)
    _finished_once(w, 51)
    _set_author(w, LF, LIST_BRANCH, "someone-else")
    before = w.load()["prs"]
    tip = w.rev(w.origin, LIST_BRANCH)
    p = w.cmd("connect", 51)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["51"]["state"] == "open" and not s["closes"].get("51"), "closed as connected on a stranger's PR"
    assert s["prs"] == before, "a PR was opened or changed from the taken branch"
    assert w.rev(w.origin, LIST_BRANCH) == tip, "the branch was rewritten"
    _taken_comment(w, 51)


def test_c6_an_open_profile_pr_with_the_factorys_title_by_another_account_is_not_the_factorys_own(tmp_path):
    w = W(tmp_path)
    bare = w.remote(NEW)
    w.issue(52, "Shashkist", NEW)
    _finished_once(w, 52)
    _set_author(w, NEW, PROFILE_BRANCH, "someone-else")
    before = w.load()["prs"]
    tip = w.rev(bare, PROFILE_BRANCH)
    p = w.cmd("connect", 52)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["52"]["state"] == "open" and not s["closes"].get("52"), "closed as connected on a stranger's PR"
    assert s["prs"] == before, "a PR was opened or changed from the taken branch"
    assert w.rev(bare, PROFILE_BRANCH) == tip, "the branch was rewritten"
    _taken_comment(w, 52)


def test_c6_an_open_list_pr_by_another_account_is_refused_on_the_first_pass_too(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(53, "Shashkist", NEW)
    url = "https://example.invalid/Shashkist/Learning_factory/pull/9"
    w.update(lambda s: s["prs"].append({"repo": LF, "head": LIST_BRANCH, "base": "main", "title": f"connect {NEW}",
                                        "body": "x", "url": url, "number": 9, "state": "open", "author": "someone-else"}))
    p = w.cmd("connect", 53)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["53"]["state"] == "open" and len(s["prs"]) == 1, s["prs"]
    assert not s["closes"].get("53"), "closed as connected on a stranger's PR"
    _taken_comment(w, 53)


def test_c6_a_pr_by_another_account_is_not_counted_when_the_author_login_differs_only_in_name(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(54, "Shashkist", NEW)
    _finished_once(w, 54)
    _set_author(w, LF, LIST_BRANCH, "lf-bot-2")
    before = w.load()["prs"]
    assert w.cmd("connect", 54).returncode == 0
    s = w.load()
    assert s["issues"]["54"]["state"] == "open" and s["prs"] == before


def test_c6_when_the_account_cannot_be_read_an_existing_pr_is_never_counted_as_own(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.issue(55, "Shashkist", NEW)
    _finished_once(w, 55)
    w.update(lambda s: s.update(api_user_fails=True))
    before = w.load()["prs"]
    p = w.cmd("connect", 55)
    s = w.load()
    assert s["issues"]["55"]["state"] == "open" and not s["closes"].get("55"), "closed as connected without knowing the account"
    assert s["prs"] == before, "a PR was opened or changed"
    assert "traceback" not in (p.stdout + p.stderr).lower()
    w.update(lambda s: s.update(api_user_fails=False))
    again = w.cmd("connect", 55)
    assert again.returncode == 0, again.stdout + again.stderr
    assert w.load()["issues"]["55"]["state"] == "closed", "the next pass, with the account known, did not finish the request"
