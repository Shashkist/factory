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
4. When the agent is done, run `factory-tools retro report check <report>`; commit the report and the ledger with the pass's state update (never push the default branch except `docs/factory/*` journal commits). A report left `status: unfinished` is resumed by the next pass before any new claim.

Progress events of a retro use `--role retro --station plan --substep retro`.
