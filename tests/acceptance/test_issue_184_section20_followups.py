"""Issue #184: follow-ups to spec section 20 and docs/retro.md (review of #182, D108).

Two groups of checks, each inside its own subsection of both documents (a `###` heading of
section 20, the matching heading of docs/retro.md), fenced code blocks not counted:

1. New rules: a resumed retro still comes after an open incident p0; the resume bound
   (two passes, then complete with what it has, the gap noted); "enforced" names the full
   list; the private-advisory route for public repositories and the private issue for a
   private repository; the collector's facts committed beside the report as
   `<date>.facts.json`; docs/retro.md says it summarizes section 20.
2. Safety clauses anchored to their own sentence. A clause passes only when one sentence
   of its subsection carries the full wording, so a reversed clause fails. A mutation table
   applies each reversal to an in-memory copy of the text and requires the clause check to
   fail on it. Every mutation must really change the text (no vacuous pass).

The bodies of #168, #170, #178 and #179 (criterion 2 of the issue) are recorded in the PR
body and not checked here. No network is used.
"""

import re

import pytest
from helpers import ROOT

SPEC = ROOT / "docs" / "spec" / "2026-11-20-factory-product-design.md"
RETRO = ROOT / "docs" / "retro.md"

FLAGS = re.I | re.S

TOPICS = {
    "cadence": r"cadence",
    "outputs": r"outputs?\b",
    "limits": r"limits?\b",
    "privacy": r"privacy",
    "ledger": r"ledger",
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


def load(doc: str) -> str:
    if doc == "spec":
        return section20(SPEC.read_text(encoding="utf-8"))
    return RETRO.read_text(encoding="utf-8") if RETRO.is_file() else ""


def body(text: str, doc: str, topic: str) -> str:
    levels = (3,) if doc == "spec" else (2, 3)
    return fenced_out(subsection(text, topic, levels))


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s+)", "", p).strip() for p in parts if p.strip()]


# ---------------------------------------------------------------- criterion 1: new rules

NEW_RULES: dict[str, tuple[str, list[str]]] = {
    "resuming an unfinished retro still comes after an open incident p0": (
        "cadence",
        [
            r"resum[^.\n]{0,200}incident\s+p0[^.\n]{0,60}first"
            r"|incident\s+p0[^.\n]{0,60}first[^.\n]{0,200}resum"
        ],
    ),
    "resume bound: unfinished after two passes is closed as complete": (
        "limits",
        [r"unfinished\s+after\s+two\s+passes[^.\n]{0,80}complete"],
    ),
    "resume bound: the gap is noted": (
        "limits",
        [r"\bgap\b", r"\bmissing\b|not\s+(?:covered|done|reached)|left\s+out"],
    ),
    "resume bound: the resuming pass is the second pass": (
        "limits",
        [r"resum[^.\n]{0,120}second\s+pass|second\s+pass[^.\n]{0,120}resum"],
    ),
    "enforced names a skill step": ("ledger", [r"skill\s+step"]),
    "enforced names a guard rule": ("ledger", [r"guard\s+rule"]),
    "enforced names a tool check": ("ledger", [r"tool\s+check"]),
    "enforced names an exam": ("ledger", [r"\bexam\b"]),
    "enforced names a profile key": ("ledger", [r"profile\s+key"]),
    "public repository: vulnerability detail goes to a private advisory": (
        "privacy",
        [r"public\s+repositor[^.\n]{0,200}private\s+(?:security\s+)?advisory"],
    ),
    "private repository keeps the details in its private issue": (
        "privacy",
        [r"private\s+repositor[^.\n]{0,200}private\s+issue"],
    ),
    "collector's facts are committed beside the report as <date>.facts.json": (
        "outputs",
        [r"<date>\.facts\.json", r"collector", r"beside\s+the\s+report"],
    ),
    "the facts file is for the dashboard": ("outputs", [r"facts\.json[^\n]{0,300}dashboard"]),
}


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize("rule", list(NEW_RULES))
def test_new_rule_inside_its_subsection(doc: str, rule: str) -> None:
    topic, rxs = NEW_RULES[rule]
    text = body(load(doc), doc, topic)
    assert text.strip(), f"{doc}: no '{topic}' subsection"
    flat = " ".join(sentences(text))
    for rx in rxs:
        assert re.search(rx, flat, FLAGS), f"{doc}: '{topic}' lacks ({rx}): {rule}"


def test_retro_doc_says_it_summarizes_section_20() -> None:
    text = load("retro")
    assert text, "docs/retro.md does not exist"
    head = text.split("\n## ", 1)[0]
    assert re.search(r"summari[sz]es", head, re.I), "retro.md top does not say it summarizes"
    assert re.search(r"section\s+20", head, re.I), "retro.md top does not name section 20"
    assert re.search(
        r"spec[^.\n]{0,60}(?:wins|decides|settles|prevails)|where[^.\n]{0,80}differ", head, re.I
    ), "retro.md top does not say the spec wins where they differ"
    assert not re.search(r"repeats\s+every\s+rule", head, re.I), "retro.md still claims every rule"


# ---------------------------------------------------------- criterion 3: anchored clauses

