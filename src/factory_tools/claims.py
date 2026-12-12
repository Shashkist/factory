"""Who is working on which issue, and what to do when they stop.

WHY THIS EXISTS. Several Claude sessions work this repo at once, and on
2026-09-15/16 they collided three times in one day: two suites testing each
other's dev server, a commit made in another session's working tree, and a
session telling the owner production lacked a fix that had been live for an
hour. Isolated worktrees fix file collisions. They do nothing about two
sessions picking up the same GitHub issue, and nothing about a session dying
with a half-finished branch nobody can find.

THE LOCK IS ADVISORY, AND SAYING SO IS THE POINT. Nothing here can stop a
determined process from editing an issue -- GitHub has no compare-and-swap on
labels, and a lock that claims to be airtight when it is not is worse than one
that admits it. What this buys is that a collision becomes VISIBLE in one
command instead of being discovered from a merge conflict three hours later.

WHY NOT `assignees`. Every session in this project authenticates as the same
GitHub user, so an assignee cannot tell `lf-manager-1` from `lf-manager-2`. The claim
therefore lives in a comment, which is the only per-issue store that can hold a
string GitHub has no opinion about.

WHY NOT A FILE IN THE REPO. A lock file is a merge conflict waiting to happen
and is stale the moment a session forgets to push it. The issue tracker is
already the shared mutable state every session can reach.

THE RECOVERY CASE IS THE REAL FEATURE. A claim records the BRANCH. When a
session dies, `stale` prints what it was doing and where the work is, so the
next session continues the branch instead of starting the issue again -- which
is the outcome this file exists to prevent.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from factory_tools import claim_hooks

NL = chr(10)

Run = Callable[[list[str]], str]
Claim = dict[str, Any]
Row = dict[str, Any]

# The marker that identifies OUR comment among a conversation's worth of
# others. Deliberately ugly and deliberately unique: a claim we cannot find
# again is a lock that can never be released.
MARKER = "<!-- pulsesign-issue-claim"
END = "-->"

CLAIM_LABEL = "status:in-progress"
OPEN_LABEL = "status:ready"

#: A claim older than this is presumed abandoned. Generous on purpose -- a
#: session can legitimately spend an hour on one failing test, and stealing a
#: live claim is worse than waiting for a dead one.
DEFAULT_STALE_AFTER = timedelta(minutes=90)


GH_TIMEOUT = 60  # seconds: a gh call that hangs must not stop a whole pass


def no_window() -> int:
    """Windows: the creation flag that keeps a child of a console-less process (pythonw, the
    scheduled runner) from opening its own console window. 0 elsewhere."""
    if sys.platform == "win32":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    return 0


def _run(args: list[str]) -> str:
    """Run `gh` and return stdout. Injected in tests; never mocked in src."""
    try:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=GH_TIMEOUT, check=False, creationflags=no_window(),
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("gh " + " ".join(args) + " timed out") from e
    if proc.returncode != 0:
        raise RuntimeError("gh " + " ".join(args) + " failed: " + proc.stderr.strip())
    return proc.stdout


#: LF's own repository. The default of `read_repos(path)` and of a direct in-process call
#: of a command with no scope; the command line resolves its own scope and never uses it.
HERE_REPO = "Shashkist/Learning_factory"

#: Which repositories the factory works on; override with LF_REPOS_FILE.
REPOS_FILE = Path("docs") / "factory" / "repos.yaml"


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _parse_repos_file(path: Path) -> list[dict[str, str]]:
    """The entries of a repos.yaml; raises OSError or ValueError when unusable."""
    return parse_repos_text(path.read_text(encoding="utf-8-sig"))


def parse_repos_text(text: str) -> list[dict[str, str]]:
    """The entries of a repos.yaml text; raises ValueError when unusable.

    A tiny parser for the flat list format (`- repo: x` then `  key: value`):
    the tooling job runs with no dependencies, so no PyYAML here.
    """
    entries: list[dict[str, str]] = []
    try:
        for raw in text.splitlines():
            line = raw.split(" #", 1)[0].rstrip()
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line.startswith("- "):
                entries.append({})
                line = "  " + line[2:]
            key, sep, value = line.strip().partition(":")
            if not entries or not sep or not key.isidentifier():
                raise ValueError(line)
            entries[-1][key] = _unquote(value)
        unique: dict[str, dict[str, str]] = {}
        for e in entries:
            unique.setdefault(e["repo"].lower(), e)
        entries = list(unique.values())
        if not entries or any(e["repo"].count("/") != 1 for e in entries):
            raise ValueError("no repositories")
    except KeyError as exc:
        raise ValueError("entry without repo") from exc
    return entries


def read_repos(
    path: Path | None = None, here: str = HERE_REPO
) -> tuple[list[str], str, dict[str, str]]:
    """(repositories, default, clone path per repository) from repos.yaml.

    `here` is the repository this checkout's `gh` reaches, or "" outside one
    (resolve_scope always passes it; the default is only for direct callers).
    With a `here`: this repository alone, with one warning line on stderr, when
    the file is missing, empty or not readable; the default is always `here`
    (no file can move it elsewhere); if the file marks another entry default,
    or lists no entry for it, one warning says so and `here` is used as the
    default (and read). Without a `here` nothing is inserted: the file's
    entries are all there is, and none when the file is unusable.
    """
    path = path or Path(os.environ.get("LF_REPOS_FILE") or REPOS_FILE)
    try:
        entries = _parse_repos_file(path)
    except (OSError, ValueError):
        print(
            "warning: " + str(path) + " (repos.yaml) is missing or unreadable"
            + ("; using " + here + " only" if here else ""),
            file=sys.stderr,
        )
        return ([here] if here else []), here, {}
    repos = [here if e["repo"].lower() == here.lower() else e["repo"] for e in entries]
    clones = {r: e["clone"] for r, e in zip(repos, entries, strict=True) if e.get("clone")}
    if not here:
        return repos, "", clones
    marked = [
        r
        for r, e in zip(repos, entries, strict=True)
        if e.get("default", "").lower() in ("true", "yes")
    ]
    listed = here in repos
    if not listed:
        repos.insert(0, here)
    if not listed or (marked and here not in marked):
        print(
            "warning: " + str(path) + " (repos.yaml) does not mark " + here
            + " as the default repository; using it as the default",
            file=sys.stderr,
        )
    return repos, here, clones


def scoped(run: Run, repo: str | None) -> Run:
    """`run` aimed at a named repository: `-R repo`, or the repo in an api path.

    Only the api path argument (`repos/{owner}/{repo}/...`) is rewritten; body
    text is never touched.
    """
    if not repo:
        return run

    def run_in(args: list[str]) -> str:
        if args[0] == "api":
            return run(
                [a.replace("{owner}/{repo}", repo) if a.startswith("repos/") else a
                 for a in args]
            )
        return run([*args, "-R", repo])

    return run_in


def now() -> str:
    """This machine's clock, to the second.

    IT IS THE CLIENT'S CLOCK, and it decides nothing about a race. Heartbeats
    and the stale age use it, and skew is accepted, because the stale age is 90
    minutes. Which of two live claims wins is decided by the server-assigned
    comment id alone (D90): the lowest id wins, so both sides reach the same
    verdict from the same comments after their read-back, whatever their clocks
    and session names say. A write that lands after the other side's read-back
    cannot be seen by it, so both go ahead until the next heartbeat, which says
    the claim is the other's (accepted, bounded risk).
    """
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def parse_claim(body: str) -> Claim | None:
    """The JSON inside a claim comment, or None if this is not one.

    Returns None rather than raising for a malformed claim: a comment somebody
    hand-edited must not take the whole tool down, and an unreadable claim is
    treated as no claim -- which errs towards letting work proceed.
    """
    if MARKER not in body:
        return None
    try:
        raw = body.split(MARKER, 1)[1].split(END, 1)[0]
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, IndexError):
        return None


def runner_label(claim: Claim) -> str:
    """`<agent>@<host>` of the runner holding a claim, `unknown` for an older claim."""
    runner = claim.get("runner")
    if isinstance(runner, dict) and runner.get("agent") and runner.get("host"):
        return str(runner["agent"]) + "@" + str(runner["host"])
    return "unknown"


HOST_LABEL = re.compile(r"host-[0-9a-f]{8}")


def _config_dir() -> Path:
    """The local factory-tools folder: %LOCALAPPDATA% on Windows, else XDG config."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "factory-tools"


