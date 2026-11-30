"""Issue #166: spec section 20 (the retrospective loop) and docs/retro.md.

Outcomes checked, not wording. Every content point is searched only inside its own
subsection (a `###` heading of section 20, the matching heading of docs/retro.md), so
a number or word elsewhere (an agenda item "7. Tech debt", the security agenda item)
cannot satisfy a point. Fenced code blocks do not count as prose. The numbers 15, 3
and 7 must agree between the two documents. Decisions D68 items 1-11 are checked as
outcomes.
"""

import re

import pytest
from helpers import ROOT

SPEC = ROOT / "docs" / "spec" / "2026-11-20-factory-product-design.md"
RETRO = ROOT / "docs" / "retro.md"

FLAGS = re.I | re.S

TOPICS = {
    "cadence": r"cadence|when a retro|trigger",
    "inputs": r"inputs?\b|facts",
    "agenda": r"agenda",
    "outputs": r"outputs?\b|deliverables",
    "limits": r"limits?\b|caps?\b|budget",
    "privacy": r"privacy|public repositor",
    "ledger": r"ledger",
}

AGENDA = [
    ("previous retro actions", r"previous|last retro|prior retro|actions? (?:work|check)"),
    ("what went wrong", r"went wrong|what failed|mistakes|root cause"),
    ("architecture drift", r"architecture"),
    ("flaky tests", r"flaky"),
    ("error triage", r"triage"),
    ("security review", r"security"),
    ("tech debt", r"tech(?:nical)?[\s-]+debt"),
    ("docs and design drift", r"docs?\b.*drift|design drift|docs and design"),
    ("improvements to the factory", r"factory itself|improvements?|the factory\b"),
]

