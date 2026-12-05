"""Issue #301 (from #164): live step events take privacy from the visibility answer too.

Since #164 the dashboard build asks GitHub (`gh repo view <repo> --json visibility`, fail closed) and
draws a repository private when the answer says so, whatever the list says. The live view
(`python -m factory_tools progress render --out live.json`, the rendered progress page) still read
privacy from the repositories list alone. This exam drives that command against a fake `gh` (the same
mechanism as the #147 and #164 exams: a `sitecustomize` that sends every `gh` subprocess to a script,
which logs the call and answers from data).

WHAT IS PINNED (outcomes)

 1. A repository the list calls public (key `public`, or no key) whose visibility answer is private: the
    title, detail, substep text and agent name of its live steps are not in live.json (the agent shows as
    `private-N`, as for a listed-private repository), and the crew nodes are blanked as for any private
    repository. A public repository next to it keeps all its text.
 2. A failed answer (gh exits non-zero, output that is not JSON, JSON that is `null`, a bare string, a
    non-empty list, a dict whose `visibility` is not a clear PUBLIC) redacts the live steps too. A clear
    PUBLIC (any case), a dict without a `visibility` key and `[]` leave the list in charge: the steps are
    shown exactly as before (the controls; redacting everything always must fail them).
 3. The answer is asked once per repository name per run of the commands (all `add` and `render` calls of one
    build together): counted on the fake gh, with three events of each of two repositories. Once per name,
    not once in total (the second repository would then be published) and not once per event.
 4. `docs/tools.md` names the single source of privacy for every published place.

CHOICES FOR THE MANAGER TO RECORD (the issue leaves them open)

 a. "Per build" is read as: the `progress` commands of one build, here one pass-start, six `add` calls and
    one `render`, all run with the fake gh. A repository listed private may be asked once or not at all
    (not pinned); a repository listed public or without a key is asked exactly once.
 b. The question is `gh repo view <name> --json visibility` (the fake also understands `gh api repos/<name>`,
    with or without `--jq`; any other way of asking counts as not asking). The token used is not pinned.
 c. The same fake answers as the #164 exam: `visibility` is compared case-insensitively.
 d. The docs rule pins words, not sentences: the `progress render` section of `docs/tools.md` holds
    `gh repo view`, `visibility` and `once`, and says the answer fails closed; the dashboard section on
    visibility says `progress render`, the live view or the live steps follow the same answer.

All values are synthetic: fake repositories, titles that start with PRIV or PUB, no token of any kind.
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from helpers import ROOT, env
from test_issue_147_private_repos import SITECUSTOMIZE

HOST = "Shashkist/Learning_factory"   # public, first in the list
VAULT = "acme/vault"                  # listed public, GitHub answers per case
ATLAS = "acme/atlas"                  # listed with no visibility key, GitHub answers per case

FAKE_GH = '''\
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"args": args}) + "\\n")
data = json.load(open(os.environ["FAKE_GH_DATA"], encoding="utf-8"))


def find():
    for a in args:
        s = a.lstrip("/")
        if s.startswith("repos/"):
            s = "/".join(s.split("/")[1:3])
        if s.lower() in data:
            return data[s.lower()]
    return None


def opt(*names):
    for i, a in enumerate(args):
        if a in names and i + 1 < len(args):
            return args[i + 1]
    return None


answer = find()
if answer is None:
    sys.stderr.write("HTTP 404: Not Found\\n")
    sys.exit(1)
mode = answer["mode"]
if mode == "error":
    sys.stderr.write("HTTP 502: Bad Gateway\\n")
    sys.exit(1)
if mode == "garbage":
    print("<html>not json</html>")
    sys.exit(0)
body = answer["json"]
if args[:2] == ["repo", "view"]:
    print(json.dumps(body))
elif args[:1] == ["api"]:
    vis = body.get("visibility") if isinstance(body, dict) else None
    full = {"private": str(vis).lower() != "public", "visibility": str(vis).lower()}
    jq = opt("--jq", "-q")
    print(json.dumps(full) if not jq else str(full.get(jq.strip(". "), json.dumps(full))).lower())
else:
    print("[]")
'''

# what GitHub says about a repository: (mode, json the fake prints)
PRIVATE_ANSWERS = {
    "PRIVATE": ("json", {"visibility": "PRIVATE"}),
    "private lower case": ("json", {"visibility": "private"}),
    "INTERNAL": ("json", {"visibility": "INTERNAL"}),
    "null visibility": ("json", {"visibility": None}),
    "empty visibility": ("json", {"visibility": ""}),
}
FAIL_ANSWERS = {
    "gh fails": ("error", None),
    "output is not json": ("garbage", None),
    "json null": ("json", None),
    "bare string": ("json", "PRIVATE"),
    "list with a private row": ("json", [{"visibility": "PRIVATE"}]),
    "unclear value": ("json", {"visibility": "UNCLEAR"}),
}
PUBLIC_ANSWERS = {
    "PUBLIC": ("json", {"visibility": "PUBLIC"}),
    "public lower case": ("json", {"visibility": "public"}),
    "no visibility key": ("json", {}),
    "empty list": ("json", []),
}


def text_of(repo: str, kind: str) -> str:
    return f"{kind}-{repo.split('/')[1].upper()}-301"


STEP_KINDS = ("TITLE", "DETAIL", "AGENT", "SUBSTEP")


class World:
    def __init__(self, base: Path, listing: list[tuple[str, str | None]], answers: dict[str, tuple[str, object]]):
        self.base = base
        self.cwd = base / "work"
        self.cwd.mkdir()
        self.log = base / "gh_calls.jsonl"
        self.out = base / "live.json"
        repos = base / "repos.yaml"
        repos.write_text(
            "".join(
                f"- repo: {name}\n  default: {'true' if n == 0 else 'false'}\n"
                + (f"  visibility: {vis}\n" if vis is not None else "")
                for n, (name, vis) in enumerate(listing)
            ),
            encoding="utf-8",
        )
        fake = base / "fake_gh.py"
        fake.write_text(FAKE_GH, encoding="utf-8")
        data = base / "data.json"
        data.write_text(
            json.dumps({k.lower(): {"mode": m, "json": j} for k, (m, j) in answers.items()}), encoding="utf-8"
        )
        site = base / "site_py"
        site.mkdir()
        (site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")
        self.env = env(
            {
                "LF_PROGRESS_FILE": str(base / "progress.jsonl"),
                "LF_REPOS_FILE": str(repos),
                "FAKE_GH_LOG": str(self.log),
                "FAKE_GH_DATA": str(data),
                "HOME": str(base),
                "USERPROFILE": str(base),
            }
        )
        self.env.pop("LF_CREW_DIR", None)
        self.env["PYTHONPATH"] = str(site) + os.pathsep + self.env["PYTHONPATH"]
        self.listing = [n for n, _ in listing]

    def cli(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
        r = subprocess.run(
            [sys.executable, "-m", "factory_tools", "progress", *args],
            cwd=self.cwd,
            env=self.env,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        assert r.returncode == 0, r.stdout + r.stderr
        return r

    def run_build(self, events_per_repo: int = 3) -> tuple[str, dict]:
        self.cli("pass-start", "--pass-no", "1")
        for repo in self.listing:
            for k in range(events_per_repo):
                self.cli(
                    "add", "--repo", repo, "--issue", str(10 + k),
                    "--title", text_of(repo, "TITLE") + f"-{k}",
                    "--agent", text_of(repo, "AGENT"), "--role", "implementer", "--station", "build",
                    "--substep", text_of(repo, "SUBSTEP") + f"-{k}", "--status", "start",
                    "--detail-file", "-", stdin=text_of(repo, "DETAIL") + f"-{k}",
                )
        self.cli("render", "--out", str(self.out))
        raw = self.out.read_text(encoding="utf-8")
        return raw, json.loads(raw)

    def calls(self) -> list[dict]:
        if not self.log.is_file():
            return []
        return [json.loads(ln) for ln in self.log.read_text(encoding="utf-8").splitlines()]

    def questions(self, repo: str) -> list[dict]:
        """The calls that ask GitHub about `repo` (not a read of its content)."""
        out = []
        for c in self.calls():
            a = c["args"]
            if not any(repo.lower() in x.lower() for x in a):
                continue
            if a[:2] == ["repo", "view"] or (a[:1] == ["api"] and not any("/contents/" in x for x in a)):
                out.append(c)
        return out


def leaked(raw: str, repo: str) -> list[str]:
    return [k for k in STEP_KINDS if text_of(repo, k) in raw]


def default_listing() -> list[tuple[str, str | None]]:
    return [(HOST, "public"), (VAULT, "public"), (ATLAS, None)]


def answers(vault: tuple[str, object], atlas: tuple[str, object]) -> dict[str, tuple[str, object]]:
    return {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: vault, ATLAS: atlas}


# ---- criterion 1: a repository GitHub reports private is redacted --------------------------------------


@pytest.mark.parametrize("listed", ["public", None], ids=["listed public", "no visibility key"])
@pytest.mark.parametrize("answer", list(PRIVATE_ANSWERS), ids=list(PRIVATE_ANSWERS))
def test_c1_live_steps_of_a_repository_listed_public_but_reported_private_are_redacted(tmp_path, answer, listed):
    w = World(tmp_path, [(HOST, "public"), (VAULT, listed)], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: PRIVATE_ANSWERS[answer]})
    raw, data = w.run_build()
    assert leaked(raw, VAULT) == [], f"live.json holds the private repository's {leaked(raw, VAULT)}"
    # the host repository next to it is public and keeps every text (redacting everything fails here)
    assert leaked(raw, HOST) == list(STEP_KINDS), f"the public repository lost {set(STEP_KINDS) - set(leaked(raw, HOST))}"
    assert data["schema"] == 1


def test_c1_the_agent_of_a_reported_private_repository_shows_as_private_n(tmp_path):
    w = World(tmp_path, [(HOST, "public"), (VAULT, "public")], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: PRIVATE_ANSWERS["PRIVATE"]})
    raw, _ = w.run_build()
    assert re.search(r"private-\d+", raw), "the agent of the private repository is not drawn as private-N"
    assert text_of(VAULT, "AGENT") not in raw


def test_c1_a_listed_private_repository_stays_redacted_whatever_the_answer_says(tmp_path):
    """The list's `private` is never overruled by a PUBLIC answer (the stricter side wins)."""
    w = World(tmp_path, [(HOST, "public"), (VAULT, "private")], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: PUBLIC_ANSWERS["PUBLIC"]})
    raw, _ = w.run_build()
    assert leaked(raw, VAULT) == [], f"a listed private repository is published: {leaked(raw, VAULT)}"
    assert leaked(raw, HOST) == list(STEP_KINDS)


