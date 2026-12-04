"""Exam for #170: `/factory:retro`, the retro role, and the deterministic part of a retrospective.

Spec: section 20 (Agenda, Outputs, Limits, Ledger). The role agent writes prose; the tools below
are what a test can hold to a contract. All commands run in the checkout (no profile means the
defaults of `retro due`: reports in `.factory/retros/`, ledger `.factory/LESSONS.md`); every `gh`
call is the fake of `fake_gh_retro_actions.py`.

`factory-tools retro report init --repo OWNER/NAME --date YYYY-MM-DD --facts FILE [--profile PATH]
                                 [--dry-run]`
    FILE is the `retro-facts.json` of #169. Writes the report skeleton to
    `<retros folder>/<date>.md` (`-2`, `-3` when one exists for that day) and prints its path.
    Header (first 15 lines): `status: unfinished`. Then the nine agenda headings of section 20,
    each a Markdown heading line (one level for all nine, any level 1 to 6) whose text is
    `<n>. <title>` with these exact titles, in order: Previous retro actions, What went wrong,
    Architecture drift, Flaky tests, Error triage, Security review, Tech debt, Docs and design
    drift, Improvements to the factory itself. Under heading 1 each action of
    `previous_retro.actions` is one list line holding `#<issue>`, the metric name, its `current`
    value, and the words `not working` when `verify_by.met` is false (a met action says `working`
    and never `not working`). Headings 3, 4, 7 and 8 say `not yet automated` (no check exists
    yet). Exit 0; 2 for a bad or missing `--facts`, a bad `--date`, or no `--repo`.
    `--dry-run` writes no file (the report text goes to stdout) and makes no `gh` write.

`factory-tools retro report check FILE`
    Exit 0 when FILE is a valid report: a `status: complete` or `status: unfinished` line in its
    first 15 lines, the nine headings in order (text after the number compared case-insensitively),
    and every list item under heading 2 holding a link: `#<n>`, an `http(s)://` URL, a decision id
    `D<n>` or a ledger id `L<n>`. A list item is a line starting with `- `, `* ` or `<n>. `,
    plus its indented continuation lines. Extra headings after heading 9 (for example `Watched`)
    are allowed. Exit 1 otherwise, every problem on stderr: a missing heading is named by its
    title, a link-less item by its text. Exit 2: the file cannot be read.

`factory-tools retro actions --repo OWNER/NAME --candidates FILE --report FILE [--dry-run]`
    FILE is a JSON list of {"title", "priority" ("p0"|"p1"|"p2"), "verify_by"
    ("<metric> <op> <value>", op one of < <= > >= == !=, value a number, metric a dotted path),
    "body" (optional), "repo" (optional, default `--repo`; a methodology fix names
    Shashkist/factory)}. The candidates are ranked by priority (p0 first), ties in file order.
    Candidates whose exact title is already an open `from:retro` issue of their repository are
    skipped (`gh issue list -R <repo> --label from:retro`). At most 7 of the rest are opened, in
    rank order: `gh issue create -R <repo> --title T --label from:retro --label priority:<p>` with
    a body that holds the line `Verify by: <metric> <op> <value>`. The others go to the report as
    a Watched list: a heading line `Watched` (appended after heading 9, any level) with one list
    item per candidate that holds its title. They are not ledger entries (D68: the ledger statuses
    stay as #167 defines them): `LESSONS.md` is not created or changed. Prints one line per opened
    issue, `opened <repo>#<n> <title>`. Exit 0. Exit 2 and nothing posted, nothing written, when
    a candidate has no valid `verify_by` (stderr names its title) or the file is unreadable.
    `--dry-run`: no `gh` write call at all, the report and the ledger are not touched, and stdout
    says `would open <repo> <title>` for each issue it would open.

Plugin: `plugin/agents/retro.md` (role agent) and `plugin/skills/retro/SKILL.md` (the
`/factory:retro` command) exist and are exported by `export --agent opencode` through the single
source of #140 (`.opencode/agents/retro.md`, `.opencode/skills/retro/SKILL.md`,
`.opencode/commands/factory-retro.md`). Progress events of a retro use `--station plan` and
`--substep retro`. The manager skill no longer carries D82's guard "If the retro skill is not
installed".

Known clash for the manager to settle: the exams of #27 (exactly four plugin agents) and #140
(a fixed role list) predate this role; adding `retro.md` makes #27's count case fail by design.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import ROOT, env
from test_issue_12_claims import SITECUSTOMIZE

FAKE = Path(__file__).resolve().parent / "fake_gh_retro_actions.py"
REPO = "Acme/client-app"
FACTORY = "Shashkist/factory"
PLUGIN = ROOT / "plugin"

TITLES = [
    "Previous retro actions",
    "What went wrong",
    "Architecture drift",
    "Flaky tests",
    "Error triage",
    "Security review",
    "Tech debt",
    "Docs and design drift",
    "Improvements to the factory itself",
]
WRITE_CALLS = {
    ("issue", "create"),
    ("issue", "edit"),
    ("issue", "close"),
    ("issue", "reopen"),
    ("issue", "comment"),
    ("label", "create"),
}


class World:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.cwd = base / "checkout"
        self.cwd.mkdir()
        site = base / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            SITECUSTOMIZE.format(fake=str(FAKE)), encoding="utf-8"
        )
        self.site = site
        self.state_path = base / "state.json"
        self.retros = self.cwd / ".factory" / "retros"
        self.ledger = self.cwd / ".factory" / "LESSONS.md"
        self.set_repos({REPO: [], FACTORY: []})

    def set_repos(self, repos: dict[str, list[dict[str, Any]]]) -> None:
        state = {
            "calls": [],
            "repos": {k: {"next": 100, "issues": v} for k, v in repos.items()},
        }
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def state(self) -> dict[str, Any]:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def writes(self) -> list[list[str]]:
        out = []
        for c in self.state()["calls"]:
            if tuple(c[:2]) in WRITE_CALLS:
                out.append(c)
            elif c[:1] == ["api"]:
                method = "GET"
                for i, a in enumerate(c[:-1]):
                    if a in ("-X", "--method"):
                        method = c[i + 1].upper()
                if method != "GET" or any(
                    a in ("-f", "-F", "--field", "--raw-field", "--input") for a in c
                ):
                    out.append(c)
        return out

    def created(self, repo: str) -> list[dict[str, Any]]:
        return [i for i in self.state()["repos"][repo]["issues"] if i["number"] >= 100]

    def tool(self, *argv: str) -> subprocess.CompletedProcess[str]:
        e = env(
            {
                "FAKE_GH_STATE": str(self.state_path),
                "HOME": str(self.base),
                "USERPROFILE": str(self.base),
                "LF_PROGRESS_FILE": str(self.base / "progress.jsonl"),
            }
        )
        e["PYTHONPATH"] = str(self.site) + os.pathsep + e["PYTHONPATH"]
        e["PYTHONDONTWRITEBYTECODE"] = "1"
        return subprocess.run(
            [sys.executable, "-m", "factory_tools", "retro", *argv],
            cwd=self.cwd,
            env=e,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def write_json(self, name: str, data: Any) -> Path:
        p = self.base / name
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def reports(self) -> list[Path]:
        return sorted(self.retros.glob("*.md")) if self.retros.exists() else []


@pytest.fixture()
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def facts(actions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    acts = actions or []
    return {
        "repo": REPO,
        "since": "2026-11-20",
        "until": "2026-12-01",
        "previous_retro": {
            "report": "2026-11-20.md" if acts else None,
            "actions_open": sum(1 for a in acts if a["state"] == "open"),
            "actions_closed": sum(1 for a in acts if a["state"] == "closed"),
            "actions": acts,
        },
    }


def action(
    issue: int,
    metric: str,
    op: str,
    value: float,
    current: float | None,
    met: bool | None,
    state: str = "open",
) -> dict[str, Any]:
    vb = {"metric": metric, "op": op, "value": value, "current": current, "met": met}
    return {"issue": issue, "state": state, "verify_by": vb}


def report_text(
    status: str = "complete",
    skip: int | None = None,
    swap: tuple[int, int] | None = None,
    wrong: list[str] | None = None,
    extra: str = "",
) -> str:
    order = list(range(9))
    if swap:
        order[swap[0]], order[swap[1]] = order[swap[1]], order[swap[0]]
    lines = ["# Retro 2026-12-01", "", f"status: {status}", ""]
    for i in order:
        if skip == i:
            continue
        lines += [f"## {i + 1}. {TITLES[i]}", ""]
        if i == 1:
            lines += [f"- {x}" for x in (wrong or ["CI red on main, see #12 (run 3)"])]
        else:
            lines += ["Not yet automated."]
        lines.append("")
    return "\n".join(lines) + extra


def check(w: World, text: str) -> subprocess.CompletedProcess[str]:
    p = w.base / "r.md"
    p.write_text(text, encoding="utf-8")
    return w.tool("report", "check", str(p))


def headings(text: str) -> list[tuple[int, str]]:
    return [
        (len(m.group(1)), m.group(2).strip())
        for m in re.finditer(r"^(#{1,6})\s+(.*?)\s*$", text, re.M)
    ]


def agenda(text: str) -> list[tuple[int, str]]:
    rx = re.compile(r"^(\d)\.\s+(.*)$")
    return [(int(m.group(1)), m.group(2)) for _, h in headings(text) if (m := rx.match(h))]


def section(text: str, n: int) -> str:
    return re.split(r"^#{1,6}\s+\d\.\s.*$", text, flags=re.M)[n]


def init(w: World, data: dict[str, Any], *extra: str) -> subprocess.CompletedProcess[str]:
    f = w.write_json("facts.json", data)
    return w.tool(
        "report", "init", "--repo", REPO, "--date", "2026-12-01", "--facts", str(f), *extra
    )


# --------------------------------------------------------------- criterion 1: the nine headings


def test_report_init_writes_all_nine_agenda_headings_in_order(w: World) -> None:
    r = init(w, facts())
    assert r.returncode == 0, r.stderr
    path = w.retros / "2026-12-01.md"
    assert path.is_file(), r.stdout + r.stderr
    text = path.read_text(encoding="utf-8")
    got = agenda(text)
    assert [n for n, _ in got] == list(range(1, 10))
    assert [t.lower() for _, t in got] == [t.lower() for t in TITLES]
    levels = {lvl for lvl, h in headings(text) if re.match(r"\d\.\s", h)}
    assert len(levels) == 1
    assert "status: unfinished" in "\n".join(text.splitlines()[:15])


def test_report_init_skeleton_passes_the_check(w: World) -> None:
    init(w, facts())
    r = w.tool("report", "check", str(w.retros / "2026-12-01.md"))
    assert r.returncode == 0, r.stderr


def test_report_init_says_not_yet_automated_for_checks_that_do_not_exist(w: World) -> None:
    init(w, facts())
    text = (w.retros / "2026-12-01.md").read_text(encoding="utf-8")
    for n in (3, 4, 7, 8):
        assert "not yet automated" in section(text, n).lower(), n


def test_report_init_second_report_on_one_day_gets_a_suffix(w: World) -> None:
    for _ in range(3):
        r = init(w, facts())
        assert r.returncode == 0, r.stderr
    assert [p.name for p in w.reports()] == [
        "2026-12-01-2.md",
        "2026-12-01-3.md",
        "2026-12-01.md",
    ]


@pytest.mark.parametrize("date", ["12/01/2026", "2026-13-40"])
def test_report_init_bad_date_is_a_usage_error(w: World, date: str) -> None:
    f = w.write_json("facts.json", facts())
    r = w.tool("report", "init", "--repo", REPO, "--date", date, "--facts", str(f))
    assert r.returncode == 2
    assert "invalid choice" not in r.stderr  # the command exists, the input is what is refused
    assert w.reports() == []


def test_report_init_missing_facts_is_a_usage_error(w: World) -> None:
    r = w.tool(
        "report", "init", "--repo", REPO, "--date", "2026-12-01",
        "--facts", str(w.base / "nope.json"),
    )  # fmt: skip
    assert r.returncode == 2
    assert "invalid choice" not in r.stderr  # the command exists, the input is what is refused
    assert w.reports() == []


def test_report_check_accepts_a_complete_report(w: World) -> None:
    r = check(w, report_text("complete"))
    assert r.returncode == 0, r.stderr


def test_report_check_accepts_a_watched_list_after_item_nine(w: World) -> None:
    r = check(w, report_text(extra="\n## Watched\n\n- Slow lint job (p2)\n"))
    assert r.returncode == 0, r.stderr


def test_report_check_names_a_missing_heading(w: World) -> None:
    r = check(w, report_text(skip=4))
    assert r.returncode == 1
    assert "error triage" in r.stderr.lower()


def test_report_check_refuses_headings_out_of_order(w: World) -> None:
    assert check(w, report_text(swap=(3, 4))).returncode == 1


def test_report_check_refuses_a_report_without_status(w: World) -> None:
    r = check(w, report_text().replace("status: complete", "state of play: fine"))
    assert r.returncode == 1


def test_report_check_each_went_wrong_item_needs_a_link(w: World) -> None:
    ok = [
        "Red main, run https://github.com/Acme/client-app/actions/runs/9",
        "Decision gap D12",
        "Lesson repeated L4",
        "Past limit, see #77",
    ]
    assert check(w, report_text(wrong=ok)).returncode == 0
    r = check(w, report_text(wrong=[*ok, "The team felt rushed"]))
    assert r.returncode == 1
    assert "felt rushed" in r.stderr


def test_report_check_unreadable_file_is_a_usage_error(w: World) -> None:
    r = w.tool("report", "check", str(w.base / "missing.md"))
    assert r.returncode == 2
    assert "invalid choice" not in r.stderr


# ---------------------------------------- criterion 3: a previous action that did not move


def test_previous_action_whose_metric_did_not_move_is_not_working_under_item_1(w: World) -> None:
    acts = [
        action(201, "prs.past_limit_merges", "<=", 1, 3, False),
        action(202, "ci.red_runs_on_main", "<", 2, 0, True, state="closed"),
    ]
    r = init(w, facts(acts))
    assert r.returncode == 0, r.stderr
    item1 = section((w.retros / "2026-12-01.md").read_text(encoding="utf-8"), 1)
    lines = [ln for ln in item1.splitlines() if ln.strip()]
    bad = [ln for ln in lines if "#201" in ln]
    good = [ln for ln in lines if "#202" in ln]
    assert len(bad) == 1 and len(good) == 1, item1
    assert "not working" in bad[0].lower()
    assert "prs.past_limit_merges" in bad[0] and "3" in bad[0]
    assert "not working" not in good[0].lower() and "working" in good[0].lower()
    assert "ci.red_runs_on_main" in good[0]


def test_a_not_working_action_is_not_listed_under_the_other_items(w: World) -> None:
    init(w, facts([action(201, "prs.past_limit_merges", "<=", 1, 3, False)]))
    text = (w.retros / "2026-12-01.md").read_text(encoding="utf-8")
    assert "#201" not in "".join(section(text, n) for n in range(2, 10))


# ------------------------------------------------ criterion 2: the cap of 7 and the Watched list

CANDS = [
    ("c1", "p2"),
    ("c2", "p2"),
    ("c3", "p1"),
    ("c4", "p0"),
    ("c5", "p1"),
    ("c6", "p2"),
    ("c7", "p2"),
    ("c8", "p2"),
    ("c9", "p2"),
]


def candidates(n: int = 9) -> list[dict[str, Any]]:
    return [
        {
            "title": f"Fix {t}",
            "priority": p,
            "verify_by": "prs.past_limit_merges <= 1",
            "body": f"Evidence for {t}: #12",
        }
        for t, p in CANDS[:n]
    ]


def prepared(w: World, cands: list[dict[str, Any]]) -> tuple[Path, Path]:
    init(w, facts())
    return w.write_json("cands.json", cands), w.retros / "2026-12-01.md"


def actions(w: World, c: Path, rep: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return w.tool("actions", "--repo", REPO, "--candidates", str(c), "--report", str(rep), *extra)


def test_more_than_seven_candidates_open_exactly_seven_issues(w: World) -> None:
    c, rep = prepared(w, candidates())
    r = actions(w, c, rep)
    assert r.returncode == 0, r.stderr
    made = w.created(REPO)
    assert len(made) == 7
    want = [f"Fix {t}" for t in ("c4", "c3", "c5", "c1", "c2", "c6", "c7")]
    assert [i["title"] for i in made] == want
    assert sum(ln.startswith("opened ") for ln in r.stdout.splitlines()) == 7


def test_each_action_issue_is_labelled_and_carries_a_verify_by_line(w: World) -> None:
    c, rep = prepared(w, candidates())
    actions(w, c, rep)
    by_title = {i["title"]: i for i in w.created(REPO)}
    for title, prio in (("Fix c4", "p0"), ("Fix c3", "p1"), ("Fix c1", "p2")):
        i = by_title[title]
        assert "from:retro" in i["labels"]
        assert f"priority:{prio}" in i["labels"]
        assert re.search(r"^Verify by: prs\.past_limit_merges <= 1\s*$", i["body"], re.M), i


def test_the_rest_become_a_watched_list_in_the_report_not_ledger_entries(w: World) -> None:
    c, rep = prepared(w, candidates())
    r = actions(w, c, rep)
    assert r.returncode == 0, r.stderr
    text = rep.read_text(encoding="utf-8")
    assert headings(text)[-1][1].lower().startswith("watched"), headings(text)
    watched = text[text.lower().rindex("watched") :]
    assert "Fix c8" in watched and "Fix c9" in watched
    assert not any(f"Fix c{k}" in watched for k in range(1, 8))
    assert not w.ledger.exists()
    assert w.tool("report", "check", str(rep)).returncode == 0


def test_seven_or_fewer_candidates_leave_nothing_watched(w: World) -> None:
    c, rep = prepared(w, candidates(7))
    r = actions(w, c, rep)
    assert r.returncode == 0, r.stderr
    assert len(w.created(REPO)) == 7
    assert "Fix c" not in rep.read_text(encoding="utf-8")


def test_a_methodology_fix_goes_to_the_factory_repository(w: World) -> None:
    cands = candidates(2)
    cands[1]["repo"] = FACTORY
    c, rep = prepared(w, cands)
    r = actions(w, c, rep, "--visibility", "public")
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in w.created(REPO)] == ["Fix c1"]
    made = w.created(FACTORY)
    assert [i["title"] for i in made] == ["Fix c2"]
    assert "from:retro" in made[0]["labels"]
    creates = [x for x in w.state()["calls"] if x[:2] == ["issue", "create"]]
    assert {x[x.index("-R") + 1] for x in creates} == {REPO, FACTORY}


def test_a_candidate_already_open_as_a_retro_issue_is_not_filed_twice(w: World) -> None:
    known = {
        "number": 7,
        "title": "Fix c1",
        "state": "open",
        "labels": ["from:retro"],
        "body": "Verify by: prs.past_limit_merges <= 1",
    }
    w.set_repos({REPO: [known], FACTORY: []})
    c, rep = prepared(w, candidates(3))
    r = actions(w, c, rep)
    assert r.returncode == 0, r.stderr
    assert sorted(i["title"] for i in w.created(REPO)) == ["Fix c2", "Fix c3"]


@pytest.mark.parametrize(
    "verify_by", [None, "", "prs.past_limit_merges", "prs.past_limit_merges ~ 1", "x <= many"]
)
def test_a_candidate_without_a_valid_verify_by_stops_everything(
    w: World, verify_by: str | None
) -> None:
    cands = candidates(3)
    if verify_by is None:
        del cands[1]["verify_by"]
    else:
        cands[1]["verify_by"] = verify_by
    c, rep = prepared(w, cands)
    before = rep.read_text(encoding="utf-8")
    r = actions(w, c, rep)
    assert r.returncode == 2
    assert "Fix c2" in r.stderr
    assert w.writes() == []
    assert rep.read_text(encoding="utf-8") == before


# ------------------------------------------------------------- criterion 4: --dry-run posts nothing


def test_dry_run_of_actions_posts_nothing_and_writes_nothing(w: World) -> None:
    c, rep = prepared(w, candidates())
    before = rep.read_text(encoding="utf-8")
    r = actions(w, c, rep, "--dry-run")
    assert r.returncode == 0, r.stderr
    assert w.writes() == []
    assert w.created(REPO) == []
    assert rep.read_text(encoding="utf-8") == before
    assert not w.ledger.exists()
    would = [ln for ln in r.stdout.splitlines() if ln.startswith("would open ")]
    assert len(would) == 7
    assert all(REPO in ln for ln in would)
    assert any("Fix c4" in ln for ln in would)


def test_dry_run_of_report_init_writes_no_file_and_posts_nothing(w: World) -> None:
    r = init(w, facts([action(201, "prs.past_limit_merges", "<=", 1, 3, False)]), "--dry-run")
    assert r.returncode == 0, r.stderr
    assert w.reports() == []
    assert w.writes() == []
    assert len(agenda(r.stdout)) == 9


# ------------------------------------------------------------------ the plugin: role and command


def split_md(text: str) -> tuple[dict[str, Any], str]:
    m = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", text, re.DOTALL)
    assert m, "no frontmatter"
    return yaml.safe_load(m.group(1)) or {}, m.group(2)


def plugin_file(*parts: str) -> str:
    p = PLUGIN.joinpath(*parts)
    assert p.is_file(), f"missing {p.relative_to(ROOT).as_posix()}"
    return p.read_text(encoding="utf-8")


def test_plugin_ships_the_retro_role_agent() -> None:
    meta, body = split_md(plugin_file("agents", "retro.md"))
    assert meta.get("name") == "retro"
    assert str(meta.get("description", "")).strip()
    assert meta.get("tools")
    for needle in (
        "factory-tools retro collect",
        "retro report",
        "retro actions",
        "from:retro",
        "Verify by",
        "docs/spec/2026-11-20-factory-product-design.md",
    ):
        assert needle in body, needle


def test_retro_role_reports_progress_with_station_plan_and_substep_retro() -> None:
    _, body = split_md(plugin_file("agents", "retro.md"))
    assert "factory-tools progress add" in body
    assert re.search(r"--role\s+retro\b", body)
    assert re.search(r"--station\s+plan\b", body)
    assert re.search(r"--substep\s+['\"]?retro\b", body)


def test_plugin_ships_the_factory_retro_command() -> None:
    meta, body = split_md(plugin_file("skills", "retro", "SKILL.md"))
    assert meta.get("name") == "retro"
    assert str(meta.get("description", "")).strip()
    assert "retro" in body and "--dry-run" in body


def test_manager_skill_no_longer_guards_on_a_missing_retro_skill() -> None:
    _, body = split_md(plugin_file("skills", "factory", "SKILL.md"))
    assert "/factory:retro" in body
    assert "retro skill is not installed" not in body


def test_opencode_export_includes_the_retro_role_and_command(tmp_path: Path) -> None:
    src_agent = PLUGIN / "agents" / "retro.md"
    src_skill = PLUGIN / "skills" / "retro" / "SKILL.md"
    assert src_agent.is_file() and src_skill.is_file(), "the plugin has no retro role or skill"
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode",
         "--out", str(tmp_path)],
        cwd=ROOT, env=env(), capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout + r.stderr
    meta, body = split_md(src_agent.read_text(encoding="utf-8"))
    agent_out = tmp_path / ".opencode" / "agents" / "retro.md"
    gmeta, gbody = split_md(agent_out.read_text(encoding="utf-8"))
    assert gmeta["description"] == meta["description"]
    assert body.replace("\r\n", "\n").strip() in gbody.replace("\r\n", "\n")
    _, sbody = split_md(src_skill.read_text(encoding="utf-8"))
    skill_out = tmp_path / ".opencode" / "skills" / "retro" / "SKILL.md"
    got = skill_out.read_text(encoding="utf-8")
    assert sbody.replace("\r\n", "\n").strip() in got.replace("\r\n", "\n")
    assert (tmp_path / ".opencode" / "commands" / "factory-retro.md").is_file()
