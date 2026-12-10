"""Support for the acceptance exams of the progress (live view) tool.

`progress render` puts a public `source` object into the view, and its host comes from the claims
code (`claims.default_host`), which keeps a random label in `host-label` of the user's config
folder (`%LOCALAPPDATA%\\factory-tools`, else `$XDG_CONFIG_HOME/factory-tools`). An exam that
renders must never create that file in the real folder (#248): the folder is redirected to a
temporary one, for the test and for every child process it starts.
"""

import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

PROGRESS_EXAMS = frozenset(
    {
        "test_factory_crew",
        "test_factory_progress",
        "test_issue_117_progress_hook_import_path",
        "test_issue_13_progress",
        "test_issue_140_live",
        "test_issue_147_private_repos",
        "test_issue_213_progress_exam_gaps",
        "test_issue_22_redaction",
        "test_issue_44_live_between_passes",
        "test_issue_481_live_view_freshness",
        "test_issue_487_live_view_leftovers",
        "test_issue_504_live_view_ties",
        "test_issue_51_live_view",
        "test_issue_551_redaction_gaps",
        "test_issue_68_live_view_lanes",
        "test_issue_68_live_view_state",
    }
)

# The live view asks GitHub (`gh repo view <name> --json visibility`, #301) and fails closed.
# These older exams render with no fake `gh` and expect the list to decide, so they get a `gh`
# that answers PUBLIC to that one question (the list stays in charge: a repository listed
# private stays private). Every other `gh` call is left alone. An exam with its own
# `sitecustomize` (#147, #164, #301) keeps it: its directory comes first on PYTHONPATH.
PUBLIC_VISIBILITY_EXAMS = frozenset(
    {
        "test_issue_13_progress",
        "test_factory_progress",
        "test_issue_51_live_view",
        "test_issue_147_private_repos",
        "test_issue_213_progress_exam_gaps",
        "test_issue_504_live_view_ties",
        "test_issue_22_redaction",
        "test_issue_44_live_between_passes",
        "test_issue_68_live_view_lanes",
        "test_issue_68_live_view_state",
        "test_issue_481_live_view_freshness",
        "test_issue_487_live_view_leftovers",
        "test_factory_crew",
        "test_issue_551_redaction_gaps",
        "test_issue_140_live",
        "test_issue_376_progress_repos_file",
        "test_issue_117_progress_hook_import_path",
    }
)

PUBLIC_VISIBILITY_SITECUSTOMIZE = '''import shutil
import subprocess
import sys

_init = subprocess.Popen.__init__
_which = shutil.which
_ANSWER = "import json; print(json.dumps({'visibility': 'PUBLIC'}))"


def _patched(self, args, *a, **k):
    if (
        isinstance(args, (list, tuple))
        and len(args) > 4
        and str(args[0]) in ("gh", "gh.exe")
        and [str(x) for x in args[1:3]] == ["repo", "view"]
        and "--json" in args
        and "visibility" in args
    ):
        args = [sys.executable, "-c", _ANSWER]
    _init(self, args, *a, **k)


def _which_gh(cmd, *a, **k):
    return _which(cmd, *a, **k) or ("gh" if str(cmd) in ("gh", "gh.exe") else None)


subprocess.Popen.__init__ = _patched
shutil.which = _which_gh
'''


@pytest.fixture(scope="module", autouse=True)
def _public_visibility_for_the_older_progress_exams(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """In the listed exams `gh repo view --json visibility` answers PUBLIC (#301)."""
    if request.module.__name__.rsplit(".", 1)[-1] not in PUBLIC_VISIBILITY_EXAMS:
        yield
        return
    site = Path(tmp_path_factory.mktemp("public-visibility-site"))
    (site / "sitecustomize.py").write_text(PUBLIC_VISIBILITY_SITECUSTOMIZE, encoding="utf-8")
    patch = pytest.MonkeyPatch()
    old = os.environ.get("PYTHONPATH", "")
    patch.setenv("PYTHONPATH", (old + os.pathsep if old else "") + str(site))
    # the same hook in this process, for the exams that render in-process; undone after the module
    popen_init, which = subprocess.Popen.__init__, shutil.which
    exec(compile(PUBLIC_VISIBILITY_SITECUSTOMIZE, "public-visibility-sitecustomize", "exec"), {})
    try:
        yield
    finally:
        subprocess.Popen.__init__, shutil.which = popen_init, which
        patch.undo()


@pytest.fixture(scope="module", autouse=True)
def _progress_exams_keep_the_host_label_out_of_the_user_folder(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """Module scope: a module-scoped fixture of an exam can render before any test starts."""
    if request.module.__name__.rsplit(".", 1)[-1] not in PROGRESS_EXAMS:
        yield
        return
    folder = tmp_path_factory.mktemp("local-config")
    patch = pytest.MonkeyPatch()
    for name in ("LOCALAPPDATA", "XDG_CONFIG_HOME"):
        patch.setenv(name, str(folder))
    try:
        yield
    finally:
        patch.undo()