def default_host() -> str:
    """A short random label for this machine, kept in `host-label` of the local folder.

    Random, never derived from the machine name (a hash of it can be confirmed
    by a guess). Generated once and read on later runs; an unusable folder gives
    a fresh label for this run only, and says so on stderr.
    """
    path = _config_dir() / "host-label"

    def stored_label() -> str | None:
        try:
            stored = path.read_text(encoding="utf-8-sig").strip()
        except (OSError, UnicodeDecodeError):
            return None
        return stored if HOST_LABEL.fullmatch(stored) else None

    def unusable() -> None:
        print("note: the host label could not be kept in " + str(path.parent)
              + "; using a fresh one for this run", file=sys.stderr)

    found = stored_label()
    if found:
        return found
    label = "host-" + os.urandom(4).hex()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive: two sessions starting together keep one label.
        with open(path, "x", encoding="utf-8") as f:
            f.write(label + NL)
    except FileExistsError:
        if not path.is_file():
            unusable()
            return label
        found = stored_label()
        if found:
            return found
        # Empty or invalid (for example a crash before the write): replace it atomically.
        tmp = path.with_name("host-label." + os.urandom(4).hex() + ".tmp")
        try:
            tmp.write_text(label + NL, encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            unusable()
        else:
            print("note: the host label file " + str(path) + " was invalid and was replaced",
                  file=sys.stderr)
            # Two runs repairing the same file agree on the label that won the rename.
            return stored_label() or label
    except OSError:
        unusable()
    return label


def render(claim: Claim) -> str:
    """The comment body: machine-readable first, human-readable after.

    Both, always. The JSON is what `status` reads; the sentence underneath is
    what a person scrolling the issue sees, and an issue whose lock is
    invisible to humans just moves the collision somewhere else.
    """
    step = claim.get("step") or "no step recorded"
    who = runner_label(claim)
    head = MARKER + NL + json.dumps(claim, indent=2, sort_keys=True) + NL + END
    said: str = (
        "**Claimed by `" + claim["session"] + "`** (" + who + ") - branch `"
        + claim["branch"] + "`"
        + NL + NL
        + "Last heartbeat `" + claim["heartbeat"] + "` - _" + step + "_"
        + NL + NL
        + "<sub>Advisory lock. If this session is gone, "
        "`python -m factory_tools stale` will say so and name the branch "
        "to continue.</sub>"
    )
    return head + NL + said


def retraction(
    session: str, reason: str, runner: Any = None, stolen_from: Any = None,
    reserved_branch: str | None = None, branch: str | None = None,
) -> str:
    """A claim withdrawn. Same marker, so the next reader finds one comment.

    It keeps `stolen_from`, so the claim it replaced stays hidden after the release.
    """
    data: dict[str, Any] = {"released": now(), "by": session, "session": session, "reason": reason}
    if runner:
        data["runner"] = runner
    if stolen_from:
        data["stolen_from"] = stolen_from
    if branch:
        data["branch"] = branch
    if reserved_branch:
        data["reserved_branch"] = reserved_branch
    payload = json.dumps(data)
    return (
        MARKER + NL + payload + NL + END + NL
        + "Released by `" + session + "`" + (" - " + reason if reason else "")
    )


def find_all_claims(number: int, run: Run = _run) -> list[tuple[Claim, int | None]]:
    """Every claim comment on an issue, in the order GitHub returns them.

    Plural because two sessions CAN both write one. The label index that
    `status` reads lags a write by a second or two, so two sessions claiming in
    the same breath each see an unclaimed issue and each post. Comments, unlike
    the label search, are consistent immediately -- which is what lets
    `cmd_claim` resolve a race the label index cannot even see.
    """
    raw = run(["issue", "view", str(number), "--json", "comments"])
    out: list[tuple[Claim, int | None]] = []
    for comment in json.loads(raw).get("comments", []):
        claim = parse_claim(comment.get("body", ""))
        if claim is not None:
            # The comment id: `gh` gives a url ending in #issuecomment-<id>.
            match = re.search(r"issuecomment-(\d+)", comment.get("url", ""))
            out.append((claim, int(match.group(1)) if match else None))
    return out


def _id(comment_id: int | None) -> int:
    """A comment id for ordering: a claim with no id sorts last."""
    return comment_id if comment_id is not None else 10**18


def _hidden(
    c: Claim, cid: int | None, pool: list[tuple[Claim, int | None]]
) -> bool:
    """True when a claim of the pool with a higher comment id names this session in
    `stolen_from` (only when it is set: two claims without it do not match)."""
    who = c.get("session")
    return bool(who) and any(
        o.get("stolen_from") == who and _id(oid) > _id(cid) for o, oid in pool if o is not c
    )


def _live(
    claims: list[tuple[Claim, int | None]], stale_after: float
) -> list[tuple[Claim, int | None]]:
    """The live claims, lowest comment id first: not released, heartbeat younger than
    the stale age, and not named in the `stolen_from` of another live claim."""
    fresh = [
        (c, cid)
        for c, cid in claims
        if "released" not in c and age_minutes(c.get("heartbeat", "")) < stale_after
    ]
    pool = fresh + [(c, cid) for c, cid in claims if "released" in c]
    out = [(c, cid) for c, cid in fresh if not _hidden(c, cid, pool)]
    return sorted(out, key=lambda x: _id(x[1]))


def find_claim(
    number: int, run: Run = _run, stale_after: float = DEFAULT_STALE_AFTER.total_seconds() / 60
) -> tuple[Claim | None, int | None]:
    """The claim to show for an issue, and its comment id.

    The race winner (lowest id) among the live claims; with none live, the newest
    unreleased claim that no live claim names in `stolen_from` (a quiet one, for
    `stale`); else None.
    """
    claims = find_all_claims(number, run)
    live = _live(claims, stale_after)
    if live:
        return live[0]
    quiet = [
        (c, cid) for c, cid in claims
        if "released" not in c and not _hidden(c, cid, claims)
    ]
    return quiet[-1] if quiet else (None, None)


def _own(claims: list[tuple[Claim, int | None]], session: str) -> tuple[Claim, int | None] | None:
    """The session's newest unreleased claim comment, if any."""
    mine = [(c, cid) for c, cid in claims if "released" not in c and c.get("session") == session]
    return mine[-1] if mine else None


def age_minutes(iso: str) -> float:
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        # An unparseable heartbeat is treated as ancient, not as fresh: the
        # failure mode of "assume alive" is a permanently locked issue.
        return float("inf")
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds() / 60


def write_comment(number: int, body: str, comment_id: int | None, run: Run = _run) -> None:
    """Post a new comment (no id), or edit the session's OWN comment by id."""
    if comment_id is None:
        run(["issue", "comment", str(number), "--body", body])
    else:
        # Edited in place rather than appended: a heartbeat every few minutes
        # would otherwise bury the issue's actual conversation.
        run(
            [
                "api",
                "-X",
                "PATCH",
                "repos/{owner}/{repo}/issues/comments/" + str(comment_id),
                "-f",
                "body=" + body,
            ]
        )


def _retract_older(
    number: int,
    read: list[tuple[Claim, int | None]],
    session: str,
    keep: int | None,
    reason: str,
    run: Run,
) -> None:
    """Retract every unreleased comment of the session except the one to keep."""
    for c, cid in read:
        if "released" in c or c.get("session") != session or cid is None or cid == keep:
            continue
        write_comment(
            number, retraction(session, reason, c.get("runner"), c.get("stolen_from")), cid, run
        )


def _reserved(claims: list[tuple[Claim, int | None]]) -> list[str]:
    """The branches an unpark left for the next claim: those of the newest comments, as long as
    no claim or ordinary release came after them."""
    out: list[str] = []
    for c, _ in sorted(claims, key=lambda x: -_id(x[1])):
        if "released" not in c or not c.get("reserved_branch"):
            break
        out.append(str(c["reserved_branch"]))
    return out


def _hook_values(
    args: Any, branch: str | None = None, step: str | None = None, with_worktree: bool = False
) -> dict[str, str]:
    """The placeholder values of a claim hook; a value the command lacks is empty."""
    worktree = (getattr(args, "worktree", None) or os.getcwd()) if with_worktree else ""
    return {
        "issue": str(args.number), "session": args.session, "branch": branch or "",
        "worktree": worktree, "step": step or "", "reason": getattr(args, "reason", None) or "",
    }


def _after_hook(args: Any, name: str, values: dict[str, str]) -> None:
    """Run the hook that follows a heartbeat or a release: a failure is one stderr line."""
    hook = claim_hooks.for_args(args, name)
    if hook:
        failed = claim_hooks.run(hook[0], values, hook[1])
        if failed != 0:
            print(
                "claim hook " + name + " failed: " + claim_hooks.describe(failed), file=sys.stderr
            )


def cmd_claim(args: Any, run: Run = _run) -> int:
    run = scoped(run, getattr(args, "repo", None))
    claims = find_all_claims(args.number, run)
    reserved = _reserved(claims)
    if reserved and args.branch not in reserved and not (args.steal and args.reason):
        print(
            "#" + str(args.number) + " was un-parked: continue branch " + " or ".join(reserved)
            + ". --steal with --reason to claim another branch.",
            file=sys.stderr,
        )
        return 1
    live = _live(claims, args.stale_after)
    own = _own(claims, args.session)
    own_id = own[1] if own else None
    # The live claim of another session that holds the issue against me: the lowest
    # id, unless my own live comment has a lower one.
    others = [(c, cid) for c, cid in live if c.get("session") != args.session]
    blocker = None
    if others and (own is None or own not in live or _id(others[0][1]) < _id(own_id)):
        blocker = others[0][0]

    # A session with a quiet claim of its own posts anew and lets the read-back decide.
    quiet_own = own is not None and own not in live
    if blocker and not args.steal and not quiet_own:
        age = age_minutes(blocker.get("heartbeat", ""))
        print(
            "#" + str(args.number) + " is claimed by " + str(blocker.get("session"))
            + " (branch " + str(blocker.get("branch"))
            + ", heartbeat " + format(age, ".0f") + "m ago)." + NL
            + "Ask them, or --steal with --reason if you know they are gone.",
            file=sys.stderr,
        )
        return 1
    target = blocker
    if args.steal and target is None:
        quiet = [c for c, _ in claims if "released" not in c and c.get("session") != args.session]
        target = quiet[-1] if quiet else None
    if args.steal and target is not None and not args.reason:
        print("--steal requires --reason", file=sys.stderr)
        return 1
    steals = bool(args.steal and target is not None)
    # A plain claim over another session's quiet claim replaces it too: record it, so
    # the quiet claim stays hidden once this one is released.
    replaced = target.get("session") if steals and target is not None else None
    if not steals:
        quiet_others = [
            c for c, _ in claims
            if "released" not in c and c.get("session") != args.session
            and not any(c is lc for lc, _ in live)
        ]
        replaced = quiet_others[-1].get("session") if quiet_others else None

    claim = {
        "session": args.session,
        "branch": args.branch,
        "worktree": args.worktree or "",
        "claimed": own[0].get("claimed") if own and not steals else now(),
        "heartbeat": now(),
        "step": args.step or "claimed",
        "runner": {
            "agent": getattr(args, "agent", None)
            or os.environ.get("FACTORY_RUNNER_AGENT")
            or "claude",
            "host": getattr(args, "host", None)
            or os.environ.get("FACTORY_RUNNER_HOST")
            or default_host(),
        },
    }
    if steals and target is not None:
        claim["stolen_from"] = target.get("session")
        claim["steal_reason"] = args.reason
    elif own is not None and own in live and not steals:
        # Editing the own live comment keeps what it already says.
        for key in ("stolen_from", "steal_reason"):
            if own[0].get(key):
                claim[key] = own[0][key]
    elif replaced:
        claim["stolen_from"] = replaced
    elif own is not None and own[0].get("stolen_from"):
        claim["stolen_from"] = own[0]["stolen_from"]
        if own[0].get("steal_reason"):
            claim["steal_reason"] = own[0]["steal_reason"]

    # Only the session's own LIVE comment is edited; a quiet one would keep its old
    # low id and beat a rival that posted first. Everything else is a new comment.
    own_live = own is not None and own in live
    edits = own_live and not steals
    mine_before = {cid for c, cid in claims if c.get("session") == args.session}
    write_comment(args.number, render(claim), own_id if edits else None, run)

    # READ AFTER WRITE, because the write is not a lock.
    #
    # GitHub has no compare-and-swap on an issue, and the label index `status`
    # reads lags a write by a second or two -- so two sessions starting
    # together both see "unclaimed" and both post. Comments are consistent
    # immediately, so reading them back is the only way to learn the race
    # happened at all.
    #
    # The winner is the live claim with the lowest comment id, which the server
    # assigns. Both sides run the same comparison over the same data, so both
    # reach the same answer without talking to each other, and the loser stands
    # down rather than both charging ahead.
    def written(read: list[tuple[Claim, int | None]]) -> tuple[Claim, int | None] | None:
        """The comment this call wrote: the edited one, or the own id not there before."""
        found = [
            (c, cid) for c, cid in read
            if "released" not in c and c.get("session") == args.session
            and (cid == own_id if edits else cid is not None and cid not in mine_before)
        ]
        return found[-1] if found else None

    claims_now = find_all_claims(args.number, run)
    mine = written(claims_now)
    if mine is None:
        # My write is not in the read-back (a lagging read): read once more.
        claims_now = find_all_claims(args.number, run)
        mine = written(claims_now)
    if mine is None:
        # Still absent: count it, last in id order.
        mine = (claim, None)
        claims_now.append(mine)
    live_now = _live(claims_now, args.stale_after)
    if live_now and live_now[0][0].get("session") != args.session:
        winner = str(live_now[0][0].get("session"))
        # Retract MY comment, by id: never the winner's.
        if mine[1] is not None:
            write_comment(
                args.number,
                retraction(args.session, "stood down: " + winner + " claimed first"),
                mine[1],
                run,
            )
        print(
            "#" + str(args.number) + " was claimed by " + winner
            + " at the same moment and their claim has the lower comment id. Stood down.",
            file=sys.stderr,
        )
        return 1

    # I hold the issue: my older unreleased comments must not come back later.
    _retract_older(args.number, claims_now, args.session, mine[1], "superseded", run)
    hook = claim_hooks.for_args(args, "claim")
    if hook:
        values = _hook_values(args, args.branch, args.step, with_worktree=True)
        failed = claim_hooks.run(hook[0], values, hook[1])
        if failed != 0:
            # The repository's own system says the issue is taken: withdraw the own claim.
            hook_target = mine[1]
            if hook_target is None:
                # Both read-backs missed the comment: read again, retract the newest one.
                again = [
                    cid for c, cid in find_all_claims(args.number, run)
                    if "released" not in c and c.get("session") == args.session
                    and cid is not None
                ]
                hook_target = max(again) if again else None
            confirmed = False
            if hook_target is not None:
                try:
                    write_comment(
                        args.number, retraction(args.session, "claim hook failed"), hook_target, run
                    )
                    confirmed = True
                except RuntimeError:
                    pass
            print(
                "claim hook claim failed: " + claim_hooks.describe(failed) + "; "
                + ("#" + str(args.number) + " is not claimed." if confirmed
                   else "withdrawal not confirmed for #" + str(args.number)),
                file=sys.stderr,
            )
            return 1
    run(
        [
            "issue",
            "edit",
            str(args.number),
            "--add-label",
            CLAIM_LABEL,
            "--remove-label",
            OPEN_LABEL,
        ]
    )
    print("#" + str(args.number) + " claimed by " + args.session + " on " + args.branch)
    return 0


def cmd_heartbeat(args: Any, run: Run = _run) -> int:
    run = scoped(run, getattr(args, "repo", None))
    claims = find_all_claims(args.number, run)
    own = _own(claims, args.session)
    if own is None:
        other, _ = find_claim(args.number, run)
        if other:
            print(
                "#" + str(args.number) + " is " + str(other.get("session")) + "'s, not yours.",
                file=sys.stderr,
            )
        else:
            print(
                "#" + str(args.number) + " has no claim to beat. Run `claim` first.",
                file=sys.stderr,
            )
        return 1
    existing, comment_id = own
    live = _live(claims, DEFAULT_STALE_AFTER.total_seconds() / 60)
    others = [(c, cid) for c, cid in live if c.get("session") != args.session]
    # A live claim of another session wins over mine when mine is quiet or stolen
    # from, or when it has the lower comment id: say so, write nothing.
    if others and (own not in live or _id(others[0][1]) < _id(comment_id)):
        print(
            "#" + str(args.number) + " is " + str(others[0][0].get("session"))
            + "'s, not yours.",
            file=sys.stderr,
        )
        return 1
    existing["heartbeat"] = now()
    if args.step:
        existing["step"] = args.step
    # Tri-state on purpose: None leaves the flag as it was, so an ordinary
    # heartbeat neither sets nor clears it. Only an explicit --blocked or
    # --unblocked moves it, because "I am still here" and "I am waiting on a
    # human" are different statements and a session says the first far more
    # often than it changes the second.
    if args.blocked is not None:
        if args.blocked:
            existing["blocked"] = True
        else:
            existing.pop("blocked", None)
    write_comment(args.number, render(existing), comment_id, run)
    _after_hook(
        args, "heartbeat",
        _hook_values(args, existing.get("branch"), args.step, with_worktree=True),
    )
    print(
        "#" + str(args.number) + " heartbeat " + existing["heartbeat"]
        + (" [held]" if existing.get("blocked") else "")
        + " - " + existing["step"]
    )
    return 0


def _release_labels(
    number: int, read: list[tuple[Claim, int | None]], mine: set[str], args: Any, run: Run
) -> None:
    """Put the issue back in the pool, but only when nobody else still holds it.

    Labels change only when no live claim of another session remains. `status:ready` is
    added only to an open issue whose only `status:` label is `status:in-progress`;
    unreadable data or a failed or timed-out read of the issue adds nothing.
    """
    stale = getattr(args, "stale_after", None)
    if stale is None:
        stale = DEFAULT_STALE_AFTER.total_seconds() / 60
    if any(c.get("session") not in mine for c, _ in _live(read, stale)):
        return
    edit = ["issue", "edit", str(number)]
    try:
        info = json.loads(run(["issue", "view", str(number), "--json", "state,labels"]))
        names = [lb.get("name", "") for lb in info.get("labels", [])]
        if info.get("state") == "OPEN" and all(
            n == CLAIM_LABEL for n in names if n.startswith("status:")
        ):
            edit += ["--add-label", OPEN_LABEL]
    except (
        ValueError, AttributeError, TypeError, OSError, RuntimeError, subprocess.SubprocessError
    ):
        pass
    run(edit + ["--remove-label", CLAIM_LABEL])


def cmd_release(args: Any, run: Run = _run) -> int:
    run = scoped(run, getattr(args, "repo", None))
    read = find_all_claims(args.number, run)
    own = _own(read, args.session)
    existing, comment_id = own if own else find_claim(args.number, run)
    if not existing:
        print("#" + str(args.number) + " has no claim.", file=sys.stderr)
        return 0
    if existing.get("session") != args.session and not args.force:
        print(
            "#" + str(args.number) + " is " + str(existing.get("session"))
            + "'s. --force to release anyway.",
            file=sys.stderr,
        )
        return 1
    write_comment(
        args.number,
        retraction(
            args.session, args.reason or "", existing.get("runner"), existing.get("stolen_from"),
            branch=existing.get("branch") or None,
        ),
        comment_id,
        run,
    )
    if own:
        _retract_older(args.number, read, args.session, comment_id, args.reason or "", run)
    # The inverse of `claim`: the issue goes back to the pool (`pick` lists ready issues).
    _release_labels(args.number, read, {args.session, str(existing.get("session"))}, args, run)
    _after_hook(args, "release", _hook_values(args))
    print("#" + str(args.number) + " released")
    return 0


#: How far back the recently-updated sweep looks. Generous: its only job is to
#: cover the window in which the label index has not caught up.
RECENT_MINUTES = 15


#: The labels whose issues are read for claims: a parked or reviewed issue keeps its claim
#: after its session goes quiet (profile keys, names from the profile).
CLAIM_KEYS = ("in-progress", "in-review", "needs-owner", "blocked")
DEFAULT_PROFILE = ".factory/factory.yaml"


def _label_names(args: Any) -> dict[str, str]:
    """The label names of the profile `--profile` names (default: that of the working
    directory), over the defaults. One reader, shared with `pick`."""
    from factory_tools import pick  # pick imports this module

    return pick._label_names(getattr(args, "profile", None) or DEFAULT_PROFILE)


def _candidates(run: Run = _run, labels: Sequence[str] = (CLAIM_LABEL,)) -> list[Row]:
    """Issues that might carry a claim, from TWO queries unioned.

    NEITHER QUERY IS TRUSTWORTHY ALONE, and finding that out cost a peer a
    confusing minute: they claimed #153, `claim` confirmed it, and `status`
    immediately answered "No issues are claimed."

    `claim` already reads back through the comments API because the label
    index lags a write by a second or two. `status` did not -- it went
    through the lagging path alone, so the first thing a session does after
    claiming could tell it the claim had not happened. That is the same
    hazard the lock exists to prevent, one layer out: a `status` that
    under-reports invites exactly the double-claim it is meant to stop.

    So: the label query is the cheap wide net, and a recently-updated sweep
    covers the window it has not indexed yet -- posting a claim comment bumps
    `updatedAt` immediately. One extra call, and the comment reads stay
    bounded to what the two sets return rather than every open issue.
    """
    labelled = [
        i
        for label in dict.fromkeys(labels)
        for i in json.loads(
            run(["issue", "list", "--label", label, "--state", "open",
                 "--json", "number,title", "-L", "100"])
        )
    ]
    recent_raw = json.loads(
        run(["issue", "list", "--state", "open", "--json", "number,title,updatedAt",
             "-L", "100"])
    )
    by_number = {i["number"]: {"number": i["number"], "title": i["title"]} for i in labelled}
    for i in recent_raw:
        if age_minutes(i.get("updatedAt", "")) < RECENT_MINUTES:
            by_number.setdefault(i["number"], {"number": i["number"], "title": i["title"]})
    return list(by_number.values())


def _claimed_issues(
    run: Run = _run, args: Any = None, failed: list[str] | None = None
) -> list[Row]:
    """Claim rows of every repository read. `failed` collects the repositories
    that could not be read (each also printed once, as skipped)."""
    out: list[Row] = []
    default = getattr(args, "default_repo", HERE_REPO)
    only = _named(args)
    names = _label_names(args)
    labels = [names[k] for k in CLAIM_KEYS]
    for repo in only or getattr(args, "repos", None) or [default]:
        # The default repository is reached with bare calls, as always.
        scope = scoped(run, None if repo == default else repo)
        rows: list[Row] = []
        try:
            for issue in _candidates(scope, labels):
                claim, _ = find_claim(issue["number"], scope)
                if claim and "released" not in claim:
                    rows.append(
                        {**issue, "repo": repo, "claim": claim,
                         "age": age_minutes(claim.get("heartbeat", ""))}
                    )
        except (RuntimeError, ValueError):
            print("cannot read " + repo + " - skipped", file=sys.stderr)
            if failed is not None:
                failed.append(repo)
            continue
        out.extend(rows)
    return out


def claimed(repos: list[str], run: Run = _run, failed: list[str] | None = None) -> list[Row]:
    """Claim rows (with `repo` and `number`) of the given repositories; `failed`
    collects the ones that could not be read. Every repository is named with -R, so no
    lookup of the current repository (and no process other than `run`) is needed."""
    args = argparse.Namespace(repos=repos, default_repo="", repo=None)
    return _claimed_issues(run, args, failed)


def _named(args: Any) -> list[str]:
    """The repositories named with --repo (one string or several), as a list,
    repeats dropped (case-insensitively) and order kept."""
    repo = getattr(args, "repo", None)
    if not repo:
        return []
    out: list[str] = []
    for r in [repo] if isinstance(repo, str) else list(repo):
        if r.lower() not in (o.lower() for o in out):
            out.append(r)
    return out


def _default_unreadable(args: Any, failed: list[str]) -> bool:
    """The repositories the caller depends on could not be read: every one named
    with --repo, else this repository's, else (no default) every one listed."""
    named = _named(args)
    if named:
        return all(r in failed for r in named)
    default = getattr(args, "default_repo", HERE_REPO)
    if default:
        return default in failed
    return bool(failed) and all(r in failed for r in getattr(args, "repos", None) or [])


def origin_repo(run: Run | None = None) -> str | None:
    """owner/name of the repository `gh` targets from here, or None.

    Asks `gh repo view`, so it agrees with every bare call; falls back to the
    `origin` remote when gh cannot say.
    """
    try:
        data = json.loads((run or _run)(["repo", "view", "--json", "nameWithOwner"]))
        name = data["nameWithOwner"]
        if isinstance(name, str) and name.count("/") == 1:
            return name
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        pass
    try:
        proc = subprocess.run(
            ["git", "remote", "get-url", "origin"], capture_output=True, text=True,
            creationflags=no_window(),
        )
    except OSError:
        return None
    # Drop `scheme://userinfo@` first: a remote may carry a token, which is never kept.
    url = re.sub(r"^([a-z][a-z0-9+.-]*://)[^/@]*@", r"", proc.stdout.strip())
    match = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", url)
    return match.group(1) if proc.returncode == 0 and match else None


def resolve_scope(args: Any) -> None:
    """Fill in repos, default_repo and clones for status and stale.

    The default repository is the one `gh` targets from here (bare calls).
    Outside a repository there is no default and every repository is named
    with -R: from --repo, else from the list file. With --repo the default list
    file is still read, silently, for clone paths only.
    """
    here = origin_repo()
    args.default_repo = here or ""
    path = getattr(args, "repos_file", None)
    if _named(args):
        args.repos, args.clones = [], {}
        file = Path(path or os.environ.get("LF_REPOS_FILE") or REPOS_FILE)
        try:
            args.clones = {
                e["repo"]: e["clone"] for e in _parse_repos_file(file) if e.get("clone")
            }
        except (OSError, ValueError):
            if path:
                print("warning: " + str(file) + " (repos.yaml) is missing or unreadable",
                      file=sys.stderr)
        return
    args.repos, _, args.clones = read_repos(Path(path) if path else None, here or "")


def _no_scope(args: Any) -> bool:
    """No repository to read at all; says so, and the caller exits 1."""
    if _named(args) or getattr(args, "repos", None) or getattr(args, "default_repo", ""):
        return False
    print("no repository here and no list file: pass --repo owner/name", file=sys.stderr)
    return True


class RepoAction(argparse.Action):
    """--repo, repeatable: a single value stays a string, several become a list."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        current = getattr(namespace, self.dest, None)
        if current is None:
            setattr(namespace, self.dest, values)
        elif isinstance(current, str):
            setattr(namespace, self.dest, [current, values])
        else:
            current.append(values)


def cmd_unpark(args: Any, run: Run = _run) -> int:
    """Hand a parked (needs-owner or blocked) issue back: release every claim on it, name the
    branch to continue, relabel to ready. The branch stays reserved for the next claim."""
    run = scoped(run, getattr(args, "repo", None))
    n = str(args.number)
    names = _label_names(args)
    info = json.loads(run(["issue", "view", n, "--json", "labels"]))
    have = {lb.get("name", "") for lb in info.get("labels", [])}
    parked = [names[k] for k in ("needs-owner", "blocked") if names[k] in have]
    if not parked:
        print("#" + n + " is not parked.", file=sys.stderr)
        return 1
    read = find_all_claims(args.number, run)
    held = [c for c, _ in _live(read, DEFAULT_STALE_AFTER.total_seconds() / 60)]
    other = next((c for c in held if c.get("session") != args.session), None)
    if other and not args.force:
        print(
            "#" + n + " is claimed by " + str(other.get("session")) + " (fresh). --force to"
            " un-park anyway.",
            file=sys.stderr,
        )
        return 1
    shown = [(c, cid) for c, cid in read if not _hidden(c, cid, read)]
    mine = [(c, cid) for c, cid in shown if "released" not in c]
    if not mine and shown:
        # The newest claim was released in the ordinary way (a take-over parked by its holder):
        # its branch is the one to continue.
        c, cid = max(shown, key=lambda x: _id(x[1]))
        if c.get("branch") and not c.get("reserved_branch"):
            mine = [(c, cid)]
    for c, cid in read:
        if "released" not in c and _hidden(c, cid, read) and cid is not None:
            # A claim a later one replaced: released too, but never named or reserved.
            write_comment(
                args.number,
                retraction(
                    args.session, "un-parked; replaced by a later claim",
                    c.get("runner"), c.get("stolen_from"),
                ),
                cid,
                run,
            )
    for c, cid in mine:
        branch = c.get("branch")
        write_comment(
            args.number,
            retraction(
                args.session,
                "un-parked; " + ("continue branch " + str(branch) if branch
                                 else "(no branch recorded)"),
                c.get("runner"), c.get("stolen_from"), branch or None,
            ),
            cid,
            run,
        )
        print("#" + n + " un-parked; " + ("continue branch " + str(branch) if branch
                                         else "(no branch recorded)"))
    if not mine:
        print("#" + n + " un-parked (no claim to release)")
    edit = ["issue", "edit", n, "--add-label", names["ready"]]
    for label in parked:
        edit += ["--remove-label", label]
    run(edit)
    return 0


def cmd_status(args: Any, run: Run = _run) -> int:
    failed: list[str] = []
    rows = _claimed_issues(run, args, failed)
    if _default_unreadable(args, failed):
        # Silence here would read as "nothing is claimed" and invite a double claim.
        return 1
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    if not rows:
        print("No issues are claimed.")
        return 0
    print("    #  repo                         session        runner               age  branch"
          "                                 step")
    for r in sorted(rows, key=lambda r: -r["age"]):
        c = r["claim"]
        print(
            format(r["number"], ">5") + "  "
            + format(r["repo"], "<28") + " "
            + format(c.get("session", ""), "<14") + " "
            + format(runner_label(c), "<20") + " "
            + format(r["age"], ">5.0f") + "m  "
            + format(c.get("branch", ""), "<38") + " "
            # A held claim reads as abandoned at a glance otherwise -- the age
            # is the same number either way, and the age is what a reader
            # scans. Saying it here means nobody has to run `stale` to find out
            # that a five-hour-old claim is deliberate.
            + ("[held] " if c.get("blocked") else "")
            + str(c.get("step", ""))
        )
    return 0


def cmd_stale(args: Any, run: Run = _run) -> int:
    """Claims nobody has touched recently -- the recovery path.

    Prints the BRANCH, because the point is not to free the issue, it is to let
    the next session continue work that already exists. An issue released
    without its branch sends someone back to the beginning, which is the
    duplicated effort this file is here to stop.

    SILENCE HAS TWO CAUSES AND THEY WANT OPPOSITE RESPONSES. This command
    measures silence, and for a long time offered `--steal` under everything it
    found. But a session that DIED waiting is safe to take over, and one that
    is WAITING ON A HUMAN is not: stealing a parked claim duplicates work that
    is already finished, which is the precise collision this file exists to
    prevent.

    The asymmetry decides the default. Failing to steal a dead claim costs
    delay; stealing a live one costs two sessions writing the same code. So a
    claim whose holder said it was blocked is still LISTED -- visibility is the
    whole point and hiding it would be worse -- but the take-over command is
    withheld, because a suggestion printed under a claim that is merely patient
    is what makes the wrong thing the easy thing.

    Found for real, not reasoned: two sessions sat five days awaiting an
    owner's decision on a push. Both claims read as stale and stealable, and
    both were holding finished work.
    """
    failed: list[str] = []
    claimed = _claimed_issues(run, args, failed)
    if _default_unreadable(args, failed):
        return 1
    rows = [r for r in claimed if r["age"] >= args.older_than]
    if not rows:
        print("No claim is older than " + format(args.older_than, ".0f") + "m.")
        return 0
    for r in rows:
        c = r["claim"]
        other = r["repo"] != getattr(args, "default_repo", HERE_REPO)
        clone = getattr(args, "clones", {}).get(r["repo"])
        git = "git -C '" + clone.replace("\\", "/") + "' " if other and clone else "git "
        common = (
            "#" + str(r["number"]) + " " + r["title"] + NL
            + "    repo       " + r["repo"] + NL
            + "    claimed by " + str(c.get("session"))
            + " (" + runner_label(c) + ")"
            + " - silent " + format(r["age"], ".0f") + "m" + NL
            + "    branch     " + str(c.get("branch")) + NL
            + "    worktree   " + (str(c.get("worktree")) or "(not recorded)") + NL
            + "    last step  " + str(c.get("step")) + NL
            + "    continue   " + git + "fetch origin && " + git + "log --oneline origin/main.."
            + str(c.get("branch")) + NL
        )
        if c.get("blocked"):
            # Absence of the key means not blocked, so every claim written
            # before this flag existed stays stealable. The alternative --
            # treating unknown as held -- would freeze them all on one deploy.
            print(
                common
                + "    HELD       deliberately, blocked on something off this"
                + " machine. Do NOT steal:" + NL
                + "               the work is probably finished and parked."
                + " Ask " + str(c.get("session")) + " first." + NL
            )
            continue
        print(
            common
            + "    take over  python -m factory_tools claim " + str(r["number"])
            + " --session <you> --branch " + str(c.get("branch"))
            + (" --repo " + r["repo"] if other else "")
            + " --steal --reason 'session gone'" + NL
        )
    return 0


def _scoped_command(cmd: Callable[..., int]) -> Callable[..., int]:
    """The command-line form of status/stale: resolves the scope from the checkout
    (which runs `gh` and `git`) first. Direct in-process calls skip all of that."""

    def handler(args: Any) -> int:
        resolve_scope(args)
        if _no_scope(args):
            return 1
        return cmd(args)

    return handler


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Advisory per-issue locking for parallel sessions."
    )
    add_commands(p.add_subparsers(dest="cmd", required=True))
    return p


def add_commands(sub: Any) -> None:
    """Register claim, heartbeat, release, status and stale on a subparsers action."""

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("number", type=int)
        sp.add_argument(
            "--session", required=True, help="this session's name, from ListAgents"
        )
        sp.add_argument("--repo", help="owner/name, when not this repository")

    def profile_arg(sp: argparse.ArgumentParser) -> None:
        sp.add_argument(
            "--profile", help="label names from this profile (default: " + DEFAULT_PROFILE + ")"
        )

    c = sub.add_parser("claim", help="take an issue, or fail if someone live holds it")
    common(c)
    c.add_argument("--branch", required=True)
    c.add_argument("--worktree")
    c.add_argument("--step")
    c.add_argument("--steal", action="store_true")
    c.add_argument("--reason")
    c.add_argument("--agent", help="runner agent (env FACTORY_RUNNER_AGENT, default claude)")
    c.add_argument("--host", help="runner host label (env FACTORY_RUNNER_HOST, default random)")
    c.add_argument(
        "--stale-after", type=float, default=DEFAULT_STALE_AFTER.total_seconds() / 60
    )
    c.set_defaults(func=cmd_claim)

    h = sub.add_parser("heartbeat", help="say you are still here, and what you are doing")
    common(h)
    h.add_argument("--step")
    h.add_argument("--worktree", help="for the heartbeat hook (default: the working directory)")
    # Tri-state: absent leaves the flag alone, so an ordinary heartbeat does
    # not silently clear a block. Only an explicit flag moves it.
    h.add_argument(
        "--blocked", dest="blocked", action="store_true", default=None,
        help="waiting on someone off this machine; `stale` will not offer a steal",
    )
    h.add_argument(
        "--unblocked", dest="blocked", action="store_false",
        help="the wait is over; the claim becomes stealable again if it goes quiet",
    )
    h.set_defaults(func=cmd_heartbeat)

    r = sub.add_parser("release", help="hand the issue back")
    common(r)
    r.add_argument("--reason")
    r.add_argument("--force", action="store_true")
    r.set_defaults(func=cmd_release)

    s = sub.add_parser("status", help="who holds what")
    s.add_argument("--json", action="store_true")
    s.add_argument("--repo", action=RepoAction, help="owner/name, repeatable: only these")
    s.add_argument("--repos-file", help="repositories list (- repo: owner/name)")
    profile_arg(s)
    s.set_defaults(func=_scoped_command(cmd_status))

    t = sub.add_parser(
        "stale", help="claims whose session has gone quiet, and how to continue them"
    )
    t.add_argument(
        "--older-than", type=float, default=DEFAULT_STALE_AFTER.total_seconds() / 60
    )
    t.add_argument("--repo", action=RepoAction, help="owner/name, repeatable: only these")
    t.add_argument("--repos-file", help="repositories list (- repo: owner/name)")
    profile_arg(t)
    t.set_defaults(func=_scoped_command(cmd_stale))

    u = sub.add_parser("unpark", help="release a parked issue's claim and make it ready again")
    common(u)
    profile_arg(u)
    u.add_argument("--force", action="store_true", help="also release a fresh claim of another")
    u.set_defaults(func=cmd_unpark)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
