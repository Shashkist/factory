---
name: design
description: Use when the user brings an idea or a brief for something to build and there is no `docs/design.md` yet, or asks to "design" a project. Turns it into `docs/design.md` before any issue is planned.
---
<!-- generated from plugin/skills/design/SKILL.md by factory-tools export, do not edit -->

# Design a project

`/factory:design` turns the user's idea or brief into one short document, `docs/design.md`, that the `plan` skill can slice into issues. Do the thinking yourself; the user only answers what you cannot decide.

## 1. Read what exists

Read the brief the user gave, `CLAUDE.md`, any existing `docs/design.md` (update it, do not start over) and the repository layout. Do not ask what the repository already answers.

## 2. Ask only what changes what gets built

Ask a question only when two plausible answers would make you build different things (a platform, a data source, who the users are, a hard limit). Ask them together, once, each with your own proposed answer so the user can just say yes. Do not ask about names, style, wording or anything easy to change later: decide it.

## 3. Write `docs/design.md`

Keep it to a page or two, with these parts:

- **Intent**: what this is and who it is for, in a few sentences.
- **Goals**: what must be true when it is done, each one checkable.
- **Non-goals**: what it will not do, so nobody slices work for it.
- **Constraints**: language, platform, budget, deadlines, things that must not break.
- **The main pieces**: the components or areas, what each does and how they talk to each other. Name them so `plan` can slice by piece.

## 4. Record every assumption

Each answer you guessed instead of asking goes into `.factory/DECISIONS.md` (the profile's decisions file, `owner_files.decisions`), one entry each, as the loop does: a number, the decision or assumption, why, the alternatives, and how to revert it. Create the file if it is missing. Never invent a secret or account detail: if one is needed, write it as a step for the user.

## 5. Finish

Show the user the design in a few lines with the assumptions that matter most, then commit `docs/design.md` and the decisions file by explicit path. Next step: `/factory:plan`.
