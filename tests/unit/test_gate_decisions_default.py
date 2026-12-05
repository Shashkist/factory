import base64
import json

import pytest

from factory_tools.pipeline import merge_gate


def _gh(profile_text):
    def run(args):
        if args[:1] == ["api"] and "/contents/" in args[-1]:
            if profile_text is None:
                raise RuntimeError("gh: Not Found (HTTP 404)")
            return json.dumps({
                "type": "file",
                "content": base64.b64encode(profile_text.encode()).decode(),
            })
        raise AssertionError(args)

    return run


@pytest.mark.parametrize(
    "profile, want",
    [
        (None, merge_gate.DECISIONS),
        ("methodology: '0.1'\n", ".factory/DECISIONS.md"),
        ("methodology: '0.1'\nowner_files:\n  decisions: ops/log.md\n", "ops/log.md"),
    ],
)
def test_profile_rules_give_the_decisions_path(profile, want):
    assert merge_gate._profile_rules(None, _gh(profile), "main")[4] == want


def test_cached_files_fetch_once_and_keep_errors():
    calls = []

    def run(args):
        calls.append(args)
        if args[-1].endswith("/bad"):
            raise RuntimeError("boom")
        return json.dumps({"files": []})

    cache: dict = {}
    for _ in range(2):
        assert merge_gate._cached_files(cache, run, "o/r", "good") == {"files": []}
        with pytest.raises(RuntimeError):
            merge_gate._cached_files(cache, run, "o/r", "bad")
    assert len(calls) == 2
