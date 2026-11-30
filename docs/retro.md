# The retrospective

The factory reviews its own record on a fixed rhythm and turns the findings into issues. The design is in `docs/spec/2026-11-20-factory-product-design.md`, section 20.

## Cadence

- A retro is due after 15 closed issues or 3 days since the last one, whichever comes first.
- Change the numbers in the profile: `retro: {every_issues: 15, every_days: 3}`.
- A due retro replaces the next new claim of a pass. In-flight work finishes first.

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
3. Architecture drift.
4. Flaky tests.
5. Error triage.
6. Security review (#173).
7. Tech debt.
8. Docs and design drift.
9. Improvements to the factory itself.

## Outputs

- A report at `docs/factory/retros/<date>.md`.
- New or updated ledger entries.
- Action items as issues labelled `from:retro`. Each names its owner repository (this client or Shashkist/factory), a priority by rule (p0 blocks the loop or exposes data, p1 repeated in this period, p2 the rest) and a "verify by" metric that the next retro checks.

## Limits

- At most 7 action items per retro. The rest go to the ledger as watched.
- A retro is one pass at most.

## Privacy

Reports and issues in a public repository hold no secret, no personal data and no raw error text. Give the error class, the count and a link. A real vulnerability goes to a private advisory or an owner item, per #173, never to a public issue.
