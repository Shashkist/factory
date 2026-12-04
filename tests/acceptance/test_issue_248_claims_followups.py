"""Issue #248 (D90 follow-ups): an invalid host-label file, and the heartbeat of a stolen claim.

Observable behaviour only: the `factory-tools` command line (run as `python -m factory_tools`)
against the fake `gh` of tests/acceptance/fake_gh_race.py, through the `Lab` of the issue #198
exam (a private config folder, the real `host-label` location of the local factory-tools folder).

Contract:
  1  A `host-label` file that exists but is empty or invalid (a crash between the exclusive
     create and the write) is replaced atomically (a temp file in the same folder, then a
     rename) by a new valid label. One stderr line says the file was invalid and was replaced.
     The next run reads that same label: it is stable across runs. A valid file is never
     rewritten, and never noted.
  4  D90 item 2 read with amendment 3 item 1: a claim is hidden as stolen only behind a LIVE
     claim that names it in `stolen_from`. While the stealer is live, the stolen session's
     `heartbeat` exits non-zero and says the claim is the other's. When the stealer goes quiet
     (heartbeat older than the stale age, 90 minutes) the stolen session's `heartbeat`
     succeeds and revives its claim, and `status` still shows exactly one holder.

Items 2 and 3 of the issue change older exam files only (the progress exams keep the host label
out of the real user folder; two dead helpers of the issue #140 exam are gone) and are pinned by
the "exam housekeeping" cases at the end of this file.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT
from test_issue_140_claims import REPO, RIVAL, claim_text, payload_of
from test_issue_198_claims_new_comment import HOST_RE, Lab, host_of, is_live

NAME_ONE = "EXAM-MACHINE-ONE-7c41"


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


# --- item 1: an invalid host-label file is replaced atomically, once, with a note ---------------

INVALID_FILES = {
    "empty": b"",
    "only-whitespace": b" \r\n\n",
    "garbage-text": b"not a label at all\n",
    "label-too-short": b"host-0a1b2c3\n",
    "label-too-long": b"host-0a1b2c3d4\n",
    "label-with-non-hex-characters": b"host-0a1b2cxz\n",
    "label-without-prefix": b"0a1b2c3d\n",
    "label-followed-by-more-text": b"host-0a1b2c3d and more\n",
    "not-text-at-all": b"\xff\xfe\x00\x80\x81\n",
}


@pytest.mark.parametrize("content", list(INVALID_FILES.values()), ids=list(INVALID_FILES))
def test_an_invalid_host_label_file_is_replaced_with_a_valid_label_and_one_stderr_note(
    lab: Lab, content: bytes
) -> None:
    lab.host_file.parent.mkdir(parents=True)
    lab.host_file.write_bytes(content)

    r = lab.claim("sess-a", extra={"EXAM_MACHINE_NAME": NAME_ONE})

    assert r.returncode == 0, r.stdout + r.stderr
    host = host_of(lab, 5)
    assert re.fullmatch(HOST_RE, host), host
    kept = lab.host_file.read_bytes().decode("utf-8")
    assert kept.strip() == host, "the file must now hold the label the claim used"
    notes = [ln for ln in r.stderr.splitlines() if ln.strip()]
    assert len(notes) == 1, "exactly one stderr line is expected, got: " + r.stderr
    assert "invalid" in notes[0].lower(), notes[0]
    assert "replaced" in notes[0].lower(), notes[0]
    assert NAME_ONE.lower() not in (r.stdout + r.stderr).lower()


@pytest.mark.parametrize("content", list(INVALID_FILES.values()), ids=list(INVALID_FILES))
def test_the_replacement_label_is_stable_across_runs_and_the_next_run_is_silent(
    lab: Lab, content: bytes
) -> None:
    lab.host_file.parent.mkdir(parents=True)
    lab.host_file.write_bytes(content)

    first = lab.claim("sess-a", number=5)
    second = lab.claim("sess-a", number=6)
    third = lab.heartbeat("sess-a", number=5)

    assert first.returncode == 0, first.stdout + first.stderr
    assert second.returncode == 0, second.stdout + second.stderr
    assert third.returncode == 0, third.stdout + third.stderr
    assert re.fullmatch(HOST_RE, host_of(lab, 5))
    assert host_of(lab, 6) == host_of(lab, 5), "the label changed between two runs"
    assert lab.host_file.read_text(encoding="utf-8").strip() == host_of(lab, 5)
    assert second.stderr.strip() == "", "the note belongs to the run that replaced the file"


def test_an_invalid_file_is_replaced_in_place_of_the_same_name_and_leaves_no_temp_file_behind(
    lab: Lab,
) -> None:
    lab.host_file.parent.mkdir(parents=True)
    lab.host_file.write_bytes(b"")
    assert lab.claim("sess-a").returncode == 0
    assert re.fullmatch(HOST_RE, lab.host_file.read_text(encoding="utf-8").strip())
    assert sorted(p.name for p in lab.host_file.parent.iterdir()) == ["host-label"]
    # The folder next to it is untouched too: nothing is written above the factory-tools folder.
    assert sorted(p.name for p in lab.config.iterdir()) == ["factory-tools"]


def test_a_valid_host_label_file_is_never_rewritten_and_never_noted(lab: Lab) -> None:
    lab.host_file.parent.mkdir(parents=True)
    # No trailing newline and padding blanks: a rewrite would change the bytes.
    original = b"  host-0a1b2c3d  "
    lab.host_file.write_bytes(original)
    before = lab.host_file.stat().st_mtime_ns

    r1 = lab.claim("sess-a", number=5)
    r2 = lab.claim("sess-a", number=6)

    assert r1.returncode == 0 and r2.returncode == 0, r1.stderr + r2.stderr
    assert host_of(lab, 5) == "host-0a1b2c3d"
    assert host_of(lab, 6) == "host-0a1b2c3d"
    assert lab.host_file.read_bytes() == original
    assert lab.host_file.stat().st_mtime_ns == before
    assert r1.stderr.strip() == "" and r2.stderr.strip() == ""
    assert sorted(p.name for p in lab.host_file.parent.iterdir()) == ["host-label"]


def test_a_flag_or_the_environment_never_touches_an_invalid_file(lab: Lab) -> None:
    """The label is only needed, so only generated, when nothing else names the host."""
    lab.host_file.parent.mkdir(parents=True)
    lab.host_file.write_bytes(b"")
    assert lab.claim("sess-a", "--host", "vps-flag", number=5).returncode == 0
    r = lab.claim("sess-a", number=6, extra={"FACTORY_RUNNER_HOST": "vps-env"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert host_of(lab, 5) == "vps-flag" and host_of(lab, 6) == "vps-env"
    assert lab.host_file.read_bytes() == b""
    assert r.stderr.strip() == ""


# --- item 4: a claim is hidden as stolen only behind a LIVE claim ------------------------------


def seed_stolen_pair(
    lab: Lab, vps_heartbeat_ago: float, stealer_heartbeat_ago: float
) -> tuple[int, int]:
    """vps-sess holds #5; laptop-sess then stole it (a claim naming vps-sess in stolen_from)."""
    mine = claim_text("vps-sess", "f/5-vps", heartbeat_ago=vps_heartbeat_ago, runner=RIVAL)
    vps_id = lab.seed(5, mine, ["status:ready", "status:in-progress"])
    stolen = claim_text(
        "laptop-sess", "f/5-laptop", heartbeat_ago=stealer_heartbeat_ago, runner=RIVAL
    )
    payload = payload_of(stolen)
    payload["stolen_from"] = "vps-sess"
    payload["steal_reason"] = "vps runner looked wedged"
    body = "<!-- pulsesign-issue-claim\n" + json.dumps(payload) + "\n-->\nClaimed by laptop-sess"
    laptop_id = lab.seed(5, body)
    assert laptop_id > vps_id
    return vps_id, laptop_id


