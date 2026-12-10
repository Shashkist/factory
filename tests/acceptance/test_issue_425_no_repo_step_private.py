"""Issue #425 (review of #301): a live step with no repository is private when no default repository is listed.

`progress add` without `--repo` stores the repository as the list's default name, or "" when the list has
no `default: true` entry. A stored "" matched nothing in the private set, so the step was published with
its title, detail, agent and substep even when every listed repository is private. Under "anything not a
clear PUBLIC is private" an unknown repository is private.

The exam drives the real commands (`progress pass-start`, `add`, `render --out live.json`) with the real
repositories-list loader (`LF_REPOS_FILE`) and the fake `gh` of the #301 exam (reused, not copied). The
page case feeds the rendered live.json to the same DOM harness the older live-view exams use.

WHAT IS PINNED (outcomes)

 1. No `default: true` entry, every listed name private (by the list and by the visibility answer), a step
    added without `--repo`: its title and detail are empty, its agent is `private-N`, its substep is
    `private` in live.json (the marker the older exams pin), and none of the four texts is on the page.
 2. A `default: true` entry that is public (answer PUBLIC): the same step is published with all four texts
    (the control; it passes on main, and redacting everything fails it).
 3. Mutation controls: a private listed name next to a public default stays redacted while the no-repo step
    is published; with no default, a step of a public listed name (explicit `--repo`, answer PUBLIC) is
    still published and only the no-repo step is redacted.

CHOICE FOR THE MANAGER TO RECORD: with no `default: true` entry, the no-repo step is private whatever
the listed names say (the issue's title), not only when every listed name is private. Case 3b pins that
a public listed name next to it is unaffected.

All values are synthetic: fake repositories, texts that end in 425, no token of any kind.
"""
# ruff: noqa: E501
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest
from test_issue_301_live_steps_visibility import PRIVATE_ANSWERS, PUBLIC_ANSWERS, World

HERE = Path(__file__).resolve().parent
LANES = HERE / "ported" / "test_issue_68_live_view_lanes.py"

SECRET = "acme/secret"   # listed private
VAULT = "acme/vault"     # listed private
OPEN = "acme/open"       # listed public

NOREPO = {
    "title": "TITLE-NOREPO-425",
    "detail": "DETAIL-NOREPO-425",
    "agent": "AGENT-NOREPO-425",
    "substep": "SUBSTEP-NOREPO-425",
}
EXPLICIT = {
    "title": "TITLE-OPEN-425",
    "detail": "DETAIL-OPEN-425",
    "agent": "AGENT-OPEN-425",
    "substep": "SUBSTEP-OPEN-425",
}


class Case(World):
    """The #301 world with its own list: `rows` are (name, visibility key or None, default or not)."""

    def __init__(self, base: Path, rows: list[tuple[str, str | None, bool]], answers: dict[str, tuple[str, object]]):
        super().__init__(base, [(n, v) for n, v, _ in rows], answers)
        (base / "repos.yaml").write_text(
            "".join(
                f"- repo: {name}\n  default: {'true' if is_default else 'false'}\n"
                + (f"  visibility: {vis}\n" if vis is not None else "")
                for name, vis, is_default in rows
            ),
            encoding="utf-8",
        )

    def step(self, texts: dict[str, str], repo: str | None) -> None:
        args = [
            "add", "--issue", "7", "--title", texts["title"], "--agent", texts["agent"],
            "--role", "implementer", "--station", "build", "--substep", texts["substep"],
            "--status", "start", "--detail-file", "-",
        ]
        if repo is not None:
            args += ["--repo", repo]
        self.cli(*args, stdin=texts["detail"])

    def build(self, explicit_repo: str | None = None) -> dict:
        self.cli("pass-start", "--pass-no", "1")
        self.step(NOREPO, None)
        if explicit_repo:
            self.step(EXPLICIT, explicit_repo)
        self.cli("render", "--out", str(self.out))
        return json.loads(self.out.read_text(encoding="utf-8"))


def step_events(live: dict) -> list[dict]:
    """Every step-shaped record anywhere in live.json (the shape is not pinned, the fields are)."""
    found: list[dict] = []

    def walk(x: object) -> None:
        if isinstance(x, dict):
            if "substep" in x and "agent" in x:
                found.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(live)
    return found


def hits(raw: str, texts: dict[str, str]) -> list[str]:
    return [k for k, v in texts.items() if v in raw]


def page_text(tmp_path: Path, live: dict) -> str:
    """The text of the live view when the real page draws this live.json."""
    spec = importlib.util.spec_from_file_location("exam425_lanes", LANES)
    assert spec and spec.loader
    lanes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lanes)
    assert shutil.which("node"), "node is required for the page cases"
    d = tmp_path / "page"
    d.mkdir()
    # the page reads "now" from the scenario; keep the rendered file's own clock
    return json.dumps(lanes.run_page(d, live), ensure_ascii=False)


ALL_PRIVATE_NO_DEFAULT = [(SECRET, "private", False), (VAULT, "private", False)]
PRIVATE_ANSWER_FOR_ALL = {SECRET: PRIVATE_ANSWERS["PRIVATE"], VAULT: PRIVATE_ANSWERS["PRIVATE"]}


# ---- criterion 1: no default entry, every name private -------------------------------------------------


