"""The ``factory-tools`` command line: an argparse subcommand tree, one group per area."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from factory_tools import (
    claims,
    docs_check,
    export,
    flaky,
    lessons,
    methodology,
    pick,
    plan,
    profile,
    progress,
    repos,
    retro,
    runner,
    sense,
    setup,
    shipping,
    signals,
    worktrees,
)
from factory_tools.pipeline import incident_gate, merge_gate, paths


def _profile_check(args: argparse.Namespace) -> int:
    path = Path(args.path).resolve()
    root = path.parent.parent if path.parent.name == ".factory" else Path.cwd()
    _, problems = profile.load_profile(path, root=root)
    if not problems:
        print("ok")
        return 0
    for p in problems:
        print(f"{p.path or '(file)'}: {p.message}")
    return 2 if any(p.fatal for p in problems) else 1


def _incident_gate(args: argparse.Namespace) -> int:
    print(incident_gate.decide(args.workflow, args.event, args.previous))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Each later slice adds its own group here with ``groups.add_parser`` and ``set_defaults``."""
    parser = argparse.ArgumentParser(prog="factory-tools")
    groups = parser.add_subparsers(dest="group", required=True)

    prof = groups.add_parser("profile", help="the project profile")
    prof_cmds = prof.add_subparsers(dest="command", required=True)
    check = prof_cmds.add_parser("check", help="validate a profile")
    check.add_argument("path", nargs="?", default=profile.DEFAULT_PATH)
    check.set_defaults(func=_profile_check)
    claims.add_commands(groups)
    worktrees.add_commands(groups)
    shipping.add_commands(groups)
    repos.add_commands(groups)
    pick.add_commands(groups)
    runner.add_commands(groups)
    setup.add_commands(groups)
    export.add_commands(groups)
    lessons.add_commands(groups)
    retro.add_commands(groups)
    flaky.add_commands(groups)
    signals.add_commands(groups)
    docs_check.add_commands(groups)
    sense.add_commands(groups)
    plan.add_commands(groups)

    meth = groups.add_parser("methodology", help="the methodology plugin")
    meth_cmds = meth.add_subparsers(dest="command", required=True)
    rend = meth_cmds.add_parser("render", help="print the skill's project section from a profile")
    rend.add_argument("--profile", default=profile.DEFAULT_PATH)
    rend.set_defaults(func=lambda a: methodology.run(a.profile))

    prog = groups.add_parser("progress", help="live progress and the crew view", add_help=False)
    prog.add_argument("args", nargs=argparse.REMAINDER)
    prog.set_defaults(func=lambda a: progress.run(a.args))

    cp = groups.add_parser("ci-paths", help="CI path rules: docs-only deploys, heavy PRs")
    cp_cmds = cp.add_subparsers(dest="command", required=True)
    for name, first, helptext in (
        ("deploys", "tag", "true or false: may a green CI for <tag> deploy (main is <head>)"),
        ("heavy", "base", "true or false: does the PR touch a heavy path"),
    ):
        sp = cp_cmds.add_parser(name, help=helptext)
        sp.add_argument(first)
        sp.add_argument("head")
        sp.set_defaults(func=lambda a, n=name, f=first: paths.main([n, getattr(a, f), a.head]))

    ig = groups.add_parser("incident-gate", help="should a failed workflow run raise an incident")
    ig.add_argument("--workflow", required=True)
    ig.add_argument("--event", required=True)
    ig.add_argument("--previous", default="")
    ig.set_defaults(func=_incident_gate)

    mg = groups.add_parser("merge-gate", help="MERGE or HOLD for a pull request, from facts only")
    mg.add_argument("pr", help="the pull request number")
    mg.add_argument("--repo", help="owner/name, when not this repository")
    mg.add_argument("--session", required=True, help="the session that must hold the claims")
    mg.add_argument("--author", help="who may give the review verdict (default: the PR author)")
    mg.add_argument(
        "--exam-gate",
        default=merge_gate.EXAM_GATE,
        help="the exam gate check, which must conclude SUCCESS (default: %(default)s)",
    )
    mg.add_argument(
        "--workflows-repo",
        default=merge_gate.WORKFLOWS_REPO,
        help="owner/name whose pinned junit-gate.yml and exam-integrity.yml must back the "
        "exam checks (default: %(default)s)",
    )
    mg.add_argument(
        "--exam-paths",
        nargs="+",
        action="extend",
        metavar="GLOB",
        help="globs that replace the tests/ part of the exam rule (as in exam-integrity); "
        "also holds a PR that changes the exam together with the CI surface",
    )
    mg.add_argument(
        "--ci-paths",
        nargs="+",
        action="extend",
        metavar="GLOB",
        help="globs that replace the default CI surface (as in exam-integrity)",
    )
    mg.add_argument(
        "--decisions",
        metavar="PATH",
        help="the decision log whose D-entries decide review rounds past the limit, D36 "
        "(default: owner_files.decisions of the profile at the PR's base branch, "
        ".factory/DECISIONS.md when that profile leaves it out, else "
        f"{merge_gate.DECISIONS}; a missing file has no entries)",
    )
    mg.add_argument(
        "--profile",
        metavar="PATH",
        help="read the heavy_check and changes_check keys from this file only (default: the "
        f"{merge_gate.PROFILE} of --repo at the PR's base branch, read with gh; not found "
        "means no rule, any other failure holds)",
    )
    mg.set_defaults(func=merge_gate.run_command)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":
    sys.exit(main())
