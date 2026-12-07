"""Issue #236: `factory-tools repos connect` follow-ups 2 (review of #152). Decision D119.

Same fixtures as #129 and #152 (local bare repositories, the fake `gh` of fake_gh_connect_followups.py); the
runner cases use the #133 runner world with one change: its fake `gh issue list` honours `--search` (as GitHub
does, by whole words) and `--json` (only the fields asked for), so a work check that leans on the label filter
alone, or on a loose search, cannot pass by accident.

CONTRACT THE IMPLEMENTER MEETS (the issue leaves these open; D119 fixes them)

Item 5, a slug that is not a branch name. `repos connect` refuses a slug whose connect branch
`f/connect-<name>` is not a valid git branch name (`git check-ref-format --branch`), for example `a/b..c`,
`a/x.lock`, `a/x.` or `a/y..`: a comment on the request issue that says the name is not valid, nothing cloned,
no PR, no label, the issue left open. A valid name such as `a/my.repo` or `a/x.lockfile` still connects.

Item 8, `members` is a list. In `docs/factory/members.yaml` a string value (`members: alice`) is not iterated
per character: the requester `a` is refused as not a member (closed with a comment, nothing done), the owner is
still served, and a real list keeps working (a one-letter member of a list is still a member).

Runner title prefix (D88). The runner's work check wakes for an open request issue without the label whose
title starts with `Connect repository ` or `Disconnect repository ` (case-insensitive), as it wakes for the
labelled ones. A title that only contains the words, or has them after other words, does not wake it.

Item 10, refusals. A target clone without an `origin` remote is refused with a comment (no crash). The entry
whose first key is not `repo` is already pinned by test_issue_152_connect_followups.py (disconnect); a connect
with such an entry anywhere in the list, and an entry with no `repo` key at all, have no stated outcome in D119
and are left to the implementer's unit tests.

Not in the exam: items 1-3 (unit-test gaps), items 4, 6, 7, 9 (wording and page text, D119).
"""
# ruff: noqa: E501
from __future__ import annotations

import re

import pytest
from test_issue_129_connect_repo import LF, NEW, git
from test_issue_133_runner import World as RunWorld
from test_issue_133_runner import issue as run_issue
from test_issue_152_connect_followups import W, prs

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

NOT_VALID = re.compile(r"not (?:a )?valid|invalid", re.I)


# ---------------------------------------------------------------- item 5: the slug must make a valid branch

def _clones(w: W) -> list[str]:
    return sorted(p.name for p in w.clones.iterdir())


@pytest.mark.parametrize("slug", ["a/b..c", "a/x.lock", "a/x.", "a/y.."])
def test_c1_a_slug_whose_connect_branch_is_not_a_valid_git_name_is_refused_with_a_comment_and_nothing_happens(tmp_path, slug):
    w = W(tmp_path)
    if not slug.endswith("."):  # a trailing dot is not a folder name on Windows: that one only has `gh repo view`
        w.remote(slug)
    else:
        w.state["repos"][slug] = "ADMIN"
        w.save()
    w.issue(60, "Shashkist", slug)
    folders = _clones(w)
    p = w.cmd("connect", 60)
    assert p.returncode == 0, "the command crashed:\n" + p.stdout + p.stderr
    said = w.assert_refused(60)  # a comment, the issue open, not closed
    assert NOT_VALID.search(said), "the refusal does not say the name is not valid:\n" + said
    s = w.load()
    assert s["prs"] == [], s["prs"]
    assert s["labels"] == {}, s["labels"]
    assert not [c for c in s["calls"] if c[:2] == ["repo", "clone"]], "cloned a repository whose branch name is not valid"
    assert _clones(w) == folders
    assert w.heads(w.origin) == {"main"}
    w.assert_checkout_untouched()


@pytest.mark.parametrize("slug", ["a/my.repo", "a/x.lockfile", "a/b.c.d"])
def test_c1_a_slug_with_dots_that_still_makes_a_valid_branch_name_connects(tmp_path, slug):
    w = W(tmp_path)
    w.remote(slug)
    w.issue(61, "Shashkist", slug)
    p = w.cmd("connect", 61)
    assert p.returncode == 0, p.stdout + p.stderr
    name = slug.split("/")[1]
    assert w.load()["issues"]["61"]["state"] == "closed", "a valid name was refused:\n" + "\n".join(w.comments(61))
    assert len(prs(w, LF, f"f/connect-{name}")) == 1, w.load()["prs"]
    assert (w.clones / name / ".git").exists()


# ---------------------------------------------------------------- item 8: members is a list, not a string

def set_members(w: W, text: str) -> None:
    """members.yaml is tracked: change it through a commit so the checkout stays clean."""
    (w.work / "docs" / "factory" / "members.yaml").write_text(text, encoding="utf-8")
    git(w.work, "add", "docs/factory/members.yaml")
    git(w.work, "commit", "-q", "-m", "members")


@pytest.mark.parametrize("login", ["a", "l", "e"])
def test_c2_a_string_members_value_is_not_read_per_character_a_one_letter_requester_is_a_stranger(tmp_path, login):
    w = W(tmp_path)
    set_members(w, "members: alice\n")
    w.remote(NEW)
    w.issue(70, login, NEW)
    p = w.cmd("connect", 70)
    assert p.returncode == 0, p.stdout + p.stderr
    s = w.load()
    assert s["issues"]["70"]["state"] == "closed", "a stranger's request was not answered"
    assert re.search(r"owner|member", w.closing_text(70), re.I), "closed without the not-a-member refusal:\n" + w.closing_text(70)
    assert s["prs"] == [] and s["labels"] == {}, "a one-letter login was served through the string value of `members`"
    assert w.heads(w.origin) == {"main"}
    w.assert_checkout_untouched()


