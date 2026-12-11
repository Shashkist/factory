"""Exam for #445: private repository follow-ups (review of #434).

1. The connect form (the prefilled connect-issue body the dashboard page opens) says, for a private
   repository, that its counts need the read-only App: click Authorize repository on the dashboard after it
   is connected. Driven through the real page (index.html + app.js in the node fake browser of #129).
2. The workflow example in docs/tools.md ("Private repositories on the dashboard") keeps
   `FACTORY_PRIVATE_READ_TOKEN: ${{ secrets.FACTORY_PRIVATE_READ_TOKEN }}` in the build step's `env`
   (a reference, never a value).
"""
# ruff: noqa: E501
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml
from helpers import ROOT
from test_issue_6_dashboard import bare_env
from test_issue_45_repo_tabs import NOW, live, make_world
from test_issue_129_connect_repo import FACTORY, LF, harness_129, run_connect_page

DOC = ROOT / "docs" / "tools.md"
HEADING = "### Private repositories on the dashboard"
REF = "${{ secrets.FACTORY_PRIVATE_READ_TOKEN }}"


SLUG = "factory-reader-445"


def run_built_page(tmp_path: Path, slug: str | None, repo: str, ship: str) -> dict:
    """Build the site (with FACTORY_APP_SLUG when a slug is given) and run the node fake browser of #129 against
    the built index.html and the built app.js, submitting the connect form."""
    node = shutil.which("node")
    assert node, "node is required for the page exam"
    repos, fx = make_world(tmp_path / "w", False, 0)
    out, cwd = tmp_path / "w" / "site", tmp_path / "w" / "cwd"
    cwd.mkdir()
    e = bare_env()
    if slug is not None:
        e["FACTORY_APP_SLUG"] = slug
    b = subprocess.run([sys.executable, "-m", "factory_tools.dashboard", "build", "--repos", str(repos), "--out", str(out),
                        "--fixtures", str(fx), "--now", NOW], cwd=cwd, env=e, capture_output=True, text=True,
                       encoding="utf-8", timeout=120)
    assert b.returncode == 0, b.stdout + b.stderr
    snap = json.loads((out / "snapshot.json").read_text(encoding="utf-8"))
    scenario = tmp_path / "scenario.json"
    step = {"now": NOW, "live": live("running", (LF, FACTORY)), "connect": {"repo": repo, "ship": ship}}
    scenario.write_text(json.dumps({"now": NOW, "hash": "", "snapshot": snap, "steps": [step]}), encoding="utf-8")
    h = harness_129(tmp_path)
    p = subprocess.run([node, str(h), str(out / "index.html"), str(out / "app.js"), str(scenario)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120, cwd=tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    s = json.loads(p.stdout.strip().splitlines()[-1])["steps"][0]
    assert not [x for x in s["errors"] if not x.startswith("no tab")], s["errors"]
    assert len(s["opened"]) == 1, s["opened"]
    return s


def connect_body(tmp_path, ship="main-ci", slug: str | None = SLUG) -> str:
    s = run_built_page(tmp_path, slug, "acme/app", ship)
    return parse_qs(urlparse(s["opened"][0]).query)["body"][0]


def section() -> str:
    text = DOC.read_text(encoding="utf-8")
    assert HEADING in text, "docs/tools.md lost the section"
    rest = text.split(HEADING, 1)[1]
    return re.split(r"(?m)^#{1,3} ", rest, maxsplit=1)[0]


def build_step() -> dict:
    blocks = re.findall(r"```ya?ml\n(.*?)```", section(), re.S)
    assert blocks, "no yaml example in the section"
    steps = yaml.safe_load(blocks[0])["steps"]
    found = [s for s in steps if "dashboard build" in str(s.get("run", ""))]
    assert len(found) == 1, "the example needs exactly one dashboard build step"
    return found[0]


# ---------------------------------------------------------------- criterion 1: the connect form

@pytest.mark.parametrize("ship", ["main-ci", "deploy-smoke"])
def test_c1_the_connect_body_says_a_private_repository_needs_the_read_only_app_and_authorize_repository(tmp_path, ship):
    body = connect_body(tmp_path, ship)
    lines = [ln for ln in body.splitlines() if re.search(r"authorize repository", ln, re.I)]
    assert lines, f"the connect body never says to click Authorize repository:\n{body}"
    para = next(p for p in re.split(r"\n\s*\n", body) if re.search(r"authorize repository", p, re.I))
    assert re.search(r"private", para, re.I), f"the Authorize repository guidance is not about a private repository:\n{para}"
    assert re.search(r"read-only", para, re.I) and re.search(r"\bApp\b", para), f"it does not name the read-only App:\n{para}"
    assert re.search(r"dashboard", para, re.I) and re.search(r"connected", para, re.I), f"it does not say to do it on the dashboard after it is connected:\n{para}"
    assert "Authorize repository" in body, f"the button label does not come through literally:\n{body}"
    assert len(lines) == 1 and re.search(r"[.!]\s*$", lines[0].strip()), f"the guidance is not one readable sentence line:\n{lines}"


@pytest.mark.parametrize("ship", ["main-ci", "deploy-smoke"])
def test_c1_built_without_a_slug_the_body_has_no_authorize_guidance_and_is_otherwise_unchanged(tmp_path, ship):
    s = run_built_page(tmp_path, None, "acme/app", ship)
    q = parse_qs(urlparse(s["opened"][0]).query)
    body = q["body"][0]
    assert not re.search(r"authorize\s+repository", body, re.I), body
    assert not re.search(r"apps/|installations|github\.com/apps", body, re.I), body
    expected = (f"repo: acme/app\nship: {ship}\n\n"
                "Private repositories are shown on the dashboard as counts only.\n"
                "CI minutes for private repositories are limited by GitHub's plan.\n")
    assert body == expected, f"built without a slug the body must be exactly the old body, nothing added:\n{body!r}"
    assert q["labels"] == ["connect-repo"] and set(q) <= {"title", "body", "labels"}


@pytest.mark.parametrize("ship", ["main-ci", "deploy-smoke"])
def test_c1_control_the_rest_of_the_connect_body_is_unchanged(tmp_path, ship):
    s = run_connect_page(tmp_path, "acme/app", ship)
    assert len(s["opened"]) == 1
    u = urlparse(s["opened"][0])
    assert (u.scheme, u.netloc, u.path) == ("https", "github.com", "/Shashkist/factory/issues/new")
    q = parse_qs(u.query, keep_blank_values=True)
    assert q["labels"] == ["connect-repo"] and set(q) <= {"title", "body", "labels"}
    assert "acme/app" in q["title"][0]
    body = q["body"][0]
    assert body.splitlines()[:2] == ["repo: acme/app", f"ship: {ship}"]
    assert "Private repositories are shown on the dashboard as counts only." in body
    assert "CI minutes for private repositories are limited by GitHub's plan." in body


# ---------------------------------------------------------------- criterion 2: the docs example

def test_c2_the_example_build_step_env_keeps_the_private_read_token_reference():
    env = build_step().get("env")
    assert isinstance(env, dict), "the build step has no env"
    assert env.get("FACTORY_PRIVATE_READ_TOKEN") == REF, env


def test_c2_the_example_holds_references_only_no_secret_value():
    text = "\n".join(re.findall(r"```ya?ml\n(.*?)```", section(), re.S))
    assert not re.search(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN", text)
    for k, v in (build_step().get("env") or {}).items():
        if "TOKEN" in k and k != "FACTORY_APP_TOKENS":
            assert str(v).startswith("${{") and str(v).endswith("}}"), f"{k} is not a reference"


def test_c2_control_the_app_path_of_the_example_is_still_there():
    step = build_step()
    env = step["env"]
    assert env["FACTORY_APP_SLUG"] == "${{ vars.FACTORY_APP_SLUG }}"
    assert "steps.mint.outputs.token" in env["FACTORY_APP_TOKENS"]
    assert "FACTORY_APP_PRIVATE_KEY" not in str(step), "the build step must not see the App private key"
    assert "secrets.FACTORY_APP_PRIVATE_KEY" in section()
