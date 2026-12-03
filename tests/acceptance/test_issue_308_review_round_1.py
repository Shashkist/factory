"""Exam for #308, review round 1 of #318: nested exam paths and two chains in one folder.

Spec: the OpenCode export section; D103 (matcher model), D175 of Learning_factory (the globs).
The first exam (test_issue_308_export_negated_globs.py) stays; this file adds to it.

Contract block "Review round 1 of #318":

  never wider    With Learning_factory's real exam list, every path the exam judge counts as exam
                 (ci/exam_integrity.py `_is_exam` with that list: the expectation comes from the
                 judge, not from a hand-written list) is denied to the implementer once the
                 permissions are evaluated as OpenCode does (defaults, global config, the agent's
                 rules, the last matching rule wins, `*` crosses `/`). The export may be stricter
                 than the judge (for example files named exactly `unit` in `tests/`), never
                 wider. This covers paths that reach exam through `tests/` nested below or inside
                 `tests/unit/` (`labs/a/tests/unit/tests/acceptance/x.py`), exam files under
                 `tests/unit/` that other globs count (`conftest.py`, `pytest.ini`), and the
                 chain itself matching through more than one segment (`labs/x/tests/tests/unit/x`).
                 `labs/manager/tests/unit/z.py`, `.../unit/sub/deep/w.py` and ordinary code stay
                 editable.
  one chain      Two negated-prefix chains in the same folder (the five globs plus
                 `labs/*/tests/uni[!/]*`) are refused, as any other unsupported glob is: exit 2,
                 a glob of the second chain named on stderr, nothing written; `--check` too.
                 (The union of two chains excludes only the intersection of their exceptions, so
                 no translation keeps the profile's meaning.)
"""

import itertools
import json
import re
import sys
from functools import cache
from pathlib import Path

import pytest
import yaml
from helpers import SRC
from test_issue_308_export_negated_globs import (
    DEFAULTS,
    FIVE,
    agent_permission,
    chain_of,
    effective,
    export,
    profile,
    said,
    snapshot,
)

sys.path.insert(0, str(SRC))
from factory_tools.ci.exam_integrity import _is_exam, _norm_glob  # noqa: E402

# Learning_factory's .factory/factory.yaml `exam:` key, copied
REAL_EXAM = [
    "labs/**/tests/acceptance/**",
    "labs/**/conftest.py",
    "labs/**/pytest.ini",
    "labs/**/tox.ini",
    "labs/**/setup.cfg",
    *FIVE,
]
_NORMED = [_norm_glob(g) for g in REAL_EXAM]


def judge(path: str) -> bool:
    return _is_exam(path, _NORMED)


NESTED = [
    "labs/a/tests/unit/tests/acceptance/x.py",
    "labs/manager/tests/unit/conftest.py",
    "labs/manager/tests/unit/pytest.ini",
    "labs/manager/tests/acceptance/fixtures/tests/unit/helper.py",
    "labs/a/tests/e2e/b/tests/unit/c.py",
    "labs/a/tests/unit/b/tests/e2e/x.py",
    "labs/x/tests/tests/unit/x",
]
STILL_ALLOWED = [
    "labs/manager/tests/unit/z.py",
    "labs/manager/tests/unit/sub/deep/w.py",
    "labs/manager/app/main.py",
]
ALPHABET = ["a", "tests", "unit", "units", "acceptance", "e2e", "conftest.py", "pytest.ini", "x.py"]
MAX_SEGMENTS = 5  # after `labs/`


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("real")
    repo, dest = profile(tmp, REAL_EXAM)
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode == 0, said(r)
    return dest


def test_the_judge_counts_the_review_paths_as_exam_and_the_allowed_ones_as_not() -> None:
    # guards the exam itself: the paths below really are what the judge says they are
    assert all(judge(p) for p in NESTED)
    assert not any(judge(p) for p in STILL_ALLOWED)


@pytest.mark.parametrize("path", NESTED)
def test_the_implementer_cannot_edit_a_nested_or_unit_exam_path(out: Path, path: str) -> None:
    assert effective(out, "implementer", path) == "deny"


@pytest.mark.parametrize("path", STILL_ALLOWED)
def test_the_implementer_can_still_edit_unit_tests_and_code(out: Path, path: str) -> None:
    assert effective(out, "implementer", path) == "allow"


def sweep() -> list[str]:
    paths = []
    for n in range(1, MAX_SEGMENTS + 1):
        for segs in itertools.product(ALPHABET, repeat=n):
            paths.append("labs/" + "/".join(segs))
    return paths


