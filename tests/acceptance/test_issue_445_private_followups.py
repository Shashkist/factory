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

import re
from urllib.parse import parse_qs, urlparse

import pytest
import yaml
from helpers import ROOT
from test_issue_129_connect_repo import run_connect_page

DOC = ROOT / "docs" / "tools.md"
HEADING = "### Private repositories on the dashboard"
REF = "${{ secrets.FACTORY_PRIVATE_READ_TOKEN }}"


def connect_body(tmp_path, ship="main-ci") -> str:
    s = run_connect_page(tmp_path, "acme/app", ship)
    assert len(s["opened"]) == 1, s["opened"]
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
