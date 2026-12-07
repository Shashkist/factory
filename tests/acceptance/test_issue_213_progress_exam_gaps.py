"""Issue #213: exam gaps of `factory-tools progress` after LF retired its own progress-script exams.

Observed from outside only: the CLI (`progress add`, `render`, `publish`) run as a subprocess, the rendered
JSON, the file a stand-in `ssh` receives and the state file `<key>.last` that `publish` writes beside the key.

* Item 1, redaction forms of LF #551: an uppercase or mixed-case URL scheme and the encoded backslash
  (`%5c`, `%5C`). Each form is its own case, on an otherwise allowed github.com/Shashkist/factory/ URL, so the
  case is red exactly when the rule for that form is missing (a plain allowed URL is still published).
* Item 2: a secret-shaped URL in the `substep` and in the `agent` field is redacted in the rendered JSON.
* Item 3 (LF #558): a successful publish pushes the rendered live JSON to the receiver and records the content
  hash; the hash is that of the content, not of the clock (a re-publish of unchanged events records the same
  hash, a changed event records another). POSIX only: the stand-in `ssh` is a shell script.
Only made-up token-shaped strings are used, never a real value.
"""
# ruff: noqa: E501
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from helpers import env

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

ALLOWED = "https://github.com/Shashkist/factory/pull/7"
LEAK = "leakmark"


def run_env(tmp_path: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    e = env({"LF_PROGRESS_FILE": str(tmp_path / "progress.jsonl")})
    for k in ("LF_CREW_DIR", "LF_REPOS_FILE", "FACTORY_RUNNER_AGENT", "FACTORY_RUNNER_HOST", "FACTORY_RUNNER_REPO"):
        e.pop(k, None)
    if extra:
        e.update(extra)
    return e


def cli(tmp_path: Path, *args: str, e: dict[str, str] | None = None, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "factory_tools", "progress", *args], cwd=tmp_path,
                          env=e or run_env(tmp_path), input=stdin, capture_output=True, text=True, timeout=120)


def add(tmp_path: Path, *, title: str = "T", agent: str = "impl-7", substep: str = "tests", detail: str = "",
        status: str = "done", issue: int = 7, e: dict[str, str] | None = None) -> None:
    r = cli(tmp_path, "add", "--issue", str(issue), "--title", title, "--agent", agent, "--role", "implementer",
            "--station", "build", "--substep", substep, "--status", status, "--detail-file", "-", e=e, stdin=detail)
    assert r.returncode == 0, r.stderr
    assert "factory_progress:" not in r.stderr, r.stderr  # main() always exits 0: an error shows only here


def render(tmp_path: Path, e: dict[str, str] | None = None) -> tuple[dict, str]:
    out = tmp_path / "live.json"
    r = cli(tmp_path, "render", "--out", str(out), e=e)
    assert r.returncode == 0, r.stderr
    assert "factory_progress:" not in r.stderr, r.stderr
    raw = out.read_text(encoding="utf-8")
    return json.loads(raw), raw


# ---- item 1: one case per redaction form ---------------------------------------------------------------------

def test_premise_a_plain_allowed_url_is_published_unchanged(tmp_path):
    add(tmp_path, title="see " + ALLOWED, detail="PR " + ALLOWED)
    _, raw = render(tmp_path)
    assert raw.count("github.com/Shashkist/factory/pull/7") >= 2, raw


def _assert_redacted_everywhere(tmp_path: Path, url: str) -> None:
    add(tmp_path, title="see " + url, detail="PR " + url)
    live, raw = render(tmp_path)
    assert LEAK not in raw, f"{url!r} was published: {raw}"
    assert live["schema"] == 1 and live["issues"], "premise: the event itself is still rendered"


def test_uppercase_scheme_url_is_redacted(tmp_path):
    _assert_redacted_everywhere(tmp_path, "HTTPS://evil.example/x/" + LEAK)


def test_mixed_case_scheme_url_is_redacted(tmp_path):
    _assert_redacted_everywhere(tmp_path, "Https://evil.example/x/" + LEAK)


def test_encoded_backslash_lower_case_url_is_redacted(tmp_path):
    _assert_redacted_everywhere(tmp_path, "https://github.com/Shashkist/factory/pull/7%5c" + LEAK)


def test_encoded_backslash_upper_case_url_is_redacted(tmp_path):
    _assert_redacted_everywhere(tmp_path, "https://github.com/Shashkist/factory/pull/7%5C" + LEAK)


# ---- item 2: substep and agent -------------------------------------------------------------------------------

# agent and substep accept only letters, digits, space and . : / # ( ) + - (up to 60), so the secret-shaped
# part is a made-up token without underscore or query characters
FAKE_PATH_TOKEN = "k3yf4k3k3yf4k3k3yf4k3k3yf4k3k3"
SECRET_URL = "https://evil.example/" + FAKE_PATH_TOKEN


def test_secret_shaped_url_in_substep_is_redacted_in_the_rendered_json(tmp_path):
    add(tmp_path, substep=SECRET_URL)
    live, raw = render(tmp_path)
    assert live["issues"], "premise: the event was recorded and is rendered"
    assert FAKE_PATH_TOKEN not in raw and "evil.example" not in raw, raw


