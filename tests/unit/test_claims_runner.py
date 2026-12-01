"""Unit tests for D72: the runner identity in a claim, and the overwritten racer."""

import json
from argparse import Namespace
from datetime import UTC, datetime

import pytest

from factory_tools import claims


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def test_default_host_is_a_hash_label_without_the_machine_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(claims.socket, "gethostname", lambda: "My-Secret-Box")
    host = claims.default_host()
    assert host == "host-" + claims.hashlib.sha256(b"My-Secret-Box").hexdigest()[:8]
    assert "secret" not in host.lower()


def test_runner_label() -> None:
    assert claims.runner_label({"session": "s"}) == "unknown"
    assert claims.runner_label({"runner": {"agent": "a", "host": "h"}}) == "a@h"


class Overwritten:
    """gh whose PATCH is immediately overwritten by a rival's claim."""

    def __init__(self) -> None:
        self.body = claims.retraction("old", "")
        self.writes: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str:
        if argv[:2] == ["issue", "view"]:
            return json.dumps({"comments": [{"body": self.body, "url": "u#issuecomment-7"}]})
        self.writes.append(argv)
        if argv[0] == "api":
            self.body = claims.render(
                {"session": "rival", "branch": "b", "worktree": "", "claimed": now_iso(),
                 "heartbeat": now_iso(), "step": "x"}
            )
        return ""


def test_an_overwritten_racer_stands_down_and_writes_nothing_more(
    capsys: pytest.CaptureFixture[str],
) -> None:
    gh = Overwritten()
    args = Namespace(
        number=5, session="me", branch="b", worktree="", step="", steal=False, reason="",
        stale_after=90.0, agent="claude", host="h", repo=None,
    )
    assert claims.cmd_claim(args, gh) == 1
    err = capsys.readouterr().err
    assert "Stood down" in err and "rival" in err
    assert len(gh.writes) == 1 and gh.writes[0][0] == "api"