def crew_dir(base: Path, label: str) -> Path:
    """One running subagent-free session transcript whose only tool call carries `label` as its description."""
    d = base / "proj"
    d.mkdir()
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    (d / "sess-1.jsonl").write_text(
        json.dumps(
            {
                "type": "assistant",
                "timestamp": now,
                "message": {
                    "model": "m",
                    "content": [
                        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "true", "description": label}}
                    ],
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return d


CREW_LABEL = "CREWLABEL-watching-the-ci-301"


def crew_text(w: World, tmp_path: Path) -> str:
    w.env["LF_CREW_DIR"] = str(crew_dir(tmp_path, CREW_LABEL))
    w.cli("render", "--out", str(w.out))
    return json.dumps(json.loads(w.out.read_text(encoding="utf-8")).get("crew"))


def test_c1_crew_labels_are_blanked_when_a_listed_public_repository_is_reported_private(tmp_path):
    w = World(tmp_path, [(HOST, "public"), (VAULT, "public")], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: PRIVATE_ANSWERS["PRIVATE"]})
    w.run_build()
    assert CREW_LABEL not in crew_text(w, tmp_path)


def test_c1_crew_labels_stay_when_every_answer_is_public(tmp_path):
    """Control: with the crew view on, all-public answers leave the crew labels as before."""
    w = World(tmp_path, [(HOST, "public"), (VAULT, "public")], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: PUBLIC_ANSWERS["PUBLIC"]})
    w.run_build()
    assert CREW_LABEL in crew_text(w, tmp_path), "the control cannot see the crew label: the exam's transcript is not read"