def holders(lab: Lab) -> list[str]:
    return [x["claim"]["session"] for x in lab.status_rows() if x["number"] == 5]


def test_while_the_stealer_is_live_the_stolen_sessions_heartbeat_is_refused_and_writes_nothing(
    lab: Lab,
) -> None:
    """The other half of the rule. The stealing of a live claim is also pinned, with a real
    `--steal`, in test_issue_198_claims_new_comment.py; this case adds that nothing is written."""
    vps_id, laptop_id = seed_stolen_pair(lab, vps_heartbeat_ago=1, stealer_heartbeat_ago=1)
    vps_body = lab.comment(vps_id)["body"]
    laptop_body = lab.comment(laptop_id)["body"]
    start = lab.calls_so_far()

    beat = lab.heartbeat("vps-sess")

    assert beat.returncode != 0, beat.stdout + beat.stderr
    assert "laptop-sess" in beat.stdout + beat.stderr
    assert lab.patched(start) == []
    assert lab.comment(vps_id)["body"] == vps_body
    assert lab.comment(laptop_id)["body"] == laptop_body
    assert holders(lab) == ["laptop-sess"]


@pytest.mark.parametrize(
    "vps_heartbeat_ago",
    [1, 200],
    ids=["stolen-claim-still-fresh", "stolen-claim-quiet-too"],
)
def test_when_the_stealer_goes_quiet_the_stolen_sessions_heartbeat_revives_its_claim(
    lab: Lab, vps_heartbeat_ago: float
) -> None:
    vps_id, laptop_id = seed_stolen_pair(
        lab, vps_heartbeat_ago=vps_heartbeat_ago, stealer_heartbeat_ago=200
    )
    laptop_body = lab.comment(laptop_id)["body"]
    start = lab.calls_so_far()

    beat = lab.heartbeat("vps-sess")

    assert beat.returncode == 0, beat.stdout + beat.stderr
    assert lab.patched(start) == [vps_id], "the stolen session writes only its own comment"
    assert lab.comment(laptop_id)["body"] == laptop_body, "the quiet stealer's comment is kept"
    revived = payload_of(lab.comment(vps_id)["body"])
    assert revived["session"] == "vps-sess" and "released" not in revived
    # Exactly one holder, and it is the session that just beat.
    assert holders(lab) == ["vps-sess"]
    assert "status:in-progress" in lab.labels()


