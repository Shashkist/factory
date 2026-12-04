"""Unit tests for what the claims port adds to LF's issue_lock: several --repo values,
--repos-file, the origin default, and failure handling across several repositories."""

import json
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from factory_tools import claims

A = "Shashkist/factory"
B = "Shashkist/Learning_factory"
C = "Shashkist/other"


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class Gh:
    """Fake gh: one claimed #5 per repository, `broken` repositories fail."""

    def __init__(self, broken: tuple[str, ...] = ()) -> None:
        self.broken = set(broken)
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(argv)
        repo = argv[argv.index("-R") + 1] if "-R" in argv else "(bare)"
        if repo in self.broken:
            raise RuntimeError("gh failed")
        if argv[:2] == ["issue", "view"]:
            body = claims.render(
                {"session": "s-" + repo, "branch": "f/5-x", "worktree": "",
                 "claimed": now_iso(), "heartbeat": now_iso(), "step": "x"}
            )
            return json.dumps({"comments": [{"body": body, "url": "u#issuecomment-1"}]})
        if argv[:2] == ["issue", "list"]:
            return json.dumps([{"number": 5, "title": "t", "updatedAt": now_iso()}])
        return ""


def parse(*argv: str) -> Namespace:
    return claims.build_parser().parse_args(argv)


def test_one_repo_value_stays_a_string() -> None:
    assert parse("status", "--repo", A).repo == A


def test_several_repo_values_become_a_list() -> None:
    assert parse("status", "--repo", A, "--repo", B).repo == [A, B]
    assert parse("stale", "--repo", A, "--repo", B, "--repo", C).repo == [A, B, C]


def test_no_repo_value_is_none() -> None:
    args = parse("status")
    assert args.repo is None and args.repos_file is None


def test_repos_file_option_is_parsed() -> None:
    assert parse("stale", "--repos-file", "x.yaml").repos_file == "x.yaml"


def test_status_reads_every_named_repository_with_dash_r(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = Gh()
    args = Namespace(json=True, repo=[A, B], default_repo="", repos=[], clones={})
    assert claims.cmd_status(args, gh) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["repo"] for r in rows] == [A, B]
    assert all("-R" in c for c in gh.calls)


def test_one_unreadable_repository_of_several_is_skipped_and_exit_zero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = Namespace(json=True, repo=[A, C], default_repo="", repos=[], clones={})
    assert claims.cmd_status(args, Gh(broken=(C,))) == 0
    cap = capsys.readouterr()
    assert [r["repo"] for r in json.loads(cap.out)] == [A]
    assert C in cap.err


def test_all_named_repositories_unreadable_exits_nonzero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = Namespace(json=True, repo=[A, C], default_repo="", repos=[], clones={})
    assert claims.cmd_status(args, Gh(broken=(A, C))) == 1
    assert "[]" not in capsys.readouterr().out


def test_resolve_scope_reads_the_named_repos_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: A)
    listing = tmp_path / "repos.yaml"
    listing.write_text("- repo: " + A + "\n- repo: " + C + "\n  clone: C:\\c\n", encoding="utf-8")
    args = Namespace(repo=None, repos_file=str(listing))
    claims.resolve_scope(args)
    assert args.repos == [A, C]
    assert args.default_repo == A
    assert args.clones == {C: "C:\\c"}


def test_resolve_scope_honours_the_lf_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = tmp_path / "repos.yaml"
    listing.write_text("- repo: " + A + "\n- repo: " + C + "\n", encoding="utf-8")
    monkeypatch.setenv("LF_REPOS_FILE", str(listing))
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: A)
    args = Namespace(repo=None, repos_file=None)
    claims.resolve_scope(args)
    assert args.repos == [A, C]