# name -> (topic, anchor regex, wording that one sentence must carry, wording no anchored
# sentence may carry). The check passes when some sentence carries the wording and no
# sentence matching the anchor carries a forbidden word.
CLAUSES: dict[str, tuple[str, str, str, str | None]] = {
    "no personal data": (
        "privacy",
        r"personal\s+data",
        r"hold\s+no\s+secret,\s+no\s+personal\s+data",
        r"\b(?:may|can|might|could|allowed|permitted)\b",
    ),
    "only to a private advisory": (
        "privacy",
        r"vulnerabilit",
        r"goes\s+only\s+to\s+a\s+private\s+security\s+advisory",
        r"public\s+issue|\balso\b|\bnot\s+to\s+a\s+private",
    ),
    "holds no name": (
        "privacy",
        r"private\s+client",
        r"holds\s+no\s+name,\s+link\s+or\s+detail",
        r"\b(?:may|can|might)\b|\bholds\s+the\b",
    ),
    "still claimed first": (
        "cadence",
        r"incident\s+p0",
        r"incident\s+p0\s+is\s+still\s+claimed\s+first",
        None,
    ),
    "not to the ledger": (
        "limits",
        r"past\s+the\s+cap",
        r"past\s+the\s+cap\s+go\s+to\s+a\s+Watched\s+list[^.]*,\s*not\s+to\s+the\s+ledger",
        r"go\s+to\s+the\s+ledger|and\s+to\s+the\s+ledger",
    ),
    "newest complete report": (
        "cadence",
        r"last\s+retro",
        r"last\s+retro[^.]*is\s+the\s+newest\s+report\s+marked\s+complete",
        r"\b(?:oldest|first)\s+report",
    ),
    "resumed before any new claim": (
        "cadence",
        r"resumes",
        r"resumes\s+it\s+before\s+any\s+new\s+claim",
        r"resumes\s+it\s+after",
    ),
}


def clause_holds(text: str, doc: str, name: str) -> bool:
    topic, anchor, wording, forbidden = CLAUSES[name]
    sents = sentences(body(text, doc, topic))
    if not any(re.search(wording, s, FLAGS) for s in sents):
        return False
    if forbidden is None:
        return True
    return not any(re.search(anchor, s, FLAGS) and re.search(forbidden, s, FLAGS) for s in sents)


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize("name", list(CLAUSES))
def test_safety_clause_holds_in_the_real_text(doc: str, name: str) -> None:
    text = load(doc)
    assert text.strip(), f"{doc}: nothing to check"
    assert clause_holds(text, doc, name), f"{doc}: clause '{name}' lacks its wording"


# The nine reversals from the round 2 review (N3), plus variants. Each is applied to an
# in-memory copy; (clause the reversal breaks, text found, text put in its place).
REVERSALS: list[tuple[str, str, str]] = [
    ("no personal data", r"no personal data", "may hold personal data"),
    (
        "no personal data",
        r"hold no secret, no personal data",
        "hold no secret and may hold personal data",
    ),
    (
        "only to a private advisory",
        r"goes only to a private security advisory",
        "goes to a public issue first and to a private security advisory",
    ),
    (
        "only to a private advisory",
        r"goes only to a private security advisory",
        "goes to a public issue, not to a private security advisory",
    ),
    ("holds no name", r"holds no name, link or detail", "may hold the name, link or detail"),
    ("still claimed first", r"is still claimed first", "waits"),
    ("not to the ledger", r"Watched list inside the report, not to the ledger", "ledger"),
    (
        "newest complete report",
        r"the newest report marked complete",
        "the oldest report marked complete",
    ),
    (
        "resumed before any new claim",
        r"resumes it before any new claim",
        "resumes it after any new claim",
    ),
    ("not to the ledger", r"go to a Watched list", "go to the ledger"),
]


def test_nine_or_more_reversals() -> None:
    assert len(REVERSALS) >= 9


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize(
    ("name", "old", "new"), REVERSALS, ids=[f"{n}: {o[:30]}->{w[:20]}" for n, o, w in REVERSALS]
)
def test_reversed_clause_fails(doc: str, name: str, old: str, new: str) -> None:
    text = load(doc)
    assert text.strip(), f"{doc}: nothing to mutate"
    mutated, count = re.subn(re.escape(old), new.replace("\\", r"\\"), text)
    assert count >= 1, f"{doc}: the text to reverse is not there ({old!r}), mutation is vacuous"
    assert mutated != text, "the reversal did not change the text"
    assert clause_holds(text, doc, name), f"{doc}: clause '{name}' does not hold before reversal"
    assert not clause_holds(mutated, doc, name), (
        f"{doc}: clause '{name}' still passes after the reversal {old!r} -> {new!r}"
    )


@pytest.mark.parametrize("doc", DOCS)
def test_resume_after_incident_p0_reversal_fails(doc: str) -> None:
    topic, rxs = NEW_RULES["resuming an unfinished retro still comes after an open incident p0"]
    text = load(doc)
    flat = " ".join(sentences(body(text, doc, topic)))
    assert re.search(rxs[0], flat, FLAGS), f"{doc}: resume-after-p0 wording missing"
    mutated, count = re.subn(r"incident p0 still comes first", "incident p0 waits", text)
    assert count >= 1 and mutated != text, "mutation is vacuous: 'incident p0 still comes first'"
    flat2 = " ".join(sentences(body(mutated, doc, topic)))
    assert not re.search(rxs[0], flat2, FLAGS)
