---
name: design
description: Use when the user brings an idea or a brief for something to build and there is no `docs/design.md` yet, or asks to "design" a project. Turns it into `docs/design.md` before any issue is planned.
---
<!-- generated from plugin/skills/design/SKILL.md by factory-tools export, do not edit -->

# Design a project

`/factory:design` turns the user's idea or brief into one short document, `docs/design.md`, that the `plan` skill can slice into issues. Do the thinking yourself; the user only answers what you cannot decide.

## 1. Read what exists

Read the brief the user gave, `CLAUDE.md`, any existing `docs/design.md` (update it, do not start over) and the repository layout. Do not ask what the repository already answers.

## 2. Map the existing code

Do this when the repository already has code; for a new project or an empty repository, skip this step. Write `docs/code-map.md`, short and factual, from the files themselves: the components, the entry points, where the tests are and how to run them, and the build and the deploy. Read it before you ask anything, so you do not ask what the code answers; the design cites it as `[source: code map]`.

## 3. Ask only what changes what gets built

Ask a question only when two plausible answers would make you build different things (a platform, a data source, who the users are, a hard limit). Ask them together, once, each with your own proposed answer so the user can just say yes. Do not ask about names, style, wording or anything easy to change later: decide it.

## 4. Write `docs/design.md`

Keep `docs/design.md` to a page or two, with these parts:

- **Intent**: what this is and who it is for, as a few list items (each one a claim with its source tag).
- **Goals**: what must be true when it is done, each one checkable. Give each an id, `- R1: ...`, which `plan` cites.
- **Non-goals**: what it will not do, so nobody slices work for it.
- **Constraints**: language, platform, budget, deadlines, things that must not break.
- **The main pieces**: the components or areas, what each does and how they talk to each other. Name them so `plan` can slice by piece.

Every claim is a list item and ends with a source tag, `[source: X]`, where X is one of `user` (the user said it), `assumption` (you guessed it), `README`, `code map`, `spec §<n>` or `file <path>`. Cite the code map for what the existing code does. An untagged claim fails `factory-tools plan check`.

## 5. Confirm the assumptions

List every `assumption` (each claim tagged so) and ask the user to confirm or correct them, all together in one message, each with what you will do if they say yes. Apply the corrections to the design, and re-tag each assumption the user confirmed or corrected from `[source: assumption]` to `[source: user]`. Each assumption that stays unconfirmed (no answer) goes into `.factory/DECISIONS.md` (the profile's decisions file, `owner_files.decisions`), one entry each as the loop does: a number, the assumption, why, the alternatives, and how to revert it, marked revertible. Create the file if it is missing. Never invent a secret or account detail: if one is needed, write it as a step for the user.

## 6. Finish

Run `factory-tools plan check` and fix every untagged claim it lists. Show the user the design in a few lines with the assumptions that matter most, then commit `docs/design.md`, `docs/code-map.md` (if written) and the decisions file by explicit path. Next step: `/factory:plan`.
