"""Exam for #280: follow-ups of #277 (retro actions, D86), items 1 to 7.

Criterion 1 (items 1 to 4) runs `factory-tools retro actions` against the fake `gh` of #170
(`fake_gh_retro_actions.py`; the crash case uses `fake_gh_retro_actions_killed.py`, which kills the
calling process after the Nth `issue create`) and reads what the command prints and what it writes
into the report:

1. A run killed after some creates must not leave room for 7 more: the issues of one retro stay at
   7 (`MAX_ACTIONS`) over the killed run and its resume.
2. A heading between `## Actions` and `## Watched` (or at the end of the report): new action lines
   go to the end of the Actions section, and the next run counts them.
3. A Watched entry is matched by the exact line the tool writes for a candidate, so a title
   containing ` (p1` is skipped, and a shorter title that is only the start of it is not.
4. A `repo` that is not a string is refused with exit 2 and a usage line, not a traceback.

Criterion 2 (items 5 to 7) checks the specific facts of docs, decision, dashboard source, plugin
manifest and profile loader, not whole sentences.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from helpers import ROOT, env, run_module
from test_issue_12_claims import SITECUSTOMIZE
from test_issue_170_retro_role import FACTORY, FAKE, REPO, World, facts, init

# Starts or stops process trees: one xdist worker runs these (#352).
pytestmark = pytest.mark.xdist_group("process-trees")

KILLER = Path(__file__).resolve().parent / "fake_gh_retro_actions_killed.py"
VERIFY = "prs.past_limit_merges <= 1"
ROLES5 = ("exam-writer", "implementer", "researcher", "retro", "reviewer")


@pytest.fixture()
def w(tmp_path: Path) -> World:
    return World(tmp_path)


def cands(n: int, prefix: str = "Fix k") -> list[dict[str, Any]]:
    """n candidates, all p2, so the rank order is the file order."""
    return [
        {
            "title": f"{prefix}{i:02d}",
            "priority": "p2",
            "verify_by": VERIFY,
            "body": f"Evidence {i}: #12",
        }
        for i in range(1, n + 1)
    ]


def fresh_report(w: World) -> Path:
    r = init(w, facts())
    assert r.returncode == 0, r.stderr
    return w.retros / "2026-12-01.md"


def actions(
    w: World, c: list[dict[str, Any]] | Any, rep: Path, *extra: str, name: str = "cands.json"
) -> subprocess.CompletedProcess[str]:
    path = w.write_json(name, c)
    args = ("--repo", REPO, "--candidates", str(path), "--report", str(rep))
    return w.tool("actions", *args, *extra)


def use_fake(w: World, fake: Path) -> None:
    (w.site / "sitecustomize.py").write_text(SITECUSTOMIZE.format(fake=str(fake)), encoding="utf-8")


def run_killed(w: World, rep: Path, c: list[dict[str, Any]], after: int) -> int:
    """Run `retro actions` killed after `after` creates; its exit code."""
    use_fake(w, KILLER)
    pid_file = w.base / "tool.pid"
    pid_file.write_text("0", encoding="utf-8")
    e = env(
        {
            "FAKE_GH_STATE": str(w.state_path),
            "FAKE_GH_KILL_AFTER": str(after),
            "FAKE_GH_KILL_PID_FILE": str(pid_file),
            "HOME": str(w.base),
            "USERPROFILE": str(w.base),
            "LF_PROGRESS_FILE": str(w.base / "progress.jsonl"),
        }
    )
    e["PYTHONPATH"] = str(w.site) + os.pathsep + e["PYTHONPATH"]
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    cand = w.write_json("cands.json", c)
    argv = [sys.executable, "-m", "factory_tools", "retro", "actions", "--repo", REPO]
    argv += ["--candidates", str(cand), "--report", str(rep)]
    proc = subprocess.Popen(
        argv, cwd=w.cwd, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    pid_file.write_text(str(proc.pid), encoding="utf-8")
    proc.communicate(timeout=120)
    use_fake(w, FAKE)
    return proc.returncode


def opened_lines(r: subprocess.CompletedProcess[str]) -> list[str]:
    return [ln for ln in r.stdout.splitlines() if ln.startswith("opened ")]


def retro_issues(w: World) -> list[dict[str, Any]]:
    return [i for i in w.created(REPO) if "from:retro" in i["labels"]]


def sections(text: str) -> dict[str, list[str]]:
    """Heading text -> the lines under it, up to the next heading (the first heading of a name)."""
    out: dict[str, list[str]] = {}
    name = None
    for ln in text.splitlines():
        m = re.match(r"^#{1,6}\s+(.*?)\s*$", ln)
        if m:
            name = m.group(1)
            out.setdefault(name, [])
        elif name is not None:
            out[name].append(ln)
    return out


def item_numbers(lines: list[str]) -> list[int]:
    return [int(m.group(1)) for ln in lines if (m := re.match(r"^[-*]\s+#(\d+)\b", ln))]


ACTIONS_THEN_NOTES = (
    "\n## Actions\n\n- #5 (p1) Verify by: x <= 1\n\n## Notes\n\nFree text of the retro.\n\n"
)


# ------------------------------------------------- criterion 1, item 1: an interrupted run


def test_c1_a_run_killed_after_some_creates_does_not_open_more_than_the_cap_on_resume(
    w: World,
) -> None:
    rep = fresh_report(w)
    assert run_killed(w, rep, cands(10), 4) != 0, "the first run was meant to be killed"
    assert len(retro_issues(w)) == 4, "the first run was meant to die after four creates"
    resume = actions(w, cands(10), rep)
    assert resume.returncode == 0, resume.stderr
    assert len(retro_issues(w)) == 7, [i["title"] for i in retro_issues(w)]
    assert len(opened_lines(resume)) == 3
    assert len({i["title"] for i in retro_issues(w)}) == 7, "a title was opened twice"


def test_c1_after_the_resume_the_rest_is_watched_in_rank_order(
    w: World,
) -> None:
    rep = fresh_report(w)
    run_killed(w, rep, cands(10), 4)
    assert len(retro_issues(w)) == 4, "the first run was meant to die after four creates"
    r = actions(w, cands(10), rep)
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in retro_issues(w)] == [f"Fix k{i:02d}" for i in range(1, 8)]
    watched = "\n".join(sections(rep.read_text(encoding="utf-8")).get("Watched", []))
    assert [t for t in ("Fix k08", "Fix k09", "Fix k10") if t in watched] == [
        "Fix k08",
        "Fix k09",
        "Fix k10",
    ]
    assert not any(f"Fix k{i:02d}" in watched for i in range(1, 8))


def test_c1_a_third_run_after_the_resume_opens_nothing(
    w: World,
) -> None:
    rep = fresh_report(w)
    run_killed(w, rep, cands(10), 4)
    assert len(retro_issues(w)) == 4, "the first run was meant to die after four creates"
    actions(w, cands(10), rep)
    r = actions(w, cands(10, "Other k"), rep)
    assert r.returncode == 0, r.stderr
    assert opened_lines(r) == []
    assert len(retro_issues(w)) == 7


# ------------------------------------- criterion 1, item 2: a heading after the Actions heading


@pytest.mark.parametrize(
    ("with_watched", "n"), [(True, 3), (False, 3), (True, 10)], ids=["watched", "no-watched", "cap"]
)
def test_c1_new_action_lines_go_to_the_end_of_the_actions_section(
    w: World, with_watched: bool, n: int
) -> None:
    rep = fresh_report(w)
    old = "- Old thing (p2, Acme/client-app; x <= 1)\n"
    extra = ACTIONS_THEN_NOTES + ("## Watched\n\n" + old if with_watched else "")
    rep.write_text(rep.read_text(encoding="utf-8") + extra, encoding="utf-8")
    r = actions(w, cands(n), rep)
    assert r.returncode == 0, r.stderr
    made = [int(re.search(r"#(\d+)", ln).group(1)) for ln in opened_lines(r)]  # type: ignore[union-attr]
    assert len(made) == min(n, 6)
    sec = sections(rep.read_text(encoding="utf-8"))
    assert item_numbers(sec["Actions"]) == [5, *made], sec["Actions"]
    assert item_numbers(sec["Notes"]) == [], sec["Notes"]
    assert "Free text of the retro." in "\n".join(sec["Notes"])
    if with_watched:
        assert old.strip() in "\n".join(sec["Watched"])


def test_c1_actions_lines_under_the_later_heading_are_counted_by_the_next_run(w: World) -> None:
    rep = fresh_report(w)
    text = rep.read_text(encoding="utf-8")
    rep.write_text(text + ACTIONS_THEN_NOTES + "## Watched\n\n", encoding="utf-8")
    first = actions(w, cands(3), rep)
    assert first.returncode == 0, first.stderr
    assert len(opened_lines(first)) == 3
    second = actions(w, cands(8, "Later k"), rep, name="more.json")
    assert second.returncode == 0, second.stderr
    assert len(opened_lines(second)) == 3, second.stdout
    assert len(retro_issues(w)) == 6


# ---------------------------------------- criterion 1, item 3: the Watched title is matched whole

WATCHED_TITLES = ["Trim queue (p1 users) delay", "Bump retries (p0)", "Tune (p2, eu) limits"]


def watched_report(w: World, title: str) -> Path:
    rep = fresh_report(w)
    line = f"- {title} (p2, {REPO}; {VERIFY})\n"
    body = "\n## Actions\n\n- #5 (p1) Verify by: x <= 1\n\n## Watched\n\n" + line
    rep.write_text(rep.read_text(encoding="utf-8") + body, encoding="utf-8")
    return rep


def one(title: str) -> list[dict[str, Any]]:
    return [{"title": title, "priority": "p2", "verify_by": VERIFY, "body": "Evidence: #12"}]


def test_c1_a_plain_watched_title_is_not_opened(w: World) -> None:
    rep = watched_report(w, "Trim queue delay")
    r = actions(w, one("Trim queue delay"), rep)
    assert r.returncode == 0, r.stderr
    assert opened_lines(r) == []
    assert retro_issues(w) == []


@pytest.mark.parametrize("title", WATCHED_TITLES)
def test_c1_a_watched_title_containing_a_priority_like_part_is_not_reopened(
    w: World, title: str
) -> None:
    rep = watched_report(w, title)
    r = actions(w, one(title), rep)
    assert r.returncode == 0, r.stderr
    assert opened_lines(r) == [], r.stdout
    assert retro_issues(w) == []
    assert rep.read_text(encoding="utf-8").count(title) == 1, "the entry was written twice"


def test_c1_a_title_that_is_only_the_start_of_a_watched_title_is_still_opened(w: World) -> None:
    rep = watched_report(w, "Trim queue (p1 users) delay")
    c = one("Trim queue (p1 users) delay") + one("Trim queue")
    r = actions(w, c, rep)
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in retro_issues(w)] == ["Trim queue"]
    assert len(opened_lines(r)) == 1


def test_c1_a_title_that_extends_a_watched_title_is_still_opened(w: World) -> None:
    rep = watched_report(w, "Trim queue")
    r = actions(w, one("Trim queue (p1 users) delay"), rep)
    assert r.returncode == 0, r.stderr
    assert [i["title"] for i in retro_issues(w)] == ["Trim queue (p1 users) delay"]


# --------------------------------------------- criterion 1, item 4: a repo that is not a string


@pytest.mark.parametrize("bad", [5, True, 1.5, ["Acme/client-app"], {"name": "x"}])
@pytest.mark.parametrize("flags", [(), ("--dry-run",)], ids=["live", "dry-run"])
def test_c1_a_repo_that_is_not_a_string_is_refused_with_exit_2(
    w: World, bad: Any, flags: tuple[str, ...]
) -> None:
    rep = fresh_report(w)
    before = rep.read_text(encoding="utf-8")
    c = cands(3)
    c[1]["repo"] = bad
    r = actions(w, c, rep, *flags)
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "Traceback" not in r.stderr and "AttributeError" not in r.stderr
    assert r.stderr.startswith("retro actions:"), r.stderr
    assert "Fix k02" in r.stderr
    assert "repo" in r.stderr.lower().replace("fix k02", "")
    assert w.writes() == []
    assert w.created(REPO) == [] and w.created(FACTORY) == []
    assert rep.read_text(encoding="utf-8") == before
    assert opened_lines(r) == [] and "would open" not in r.stdout


def test_c1_a_string_repo_of_the_reviewed_repository_still_works(w: World) -> None:
    rep = fresh_report(w)
    c = cands(2)
    c[0]["repo"] = REPO.upper()
    r = actions(w, c, rep)
    assert r.returncode == 0, r.stderr
    assert len(retro_issues(w)) == 2


# ------------------------------------------------------ criterion 2, item 5: docs/tools.md wording


def retro_actions_doc() -> str:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    m = re.search(r"^### `factory-tools retro actions`.*?(?=^### )", text, re.M | re.S)
    assert m, "no retro actions section in docs/tools.md"
    return m.group(0)


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.;])\s+(?=[A-Z`(])|\n\n", text) if s.strip()]


def test_c2_the_docs_no_longer_say_the_first_seven_of_the_rest_are_opened() -> None:
    assert "Of the rest the first 7 are opened" not in retro_actions_doc()


def test_c2_the_docs_say_existing_actions_items_count_against_the_cap() -> None:
    hit = [
        s
        for s in sentences(retro_actions_doc())
        if "## Actions" in s
        and re.search(r"\b(already|existing)\b", s, re.I)
        and re.search(r"\b7\b", s)
    ]
    assert hit, "no sentence ties the items already under ## Actions to the cap of 7"


def test_c2_the_docs_say_a_watched_candidate_is_skipped() -> None:
    hit = [
        s
        for s in sentences(retro_actions_doc())
        if "## Watched" in s and re.search(r"skip|not (?:re)?open|never (?:re)?open", s, re.I)
    ]
    assert hit, "no sentence says a candidate already under ## Watched is not opened again"


def test_c2_the_docs_say_a_foreign_repository_is_refused() -> None:
    hit = [
        s
        for s in sentences(retro_actions_doc())
        if re.search(r"refus", s, re.I) and ("Shashkist/factory" in s or "--repo" in s)
    ]
    assert hit, "no sentence says a candidate for another repository is refused"


# ----------------------------------------------------------------- criterion 2, item 6: D86 naming


def d86_block() -> str:
    text = (ROOT / "docs" / "factory" / "DECISIONS.md").read_text(encoding="utf-8")
    m = re.search(r"^## D86 .*?(?=^## D\d+ )", text, re.M | re.S)
    assert m, "no D86 in DECISIONS.md"
    return m.group(0)


def test_c2_d86_has_one_paragraph_titled_amendment_1() -> None:
    assert len(re.findall(r"\*\*Amendment 1\b", d86_block())) == 1


def test_c2_the_277_paragraph_is_titled_amendment_3() -> None:
    block = d86_block()
    assert len(re.findall(r"\*\*Amendment 3 \(#277 round 1\)", block)) == 1
    assert "**Amendment 1 (#277" not in block
    assert "Amendment 2 (#277" not in block
    assert len(re.findall(r"\*\*D86 amendment 2 \(#233\)", block)) == 1, "#233 lost its number"
    assert "**Amendment 1 (review round 1 of #230)" in block, "the first amendment lost its title"


def test_c2_tools_md_cites_the_277_rules_as_d86_amendment_3() -> None:
    text = (ROOT / "docs" / "tools.md").read_text(encoding="utf-8")
    assert re.search(r"D86 amendment 3", text, re.I), "no D86 amendment 3 in tools.md"
    assert not re.search(r"Amendment [12] \(#277", text, re.I)
    assert re.search(r"D86 amendment 2", text, re.I), "the #233 reference must stay"


# ---------------------------------------------- criterion 2, item 7: the retro role in the places


def app_js() -> str:
    return (ROOT / "src" / "factory_tools" / "dashboard" / "static" / "app.js").read_text(
        encoding="utf-8"
    )


def declaration(src: str, name: str) -> str:
    m = re.search(rf"\bvar\s+{name}\s*=\s*(.*?\}})\s*\)?;", src, re.S)
    assert m, f"no `var {name} = ...` in app.js"
    return m.group(1)


def test_c2_the_dashboard_maps_the_retro_role_to_the_plan_station() -> None:
    body = declaration(app_js(), "ROLE_STATION")
    assert re.search(r"""["']?\bretro\b["']?\s*:\s*["']plan["']""", body), body


