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
**Goal.** One sentence on what exists after this issue that did not before.

**Acceptance criteria**
- [ ] A behaviour a test can check.
- [ ] Another behaviour a test can check.

Design: R<n>, R<m>

Depends on #<n>, #<m> or none
```

Rules for the template:

- Exactly one `Depends on` line, at the start of its own line. List the issue numbers (`Depends on #12, #14`) or write `Depends on none`. `factory-tools pick` offers an issue only when every issue named there is closed.
- Replace that whole line; do not write "depends on" anywhere else in the body.
- Exactly one `Design:` line, listing the ids (`R1`, `R2`) of the design requirements the issue covers. Every issue has one, and every requirement of `docs/design.md` is listed in at least one issue.
- No secrets, no personal data.

## 3. Create the issues in dependency order

Create the issues that depend on nothing first, so the `#n` numbers of the later ones exist when you write their `Depends on` line. Note each number as `gh` prints it and keep the list of the numbers you created in this run: step 5 checks exactly those.

Write the body from a heredoc on standard input, so no file is left in the repository:

```
gh issue create --title "Storage layer" --body-file - \
  --label status:ready --label priority:p1 --label type:feature <<'EOF'
**Goal.** ...
EOF
```

The default label names are `status:ready`, `priority:p0` to `priority:p3` and `type:feature`, `type:bug`, `type:incident` (`/factory:setup` creates `status:*`, `priority:p0` to `priority:p2`, `type:feature`, `type:bug` and `type:incident`). A profile's `labels` map renames them; its keys are `ready`, `p0`, `p1`, `p2`, `p3` and `incident` (see `docs/profile.md`): use the project's names when the profile has them. Create a label that does not exist yet (`priority:p3`, for one) with `gh label create` before using it.

## 4. Record assumptions

Every slicing choice you made without asking (an order, a split, a priority, a scope you left out) goes into `.factory/DECISIONS.md` (the profile's decisions file) as an assumption: what, why, alternatives, how to revert. Commit that file by explicit path (`git add .factory/DECISIONS.md`, never `git add -A`). Ask the user only about a gap in the design that changes what gets built.

## 5. Check

Check only the issues you created in this run, never every issue of the repository (older and closed issues cite no design section and are not yours to edit). Save them with an explicit `--limit`, since `gh issue list` stops at 30 otherwise: `gh issue list --state all --limit 1000 --json number,title,body --jq '[.[] | select(.number | IN(<n1>, <n2>))]' > <file outside the repository>`, with the numbers you noted, and run `factory-tools plan check --issues <file>`. It lists every requirement no created issue covers, every issue that cites none or whose `Design:` line is not exactly `Design: R<n>(, R<n>)*` (one line, no other text), every unknown id and every duplicate requirement in the design; fix each (edit the issue with `gh issue edit`, or create the missing one and add its number to the list) until it exits 0.

Run `factory-tools pick --repo <owner/name>`, with the name from `gh repo view --json nameWithOwner` (a repository set up by `/factory:setup` has no `docs/factory/repos.yaml`, so a bare `pick` exits 1 with `no repository: pass --repo owner/name`). It should list the first slices, the ones without an open dependency, best priority first. If one is missing, check its labels and its `Depends on` line. Then tell the user how many issues you created and that the loop can start (`/factory:run`).