# ---- criterion 2: fail closed; a public answer changes nothing ------------------------------------------


@pytest.mark.parametrize("listed", ["public", None], ids=["listed public", "no visibility key"])
@pytest.mark.parametrize("answer", list(FAIL_ANSWERS), ids=list(FAIL_ANSWERS))
def test_c2_a_failed_or_unclear_answer_redacts_the_live_steps_too(tmp_path, answer, listed):
    w = World(tmp_path, [(HOST, "public"), (VAULT, listed)], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: FAIL_ANSWERS[answer]})
    raw, _ = w.run_build()
    assert leaked(raw, VAULT) == [], f"answer {answer!r}: live.json holds {leaked(raw, VAULT)}"
    assert leaked(raw, HOST) == list(STEP_KINDS), "the repository with a clear PUBLIC answer lost its text"


@pytest.mark.parametrize("answer", list(PUBLIC_ANSWERS), ids=list(PUBLIC_ANSWERS))
def test_c2_a_public_answer_leaves_the_live_steps_exactly_as_they_are(tmp_path, answer):
    """The control: the same events, answered public, keep every text of every repository (redacting always fails)."""
    w = World(tmp_path, default_listing(), answers(PUBLIC_ANSWERS[answer], PUBLIC_ANSWERS[answer]))
    raw, data = w.run_build()
    for repo in (HOST, VAULT, ATLAS):
        for k in range(3):
            assert text_of(repo, "TITLE") + f"-{k}" in raw, f"{repo}: title {k} lost"
            assert text_of(repo, "DETAIL") + f"-{k}" in raw, f"{repo}: detail {k} lost"
        assert text_of(repo, "AGENT") in raw, f"{repo}: agent name lost"
        assert text_of(repo, "SUBSTEP") + "-0" in raw, f"{repo}: substep text lost"
    assert not re.search(r"private-\d", raw)
    assert data["runner"]["state"] in ("running", "idle")


