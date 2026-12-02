---
name: plan
description: Use when `docs/design.md` exists and there are no ready issues, or the user asks to "plan" or "slice the design into issues". Creates the GitHub issues the factory loop can take, in dependency order.
---
<!-- generated from plugin/skills/plan/SKILL.md by factory-tools export, do not edit -->

# Plan the work into issues

`/factory:plan` reads `docs/design.md` and turns it into GitHub issues, each small enough for one pull request. If there is no design, run the `design` skill first.

## 1. Slice

Read `docs/design.md` and `CLAUDE.md`. Cut the work into slices that each:

- fit one PR of about 400 lines or less, tests included (if a slice is bigger, split it);
- have one goal and acceptance criteria a test can check;
- work on their own once their dependencies are merged.

Put the dependencies first: storage before the API on top of it, the walking skeleton before the features. Give each slice one priority (`p0` urgent, `p1` the core path, `p2` later, `p3` nice to have) and one type.

## 2. Write each issue from this template

```markdown issue-template
- [ ] Goal: one sentence on what exists after this issue that did not before.
- [ ] Acceptance criteria: a behaviour a test can check.
- [ ] Acceptance criteria: another behaviour a test can check.

Depends on #<n>, #<m> or none
```

Rules for the template:

- Exactly one `Depends on` line, at the start of its own line. List the issue numbers (`Depends on #12, #14`) or write `Depends on none`. `factory-tools pick` offers an issue only when every issue named there is closed.
- Replace that whole line; do not write "depends on" anywhere else in the body.
- No secrets, no personal data.

## 3. Create the issues in dependency order

Create the issues that depend on nothing first, so the `#n` numbers of the later ones exist when you write their `Depends on` line. Note each number as `gh` prints it.

```
gh issue create --title "Storage layer" --body-file body.md \
  --label status:ready --label priority:p1 --label type:feature
```

Those are the Factory's default label names (`status:ready`, `priority:p0` to `priority:p3`, `type:feature`, `type:bug`, `type:chore`). A profile's `labels` map renames them (see `docs/profile.md`): use the project's names when the profile has them. Create a label that does not exist yet with `gh label create` before using it.

## 4. Record assumptions

Every slicing choice you made without asking (an order, a split, a priority, a scope you left out) goes into `.factory/DECISIONS.md` (the profile's decisions file) as an assumption: what, why, alternatives, how to revert. Ask the user only about a gap in the design that changes what gets built.

## 5. Check

Run `factory-tools pick`. It should list the first slices, the ones without an open dependency, best priority first. If one is missing, check its labels and its `Depends on` line. Then tell the user how many issues you created and that the loop can start (`/factory:run`).