def test_secret_shaped_url_in_agent_is_redacted_in_the_rendered_json(tmp_path):
    add(tmp_path, agent=SECRET_URL)
    live, raw = render(tmp_path)
    assert live["issues"], "premise: the event was recorded and is rendered"
    assert FAKE_PATH_TOKEN not in raw and "evil.example" not in raw, raw


def test_upper_and_mixed_case_scheme_urls_in_substep_and_agent_are_redacted(tmp_path):
    add(tmp_path, agent="a HTTPS://evil.example/" + LEAK, substep="s Https://evil.example/" + LEAK)
    live, raw = render(tmp_path)
    assert live["issues"], "premise: the event was recorded and is rendered"
    assert LEAK not in raw and "evil.example" not in raw, raw


# ---- item 3: end-to-end publish ------------------------------------------------------------------------------

def stand_in_ssh(tmp_path: Path) -> tuple[dict[str, str], Path]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    got = tmp_path / "received.json"
    ssh = bin_dir / "ssh"
    ssh.write_text(f'#!/bin/sh\ncat > "{got}"\n', encoding="utf-8")
    ssh.chmod(0o755)
    return run_env(tmp_path, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}), got


def publish(tmp_path: Path, e: dict[str, str]) -> subprocess.CompletedProcess[str]:
    r = cli(tmp_path, "publish", "--key", str(tmp_path / "key"), "--host", "nobody@127.0.0.1", "--force", e=e)
    assert r.returncode == 0, r.stderr
    assert "factory_progress:" not in r.stderr, r.stderr
    return r


def recorded_hash(tmp_path: Path) -> str:
    state = tmp_path / "key.last"
    assert state.exists(), "publish recorded no state beside the key"
    first = state.read_text(encoding="utf-8").split()[0]
    assert first != "fail", state.read_text(encoding="utf-8")
    return first


def without_clock(d: dict) -> dict:
    return {k: v for k, v in d.items() if k not in ("generated_at", "updated")}


def expected_hash(view: dict) -> str:
    """The content hash as the spec of the receiver's change check defines it, computed here on purpose and
    not with the tool's own function: sha256 of the canonical JSON (sorted keys) of the whole view minus its
    clock fields. A hash over fewer parts of the view would not equal it."""
    return hashlib.sha256(json.dumps(without_clock(view), sort_keys=True).encode()).hexdigest()


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in ssh is a shell script")
def test_successful_publish_receives_the_rendered_json_and_records_the_content_hash(tmp_path):
    e, got = stand_in_ssh(tmp_path)
    assert cli(tmp_path, "pass-start", "--pass-no", "1", "--budget", "2", e=e).returncode == 0
    # the event carries a form redaction changes: the receiver must not get the secret
    add(tmp_path, title="see " + ALLOWED, detail="PR HTTPS://evil.example/" + LEAK, e=e)
    publish(tmp_path, e)
    assert got.exists(), "the receiver got nothing"
    text = got.read_text(encoding="utf-8")
    assert LEAK not in text and "evil.example" not in text, text
    received = json.loads(text)
    rendered, _ = render(tmp_path, e)
    # the clock fields move between two runs; everything else is the same view
    assert without_clock(received) == without_clock(rendered)
    assert received["schema"] == 1 and received["issues"] and received["runner"]["pass_no"] == 1
    # the recorded hash is the content hash of the received view (the view minus its clock fields)
    h1 = recorded_hash(tmp_path)
    assert re.fullmatch(r"[0-9a-f]{16,}", h1), h1
    assert h1 == expected_hash(received)
    # a re-publish of the same events (a later clock) records the same hash ...
    time.sleep(1.1)
    publish(tmp_path, e)
    assert recorded_hash(tmp_path) == h1
    # ... and a change that leaves the issues part alone (a new sub-step on issue 7, same title) records
    # another one, and the receiver gets it: only agents and log moved, so a hash over the issues alone, or
    # without agents and log, would not change
    add(tmp_path, title="see " + ALLOWED, substep="a brand new substep", issue=7, e=e)
    publish(tmp_path, e)
    received2 = json.loads(got.read_text(encoding="utf-8"))
    assert received2["issues"] == received["issues"], "premise: the issues part did not change"
    assert "a brand new substep" in json.dumps(received2)
    h2 = recorded_hash(tmp_path)
    assert h2 != h1
    assert h2 == expected_hash(received2)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in ssh is a shell script")
def test_failed_publish_records_no_content_hash_and_does_not_fail_the_caller(tmp_path):
    e, _ = stand_in_ssh(tmp_path)
    (tmp_path / "bin" / "ssh").write_text("#!/bin/sh\ncat > /dev/null\nexit 255\n", encoding="utf-8")
    assert cli(tmp_path, "pass-start", "--pass-no", "1", "--budget", "2", e=e).returncode == 0
    r = cli(tmp_path, "publish", "--key", str(tmp_path / "key"), "--host", "nobody@127.0.0.1", "--force", e=e)
    assert r.returncode == 0, "nothing in progress fails the caller"
    state = tmp_path / "key.last"
    assert state.exists(), "a failed push leaves its state beside the key"
    assert state.read_text(encoding="utf-8").split()[0] == "fail"
