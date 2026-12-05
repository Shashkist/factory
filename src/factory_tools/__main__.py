import sys


def entry(argv: list[str]) -> int:
    """`progress hook` and `sense` (the write-time hook) run on every tool call, so they skip the
    CLI tree (YAML, profile, claims, worktrees, pipeline) and load only their own module.
    Everything else is the full CLI."""
    if argv[:2] == ["progress", "hook"]:
        from factory_tools import progress

        return progress.run(argv[1:])
    if argv[:1] == ["sense"]:
        from factory_tools import sense

        return sense.run(argv[1:])
    from factory_tools.cli import main

    return main()


if __name__ == "__main__":
    sys.exit(entry(sys.argv[1:]))
