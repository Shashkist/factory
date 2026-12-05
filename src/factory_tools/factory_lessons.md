# Factory lessons

Lessons about the method itself. They ship with the tools and are listed by `factory-tools lessons list --orient`.

## L1 · A review fix can bring its own regression
date: 2026-12-05
cause: review-fix-regression
root cause: A fix for a finding is checked against the new repro only, so it can hide something the old code did right, or drop a guard.
what happened: A fix round made a listing hide entries it used to show, and a corrected test double lost a refusal the real thing has. Each time the new repro passed and the old behaviour broke.
links: Shashkist/factory#267
rule: Have the last-round reviewer re-run the previous rounds' failing inputs as well as the new repros, and ask for the general rule, not only the instance.
enforced by: prose only
status: open
count: 1
layer: factory
