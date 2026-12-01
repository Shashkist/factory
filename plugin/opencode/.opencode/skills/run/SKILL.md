---
name: run
description: Use when asked to "run the factory now", "run one pass" or "run a pass now". Runs one manager pass right away, the same pass the scheduled runner starts, instead of waiting for the next tick.
---
<!-- generated from plugin/skills/run/SKILL.md by factory-tools export, do not edit -->

# Run one pass now

Run one manager pass now: load the `factory` skill (`factory:factory`) and follow it from the state file, exactly as a scheduled pass does. Do not start a second pass beside a running one: run `factory-tools runner status` first: when its second line says `pass running`, say so and stop.

The scheduled pass is `factory-tools runner once`; install the schedule with `factory-tools runner install` (`--agent opencode` on Linux for an OpenCode runner).
