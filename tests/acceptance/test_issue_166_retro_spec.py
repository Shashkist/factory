"""Issue #166: spec section 20 (the retrospective loop) and docs/retro.md.

Outcomes checked, not wording: section 20 follows section 19 of the spec; it has a
heading for each of cadence, inputs, agenda, outputs, limits and privacy; the agenda
lists nine items, in order, each as its own heading or numbered entry (stable anchors
for later issues); the facts the issue fixes are present; docs/retro.md exists, links
section 20 and covers the same points.
"""

import re

import pytest
from helpers import ROOT

SPEC = ROOT / "docs" / "spec" / "2026-11-20-factory-product-design.md"
RETRO = ROOT / "docs" / "retro.md"

ENTRY = re.compile(r"^\s*(#{3,6}\s|\d+[.)]\s|[-*]\s+\*\*\d+[.)])")
HEADING = re.compile(r"^#{2,6}\s")

TOPICS = {
    "cadence": r"cadence|when a retro|trigger",
    "inputs": r"inputs?\b|facts",
    "agenda": r"agenda",
    "outputs": r"outputs?\b|deliverables|results",
    "limits": r"limits?\b|caps?\b|budget",
    "privacy": r"privacy|public repositor",
}

AGENDA = [
    ("previous retro actions", r"previous|last retro|prior retro|actions? (?:work|check)"),
    ("what went wrong", r"went wrong|what failed|mistakes|root cause"),
    ("architecture drift", r"architecture"),
    ("flaky tests", r"flaky"),
    ("error triage", r"error\s+triage|triage"),
    ("security review", r"security"),
    ("tech debt", r"tech(?:nical)?[\s-]+debt"),
    ("docs and design drift", r"docs?\b.*drift|design drift|docs and design"),
    ("improvements to the factory", r"factory itself|improvements?|the factory\b"),
]

# Content points, each: any of the regexes (case-insensitive) must match the text.
POINTS = {
    "default 15 closed issues": [r"\b15\b"],
    "default 3 days": [r"\b3\s*days?\b|\bd\s*=\s*3\b|\b3\b[^\n]{0,20}\bdays?\b"],
    "profile can override": [r"profile"],
    "whichever comes first": [r"whichever[^\n]{0,20}first|first of|earlier of|either"],
    "replaces the next new claim": [
        r"replaces?[^\n]{0,40}(?:claim|pick)",
        r"instead of[^\n]{0,30}claim",
    ],
    "in-flight work finishes first": [r"in[\s-]flight"],
    "source: collector numbers": [r"collector|retro collect|#169"],
    "source: lessons ledger": [r"ledger|#167"],
    "source: open follow-ups": [r"follow[\s-]?ups?"],
    "source: incidents": [r"incidents?"],
    "source: D-entries and amendments": [r"d-entr|decisions?\b[^\n]{0,40}amend|amendments?"],
    "source: pass logs": [r"pass\s+logs?|pass\s+journal|pass\s+history"],
    "no impressions without a link": [
        r"impression|without a link|link to (?:a )?(?:fact|record|source)"
    ],
    "report path": [r"docs/factory/retros/<date>\.md|docs/factory/retros/"],
    "ledger entries": [r"ledger"],
    "action issues labelled from:retro": [r"from:retro"],
    "owner repository": [
        r"owner\s+repo|owning\s+repo|which repo|this client[^\n]{0,60}shashkist/factory"
    ],
    "priority by rule": [r"priority"],
    "verify by metric": [r"verify[\s-]+by"],
    "at most 7 action items": [r"\b7\b|\bseven\b"],
    "rest go to ledger as watched": [r"watched"],
    "one pass at most": [r"one\s+pass|single\s+pass|at most (?:one|a) pass"],
    "no secret": [r"secret"],
    "no personal data": [r"personal\s+data"],
    "no raw error text": [r"raw\s+error"],
    "security findings per #173": [r"#173"],
}