def test_c2_one_failed_answer_redacts_only_its_own_repository(tmp_path):
    w = World(tmp_path, default_listing(), answers(FAIL_ANSWERS["gh fails"], PUBLIC_ANSWERS["PUBLIC"]))
    raw, _ = w.run_build()
    assert leaked(raw, VAULT) == []
    assert leaked(raw, ATLAS) == list(STEP_KINDS), "a failed answer for one repository redacted another"
    assert leaked(raw, HOST) == list(STEP_KINDS)


# ---- criterion 3: asked once per name, not per event ----------------------------------------------------


def test_c3_the_answer_is_asked_once_per_repository_name_not_per_event(tmp_path):
    w = World(tmp_path, default_listing(), answers(PRIVATE_ANSWERS["PRIVATE"], PUBLIC_ANSWERS["PUBLIC"]))
    w.run_build(events_per_repo=3)
    for repo in (HOST, VAULT, ATLAS):
        n = len(w.questions(repo))
        assert n == 1, f"{repo} was asked about {n} times for 3 events (once per name is the rule): {w.questions(repo)}"


def test_c3_every_repository_is_asked_not_only_the_first(tmp_path):
    """Asking once in total would publish the second repository: the answer for each name decides its own steps."""
    w = World(tmp_path, [(HOST, "public"), (VAULT, "public"), (ATLAS, "public")],
              answers(PUBLIC_ANSWERS["PUBLIC"], PRIVATE_ANSWERS["PRIVATE"]))
    raw, _ = w.run_build()
    assert len(w.questions(VAULT)) == 1 and len(w.questions(ATLAS)) == 1
    assert leaked(raw, ATLAS) == [], f"the second repository asked about was published: {leaked(raw, ATLAS)}"
    assert leaked(raw, VAULT) == list(STEP_KINDS)


def test_c3_more_events_do_not_mean_more_questions(tmp_path):
    w = World(tmp_path, [(HOST, "public"), (VAULT, "public")], {HOST: PUBLIC_ANSWERS["PUBLIC"], VAULT: PRIVATE_ANSWERS["PRIVATE"]})
    w.run_build(events_per_repo=6)
    assert len(w.questions(VAULT)) == 1 and len(w.questions(HOST)) == 1


# ---- criterion 4: docs/tools.md names the single source ------------------------------------------------

DOC = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")


def section(title: str) -> str:
    m = re.search(rf"^### {re.escape(title)}\s*$(.*?)(?=^### |\Z)", DOC, re.S | re.M)
    assert m, f"docs/tools.md has no section {title!r}"
    return m.group(1)


def test_c4_the_progress_render_section_names_the_visibility_answer_as_the_source_of_privacy():
    s = section("`factory-tools progress render`")
    assert "gh repo view" in s, "the progress render section does not name the visibility question (`gh repo view`)"
    assert "visibility" in s
    assert re.search(r"(?i)\bonce\b", s), "it does not say the answer is asked once per name"
    assert re.search(r"(?i)fail(s|ed)?[ -]closed|closed", s), "it does not say the check fails closed"
    assert re.search(r"(?i)step|crew|live", s)


def test_c4_the_dashboard_visibility_paragraph_says_the_live_view_takes_the_same_answer():
    s = section("Private repositories on the dashboard")
    para = next((p for p in s.split("\n\n") if "gh repo view" in p), "")
    assert para, "no paragraph of the dashboard section names `gh repo view`"
    assert re.search(r"(?i)progress render|live (view|step)|live\.json", para), "the visibility paragraph does not say the live view follows the same answer"