# Content points: id -> (subsections searched together, regexes that must ALL match,
# mode: "prose" removes fenced code blocks first, "raw" keeps them).
P = "prose"
R = "raw"
POINTS: dict[str, tuple[tuple[str, ...], list[str], str]] = {
    # Cadence
    "default 15 closed issues": (("cadence",), [r"\b15\b[^\n.]{0,40}issues?"], P),
    "default 3 days": (("cadence",), [r"\b3\b[^\n.]{0,20}days?"], P),
    "profile can change the defaults": (("cadence",), [r"profile"], P),
    "profile key is added by #168, not accepted yet": (
        ("cadence",),
        [
            r"#168",
            r"not\s+(?:yet\s+)?(?:accepted|valid|read|recogni[sz]ed|supported|available)"
            r"|added by #168|until #168|#168 adds|lands with #168|ships with #168",
        ],
        P,
    ),
    "whichever comes first": (("cadence",), [r"whichever[^\n]{0,30}first|first of|earlier of"], P),
    "due retro replaces the next new claim": (
        ("cadence",),
        [r"replaces?[^\n.]{0,50}(?:claim|pick)|instead of[^\n.]{0,40}claim"],
        P,
    ),
    "in-flight work finishes first": (
        ("cadence",),
        [r"in[\s-]flight[^\n.]{0,60}finish(?:es|ed)?[^\n.]{0,30}first"],
        P,
    ),
    "incident p0 is still claimed first": (
        ("cadence",),
        [r"incident", r"p0[^\n.]{0,100}first|first[^\n.]{0,100}p0"],
        P,
    ),
    "retro is due per repository": (
        ("cadence",),
        [r"per[\s-]repositor|each repositor|every repositor|in each repo|per repo\b"],
        P,
    ),
    "last retro means the newest complete report": (
        ("cadence",),
        [
            r"(?:newest|latest|most recent)[^\n.]{0,60}complete"
            r"|complete[^\n.]{0,60}(?:newest|latest)"
        ],
        P,
    ),
    "report header status complete and unfinished": (
        ("cadence", "outputs", "limits"),
        [r"status:\s*`?complete", r"status:\s*`?unfinished"],
        R,
    ),
    "unfinished report is resumed before any new claim": (
        ("cadence", "limits"),
        [r"unfinished", r"resum[^\n.]{0,100}(?:before|ahead of)[^\n.]{0,50}claim"],
        P,
    ),
    "clock starts at the first pass, written to the retros README": (
        ("cadence", "outputs"),
        [r"README\.md", r"first\s+pass", r"retros"],
        P,
    ),
    # Inputs
    "source: collector numbers": (("inputs",), [r"collector|retro collect|#169"], P),
    "source: lessons ledger": (("inputs",), [r"ledger|#167"], P),
    "source: open follow-ups": (("inputs",), [r"follow[\s-]?ups?"], P),
    "source: incidents": (("inputs",), [r"incidents?"], P),
    "source: D-entries and amendments": (
        ("inputs",),
        [r"d-entr|decisions?\b[^\n]{0,40}amend|amendments?"],
        P,
    ),
    "source: pass logs": (("inputs",), [r"pass\s+(?:logs?|journal|history)"], P),
    "no impressions without a link": (
        ("inputs",),
        [r"impression|without a link|link to (?:a )?(?:fact|record|source)"],
        P,
    ),
    # Outputs
    "report folder beside the decisions file": (
        ("outputs",),
        [
            r"retros/<date>\.md",
            r"decisions?[\s-]+file",
            r"\.factory/retros",
            r"docs/factory/retros",
        ],
        P,
    ),
    "same-day report gets a -2 suffix": (
        ("outputs",),
        [r"-2\b", r"same[\s-]day|one day|second report"],
        P,
    ),
    "outputs include ledger entries": (("outputs",), [r"ledger"], P),
    "action issues labelled from:retro": (("outputs",), [r"from:retro"], P),
    "action issue has an owner repository": (
        ("outputs",),
        [r"owner\s+repo|owning\s+repo|which repo|this client[^\n]{0,80}shashkist/factory"],
        P,
    ),
    "priority by rule p0 p1 p2": (
        ("outputs",),
        [r"priorit", r"\bp0\b", r"\bp1\b", r"\bp2\b"],
        P,
    ),
    "verify by line format": (
        ("outputs",),
        [r"verify by:", r"<metric>[^\n]{0,30}<op[a-z]*>[^\n]{0,30}<value>", r"#169"],
        R,
    ),
    # Limits
    "at most 7 action items": (("limits",), [r"at most (?:7|seven)\s+action items?"], P),
    "a retro is one pass at most": (
        ("limits",),
        [r"one\s+pass\s+at\s+most|at most (?:one|a|1) pass|single\s+pass"],
        P,
    ),
    "overflow goes to a Watched list in the report": (
        ("limits",),
        [r"watched", r"(?:list|section)[^\n.]{0,60}report|report[^\n.]{0,60}(?:list|section)"],
        P,
    ),
    # Privacy
    "privacy: no secret": (("privacy",), [r"secret"], P),
    "privacy: no personal data": (("privacy",), [r"personal\s+data"], P),
    "privacy: no raw error text": (("privacy",), [r"raw\s+error"], P),
    "privacy: vulnerability details only in a private advisory (#173)": (
        ("privacy",),
        [r"#173", r"private[^\n.]{0,40}advisor"],
        P,
    ),
    "privacy: nothing from a private client in a public repository": (
        ("privacy",),
        [r"private\s+client", r"public\s+repositor|shashkist/factory", r"name|link|detail"],
        P,
    ),
    "privacy covers reports, ledger entries and issues": (
        ("privacy",),
        [r"reports?", r"ledger", r"issues?"],
        P,
    ),
    # Ledger
    "ledger: a lesson counts once enforced": (("ledger",), [r"enforced", r"test|check|guard"], P),
    "ledger: prose for two retros becomes an action item": (
        ("ledger",),
        [r"two\s+retros", r"prose", r"action item"],
        P,
    ),
}

# Phrases a compliant document must not contain (kept narrow).
FORBIDDEN = {
    "in-flight work is cancelled": (
        ("cadence",),
        r"in[\s-]flight\s+work\s+(?:is|are|gets|will be)\s+(?:cancel|abort|kill|interrupt)",
    ),
    "overflow goes to the ledger": (
        ("limits", "outputs"),
        r"(?:rest|overflow|remaining|past the cap|beyond the cap)[^\n.]{0,60}"
        r"(?:go|goes|are sent|is sent|sent)\s+to\s+the\s+ledger",
    ),
}

DOCS = ["spec", "retro"]