def test_every_path_the_judge_counts_as_exam_is_denied_to_the_implementer(out: Path) -> None:
    cfg = json.loads((out / "opencode.json").read_text(encoding="utf-8"))
    chain = chain_of(cfg, agent_permission(out, "implementer"))
    edit = [(p, a) for t, p, a in chain if t in ("edit", "*")]
    compiled = [(_rx(p), a) for p, a in edit]
    widened = []
    exam_count = 0
    for path in sweep():
        if not judge(path):
            continue
        exam_count += 1
        if _verdict(compiled, path) != "deny":
            widened.append(path)
    assert exam_count > 1000, "the sweep should reach many exam paths"
    assert not widened, f"{len(widened)} exam paths are editable, for example {widened[:10]}"


@cache
def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(".*".join(re.escape(part) for part in pattern.split("*")), re.DOTALL)


def _verdict(compiled: list[tuple[re.Pattern[str], str]], path: str) -> str:
    result = "ask"
    for rx, action in compiled:
        if rx.fullmatch(path):
            result = action
    return result


# ---- achievable: an order that satisfies the contract (behaviour, not the rule text) ----------


def test_an_order_chain_deny_unit_allow_nested_redeny_then_the_rest_is_never_wider() -> None:
    config = ["conftest.py", "pytest.ini", "tox.ini", "setup.cfg"]
    rules_ = [
        ("labs/*/tests/*", "deny"),
        ("labs/*/tests/unit/*", "allow"),
        ("labs/*/tests/*/tests/*", "deny"),
        ("labs/*/tests/tests/*", "deny"),
        ("labs/*/tests/acceptance/*", "deny"),
        ("labs/*/tests/acceptance*", "deny"),
        *[("labs/*" + c, "deny") for c in config],
        *[("labs/*/" + c, "deny") for c in config],
    ]
    base = [(p, a) for t, p, a in DEFAULTS if t == "*"]
    compiled = [(_rx(p), a) for p, a in [*base, ("*", "allow"), *rules_]]
    widened = [p for p in sweep() if judge(p) and _verdict(compiled, p) != "deny"]
    assert not widened, widened[:10]
    for p in STILL_ALLOWED[:2]:
        assert _verdict(compiled, p) == "allow"


# ---- two chains in one folder are refused -----------------------------------------------------

SECOND = "labs/*/tests/uni[!/]*"
# the globs by which the second chain differs from the first
DIFFERING = [SECOND, "labs/*/tests/uni[!t]*", "labs/*/tests/unit[!/]*"]
ORDINARY = ["labs/**/tests/acceptance/**", "labs/**/conftest.py"]


def refused_one_of(tmp: Path, exam: list[str], *extra: str) -> None:
    repo, dest = profile(tmp, exam)
    before = snapshot(dest)
    r = export(*extra, "--out", str(dest), cwd=repo)
    assert r.returncode == 2, said(r)
    assert any(g in r.stderr for g in DIFFERING), said(r)
    assert snapshot(dest) == before, "a refused export must write nothing"
    assert not (dest / "opencode.json").exists()
    assert not (dest / ".opencode").exists()


def test_two_chains_in_the_same_folder_are_refused_naming_a_glob(tmp_path: Path) -> None:
    refused_one_of(tmp_path, [*FIVE, SECOND])


def test_two_chains_are_refused_beside_ordinary_globs(tmp_path: Path) -> None:
    refused_one_of(tmp_path, [*ORDINARY, *FIVE, SECOND, "docs/exam/**"])


def test_two_chains_are_refused_whatever_the_order(tmp_path: Path) -> None:
    refused_one_of(tmp_path, [SECOND, *reversed(FIVE)])


def test_check_refuses_two_chains_too(tmp_path: Path) -> None:
    refused_one_of(tmp_path, [*FIVE, SECOND], "--check")


def test_two_chains_with_different_words_in_one_folder_are_refused(tmp_path: Path) -> None:
    docs = [
        "labs/*/tests/[!d]*",
        "labs/*/tests/d[!o]*",
        "labs/*/tests/do[!c]*",
        "labs/*/tests/doc[!/]*",
    ]
    repo, dest = profile(tmp_path, [*FIVE, *docs])
    before = snapshot(dest)
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode == 2, said(r)
    assert any(g in r.stderr for g in [*FIVE[1:], *docs]), said(r)
    assert snapshot(dest) == before


def test_a_refusal_of_two_chains_does_not_overwrite_an_earlier_export(tmp_path: Path) -> None:
    repo, dest = profile(tmp_path, FIVE)
    assert export("--out", str(dest), cwd=repo).returncode == 0
    (dest / ".factory" / "factory.yaml").write_text(
        yaml.safe_dump({"methodology": "v0.3.0", "exam": [*FIVE, SECOND]}), encoding="utf-8"
    )
    before = snapshot(dest)
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode == 2, said(r)
    assert snapshot(dest) == before


def test_one_chain_per_folder_in_two_folders_is_still_accepted(tmp_path: Path) -> None:
    other = [g.replace("labs/*/tests/", "apps/*/tests/") for g in FIVE]
    repo, dest = profile(tmp_path, [*FIVE, *other])
    r = export("--out", str(dest), cwd=repo)
    assert r.returncode == 0, said(r)