def test_c2_with_a_string_members_value_the_owner_is_still_served(tmp_path):
    w = W(tmp_path)
    set_members(w, "members: alice\n")
    w.remote(NEW)
    w.issue(71, "Shashkist", NEW)
    p = w.cmd("connect", 71)
    assert p.returncode == 0, "a string value made the command crash:\n" + p.stdout + p.stderr
    assert w.load()["issues"]["71"]["state"] == "closed"
    assert len(prs(w, LF, "f/connect-app")) == 1


def test_c2_a_list_of_members_still_works_and_a_one_letter_member_of_a_list_is_a_member(tmp_path):
    w = W(tmp_path)
    set_members(w, "members:\n  - alice\n  - b\n")
    w.remote(NEW)
    w.issue(72, "b", NEW)
    p = w.cmd("connect", 72)
    assert p.returncode == 0, p.stdout + p.stderr
    assert w.load()["issues"]["72"]["state"] == "closed"
    assert len(prs(w, LF, "f/connect-app")) == 1, "a listed one-letter member was refused"


def test_c2_a_stranger_next_to_a_list_of_members_is_still_refused(tmp_path):
    w = W(tmp_path)
    set_members(w, "members:\n  - alice\n  - b\n")
    w.remote(NEW)
    w.issue(73, "a", NEW)
    assert w.cmd("connect", 73).returncode == 0
    s = w.load()
    assert s["issues"]["73"]["state"] == "closed" and s["prs"] == [], "`a` is not in the list [alice, b]"


# ---------------------------------------------------------------- runner: the work check knows the title prefix

class TitleWorld(RunWorld):
    """The #133 runner world whose `issue list` honours --search (whole words in the title, as GitHub does)
    and --json (only the fields asked for)."""

    def __init__(self, base, issues):
        super().__init__(base, issues)
        from test_issue_133_runner import FAKE_GH

        old = '        row = shaped(n, it)\n        row.pop("comments")\n        rows.append(row)\n'
        new = (
            "        import re\n"
            "        q = (values('--search', '-S') or [''])[-1].lower()\n"
            "        words = re.findall(r'[a-z0-9]+', re.sub(r'\\S+:\\S*', ' ', q))\n"
            "        have = re.findall(r'[a-z0-9]+', it['title'].lower())\n"
            "        if any(w not in have for w in words):\n"
            "            continue\n"
            "        row = shaped(n, it)\n"
            "        row.pop('comments')\n"
            "        asked = [f for v in values('--json') for f in v.split(',')]\n"
            "        rows.append({k: row[k] for k in asked if k in row} if asked else row)\n"
        )
        assert old in FAKE_GH, "the #133 fake changed"
        (self.fake / "gh.py").write_text(FAKE_GH.replace(old, new), encoding="utf-8")


def woke(tmp_path, title: str, labels: list[str] | None = None, state: str = "open") -> bool:
    it = run_issue(title, labels or [])
    it["state"] = state
    w = TitleWorld(tmp_path, {"7": it})
    rc, text = w.once()
    assert rc == 0, text
    calls = w.claude_calls()
    assert len(calls) <= 1
    if not calls:
        out = [ln for ln in text.splitlines() if ln.strip()]
        assert len(out) == 1 and "no work" in out[0].lower(), text
    return bool(calls)


@pytest.mark.parametrize("label", ["connect-repo", "disconnect-repo"])
def test_c3_the_labelled_request_still_wakes_the_runner(tmp_path, label):
    assert woke(tmp_path, "Some title", [label]), "the label no longer wakes the runner"


@pytest.mark.parametrize("title", ["Connect repository acme/app", "connect repository acme/app", "CONNECT REPOSITORY acme/app"])
def test_c3_an_unlabelled_connect_request_titled_like_the_dashboards_wakes_the_runner(tmp_path, title):
    assert woke(tmp_path, title), "an unlabelled connect request did not wake the runner"


@pytest.mark.parametrize("title", ["Disconnect repository acme/app", "disconnect repository acme/app", "DISCONNECT REPOSITORY acme/app"])
def test_c3_an_unlabelled_disconnect_request_wakes_the_runner(tmp_path, title):
    assert woke(tmp_path, title), "an unlabelled disconnect request did not wake the runner"


@pytest.mark.parametrize("title", ["Reconnect repository docs", "Please connect repository acme/app", "Fix: disconnect repository page",
                                   "Connect repositories page", "Connect repository"])
def test_c3_a_title_that_is_not_a_request_does_not_wake_the_runner(tmp_path, title):
    assert not woke(tmp_path, title), f"{title!r} woke the runner"


def test_c3_a_closed_request_with_the_prefix_does_not_wake_the_runner(tmp_path):
    assert not woke(tmp_path, "Connect repository acme/app", state="closed")


# ---------------------------------------------------------------- item 10: a target clone without `origin`

def test_c4_an_existing_clone_without_an_origin_remote_is_refused_with_a_comment_and_nothing_is_pushed(tmp_path):
    w = W(tmp_path)
    w.remote(NEW)
    w.preclone(NEW, "app")
    git(w.clones / "app", "remote", "remove", "origin")
    w.issue(80, "Shashkist", NEW)
    p = w.cmd("connect", 80)
    assert p.returncode == 0, "the command crashed:\n" + p.stdout + p.stderr
    assert "traceback" not in (p.stdout + p.stderr).lower()
    w.assert_refused(80)
    s = w.load()
    assert s["prs"] == [] and s["labels"] == {}, s
    assert w.heads(w.origin) == {"main"}
    assert (w.clones / "app" / "keep.txt").exists()
    w.assert_checkout_untouched()
