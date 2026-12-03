---
name: retro
description: Use when asked to "run a retro" or "retrospective", or when `factory-tools retro due` says a retro is due. Runs the retrospective of one repository (report, ledger and action items, spec section 20).
---
<!-- generated from plugin/skills/retro/SKILL.md by factory-tools export, do not edit -->

# Run a retrospective

`/factory:retro` runs the retrospective of one repository now, the one the manager found due with `factory-tools retro due --repo <owner/name>` (exit 0).

1. Finish the in-flight work first. An open incident p0 is still claimed before the retro.
2. Dispatch the `retro` role agent (`factory:retro`) for that repository, in that repository's own clone. It collects the facts, writes `<retros folder>/<date>.md`, updates the ledger and opens at most 7 `from:retro` issues.
3. `--dry-run`: tell the agent to pass `--dry-run` to `retro report init` and `retro actions`, so the report text is printed, no file is written and no issue is opened.
4. When the agent is done, run `factory-tools retro report check <report>`; commit the report and the ledger with the pass's state update, as the state file is committed. A report left `status: unfinished` is resumed by the next pass before any new claim.
5. Agenda item 6, the security review, runs inside the agent's actions step: `factory-tools retro security --since <start of the period> --visibility <public|private> [--audit FILE] [--guard-log FILE]` in the clone. Read the visibility with `gh repo view <owner/name> --json visibility`; when it cannot be read it is `public`. The skill opens nothing itself: each `route issue` line is handed to the capped path, `factory-tools retro actions` (a candidate under the 7-issue cap, then a `from:retro` issue); each `route advisory-draft` line goes to a GitHub private security advisory draft (or an owner item that only says an advisory is waiting), never an issue and never the detail, and is skipped under `--dry-run`. Before the agent's actions step, dispatch a fresh-context `factory:reviewer` over the cumulative diff of the period (`git diff <start>..HEAD`, where `<start>` is the base the security command resolved) with these questions: new trust boundaries, input reaching a shell or a path, secrets handling, widened permissions, dependency changes, anything that touches personal data. Its findings are handed to the agent as extra input and become action candidates in that same single capped `retro actions` run: there is no second `retro actions` run, and nothing after the report is checked and committed. Under `--dry-run` nothing is opened.

Progress events of a retro use `--role retro --station plan --substep retro`.
