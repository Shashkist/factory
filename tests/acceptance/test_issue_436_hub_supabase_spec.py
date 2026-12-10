"""Issue #436: the spec says the Hub runs on Supabase with no server of its own (D136).

Each check reads the real text of one section of the spec, so a phrase placed in the wrong
section does not pass. Wording is matched by key terms, case-insensitive.

Criterion 1:
  - section 5.3 names Supabase (Auth, Postgres with row-level security, Edge Functions,
    scheduled jobs in Postgres) and the static page, says there is no Hub server of our own and
    nothing new on the production server, and links D136;
  - section 13 "Hub stack" call is replaced: no FastAPI, React or "existing server" left in it;
  - a new section 21 "Owner decisions, 2026-12-06" after section 20 states the four decisions
    and links D136, #434 and #435.
Criterion 2: the docs check passes.
"""

import re
import subprocess
import sys

from helpers import ROOT, env

SPEC = ROOT / "docs" / "spec" / "2026-11-20-factory-product-design.md"
SPEC_REL = "docs/spec/2026-11-20-factory-product-design.md"


def spec_text() -> str:
    assert SPEC.is_file(), f"{SPEC_REL} does not exist"
    return SPEC.read_text(encoding="utf-8").replace("\r\n", "\n")


def section(text: str, heading_re: str) -> str:
    """Text from the heading matching heading_re to the next heading of the same or higher level."""
    m = re.search(rf"^(#+)[ \t]+{heading_re}.*$", text, re.M)
    assert m, f"heading /{heading_re}/ not found in {SPEC_REL}"
    level = len(m.group(1))
    rest = text[m.end() :]
    nxt = re.search(rf"^#{{1,{level}}}[ \t]+\S", rest, re.M)
    return text[m.start() : m.end() + (nxt.start() if nxt else len(rest))]


def has(text: str, *patterns: str) -> list[str]:
    return [p for p in patterns if not re.search(p, text, re.I | re.S)]


def paragraph_with(text: str, *patterns: str) -> bool:
    """One paragraph or list item that carries all the patterns."""
    parts = re.split(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+[.)])\s)", text)
    return any(not has(p, *patterns) for p in parts)


# ------------------------------------------------------------------ section 5.3


def test_5_3_hub_is_supabase_plus_static_page_with_no_server():
    s = section(spec_text(), r"5\.3\b")
    missing = has(
        s,
        r"supabase",
        r"\bauth\b",
        r"postgres",
        r"row[- ]level security|\bRLS\b",
        r"edge functions?",
        r"scheduled (jobs?|tasks?)|pg_cron|cron",
        r"static page",
    )
    assert not missing, f"section 5.3 does not mention: {missing}"


def test_5_3_says_no_hub_server_of_our_own_and_nothing_new_on_production_server():
    s = section(spec_text(), r"5\.3\b")
    assert re.search(
        r"no (hub )?server of (its|our) own|no (hub )?server\b|without (a|any) (hub )?server",
        s,
        re.I,
    ), "section 5.3 does not say the Hub has no server of its own"
    assert re.search(
        r"nothing (new )?(runs|is added|is installed|new)[^.\n]*production server|"
        r"nothing new[^.\n]*production server",
        s,
        re.I,
    ), "section 5.3 does not say nothing new runs on the production server"


def test_5_3_links_d136():
    s = section(spec_text(), r"5\.3\b")
    assert re.search(r"\bD136\b", s), "section 5.3 does not link D136"


# ------------------------------------------------------------------ section 13


def test_13_hub_stack_call_is_replaced_not_kept_beside_the_new_one():
    s = section(spec_text(), r"13\.")
    lines = [ln for ln in s.splitlines() if re.search(r"hub stack", ln, re.I)]
    assert lines, "section 13 has no 'Hub stack' call"
    for ln in lines:
        assert not re.search(r"fastapi|\breact\b|existing server", ln, re.I), (
            f"the old Hub stack call is still there: {ln[:120]}"
        )
        assert re.search(r"supabase", ln, re.I), "the Hub stack call does not name Supabase"
    # the old call is gone from the whole section, not only the bullet
    assert not re.search(r"fastapi", s, re.I), "section 13 still mentions FastAPI"


# ------------------------------------------------------------------ section 21


def test_21_exists_after_20_with_the_owner_decisions_title():
    t = spec_text()
    h21 = re.search(r"^##[ \t]+21\.[ \t]+Owner decisions, 2026-12-06", t, re.M | re.I)
    assert h21, "no section '## 21. Owner decisions, 2026-12-06'"
    h20 = re.search(r"^##[ \t]+20\.", t, re.M)
    assert h20 and h20.start() < h21.start(), "section 21 is not after section 20"


def test_21_guest_laptops_do_all_github_work_and_report_with_runner_token():
    s = section(spec_text(), r"21\.")
    assert paragraph_with(
        s, r"laptops?", r"all github", r"own (github )?logins?", r"report", r"runner token"
    ), "section 21: guest laptops, own logins, runner token missing"


def test_21_factory_holds_no_github_credential_for_a_guest_repo_by_default():
    s = section(spec_text(), r"21\.")
    assert paragraph_with(
        s, r"(holds|keeps|has) no github (credential|token|login)", r"by default", r"guest"
    ), "section 21: no GitHub credential by default missing"


def test_21_private_repos_read_through_read_only_app_the_guest_installs():
    s = section(spec_text(), r"21\.")
    assert paragraph_with(
        s, r"private repositor", r"read[- ]only", r"\bapp\b", r"install", r"#434"
    ), "section 21: read-only App for private repos (#434) missing"


def test_21_write_app_waits_until_a_repository_has_more_than_one_member():
    s = section(spec_text(), r"21\.")
    assert paragraph_with(
        s, r"write", r"\bapp\b", r"more than one member|two or more members|second member"
    ), "section 21: write App waits for a second member, missing"
    assert paragraph_with(s, r"merge"), "section 21 does not mention merges by the App"


def test_21_links_d136_434_and_435():
    s = section(spec_text(), r"21\.")
    missing = has(s, r"\bD136\b", r"#434\b", r"#435\b")
    assert not missing, f"section 21 lacks links: {missing}"


# ------------------------------------------------------------------ docs check


def test_docs_check_passes():
    """Control: the docs check CI runs (`factory-tools docs check`) exits 0 and finds nothing
    new in the sections this issue adds."""
    r = subprocess.run(
        [sys.executable, "-m", "factory_tools", "docs", "check"],
        cwd=ROOT,
        env=env(),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert r.returncode == 0, f"docs check failed:\n{r.stdout[-1500:]}{r.stderr[-500:]}"
    t = spec_text()
    h21 = re.search(r"^##[ \t]+21\.", t, re.M)
    if h21:
        first = t[: h21.start()].count("\n") + 1
        for ln in r.stdout.splitlines():
            m = re.match(rf"{re.escape(SPEC_REL)}:(\d+):", ln)
            assert not (m and int(m.group(1)) >= first), f"docs check finding in section 21: {ln}"
