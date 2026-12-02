"""Unit tests for D72: the runner identity in a claim, and the race decided by comment id."""

import json
import re
from argparse import Namespace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from factory_tools import claims


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def test_default_host_is_random_kept_in_the_config_folder_and_not_the_machine_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    host = claims.default_host()
    assert re.fullmatch(r"host-[0-9a-f]{8}", host)
    assert claims.default_host() == host
    assert (tmp_path / "factory-tools" / "host-label").read_text().strip() == host


def test_default_host_in_an_unusable_folder_is_fresh_and_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("LOCALAPPDATA", str(blocker))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(blocker))
    assert re.fullmatch(r"host-[0-9a-f]{8}", claims.default_host())
    assert capsys.readouterr().err.strip()


def test_runner_label() -> None:
    assert claims.runner_label({"session": "s"}) == "unknown"
    assert claims.runner_label({"runner": {"agent": "a", "host": "h"}}) == "a@h"


class Issue:
    """gh over one issue: comments with server ids; a post gets the next id."""

    def __init__(self, bodies: list[str]) -> None:
        self.comments = {1000 + i: b for i, b in enumerate(bodies)}
        self.writes: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str:
        if argv[:2] == ["issue", "view"]:
            return json.dumps(
                {"comments": [{"body": b, "url": "u#issuecomment-" + str(i)}
                              for i, b in self.comments.items()]}
            )
        self.writes.append(argv)
        if argv[:2] == ["issue", "comment"]:
            self.comments[max(self.comments, default=999) + 1] = argv[argv.index("--body") + 1]
        elif argv[0] == "api":
            self.comments[int(argv[3].rsplit("/", 1)[1])] = argv[-1][len("body="):]
        return ""


def claim_body(session: str, ago: float = 1) -> str:
    beat = (datetime.now(UTC) - timedelta(minutes=ago)).replace(microsecond=0).isoformat()
    return claims.render(
        {"session": session, "branch": "b", "worktree": "", "claimed": beat,
         "heartbeat": beat, "step": "x"}
    )


def args_for(session: str = "me", steal: bool = False) -> Namespace:
    return Namespace(
        number=5, session=session, branch="b", worktree="", step="", steal=steal,
        reason="gone" if steal else "", stale_after=90.0, agent="claude", host="h", repo=None,
    )


def test_a_claim_over_a_released_comment_posts_a_new_one() -> None:
    gh = Issue([claims.retraction("me", "")])
    assert claims.cmd_claim(args_for(), gh) == 0
    assert gh.writes[0][:2] == ["issue", "comment"]
    assert len(gh.comments) == 2


def test_a_loser_retracts_only_its_own_comment_and_names_the_winner(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = Issue([])
    posted = {"n": 0}

    def racing(argv: list[str]) -> str:
        out = gh(argv)
        if argv[:2] == ["issue", "comment"] and not posted["n"]:
            posted["n"] = 1
            gh.comments[1] = claim_body("rival")
        return out

    assert claims.cmd_claim(args_for(), racing) == 1
    assert "Stood down" in capsys.readouterr().err
    patched = [w[3] for w in gh.writes if w[0] == "api"]
    assert len(patched) == 1 and not patched[0].endswith("/1")
    assert "released" not in claims.parse_claim(gh.comments[1]) or False


def test_a_steal_posts_a_new_comment_and_hides_the_stolen_claim() -> None:
    old = claim_body("gone")
    gh = Issue([old])
    assert claims.cmd_claim(args_for(steal=True), gh) == 0
    assert gh.comments[1000] == old
    assert len(gh.comments) == 2
    found, _ = claims.find_claim(5, gh)
    assert found is not None and found["session"] == "me"


def test_a_heartbeat_of_the_higher_id_claim_is_refused_and_writes_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = Issue([claim_body("rival"), claim_body("me")])
    beat = Namespace(number=5, session="me", step=None, blocked=None, repo=None)
    assert claims.cmd_heartbeat(beat, gh) == 1
    assert "rival" in capsys.readouterr().err
    assert gh.writes == []


def test_no_live_claim_in_the_read_back_does_not_stand_down() -> None:
    assert claims.cmd_claim(args_for(), Issue([])) == 0


def test_release_keeps_the_runner() -> None:
    body = claims.retraction("me", "done", {"agent": "a", "host": "h"})
    claim = claims.parse_claim(body)
    assert claim is not None and claims.runner_label(claim) == "a@h"