def test_c1_no_default_all_private_the_no_repo_step_is_redacted_in_live_json(tmp_path):
    w = Case(tmp_path, ALL_PRIVATE_NO_DEFAULT, PRIVATE_ANSWER_FOR_ALL)
    live = w.build()
    raw = json.dumps(live)
    assert hits(raw, NOREPO) == [], f"live.json holds the no-repo step's {hits(raw, NOREPO)}"
    mine = [e for e in step_events(live) if e.get("substep") != "finished" and e.get("issue") == 7]
    assert mine, "the step is not in live.json at all (the exam cannot see the redaction marker)"


def test_c1_the_redaction_marker_is_the_one_older_exams_pin(tmp_path):
    w = Case(tmp_path, ALL_PRIVATE_NO_DEFAULT, PRIVATE_ANSWER_FOR_ALL)
    live = w.build()
    steps = [e for e in step_events(live) if e.get("issue") == 7]
    assert steps, "no step record for issue 7 in live.json"
    for e in steps:
        assert e.get("title", "") == "", f"title not emptied: {e.get('title')!r}"
        assert e.get("detail", "") == "", f"detail not emptied: {e.get('detail')!r}"
        assert e.get("substep") == "private", f"substep is {e.get('substep')!r}, not 'private'"
        assert str(e.get("agent", "")).startswith("private-"), f"agent is {e.get('agent')!r}, not private-N"


def test_c1_no_default_all_private_the_no_repo_step_is_not_on_the_page(tmp_path):
    w = Case(tmp_path, ALL_PRIVATE_NO_DEFAULT, PRIVATE_ANSWER_FOR_ALL)
    live = w.build()
    page = page_text(tmp_path, live)
    assert hits(page, NOREPO) == [], f"the page draws the no-repo step's {hits(page, NOREPO)}"


def test_c1_list_private_only_with_a_public_answer_stays_redacted(tmp_path):
    """The list's private is never overruled by a PUBLIC answer; no default, so the no-repo step is private too."""
    w = Case(tmp_path, ALL_PRIVATE_NO_DEFAULT, {SECRET: PUBLIC_ANSWERS["PUBLIC"], VAULT: PUBLIC_ANSWERS["PUBLIC"]})
    raw = json.dumps(w.build())
    assert hits(raw, NOREPO) == []


# ---- criterion 2: a public default publishes the same step as today (controls) -------------------------


def test_c2_a_public_default_publishes_the_no_repo_step_in_live_json(tmp_path):
    rows = [(OPEN, "public", True), (SECRET, "private", False)]
    w = Case(tmp_path, rows, {OPEN: PUBLIC_ANSWERS["PUBLIC"], SECRET: PRIVATE_ANSWERS["PRIVATE"]})
    live = w.build()
    raw = json.dumps(live)
    assert hits(raw, NOREPO) == list(NOREPO), f"the public default lost {set(NOREPO) - set(hits(raw, NOREPO))}"
    assert "private-" not in raw


def test_c2_a_public_default_publishes_the_no_repo_step_on_the_page(tmp_path):
    rows = [(OPEN, "public", True), (SECRET, "private", False)]
    w = Case(tmp_path, rows, {OPEN: PUBLIC_ANSWERS["PUBLIC"], SECRET: PRIVATE_ANSWERS["PRIVATE"]})
    page = page_text(tmp_path, w.build())
    assert NOREPO["title"] in page or NOREPO["agent"] in page, "the control cannot see a published step on the page"


def test_c2_a_private_default_still_redacts_the_no_repo_step(tmp_path):
    """Unchanged behaviour: the no-repo step is the default's step, and the default is private."""
    rows = [(SECRET, "private", True), (OPEN, "public", False)]
    w = Case(tmp_path, rows, {OPEN: PUBLIC_ANSWERS["PUBLIC"], SECRET: PRIVATE_ANSWERS["PRIVATE"]})
    raw = json.dumps(w.build())
    assert hits(raw, NOREPO) == []


# ---- mutation controls: redacting everything must fail these -----------------------------------------------


@pytest.mark.parametrize("answer", ["PRIVATE", "INTERNAL"])
def test_c3a_a_private_name_next_to_a_public_default_is_redacted_while_the_default_step_is_published(tmp_path, answer):
    rows = [(OPEN, "public", True), (VAULT, "public", False)]
    w = Case(tmp_path, rows, {OPEN: PUBLIC_ANSWERS["PUBLIC"], VAULT: PRIVATE_ANSWERS[answer]})
    w.cli("pass-start", "--pass-no", "1")
    w.step(NOREPO, None)
    w.step(EXPLICIT, VAULT)
    w.cli("render", "--out", str(w.out))
    raw = w.out.read_text(encoding="utf-8")
    assert hits(raw, EXPLICIT) == [], f"the private name's {hits(raw, EXPLICIT)} are published"
    assert hits(raw, NOREPO) == list(NOREPO), "the public default's no-repo step was redacted too"


def test_c3b_with_no_default_a_public_listed_name_is_published_and_only_the_no_repo_step_is_redacted(tmp_path):
    rows = [(OPEN, "public", False), (SECRET, "private", False)]
    w = Case(tmp_path, rows, {OPEN: PUBLIC_ANSWERS["PUBLIC"], SECRET: PRIVATE_ANSWERS["PRIVATE"]})
    raw = json.dumps(w.build(explicit_repo=OPEN))
    assert hits(raw, EXPLICIT) == list(EXPLICIT), f"the public listed name lost {set(EXPLICIT) - set(hits(raw, EXPLICIT))}"
    assert hits(raw, NOREPO) == [], f"no default listed, yet the no-repo step is published: {hits(raw, NOREPO)}"
