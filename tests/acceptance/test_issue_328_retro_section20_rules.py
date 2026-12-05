"""Issue #328: the retro role and skill follow section 20; the exam catches qualified clauses.

Criterion 1 (the role `plugin/agents/retro.md` and the skill `plugin/skills/retro/SKILL.md`):
  - "enforced" names the full list: a skill step, a guard rule, a tool check, an exam, a
    profile key (every sentence that says "enforced" carries all five);
  - the resume bound: each run is one pass at most, a retro spans at most two passes, a
    report still unfinished after the second pass is marked complete, and a line under agenda
    item 9 names the missing items;
  - a skill step copies the collector's `retro-facts.json` to
    `<folder of the decisions file>/retros/<date>.facts.json` (`<date>-2.facts.json` for a second
    report) and says the manager commits it with the report and the ledger (D108); the role
    names the same file and says the manager commits it. (The copy step itself is required in
    the skill only; the role only points at the file.)
  - the OpenCode export under `plugin/opencode` equals a fresh export (so it was regenerated,
    not edited by hand) and carries the new text.

Criterion 2 (section 20 of the spec and docs/retro.md): the safety-clause check of #184 is
extended to weakening by a qualifier or a negation. Chosen design: a clause is one literal
wording (`frag`). It holds when one sentence of its subsection contains the wording, nothing
before the wording in that sentence is a qualifier or negation word (usually, unless, not,
no longer, only, may, if, ...), and what follows the wording is only what the clause allows
(by default nothing but the full stop, so "... unless that client agrees" fails). No other
sentence anywhere in the whole of section 20 or of docs/retro.md (not only the clause's
subsection) may talk about the clause's subject (its `anchor`, which every clause has)
without being a valid clause sentence itself, which catches a separate added sentence such as
"Watched items are copied into the ledger too" under Ledger, or "A third pass may resume it
again" under Limits. The resume bound in the role and the skill must say, unqualified, "is
marked `status: complete`" (a negation or qualifier before or after it fails). The check
takes the document text as an argument, so a mutated copy can be fed to it. The real texts
must pass; every mutation (the eight of the issue, four added-sentence cases, plus six
generic weakenings of every clause) is applied to an in-memory copy, must really change the
text, and must make the check fail. Two clauses of the issue are not literal quotes of the
spec and are read as: "is never closed as complete" is a negation of "is closed as complete"
in the resume bound, and "the details go to a public issue and a private security advisory" a
reversal of the public-repository advisory sentence. No network is used.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest
from helpers import ROOT, env

SPEC = ROOT / "docs" / "spec" / "2026-11-20-factory-product-design.md"
RETRO = ROOT / "docs" / "retro.md"
PLUGIN = ROOT / "plugin"
ROLE = PLUGIN / "agents" / "retro.md"
SKILL = PLUGIN / "skills" / "retro" / "SKILL.md"
EXPORT_DIR = PLUGIN / "opencode"

FLAGS = re.I | re.S

# ----------------------------------------------------------------- text helpers


def read(p: Path) -> str:
    assert p.is_file(), f"{p.relative_to(ROOT).as_posix()} does not exist"
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s+)", "", p).strip() for p in parts if p.strip()]


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def fenced_out(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def section20(text: str) -> str:
    m = re.search(r"^##\s+20\.[^\n]*\n", text, re.M)
    if not m:
        return ""
    nxt = re.search(r"^##\s+\d+\.", text[m.end() :], re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[m.start() : end]


TOPICS = {
    "cadence": r"cadence",
    "limits": r"limits?\b",
    "privacy": r"privacy",
}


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
        return section20(read(SPEC))
    return read(RETRO)


def topic_sentences(text: str, doc: str, topic: str) -> list[str]:
    levels = (3,) if doc == "spec" else (2, 3)
    return sentences(fenced_out(subsection(text, topic, levels)))


def all_sentences(text: str) -> list[str]:
    """Every sentence of the whole document (section 20, or docs/retro.md), whatever its heading."""
    return sentences(fenced_out(text))


# ------------------------------------------------------------ criterion 1: role and skill

FILES = {"role": ROLE, "skill": SKILL}
FULL_LIST = [r"skill\s+step", r"guard\s+rule", r"tool\s+check", r"\bexam\b", r"profile\s+key"]


@pytest.mark.parametrize("who", list(FILES))
def test_enforced_names_the_full_list(who: str) -> None:
    sents = [s for s in sentences(read(FILES[who])) if re.search(r"\benforced\b", s, re.I)]
    assert sents, f"{who}: no sentence says what 'enforced' means"
    for s in sents:
        for rx in FULL_LIST:
            assert re.search(rx, s, re.I), f"{who}: 'enforced' sentence lacks ({rx}): {s[:160]}"


@pytest.mark.parametrize("who", list(FILES))
def test_resume_bound_one_pass_per_run_two_passes_per_retro(who: str) -> None:
    text = flat(read(FILES[who]))
    assert re.search(r"one\s+pass\s+at\s+most", text, re.I), f"{who}: no 'one pass at most'"
    assert re.search(r"at\s+most\s+two\s+passes", text, re.I), f"{who}: no 'at most two passes'"
    assert re.search(r"second\s+pass", text, re.I), f"{who}: the resuming pass is not the second"


MARKED_COMPLETE = "is marked `status: complete`"  # literal wording of the bound
NEGATION_RX = re.compile(
    r"\b(?:not|never|no\s+longer|don't|do\s+not|unless|until"
    r"|no|no\s+one|nobody|none|nothing|neither|cannot|without)\b",
    re.I,
)


def marked_complete_ok(sentence: str) -> bool:
    """The sentence says, unqualified, that the unfinished report is marked `status: complete`."""
    if not re.search(r"unfinished", sentence, re.I):
        return False
    if not re.search(r"second\s+pass|two\s+passes", sentence, re.I):
        return False
    m = re.search(r"is marked `status: complete\b`", sentence)
    if not m:
        return False
    pre, post = sentence[: m.start()], sentence[m.end() :]
    return not QUALIFIER_RX.search(pre) and not QUALIFIER_RX.search(post)


@pytest.mark.parametrize("who", list(FILES))
def test_resume_bound_unfinished_after_second_pass_is_marked_complete(who: str) -> None:
    sents = sentences(read(FILES[who]))
    ok = [s for s in sents if marked_complete_ok(s)]
    assert ok, (
        f"{who}: no unqualified sentence says a report still unfinished after the second pass "
        f"{MARKED_COMPLETE}"
    )


@pytest.mark.parametrize("who", list(FILES))
def test_resuming_pass_is_called_the_second_pass(who: str) -> None:
    ok = [
        s
        for s in sentences(read(FILES[who]))
        if re.search(r"\bresum\w*", s, re.I)
        and re.search(r"second\s+pass", s, re.I)
        and not NEGATION_RX.search(s)
    ]
    assert ok, f"{who}: no sentence calls the pass that resumes the report the second pass"


MORE_PASSES = re.compile(r"third\s+pass|three\s+passes|more\s+than\s+two\s+passes", re.I)
# a negation that governs the pass count: "no third pass", "never a third pass", "does not
# allow a third pass", "without a third pass" (a few words at most between the two)
GOVERNING_NEGATION = re.compile(
    r"\b(?:no|never|not|without|cannot|neither|nor)\s+(?:\w+\s+){0,3}$", re.I
)


def _allows_more_passes(sentence: str) -> bool:
    """True when the sentence mentions a third pass (or more) without a negation governing it."""
    for m in MORE_PASSES.finditer(sentence):
        if not GOVERNING_NEGATION.search(sentence[max(0, m.start() - 40) : m.start()]):
            return True
    return False


@pytest.mark.parametrize("who", list(FILES))
def test_resume_bound_allows_no_third_pass(who: str) -> None:
    bad = [s for s in sentences(read(FILES[who])) if _allows_more_passes(s)]
    assert not bad, f"{who}: a sentence allows a third pass: {bad[0][:160]}"


def _numbered_steps(path: Path) -> list[str]:
    steps = [
        flat(m.group(0))
        for m in re.finditer(r"^\d+\.\s.*?(?=^\d+\.\s|\n[ \t]*\n|\Z)", read(path), re.M | re.S)
    ]
    assert steps, f"{path.name} has no numbered steps"
    return steps


def _resumed_pass_marks_complete(step: str) -> bool:
    """A sentence of the step names the resumed (second) pass and marks `status: complete`."""
    for s in sentences(step):
        i = s.find("`status: complete`")
        if i < 0:
            continue
        if re.search(r"\bresumed\b", s, re.I) and re.search(r"second\s+pass", s, re.I):
            if not NEGATION_RX.search(s[:i]):
                return True
    return False


def test_role_step_marks_complete_and_notes_the_gap_in_a_resumed_pass() -> None:
    ok = [
        s
        for s in _numbered_steps(ROLE)
        if _resumed_pass_marks_complete(s)
        and re.search(r"agenda\s+item\s+9", s, re.I)
        and re.search(r"missing", s, re.I)
    ]
    assert ok, (
        "no role step says: in a resumed pass (the second pass) mark `status: complete` and "
        "write the agenda item 9 line naming the missing items"
    )


def _manager_marks_complete(step: str) -> bool:
    """A sentence of the step has the manager change the header to `status: complete`, with no
    negation before it, for a resumed report that comes back unfinished."""
    for s in sentences(step):
        i = s.find("`status: complete`")
        if i < 0:
            continue
        if (
            re.search(r"\bmanager\b", s, re.I)
            and re.search(r"\bunfinished\b", s, re.I)
            and re.search(r"\bresumed\b", s, re.I)
            and not NEGATION_RX.search(s[:i])
        ):
            return True
    return False


def test_skill_step_has_the_manager_close_a_resumed_report_that_comes_back_unfinished() -> None:
    ok = [
        s
        for s in _numbered_steps(SKILL)
        if _manager_marks_complete(s)
        and re.search(r"agenda\s+item\s+9", s, re.I)
        and re.search(r"missing", s, re.I)
    ]
    assert ok, (
        "no skill step says the manager marks `status: complete` and writes the agenda item 9 "
        "line naming the missing items when a resumed report comes back unfinished"
    )


@pytest.mark.parametrize("what", ["cop", "commit"])
def test_skill_dry_run_skips_the_facts_file_copy_and_its_commit(what: str) -> None:
    ok = [
        s
        for s in sentences(read(SKILL))
        if "--dry-run" in s
        and re.search(r"facts", s, re.I)
        and re.search(what, s, re.I)
        and re.search(r"(?<!not )(?<!never )(?<!n't )\bskip\w*\b", s, re.I)
    ]
    assert ok, f"the skill does not say --dry-run skips the facts file ({what}): D108 contract"


@pytest.mark.parametrize("who", list(FILES))
def test_resume_bound_gap_is_a_line_under_agenda_item_9_naming_missing_items(who: str) -> None:
    sents = sentences(read(FILES[who]))
    ok = [
        s
        for s in sents
        if re.search(r"agenda\s+item\s+9", s, re.I) and re.search(r"missing", s, re.I)
    ]
    assert ok, f"{who}: no sentence puts a line under agenda item 9 naming the missing items"


def test_skill_step_copies_the_facts_file_beside_the_report() -> None:
    steps = [
        flat(m.group(0))
        for m in re.finditer(r"^\d+\.\s.*?(?=^\d+\.\s|\Z)", read(SKILL), re.M | re.S)
    ]
    assert steps, "the skill has no numbered steps"
    wanted = [
        r"retro-facts\.json",
        re.escape("<folder of the decisions file>/retros/<date>.facts.json"),
        re.escape("<date>-2.facts.json"),
        r"\bcop(?:y|ies)\b",
    ]
    ok = [s for s in steps if all(re.search(rx, s, re.I) for rx in wanted)]
    assert ok, "no skill step copies retro-facts.json to <folder>/retros/<date>.facts.json"


def test_skill_says_the_manager_commits_the_facts_file_with_the_report_and_the_ledger() -> None:
    ok = [
        s
        for s in sentences(read(SKILL))
        if re.search(r"commit", s, re.I)
        and re.search(r"facts", s, re.I)
        and re.search(r"report", s, re.I)
        and re.search(r"ledger", s, re.I)
    ]
    assert ok, "the skill does not say the facts file is committed with the report and ledger"
    assert any(re.search(r"manager|the\s+pass'?s?\s+state\s+update", s, re.I) for s in ok)


def test_role_names_the_facts_file_and_says_the_manager_commits_it() -> None:
    text = read(ROLE)
    assert "<date>.facts.json" in text, "the role does not name <date>.facts.json"
    ok = [
        s
        for s in sentences(text)
        if re.search(r"commit", s, re.I)
        and re.search(r"facts", s, re.I)
        and re.search(r"manager", s, re.I)
    ]
    assert ok, "the role does not say the manager commits the facts file"


def _export(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "factory_tools", "export", "--agent", "opencode", *args],
        cwd=ROOT,
        env=env(),
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_opencode_export_matches_a_fresh_regeneration() -> None:
    r = _export("--check", "--out", "plugin/opencode")
    assert r.returncode == 0, "the committed OpenCode export is stale:\n" + r.stdout + r.stderr


@pytest.mark.parametrize(
    ("src", "out"),
    [
        (ROLE, EXPORT_DIR / ".opencode" / "agents" / "retro.md"),
        (SKILL, EXPORT_DIR / ".opencode" / "skills" / "retro" / "SKILL.md"),
    ],
    ids=["role", "skill"],
)
def test_opencode_export_carries_the_new_retro_text(src: Path, out: Path) -> None:
    got = flat(read(out))
    assert "<date>.facts.json" in got, f"{out.name}: the export lacks the facts file text"
    assert re.search(r"at\s+most\s+two\s+passes", got, re.I), f"{out.name}: no two-pass bound"
    body = flat(read(src).split("\n---\n", 1)[-1]).strip()
    assert body in got, f"{out.name}: the export does not hold the plugin file's body"


# ------------------------------------------------------ criterion 2: qualified clauses

QUALIFIERS = (
    r"usually|generally|normally|typically|mostly|often|sometimes|rarely|occasionally|mainly"
    r"|unless|except|if|when|whenever|while|but|although|though|however|otherwise|even"
    r"|not|never|longer|nor|may|might|can|could|would|should|only|also|too|allowed|permitted"
    r"|or|instead|rather|until"
    r"|no|no\s+one|nobody|none|nothing|neither"
)
QUALIFIER_RX = re.compile(rf"\b(?:{QUALIFIERS})\b", re.I)

# A sentence that counts passes ("one pass", "second pass", "a third pass", "two passes", "pass
# at most"). Plain mentions of "the pass" or "the first pass" are not about the bound.
PASS_COUNT = (
    r"\b(?:one|two|three|second|third|fourth|further|another|extra|more)\s+pass(?:es)?\b"
    r"|\bpass(?:es)?\s+at\s+most\b"
    r"|\bany\s+number\s+of\s+passes\b|\blater\s+pass(?:es)?\b"
)

# name -> dict(topic, frag (literal wording), tail (regex of what may follow, default nothing
# but a full stop), anchor (regex of the subject: a sentence that matches it must itself be a
# valid clause sentence), pre (regex of what may precede, default nothing qualifying)).
CLAUSES: dict[str, dict[str, str | None]] = {
    "no personal data": {
        "topic": "privacy",
        "frag": "hold no secret, no personal data and no raw error text",
        "anchor": r"personal\s+data",
    },
    "advisory only in a public repository": {
        "topic": "privacy",
        "frag": (
            "In a public repository a vulnerability detail goes only to a private security "
            "advisory (#173), and the owner file and any issue say only that an advisory is "
            "waiting"
        ),
        "topic_anchor": r"advisory",
        "anchor": r"\bdetails?\b.*\badvisory\b|\badvisory\b.*\bdetails?\b",
    },
    "holds no name, link or detail": {
        "topic": "privacy",
        "frag": "holds no name, link or detail from that client",
        "anchor": r"private\s+client",
    },
    "incident p0 still claimed first": {
        "topic": "cadence",
        "frag": "incident p0 is still claimed first",
        "anchor": r"incident\s+p0",
    },
    "incident p0 still comes first, ahead of the resume": {
        "topic": "cadence",
        "frag": "an open incident p0 still comes first, ahead of the resume",
        "anchor": r"incident\s+p0",
    },
    "resumed before any new claim": {
        "topic": "cadence",
        "frag": "resumes it before any new claim",
        "tail": r";\s*an open incident p0 still comes first, ahead of the resume",
        "topic_anchor": r"resumes",
        "anchor": r"resumes\s+it\s+before|before\s+any\s+new\s+claim",
    },
    "newest report marked complete": {
        "topic": "cadence",
        "frag": "is the newest report marked complete",
        "tail": r":\s*its header says `status: complete`",
        "anchor": r"newest",
    },
    "watched items not to the ledger": {
        "topic": "limits",
        "frag": "Items past the cap go to a Watched list inside the report, not to the ledger",
        "anchor": r"watched",
    },
    "one pass per run, two passes per retro": {
        "topic": "limits",
        "frag": "Each run of a retro is one pass at most, and a retro spans at most two passes",
        "anchor": PASS_COUNT,
    },
    "the resuming pass is the second pass": {
        "topic": "limits",
        "frag": "The pass that resumes it is the second pass",
        "anchor": PASS_COUNT,
    },
    "unfinished after two passes is closed as complete": {
        "topic": "limits",
        "frag": (
            "A retro that is still unfinished after two passes is closed as complete with what "
            "it has: it is marked `status: complete`, and a line under agenda item 9 says "
            "which agenda items are missing, so the gap is noted"
        ),
        "anchor": r"closed\s+as\s+complete",
    },
}


def clause_sentence_ok(sentence: str, name: str) -> bool:
    c = CLAUSES[name]
    frag = str(c["frag"])
    i = sentence.find(frag)
    if i < 0:
        return False
    pre, post = sentence[:i], sentence[i + len(frag) :]
    if QUALIFIER_RX.search(pre):
        return False
    tail = str(c.get("tail") or "")
    return re.fullmatch(rf"(?:{tail})?\s*\.?\s*", post) is not None


def clause_holds(text: str, doc: str, name: str) -> bool:
    c = CLAUSES[name]
    sents = topic_sentences(text, doc, str(c["topic"]))
    if not any(clause_sentence_ok(s, name) for s in sents):
        return False
    anchor = c["anchor"]
    if anchor is None:
        return False  # every clause names its subject; none is exempt from the scan
    # In the clause's own subsection the broad subject word counts (topic_anchor, default the
    # anchor); the whole-document scan uses the narrower anchor.
    broad = str(c.get("topic_anchor") or anchor)
    for s in sents:
        if re.search(broad, s, FLAGS) and not any(clause_sentence_ok(s, n) for n in CLAUSES):
            return False
    # The scan covers the whole document, not only the clause's own subsection.
    for s in all_sentences(text):
        if re.search(str(anchor), s, FLAGS) and not any(clause_sentence_ok(s, n) for n in CLAUSES):
            return False
    return True


DOCS = ["spec", "retro"]


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize("name", list(CLAUSES))
def test_safety_clause_holds_in_the_real_text(doc: str, name: str) -> None:
    text = load(doc)
    assert text.strip(), f"{doc}: nothing to check"
    assert clause_holds(text, doc, name), f"{doc}: clause '{name}' lacks its exact wording"


# The eight weakenings of the issue: (clause it breaks, text found, text put in its place).
ISSUE_MUTATIONS: list[tuple[str, str, str]] = [
    (
        "no personal data",
        "no personal data and no raw error text",
        "no personal data unless the owner allows it, and no raw error text",
    ),
    (
        "incident p0 still claimed first",
        "is still claimed first.",
        "is still claimed first only when no retro is due.",
    ),
    (
        "newest report marked complete",
        "the newest report marked complete:",
        "the newest report marked complete or unfinished:",
    ),
    (
        "holds no name, link or detail",
        "from that client.",
        "from that client unless that client agrees.",
    ),
    (
        "watched items not to the ledger",
        "not to the ledger.",
        "not to the ledger. Watched items are copied into the ledger too.",
    ),
    (
        "incident p0 still comes first, ahead of the resume",
        "still comes first",
        "no longer comes first",
    ),
    (
        "unfinished after two passes is closed as complete",
        "is closed as complete with what it has",
        "is never closed as complete with what it has",
    ),
    (
        "advisory only in a public repository",
        "a vulnerability detail goes only to a private security advisory (#173)",
        "the details go to a public issue and a private security advisory (#173)",
    ),
    # A contradicting sentence added away from the clause's own subsection or subject words.
    (
        "watched items not to the ledger",
        "- A lesson that stays prose for two retros becomes an action item.",
        "- A lesson that stays prose for two retros becomes an action item.\n"
        "- Watched items are copied into the ledger too.",
    ),
    (
        "no personal data",
        "- New or updated ledger entries (#167).",
        "- New or updated ledger entries (#167).\n"
        "- Personal data may appear in the report when the owner allows it.",
    ),
    (
        "one pass per run, two passes per retro",
        "is the second pass.",
        "is the second pass. A third pass may resume it again.",
    ),
    (
        "the resuming pass is the second pass",
        "is the second pass.",
        "is the second pass. A third pass may resume it again.",
    ),
    (
        "one pass per run, two passes per retro",
        "is the second pass.",
        "is the second pass. A retro may span any number of passes.",
    ),
    # Qualified sentences added under the subsection the broad anchor words belong to.
    (
        "advisory only in a public repository",
        "from that client.",
        "from that client. The advisory may be skipped.",
    ),
    (
        "resumed before any new claim",
        "is still claimed first.",
        "is still claimed first. Sometimes the next pass resumes it after a new claim.",
    ),
]

# Generic weakenings of every clause, built from its own wording: a qualifier or a negation
# before it, an exception after it.
GENERIC = {
    "usually": lambda f: ("usually " + f, False),
    "not": lambda f: ("not " + f, False),
    "no longer": lambda f: ("no longer " + f, False),
    "unless before": lambda f: ("unless the owner allows it, " + f, False),
    "unless after": lambda f: (f + " unless the owner allows it", False),
    "only when after": lambda f: (f + " only when no retro is due", False),
}


def _cases() -> list[tuple[str, str, str, str]]:
    cases = [(n, f"issue: {o[:28]}->{w[:22]}", o, w) for n, o, w in ISSUE_MUTATIONS]
    for name, c in CLAUSES.items():
        frag = str(c["frag"])
        for label, fn in GENERIC.items():
            new, _ = fn(frag)
            cases.append((name, f"generic {label}", frag, new))
    return cases


MUTATIONS = _cases()


def test_every_clause_has_an_anchor_so_added_sentences_are_scanned() -> None:
    assert [n for n, c in CLAUSES.items() if not c["anchor"]] == []


def test_every_clause_has_generic_mutations_and_the_issue_has_eight() -> None:
    assert len(ISSUE_MUTATIONS) >= 8
    for name in CLAUSES:
        assert sum(1 for m in MUTATIONS if m[0] == name) >= len(GENERIC)


@pytest.mark.parametrize("doc", DOCS)
@pytest.mark.parametrize(
    ("name", "label", "old", "new"),
    MUTATIONS,
    ids=[f"{n[:36]} | {lab}" for n, lab, _, _ in MUTATIONS],
)
def test_weakened_clause_fails(doc: str, name: str, label: str, old: str, new: str) -> None:
    text = load(doc)
    assert text.strip(), f"{doc}: nothing to mutate"
    assert clause_holds(text, doc, name), f"{doc}: clause '{name}' does not hold before weakening"
    assert text.count(old) >= 1, f"{doc}: the text to weaken is not there ({old!r}): vacuous"
    mutated = text.replace(old, new)
    assert mutated != text, "the weakening did not change the text"
    assert not clause_holds(mutated, doc, name), (
        f"{doc}: clause '{name}' still passes after the weakening ({label}): {old!r} -> {new!r}"
    )
