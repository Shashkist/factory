"""The repository list of the progress commands: its source, its trust and redaction."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from factory_tools import progress
from factory_tools import visibility as visibility_mod

LF = "Shashkist/Learning_factory"
FACTORY = "Shashkist/factory"


@pytest.fixture(autouse=True)
def no_repos_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LF_REPOS_FILE", raising=False)
    progress._repo_cache.clear()
    monkeypatch.setattr(visibility_mod, "reported_private", lambda repo, ask=None: False)


def listing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> Path:
    f = tmp_path / "repos.yaml"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setenv("LF_REPOS_FILE", str(f))
    return f


def test_without_a_file_the_built_in_pair_applies() -> None:
    assert progress.lane_repo("") == ""
    assert progress.lane_repo(LF.lower()) == ""
    assert progress.lane_repo("shashkist/FACTORY") == FACTORY
    assert progress.lane_repo("acme/widgets") is None


def test_canonical_name_is_the_full_name_and_the_default_when_none_given() -> None:
    assert progress.canon_repo("") == LF
    assert progress.canon_repo(LF.lower()) == LF
    assert progress.canon_repo(["x"]) is None
    assert progress.canon_repo("acme/widgets") is None


def test_no_default_in_the_list_means_no_default_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing(tmp_path, monkeypatch, "- repo: acme/w\n")
    assert progress.canon_repo("") == ""
    assert progress.lane_repo("acme/w") == "acme/w"
    assert progress.lane_repo("") == ""


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not: a list\n",
        "- just a string\n",
        "- [unclosed\n",
        "- repo: 123\n- repo: [a, b]\n- repo: a/b/c\n- repo: me@x.com\n",
        "[" * 20000 + "]" * 20000 + "\n",
    ],
)
def test_an_unusable_file_falls_back_with_one_stderr_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    text: str,
) -> None:
    listing(tmp_path, monkeypatch, text)
    assert progress.lane_repo(FACTORY) == FACTORY
    assert progress.lane_repo(LF) == ""
    assert progress.lane_repo("acme/widgets") is None
    err = capsys.readouterr().err
    assert err.count("repository list ignored") == 1


def test_a_missing_file_falls_back_to_the_built_in_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LF_REPOS_FILE", str(tmp_path / "nope.yaml"))
    assert progress.lane_repo(LF) == ""


def test_a_file_over_64_kb_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = "".join(f"- repo: acme/r{i}\n" for i in range(5000)) + "- repo: acme/last\n"
    assert len(body) > progress.REPOS_FILE_MAX
    listing(tmp_path, monkeypatch, body)
    assert progress.lane_repo("acme/last") is None
    assert progress.lane_repo(LF) == ""


def test_an_alias_bomb_is_never_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = ["- &a0 [x, x, x, x, x, x, x, x, x, x]"]
    for i in range(1, 12):
        lines.append(f"- &a{i} [" + ", ".join([f"*a{i - 1}"] * 10) + "]")
    lines.append("- repo: *a11")
    listing(tmp_path, monkeypatch, "\n".join(lines) + "\n")
    t0 = time.time()
    assert progress.lane_repo(LF) == ""
    assert time.time() - t0 < 5


def test_only_owner_name_strings_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listing(
        tmp_path,
        monkeypatch,
        f"- repo: {LF}\n  default: true\n- repo: acme/ok.name-1\n- repo: Shashkist\n"
        "- repo: https://evil.example/x\n- repo: 'a b/c'\n- 5\n",
    )
    assert progress.lane_repo("acme/ok.name-1") == "acme/ok.name-1"
    assert progress.lane_repo("Shashkist") is None
    assert progress.lane_repo("https://evil.example/x") is None


def test_entries_differing_only_in_case_are_one_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing(tmp_path, monkeypatch, "- repo: Acme/Widgets\n- repo: acme/widgets\n  default: true\n")
    assert progress._repo_list() == (("Acme/Widgets",), "Acme/Widgets")
    assert progress.lane_repo("ACME/WIDGETS") == ""


def test_the_default_is_the_listed_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listing(tmp_path, monkeypatch, f"- repo: {LF}\n- repo: acme/w\n  default: true\n")
    assert progress.lane_repo("acme/W") == ""
    assert progress.lane_repo(LF) == LF
    assert progress.lane_repo(FACTORY) is None


def test_the_list_is_loaded_once_per_file_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = listing(tmp_path, monkeypatch, "- repo: acme/w\n  default: true\n")
    calls: list[str] = []
    real = progress._read_repo_list
    monkeypatch.setattr(progress, "_read_repo_list", lambda p: (calls.append(p), real(p))[1])
    for _ in range(5):
        progress.lane_repo("acme/w")
        progress.scrub("x")
    assert len(calls) == 1
    f.write_text("- repo: acme/other\n  default: true\n", encoding="utf-8")
    assert progress.lane_repo("acme/w") is None
    assert len(calls) == 2


def test_scrub_follows_the_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listing(tmp_path, monkeypatch, "- repo: acme/w.io\n  default: true\n")
    assert progress.scrub("see https://github.com/acme/w.io/pull/1") == (
        "see https://github.com/acme/w.io/pull/1"
    )
    assert progress.scrub("see https://github.com/acme/wXio/pull/1") == "see <url>"
    assert progress.scrub("see https://github.com/Shashkist/factory/pull/1") == "see <url>"
    assert progress.scrub("see github.com/Shashkist/factory/pull/1") == "see <url>"


def test_a_stored_empty_repo_renders_in_the_default_lane() -> None:
    ev = {
        "kind": "step",
        "at": "2999-01-01T00:00:00+00:00",
        "issue": 3,
        "repo": "",
        "agent": "a",
        "role": "implementer",
        "station": "build",
        "substep": "x",
        "status": "start",
        "detail": "",
        "title": "",
    }
    live = progress.render([ev, {**ev, "repo": FACTORY, "agent": "b"}])
    assert sorted((i["repo"], i["issue"]) for i in live["issues"]) == [("", 3), (FACTORY, 3)]


def test_add_stores_the_full_default_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ev = tmp_path / "e.jsonl"
    monkeypatch.setenv("LF_PROGRESS_FILE", str(ev))
    args = ["add", "--issue", "3", "--agent", "a", "--role", "implementer", "--station", "build"]
    assert progress.main([*args, "--substep", "x", "--status", "start"]) == 0
    assert f'"repo": "{LF}"' in ev.read_text(encoding="utf-8")


def run_file(
    args: list[str], env: dict[str, str], flags: list[str] | None = None
) -> "subprocess.CompletedProcess[str]":
    r = subprocess.run(
        [sys.executable, *(flags or []), progress.__file__, *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 0 and "factory_progress" not in r.stderr, r.stderr
    return r


def test_progress_runs_as_a_plain_file_without_site_packages(tmp_path: Path) -> None:
    out = tmp_path / "live.json"
    env = {**os.environ, "LF_PROGRESS_FILE": str(tmp_path / "e.jsonl")}
    env.pop("PYTHONPATH", None)
    env.pop("LF_REPOS_FILE", None)
    run_file(["pass-start"], env, ["-S"])
    empty = tmp_path / "nopath"  # no gh on PATH: the child fails closed offline
    empty.mkdir()
    env["PATH"] = str(empty)
    r = run_file(["render", "--out", str(out)], env, ["-S"])
    lines = r.stderr.splitlines()
    assert len(lines) == 2 and all(
        line.startswith("warning: visibility of ") and " not read, treated as private: " in line
        for line in lines
    ), r.stderr
    assert out.exists()


def test_progress_runs_as_a_plain_file_with_a_list(tmp_path: Path) -> None:
    out = tmp_path / "live.json"
    repos = tmp_path / "r.yaml"
    repos.write_text(f"- repo: {FACTORY}\n  default: true\n", encoding="utf-8")
    env = {
        **os.environ,
        "LF_PROGRESS_FILE": str(tmp_path / "e.jsonl"),
        "LF_REPOS_FILE": str(repos),
    }
    site = tmp_path / "site"  # the child never reaches the real gh: it answers PUBLIC
    site.mkdir()
    (site / "sitecustomize.py").write_text(
        "import subprocess\n"
        "_run = subprocess.run\n"
        "class _R:\n    returncode = 0\n    stderr = ''\n"
        "    stdout = '{\"visibility\": \"PUBLIC\"}'\n"
        "subprocess.run = lambda c, *a, **k: (\n"
        "    _R() if c[0] == 'gh' else _run(c, *a, **k))\n",
        encoding="utf-8",
    )
    env["PYTHONPATH"] = str(site)
    run_file(["render", "--out", str(out)], env)
    assert out.exists()


def test_main_starts_no_watchdog_but_run_does(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(progress.hook_io, "start_watchdog", lambda code: started.append("hook"))
    monkeypatch.setattr(progress, "_start_publish_watchdog", lambda argv: started.append("pub"))
    monkeypatch.setattr(progress, "cmd_hook", lambda: None)
    monkeypatch.setattr(progress, "cmd_publish", lambda a: False)
    progress.main(["hook"])
    progress.main(["publish", "--key", "k", "--host", "h"])
    assert started == []
    progress.run(["hook"])
    progress.run(["publish", "--key", "k", "--host", "h"])
    progress.run(["pass-end", "--help"])
    assert started == ["hook", "pub"]


def test_without_env_the_working_directory_list_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs" / "factory").mkdir(parents=True)
    (tmp_path / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: acme/widgets\n  default: true\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    assert progress._repo_list() == (("acme/widgets",), "acme/widgets")


def test_env_file_wins_over_the_working_directory_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs" / "factory").mkdir(parents=True)
    (tmp_path / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: acme/widgets\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    listing(tmp_path, monkeypatch, "- repo: acme/other\n")
    assert progress._repo_list()[0] == ("acme/other",)


def test_no_env_and_no_list_gives_the_built_in_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert progress._repo_list() == (progress.DEFAULT_REPOS, progress.DEFAULT_REPO)


def test_a_no_repo_step_is_private_only_when_the_list_has_no_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ev = [{"kind": "step", "repo": "", "agent": "a", "title": "T", "detail": "D", "substep": "s"}]
    listing(tmp_path, monkeypatch, "- repo: acme/open\n  default: false\n")
    out = progress.redact_private(ev, frozenset())
    assert (out[0]["title"], out[0]["detail"], out[0]["substep"]) == ("", "", "private")
    progress._repo_cache.clear()
    listing(tmp_path, monkeypatch, "- repo: acme/open\n  default: true\n")
    assert progress.redact_private(ev, frozenset())[0]["title"] == "T"


_UNUSABLE_LISTS = {
    "oversized": "x" * (progress.REPOS_FILE_MAX + 1),
    "unparsable": "- repo: acme/w\n  : [unclosed\n",
    "not-a-list": "repo: acme/w\n",
    # parses, but no owner/name row: `_repo_list` falls back on these too (review round 2)
    "empty-list": "[]\n",
    "half-row": "- re\n",
    "not-a-name": "- repo: not a name\n",
    "empty-row": "- {}\n",
    "string-row": "- acme/secret\n",
    "half-name": "- repo: acme\n",
}


@pytest.mark.parametrize("kind", [*_UNUSABLE_LISTS, "missing"])
@pytest.mark.parametrize("stored", [{"repo": ""}, {}, {"repo": None}, {"repo": 0}, {"repo": []}])
def test_an_empty_repo_step_is_private_under_an_unusable_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, stored: dict[str, object]
) -> None:
    if kind == "missing":
        monkeypatch.setenv("LF_REPOS_FILE", str(tmp_path / "absent.yaml"))
    else:
        listing(tmp_path, monkeypatch, _UNUSABLE_LISTS[kind])
    ev = [{"kind": "step", "agent": "a", "title": "T", "detail": "D", "substep": "s", **stored}]
    out = progress.redact_private(ev, frozenset())
    assert (out[0]["title"], out[0]["detail"], out[0]["substep"]) == ("", "", "private")
    assert out[0]["agent"] == "private-1"


def test_an_empty_repo_step_is_private_under_an_empty_list_in_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs" / "factory").mkdir(parents=True)
    (tmp_path / "docs" / "factory" / "repos.yaml").write_text("[]\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    ev = [{"kind": "step", "repo": "", "agent": "a", "title": "T", "detail": "D", "substep": "s"}]
    assert progress.redact_private(ev, frozenset())[0]["title"] == ""
    # control: a usable list with a public default publishes the same step
    progress._repo_cache.clear()
    (tmp_path / "docs" / "factory" / "repos.yaml").write_text(
        "- repo: acme/open\n  default: true\n", encoding="utf-8"
    )
    assert progress.redact_private(ev, frozenset())[0]["title"] == "T"


def test_a_named_public_step_stays_published_under_an_unusable_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing(tmp_path, monkeypatch, _UNUSABLE_LISTS["oversized"])
    ev = [{"kind": "step", "repo": LF, "agent": "a", "title": "T", "detail": "D", "substep": "s"}]
    assert progress.redact_private(ev, frozenset())[0]["title"] == "T"