def test_resolve_scope_with_repo_and_no_file_does_not_read_a_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: None)
    args = Namespace(repo=A, repos_file=None)
    claims.resolve_scope(args)
    assert args.default_repo == "" and args.repos == []
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/Shashkist/factory.git",
        "https://github.com/Shashkist/factory",
        "git@github.com:Shashkist/factory.git",
    ],
)
def test_origin_repo_parses_remote_urls(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Proc:
        returncode = 0
        stdout = url + "\n"

    monkeypatch.setattr(claims, "_run", lambda argv: (_ for _ in ()).throw(RuntimeError("no")))
    monkeypatch.setattr(claims.subprocess, "run", lambda *a, **k: Proc())
    assert claims.origin_repo() == A


def test_origin_repo_is_none_without_a_remote(monkeypatch: pytest.MonkeyPatch) -> None:
    class Proc:
        returncode = 2
        stdout = ""

    monkeypatch.setattr(claims, "_run", lambda argv: (_ for _ in ()).throw(RuntimeError("no")))
    monkeypatch.setattr(claims.subprocess, "run", lambda *a, **k: Proc())
    assert claims.origin_repo() is None


def test_origin_repo_is_what_gh_targets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claims, "_run", lambda argv: json.dumps({"nameWithOwner": C}))
    assert claims.origin_repo() == C


def test_all_unreadable_without_a_default_exits_one() -> None:
    args = Namespace(json=True, repo=None, default_repo="", repos=[A, C], clones={})
    assert claims.cmd_status(args, Gh(broken=(A, C))) == 1
    args = Namespace(older_than=0.0, repo=None, default_repo="", repos=[A, C], clones={})
    assert claims.cmd_stale(args, Gh(broken=(A, C))) == 1


def test_one_readable_without_a_default_exits_zero() -> None:
    args = Namespace(json=True, repo=None, default_repo="", repos=[A, C], clones={})
    assert claims.cmd_status(args, Gh(broken=(C,))) == 0


def test_no_repository_and_no_file_exits_one_and_says_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: None)
    assert claims.main(["status", "--json"]) == 1
    assert "--repo" in capsys.readouterr().err


def test_no_origin_uses_only_the_file_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: None)
    listing = tmp_path / "repos.yaml"
    listing.write_text("- repo: " + C + "\n", encoding="utf-8")
    args = Namespace(repo=None, repos_file=str(listing))
    claims.resolve_scope(args)
    assert args.repos == [C] and args.default_repo == ""
    assert capsys.readouterr().err == ""


def test_in_process_calls_start_no_process(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> None:
        raise AssertionError("a real process was started")

    monkeypatch.setattr(claims.subprocess, "run", boom)
    monkeypatch.setattr(claims.subprocess, "Popen", boom)
    gh = Gh()
    assert [r["repo"] for r in claims.claimed([A], gh)] == [A]
    assert claims.cmd_status(Namespace(json=True, repo=None), gh) == 0
    assert claims.cmd_stale(Namespace(older_than=0.0, repo=None), gh) == 0


def test_command_line_resolves_scope_but_direct_call_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []
    scoped: list[str] = []
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: seen.append(1) or A)
    assert claims.cmd_status(Namespace(json=True, repo=None), Gh()) == 0
    assert seen == []
    # The command line wraps the command found at parse time; a stub keeps the real gh out
    # (cmd_status's own default runner is bound at definition time, so patching _run is not enough).
    monkeypatch.setattr(claims, "cmd_status", lambda args: scoped.append(args.default_repo) or 0)
    assert claims.main(["status", "--json"]) == 0
    assert seen == [1] and scoped == [A]


def test_named_repos_file_that_cannot_be_read_warns_with_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: None)
    args = Namespace(repo=A, repos_file=str(tmp_path / "nope.yaml"))
    claims.resolve_scope(args)
    assert "nope.yaml" in capsys.readouterr().err


def test_origin_fallback_never_keeps_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    class Proc:
        returncode = 0
        stdout = "https://user:s3cret@github.com/Shashkist/factory.git"

    def no_gh(argv: list[str]) -> str:
        raise RuntimeError("no")

    monkeypatch.setattr(claims.subprocess, "run", lambda *a, **k: Proc())
    assert claims.origin_repo(no_gh) == A
    Proc.stdout = "https://tok@github.com/Shashkist/factory"
    assert claims.origin_repo(no_gh) == A


