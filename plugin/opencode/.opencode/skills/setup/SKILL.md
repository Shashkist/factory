---
name: setup
description: Use when asked to "set up the factory", "make this repository factory-ready" or "/factory:setup". Run once in the user's own repository; it checks the prerequisites, writes the profile, the CLAUDE.md section, the decision and owner files, the labels and a pinned CI workflow, and opens all of it as one pull request. Safe to run again.
---
<!-- generated from plugin/skills/setup/SKILL.md by factory-tools export, do not edit -->

# Set up the factory in this repository

Run this once in the user's repository, from its default branch. Explain each step in a sentence before you do it. Ask the user only what you cannot infer from the repository's files; never ask for a secret.

```bash
factory-tools setup
```

The command never prompts and never touches the working tree: it builds the change in a temporary worktree. It has these steps:

1. **Prerequisites.** `git` and a git repository, `gh` signed in (`gh auth login`), the right to push, `uv`, and Issues enabled. The first missing one stops the run with one line that says how to fix it (exit 2); nothing is written. Tell the user that line, let them fix it, run again.
2. **Profile.** `.factory/factory.yaml` is inferred from the repository's files: the verify commands from `pyproject.toml` or `package.json`, the exam paths `tests/acceptance/**`, the two required checks. It is validated as `factory-tools profile check` does. An existing profile is never rewritten.
3. **Project rules.** A factory section between `<!-- factory:begin -->` and `<!-- factory:end -->` is appended to `CLAUDE.md` (the user's text stays as it is), plus `.factory/DECISIONS.md` and `.factory/OWNER.md`.
4. **Labels.** The missing `status:*`, `priority:*`, `type:*` and `phase:*` labels are created; existing ones are left alone.
5. **CI.** `.github/workflows/factory.yml` (exam integrity and the no-skip exam gate) and `.github/workflows/factory-incident.yml` call the Factory's reusable workflows, pinned by full commit SHA with the release tag in a comment. `--pin SHA` and `--pin-tag TAG` choose another release.
6. **One pull request.** Everything is committed on the branch `factory/setup` and opened as one pull request. Nothing goes to the default branch.

What you can infer, do: read the repository, and when the exam paths or verify commands the command wrote do not fit, tell the user what to change in the pull request. What you cannot infer, ask once: when the default exam command (pytest, or `node --test`, writing `acceptance.xml`) does not fit the repository, ask for the command that runs its exam and pass it as `factory-tools setup --test-command CMD` (written verbatim; no starter test is added). A fresh repository gets a starter acceptance test in its own first commit so the gate is green.

Running it again is safe: while the pull request is open it only prints its URL, and after it merged it changes nothing. Finish by giving the user the pull request URL and saying what to review: the profile, the workflows and the pin.
