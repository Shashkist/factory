# The retrospective

The factory reviews its own record on a fixed rhythm and turns the findings into issues. The design is in `docs/spec/2026-11-20-factory-product-design.md`, section 20. This page summarizes it; where the two differ, the spec wins.

## Cadence

- A retro is due per repository, after 15 closed issues or 3 days since the last retro, whichever comes first.
- The profile can change both numbers with a `retro` key (`every_issues`, `every_days`). The key was added by #168 and is accepted since then (`factory-tools profile check` validates it); `retro: off` turns the trigger off.
- "The last retro" is the newest report marked complete: its header says `status: complete`. With no complete report, the clock starts at the first pass that runs a methodology holding section 20. That first pass writes the start date into `README.md` in the retros folder.
- A due retro replaces the next new claim of that repository. An open incident p0 is still claimed first. In-flight work finishes first; nothing is dropped or interrupted.
- A retro that runs out of its pass leaves its report marked `status: unfinished`. The next pass of that repository resumes it before any new claim; an open incident p0 still comes first, ahead of the resume. After a complete retro the rest of the pass works as usual.

## Inputs

Only recorded facts:
- the collector's numbers (#169);
- the lessons ledger (#167);
- open follow-ups;
- incidents;
- D-entries and their amendments;
- pass logs.

No impressions without a link. A statement with no link to a fact is dropped.

## Agenda

Always the same nine items, in this order:

1. Previous retro actions: did they work, with the metric before and after.
2. What went wrong: each item with evidence and a root cause.
3. Architecture drift. `factory-tools retro drift` (see `docs/tools.md`) compares the declared areas, module map and decisions with the code.
4. Flaky tests: `factory-tools flaky scan --json FILE` finds them from CI history and opens an issue for each test with 2 or more flakes; the result goes into the facts file under the key `flaky` and the report lists every test with its flake count and issue.
5. Error triage.
6. Security review: `factory-tools retro security --since <ref|date>` lists secrets added in the period (by file and rule, never the value), widened workflow permissions, unpinned actions, `pull_request_target`, new secret references, audited vulnerable dependencies and guard denials, and says where each goes (`route advisory-draft|issue`). In a public repository a secret or dependency vulnerability goes only to a private security advisory draft; a fresh-context reviewer also reads the cumulative diff of the period before the retro agent is dispatched, and its findings take the same routing (in a public repository only hygiene findings become issues).
7. Tech debt.
   The facts key `debt` (see `retro collect` in `docs/tools.md`) is the inventory: the open debt issues and those older than `max_age_days`, oldest first. List each one with a decision: close it, merge it into one issue, or re-prioritize it (it then goes into the pick budget), with a reason.
8. Docs and design drift.
9. Improvements to the factory itself.

Flaky scan scope. The scan counts a job that failed and then passed on the same commit. An incident issue counts as one more flake when it carries the labels `type:incident` and `flake` and a line `Test: <workflow> / <job>` in its body, and it was closed inside the window; an incident that links the red run (`/actions/runs/<id>`) of a flake already counted is not counted twice. A flake inside a job (a test-level flake, from the JUnit reports CI uploads) is out of scope: the scan does not read JUnit files. A quarantine that outlives 2 complete retros comes back as a retro action candidate in the scan's `--json` (`retro_actions`).

## Outputs

- A report at `<folder of the decisions file>/retros/<date>.md`. For this repository and Learning Factory that is `docs/factory/retros/`; for a default client it is `.factory/retros/`. A second report on the same day gets `-2`, then `-3`. The header says `status: complete` or `status: unfinished`.
- The collector's facts (#169), committed beside the report as `<date>.facts.json` (`<date>-2.facts.json` for a second report), for the dashboard (#177).
- New or updated ledger entries (#167).
- Action items as issues labelled `from:retro`. Each has:
  - an owner repository: this client's repository, or Shashkist/factory when the cause is in the methodology or the tools;
  - a priority by rule: p0 when it blocks the loop or exposes data, p1 when it repeated in this retro period, p2 for the rest;
  - one line `Verify by: <metric> <op> <value>`, the metric named as in #169. The next retro checks it.

## Running it

`/factory:retro` dispatches the `retro` role agent for the due repository. It runs `factory-tools retro collect`, `retro report init`, fills the nine items, runs `retro actions` and ends with `retro report check`; with `--dry-run` it prints the report and the issues it would open and writes and posts nothing. The agent never pushes to the default branch; the manager commits the report and the ledger with the pass's state update. Details of the commands: `docs/tools.md`.

## Limits

- At most 7 action items per retro.
- Items past the cap go to a Watched list inside the report, not to the ledger. The next retro may promote them.
- Each run of a retro is one pass at most, and a retro spans at most two passes. If it does not finish, it marks the report `status: unfinished` and the next pass resumes it. The pass that resumes it is the second pass. A retro that is still unfinished after two passes is closed as complete with what it has: it is marked `status: complete`, and a line under agenda item 9 says which agenda items are missing, so the gap is noted.

## Ledger

- A lesson counts once it is enforced: by a skill step, a guard rule, a tool check, an exam or a profile key.
- A lesson that stays prose for two retros becomes an action item.

## Privacy

- Reports, ledger entries and issues hold no secret, no personal data and no raw error text. Give the error class, the count and a link.
- In a public repository a vulnerability detail goes only to a private security advisory (#173), and the owner file and any issue say only that an advisory is waiting. A data-exposure action follows the same path. A private repository keeps the details in its private issue.
- An action filed in a public repository (Shashkist/factory) for a private client holds no name, link or detail from that client.