def test_repo_with_the_default_file_reads_clones_silently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    monkeypatch.setattr(claims, "origin_repo", lambda run=None: None)
    (tmp_path / "docs" / "factory").mkdir(parents=True)
    (tmp_path / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: " + A + "\n  clone: C:\\a\n- repo: " + C + "\n", encoding="utf-8"
    )
    args = Namespace(repo=A, repos_file=None)
    claims.resolve_scope(args)
    assert args.repos == [] and args.clones == {A: "C:\\a"}
    assert capsys.readouterr().err == ""


def test_repeated_repo_values_are_dropped_case_insensitively(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = Namespace(json=True, repo=[A, A.lower(), C, A], default_repo="", repos=[], clones={})
    assert claims.cmd_status(args, Gh()) == 0
    assert [r["repo"] for r in json.loads(capsys.readouterr().out)] == [A, C]


def test_take_over_line_uses_the_factory_tools_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args: Any = Namespace(older_than=0.0, repo=[A], default_repo="", repos=[], clones={})
    assert claims.cmd_stale(args, Gh()) == 0
    out = capsys.readouterr().out
    assert "python -m factory_tools claim 5" in out and "--repo " + A in out


def _c(session: str, **extra: Any) -> dict[str, Any]:
    return {"session": session, "heartbeat": datetime.now(UTC).isoformat(), **extra}


def test_a_steal_hides_only_older_claims_of_the_stolen_session() -> None:
    a1, b2 = _c("a"), _c("b", stolen_from="a")
    a3 = _c("a", stolen_from="b")
    live = claims._live([(a1, 1), (b2, 2), (a3, 3)], 60)
    assert [cid for _, cid in live] == [3]


def test_a_claim_without_a_comment_id_sorts_last() -> None:
    live = claims._live([(_c("x"), None), (_c("y"), 7)], 60)
    assert [c["session"] for c, _ in live] == ["y", "x"]


def test_the_host_label_is_created_once_and_reread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(claims, "_config_dir", lambda: tmp_path)
    first = claims.default_host()
    assert claims.default_host() == first
    assert (tmp_path / "host-label").read_text(encoding="utf-8").strip() == first


@pytest.mark.parametrize(
    "content", [b"", b"  \n", b"\xff\xfe\x00bad", b"not-a-label", b"host-zz"]
)
def test_an_invalid_host_label_file_is_replaced_once_with_one_note(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    content: bytes,
) -> None:
    monkeypatch.setattr(claims, "_config_dir", lambda: tmp_path)
    (tmp_path / "host-label").write_bytes(content)
    first = claims.default_host()
    err = capsys.readouterr().err
    assert claims.HOST_LABEL.fullmatch(first)
    assert len(err.splitlines()) == 1 and "invalid" in err and "replaced" in err
    assert (tmp_path / "host-label").read_text(encoding="utf-8").strip() == first
    assert [p.name for p in tmp_path.iterdir()] == ["host-label"]
    assert claims.default_host() == first
    assert capsys.readouterr().err == ""


def test_a_valid_host_label_file_is_not_rewritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(claims, "_config_dir", lambda: tmp_path)
    (tmp_path / "host-label").write_bytes(b" host-0a1b2c3d ")
    assert claims.default_host() == "host-0a1b2c3d"
    assert (tmp_path / "host-label").read_bytes() == b" host-0a1b2c3d "
    assert capsys.readouterr().err == ""


def test_a_valid_label_saved_with_a_bom_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(claims, "_config_dir", lambda: tmp_path)
    (tmp_path / "host-label").write_bytes(b"\xef\xbb\xbfhost-0a1b2c3d\r\n")
    assert claims.default_host() == "host-0a1b2c3d"
    assert capsys.readouterr().err == ""


def test_a_repair_returns_the_label_that_is_in_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that loses the race to replace the file returns the winner's label."""
    monkeypatch.setattr(claims, "_config_dir", lambda: tmp_path)
    (tmp_path / "host-label").write_bytes(b"")

    def other_wins(src: object, dst: object) -> None:
        Path(str(src)).unlink()
        Path(str(dst)).write_text("host-aaaaaaaa\n", encoding="utf-8")

    monkeypatch.setattr(claims.os, "replace", other_wins)
    assert claims.default_host() == "host-aaaaaaaa"


class Issue:
    """Fake gh with one issue #5 whose comments can be posted and edited."""

    def __init__(self) -> None:
        self.bodies: dict[int, str] = {}
        self.next_id = 100
        self.state = "OPEN"
        self.labels = ["status:in-progress"]
        self.edits: list[list[str]] = []

    def seed(self, session: str, heartbeat_ago: int = 0, **extra: Any) -> int:
        beat = (datetime.now(UTC) - timedelta(minutes=heartbeat_ago)).replace(microsecond=0)
        data = {"session": session, "branch": "f/5-x", "worktree": "", "claimed": now_iso(),
                "heartbeat": beat.isoformat(), "step": "x", **extra}
        return self.post(claims.render(data))

    def post(self, body: str) -> int:
        self.bodies[self.next_id] = body
        self.next_id += 1
        return self.next_id - 1

    def __call__(self, argv: list[str]) -> str:
        if argv[:2] == ["issue", "edit"]:
            self.edits.append(argv[3:])
        if argv[:2] == ["issue", "view"] and "state,labels" in argv:
            return json.dumps({"state": self.state, "labels": [{"name": n} for n in self.labels]})
        if argv[:2] == ["issue", "view"]:
            return json.dumps({"comments": [
                {"body": b, "url": "u#issuecomment-" + str(i)} for i, b in self.bodies.items()
            ]})
        if argv[:2] == ["issue", "comment"]:
            self.post(argv[argv.index("--body") + 1])
        if argv[:1] == ["api"]:
            self.bodies[int(argv[3].rsplit("/", 1)[1])] = argv[5][len("body="):]
        return ""

    def claim(self, session: str, *extra: str) -> int:
        args = parse("claim", "5", "--session", session, "--branch", "f/5-x",
                     "--host", "h", *extra)
        return claims.cmd_claim(args, self)

    def release(self, session: str) -> int:
        return claims.cmd_release(parse("release", "5", "--session", session), self)
    def found(self) -> bool:
        return claims.find_claim(5, self)[0] is not None

    def released(self, comment_id: int) -> bool:
        parsed = claims.parse_claim(self.bodies[comment_id])
        return parsed is not None and "released" in parsed


def test_release_after_a_steal_hides_the_stolen_claim() -> None:
    gh = Issue()
    gh.seed("gone", heartbeat_ago=300)
    assert gh.claim("s", "--steal", "--reason", "gone") == 0
    assert gh.release("s") == 0
    assert not gh.found()


def test_a_plain_claim_over_a_quiet_claim_records_stolen_from() -> None:
    gh = Issue()
    gh.seed("gone", heartbeat_ago=300)
    assert gh.claim("s") == 0
    assert claims.find_all_claims(5, gh)[-1][0]["stolen_from"] == "gone"
    assert gh.release("s") == 0
    assert not gh.found()


def test_a_repeated_claim_keeps_stolen_from() -> None:
    gh = Issue()
    gh.seed("gone", heartbeat_ago=300)
    assert gh.claim("s") == 0
    assert gh.claim("s") == 0
    assert claims.find_all_claims(5, gh)[-1][0]["stolen_from"] == "gone"


def test_release_retracts_every_older_comment_of_the_session() -> None:
    gh = Issue()
    gh.seed("s", heartbeat_ago=300)
    assert gh.claim("s") == 0
    assert gh.release("s") == 0
    assert all("released" in c for c, _ in claims.find_all_claims(5, gh))
    assert claims.cmd_heartbeat(parse("heartbeat", "5", "--session", "s"), gh) == 1


def test_a_winning_reclaim_retracts_the_older_own_comment() -> None:
    gh = Issue()
    old = gh.seed("s", heartbeat_ago=300)
    assert gh.claim("s") == 0
    assert gh.released(old)


def test_claims_without_stolen_from_do_not_hide_each_other() -> None:
    a = ({"session": "a", "heartbeat": now_iso()}, 1)
    b = ({"session": "b", "heartbeat": now_iso()}, 2)
    assert claims._live([a, b], 60) == [a, b]
    assert not claims._hidden({}, 1, [({}, 2)])


def test_a_late_retraction_finds_the_new_comment_next_to_a_quiet_own_one() -> None:
    gh = Issue()
    quiet = gh.seed("s", heartbeat_ago=300)
    gh.seed("rival")
    lag = {"left": 1}

    def lagging(argv: list[str]) -> str:
        out = gh(argv)
        if argv[:2] == ["issue", "view"] and lag["left"] and "-102" in out:
            lag["left"] -= 1
            data = json.loads(out)
            data["comments"] = [c for c in data["comments"] if not c["url"].endswith("-102")]
            return json.dumps(data)
        return out

    args = parse("claim", "5", "--session", "s", "--branch", "b", "--host", "h")
    assert claims.cmd_claim(args, lagging) == 1
    assert gh.released(102)
    assert not gh.released(quiet)


def test_release_puts_the_issue_back_in_the_pool() -> None:
    gh = Issue()
    gh.seed("s")
    assert gh.release("s") == 0
    assert gh.edits == [
        ["--add-label", "status:ready", "--remove-label", "status:in-progress"]
    ]


def test_release_of_a_closed_shipped_issue_adds_no_ready() -> None:
    gh = Issue()
    gh.seed("s")
    gh.state, gh.labels = "CLOSED", ["status:done", "status:in-progress"]
    assert gh.release("s") == 0
    assert gh.edits == [["--remove-label", "status:in-progress"]]


@pytest.mark.parametrize("other", ["status:parked", "status:in-review"])
def test_release_does_not_make_a_parked_or_reviewed_issue_ready(other: str) -> None:
    gh = Issue()
    gh.seed("s")
    gh.labels = [other, "status:in-progress"]
    assert gh.release("s") == 0
    assert gh.edits == [["--remove-label", "status:in-progress"]]


def test_release_by_a_stolen_from_session_leaves_the_labels() -> None:
    gh = Issue()
    gh.seed("gone")
    assert gh.claim("thief", "--steal", "--reason", "gone") == 0
    gh.edits.clear()
    assert gh.release("gone") == 0
    assert gh.edits == []


def test_release_with_unreadable_issue_data_adds_nothing() -> None:
    gh = Issue()
    gh.seed("s")

    def broken(argv: list[str]) -> str:
        return "not json" if "state,labels" in argv else gh(argv)

    assert claims.cmd_release(parse("release", "5", "--session", "s"), broken) == 0
    assert gh.edits == [["--remove-label", "status:in-progress"]]


@pytest.mark.parametrize("error", ["failed: HTTP 502", "timed out"])
def test_release_with_a_failed_issue_read_still_removes_in_progress(error: str) -> None:
    gh = Issue()
    gh.seed("s")

    def failing(argv: list[str]) -> str:
        if "state,labels" in argv:
            raise RuntimeError("gh " + " ".join(argv) + " " + error)
        return gh(argv)

    assert claims.cmd_release(parse("release", "5", "--session", "s"), failing) == 0
    assert gh.edits == [["--remove-label", "status:in-progress"]]


def test_a_repeated_claim_keeps_stolen_from_and_steal_reason() -> None:
    gh = Issue()
    gh.seed("gone", heartbeat_ago=300)
    assert gh.claim("s", "--steal", "--reason", "gone for good") == 0
    assert gh.claim("s") == 0
    last = claims.find_all_claims(5, gh)[-1][0]
    assert (last["stolen_from"], last["steal_reason"]) == ("gone", "gone for good")