def test_after_the_revival_there_is_still_one_holder_after_every_heartbeat(lab: Lab) -> None:
    seed_stolen_pair(lab, vps_heartbeat_ago=200, stealer_heartbeat_ago=200)
    for _ in range(2):
        assert lab.heartbeat("vps-sess").returncode == 0
        assert holders(lab) == ["vps-sess"]
    # A third session still cannot take the issue: the revived claim is a live one.
    third = lab.claim("sess-c")
    assert third.returncode != 0, third.stdout + third.stderr
    assert [c for c in lab.comments_of("sess-c") if is_live(c["body"])] == []
    assert holders(lab) == ["vps-sess"]


def test_a_revived_claim_is_not_listed_as_stale_and_the_quiet_stealer_does_not_hold_the_issue(
    lab: Lab,
) -> None:
    seed_stolen_pair(lab, vps_heartbeat_ago=200, stealer_heartbeat_ago=200)
    assert lab.heartbeat("vps-sess").returncode == 0
    out = lab.run("stale", "--older-than", "90", "--repo", REPO)
    assert out.returncode == 0, out.stderr
    assert "vps-sess" not in out.stdout
    # The quiet stealer's own heartbeat is now the one refused: a live claim of another session.
    other = lab.heartbeat("laptop-sess")
    assert other.returncode != 0, other.stdout + other.stderr
    assert "vps-sess" in other.stdout + other.stderr


# --- items 2 and 3: exam housekeeping, pinned from outside the files ----------------------------

ACCEPTANCE = ROOT / "tests" / "acceptance"


def test_the_dead_helpers_are_gone_from_the_issue_140_exam() -> None:
    text = (ACCEPTANCE / "test_issue_140_claims.py").read_text(encoding="utf-8")
    assert "def released_comment" not in text
    assert "def mutating_calls_after" not in text
    for path in ACCEPTANCE.rglob("*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\breleased_comment\(", text), str(path)
        assert not re.search(r"\bmutating_calls_after\(", text), str(path)


CHEAP_PROGRESS_EXAMS = (
    "ported/test_factory_crew.py",
    "ported/test_issue_551_redaction_gaps.py",
    "ported/test_issue_504_live_view_ties.py",
    "test_issue_117_progress_hook_import_path.py",
)


def test_the_progress_exams_keep_the_host_label_out_of_the_real_user_folder(
    tmp_path: Path,
) -> None:
    """Progress exams run with an empty user config folder leave it empty."""
    real = tmp_path / "user-config"
    real.mkdir()
    env = dict(os.environ)
    env["LOCALAPPDATA"] = str(real)
    env["XDG_CONFIG_HOME"] = str(real)
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         *[str(ACCEPTANCE / name) for name in CHEAP_PROGRESS_EXAMS]],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-1000:]
    assert list(real.rglob("*")) == [], "a progress exam wrote into the user's config folder"