def section20(text: str) -> str:
    m = re.search(r"^##\s+20\.[^\n]*\n", text, re.M)
    if not m:
        return ""
    nxt = re.search(r"^##\s+\d+\.", text[m.end() :], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[m.start() : end]


@pytest.fixture(scope="module")
def spec_text() -> str:
    return SPEC.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def s20(spec_text: str) -> str:
    return section20(spec_text)


@pytest.fixture(scope="module")
def retro_text() -> str:
    return RETRO.read_text(encoding="utf-8") if RETRO.is_file() else ""


def test_section_20_exists_after_section_19(spec_text: str) -> None:
    m19 = re.search(r"^##\s+19\.", spec_text, re.M)
    m20 = re.search(r"^##\s+20\.", spec_text, re.M)
    assert m19, "section 19 vanished"
    assert m20, "spec has no '## 20. ...' section"
    assert m20.start() > m19.start()
    assert re.search(r"retro", re.search(r"^##\s+20\.[^\n]*", spec_text, re.M).group(0), re.I)


@pytest.mark.parametrize("topic", list(TOPICS))
def test_section_20_has_heading_per_topic(s20: str, topic: str) -> None:
    heads = [ln for ln in s20.splitlines()[1:] if re.match(r"^#{3,6}\s", ln)]
    assert any(re.search(TOPICS[topic], h, re.I) for h in heads), (
        f"section 20 has no sub-heading for {topic}: {heads}"
    )


def test_agenda_has_nine_items_in_order(s20: str) -> None:
    lines = s20.splitlines()
    start = next(
        (i for i, ln in enumerate(lines) if HEADING.match(ln) and re.search("agenda", ln, re.I)),
        None,
    )
    assert start is not None, "no agenda heading in section 20"
    entries = [(i, ln) for i, ln in enumerate(lines) if i > start and ENTRY.match(ln)]
    pos = start
    for name, rx in AGENDA:
        hit = next((i for i, ln in entries if i > pos and re.search(rx, ln, re.I)), None)
        assert hit is not None, (
            f"agenda item '{name}' is not its own heading or numbered entry, in order"
        )
        pos = hit


def test_agenda_numbered_one_to_nine(s20: str) -> None:
    nums = re.findall(r"^\s*(?:#{3,6}\s+|[-*]\s+\*\*)?\(?(\d+)[.)]", s20, re.M)
    ints = [int(n) for n in nums]
    assert all(n in ints for n in range(1, 10)), f"agenda numbers 1..9 not all present: {ints}"


@pytest.mark.parametrize("point", list(POINTS))
def test_section_20_covers_point(s20: str, point: str) -> None:
    assert any(re.search(rx, s20, re.I) for rx in POINTS[point]), f"section 20 lacks: {point}"


def test_retro_doc_exists() -> None:
    assert RETRO.is_file(), "docs/retro.md does not exist"


def test_retro_doc_links_section_20(retro_text: str) -> None:
    linked = re.search(r"2026-11-20-factory-product-design\.md", retro_text) and re.search(
        r"section\s+20|§\s*20|#20-|\b20\.", retro_text, re.I
    )
    assert linked, "docs/retro.md does not link spec section 20"


@pytest.mark.parametrize("topic", list(TOPICS))
def test_retro_doc_has_heading_per_topic(retro_text: str, topic: str) -> None:
    heads = [ln for ln in retro_text.splitlines() if HEADING.match(ln)]
    assert any(re.search(TOPICS[topic], h, re.I) for h in heads), (
        f"retro.md lacks heading for {topic}"
    )


@pytest.mark.parametrize("point", list(POINTS))
def test_retro_doc_covers_point(retro_text: str, point: str) -> None:
    assert any(re.search(rx, retro_text, re.I) for rx in POINTS[point]), f"retro.md lacks: {point}"


def test_retro_doc_lists_nine_agenda_items_in_order(retro_text: str) -> None:
    lines = retro_text.splitlines()
    pos = -1
    for name, rx in AGENDA:
        hit = next(
            (
                i
                for i, ln in enumerate(lines)
                if i > pos and ENTRY.match(ln) and re.search(rx, ln, re.I)
            ),
            None,
        )
        assert hit is not None, f"retro.md agenda item '{name}' missing or out of order"
        pos = hit
