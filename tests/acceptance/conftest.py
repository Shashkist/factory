"""Support for the acceptance exams of the progress (live view) tool.

`progress render` puts a public `source` object into the view, and its host comes from the claims
code (`claims.default_host`), which keeps a random label in `host-label` of the user's config
folder (`%LOCALAPPDATA%\\factory-tools`, else `$XDG_CONFIG_HOME/factory-tools`). An exam that
renders must never create that file in the real folder (#248): the folder is redirected to a
temporary one, for the test and for every child process it starts.
"""

from collections.abc import Iterator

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