def test_c2_the_dashboard_has_an_icon_for_the_retro_role() -> None:
    body = declaration(app_js(), "LIVE_ROLE_ICONS")
    assert re.search(r"""["']?\bretro\b["']?\s*:\s*["'][^"']+["']""", body), body
    assert "Object.create(null)" in body or "Object.assign" in body


def test_c2_the_existing_dashboard_roles_keep_their_station_and_icon() -> None:
    src = app_js()
    st = declaration(src, "ROLE_STATION")
    for role, station in (("exam-writer", "exam"), ("implementer", "build"), ("reviewer", "check")):
        assert re.search(rf"""["']?{role}["']?\s*:\s*["']{station}["']""", st), role
    icons = declaration(src, "LIVE_ROLE_ICONS")
    for role in ("manager", "exam-writer", "implementer", "reviewer", "researcher"):
        assert role in icons


def test_c2_the_plugin_description_names_the_five_role_agents() -> None:
    meta = json.loads((ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text("utf-8"))
    desc = meta["description"]
    for role in ROLES5:
        assert role in desc, f"{role} is not named in the plugin description: {desc!r}"
    assert not re.search(r"\bfour\b", desc, re.I), desc
    assert meta["name"] == "factory"


def test_c2_the_profile_accepts_a_model_for_the_retro_role(tmp_path: Path) -> None:
    prof = tmp_path / "p.yaml"
    prof.write_text('methodology: "1"\nmodels:\n  retro: sonnet\n  manager: opus\n', "utf-8")
    r = run_module("factory_tools", "profile", "check", str(prof), cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "models.retro" not in r.stdout
    sys.path.insert(0, str(ROOT / "src"))
    try:
        import factory_tools.profile as mod  # noqa: PLC0415
    finally:
        sys.path.remove(str(ROOT / "src"))
    loaded, problems = mod.load_profile(prof, root=None)
    assert dict(loaded.models) == {"retro": "sonnet", "manager": "opus"}
    assert not [p for p in problems if "models" in str(p)]


def test_c2_the_profile_still_refuses_an_unknown_model_role(tmp_path: Path) -> None:
    prof = tmp_path / "p.yaml"
    prof.write_text('methodology: "1"\nmodels:\n  retr0: sonnet\n', "utf-8")
    r = run_module("factory_tools", "profile", "check", str(prof), cwd=tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "models.retr0" in r.stdout


def test_c2_the_profile_doc_lists_the_retro_role_for_models() -> None:
    text = (ROOT / "docs" / "profile.md").read_text(encoding="utf-8")
    m = re.search(r"^## `models`\n(.*?)(?=^## )", text, re.M | re.S)
    assert m, "no models section in docs/profile.md"
    assert "`retro`" in m.group(1)