def fenced_out(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def section20(text: str) -> str:
    m = re.search(r"^##\s+20\.[^\n]*\n", text, re.M)
    if not m:
        return ""
    nxt = re.search(r"^##\s+\d+\.", text[m.end() :], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[m.start() : end]


def subsection(text: str, topic: str, levels: tuple[int, ...]) -> str:
    """Text under the first heading of one of `levels` whose title matches the topic,
    up to the next heading of the same or a higher level. Empty when absent."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if not m or len(m.group(1)) not in levels:
            continue
        if not re.search(TOPICS[topic], m.group(2), re.I):
            continue
        level = len(m.group(1))
        out = [ln]
        for nxt in lines[i + 1 :]:
            h = re.match(r"^(#{1,6})\s", nxt)
            if h and len(h.group(1)) <= level:
                break
            out.append(nxt)
        return "\n".join(out)
    return ""


@pytest.fixture(scope="module")
def spec_text() -> str:
    return SPEC.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def retro_text() -> str:
    return RETRO.read_text(encoding="utf-8") if RETRO.is_file() else ""


@pytest.fixture(scope="module")
def docs(spec_text: str, retro_text: str) -> dict[str, str]:
    return {"spec": section20(spec_text), "retro": retro_text}


def body(docs: dict[str, str], doc: str, topic: str) -> str:
    levels = (3,) if doc == "spec" else (2, 3)
    return subsection(docs[doc], topic, levels)


def test_section_20_exists_after_section_19(spec_text: str) -> None:
    m19 = re.search(r"^##\s+19\.", spec_text, re.M)
    m20 = re.search(r"^##\s+20\.[^\n]*", spec_text, re.M)
    assert m19, "section 19 vanished"
    assert m20, "spec has no '## 20. ...' section"
    assert m20.start() > m19.start()
    assert re.search(r"retro", m20.group(0), re.I)


def test_retro_doc_exists() -> None:
    assert RETRO.is_file(), "docs/retro.md does not exist"


def test_retro_doc_links_section_20(retro_text: str) -> None:
    linked = re.search(r"2026-11-20-factory-product-design\.md", retro_text) and re.search(
        r"section\s+20|§\s*20|#20-|\b20\.", retro_text, re.I
    )
    assert linked, "docs/retro.md does not link spec section 20"


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize("topic", list(TOPICS))
def test_has_subsection_per_topic(docs: dict[str, str], doc: str, topic: str) -> None:
    assert body(docs, doc, topic).strip(), f"{doc} has no '{topic}' subsection"


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize("point", list(POINTS))
def test_point_inside_its_subsection(docs: dict[str, str], doc: str, point: str) -> None:
    topics, rxs, mode = POINTS[point]
    text = "\n".join(body(docs, doc, t) for t in topics)
    if mode == P:
        text = fenced_out(text)
    assert text.strip(), f"{doc}: no subsection {topics} to search for: {point}"
    for rx in rxs:
        assert re.search(rx, text, FLAGS), f"{doc}: {topics} subsection lacks ({rx}): {point}"


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize("name", list(FORBIDDEN))
def test_forbidden_phrase_absent(docs: dict[str, str], doc: str, name: str) -> None:
    topics, rx = FORBIDDEN[name]
    assert any(body(docs, doc, t).strip() for t in topics), f"{doc}: no subsection {topics}"
    text = fenced_out("\n".join(body(docs, doc, t) for t in topics))
    assert not re.search(rx, text, FLAGS), f"{doc} says: {name}"


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize(
    ("topic", "rx", "expected"),
    [
        ("cadence", r"\b(\d+)\b\s+(?:closed\s+)?issues", "15"),
        ("cadence", r"\b(\d+)\s+days?", "3"),
        ("limits", r"at most (\d+|seven)\s+action items?", "7"),
    ],
    ids=["issues-15", "days-3", "cap-7"],
)
def test_numbers_agree_between_spec_and_retro(
    docs: dict[str, str], doc: str, topic: str, rx: str, expected: str
) -> None:
    text = fenced_out(body(docs, doc, topic))
    got = {"7" if m.lower() == "seven" else m for m in re.findall(rx, text, FLAGS)}
    assert got == {expected}, f"{doc} {topic}: numbers {got}, expected only {expected}"


def test_retro_doc_has_no_pasteable_retro_profile_key(retro_text: str) -> None:
    assert retro_text, "docs/retro.md does not exist"
    assert not re.search(r"^\s*retro\s*:", retro_text, re.M), "retro.md has a `retro:` YAML line"
    assert not re.search(r"retro:\s*\{", retro_text), "retro.md has an inline `retro: {` example"


@pytest.mark.parametrize("doc", DOCS)
def test_agenda_nine_items_in_order_inside_agenda(docs: dict[str, str], doc: str) -> None:
    agenda = body(docs, doc, "agenda")
    assert agenda.strip(), f"{doc} has no agenda subsection"
    pat = r"^####\s" if doc == "spec" else r"^(?:#{3,6}\s|\s*\d+[.)]\s)"
    entries = [(i, ln) for i, ln in enumerate(agenda.splitlines()) if i and re.match(pat, ln)]
    pos = -1
    for name, rx in AGENDA:
        hit = next((i for i, ln in entries if i > pos and re.search(rx, ln, re.I)), None)
        kind = "#### heading" if doc == "spec" else "heading or numbered entry"
        assert hit is not None, f"{doc} agenda item '{name}' is not its own {kind}, in order"
        pos = hit
