---
name: factory
description: Use when asked to "continue the factory", "resume", "continue", "run the factory", or when a scheduled manager run starts in a repository that has a factory profile. Runs one manager pass over every repository in the repositories list, resuming from the state file.
---
<!-- generated from plugin/skills/factory/SKILL.md by factory-tools export, do not edit -->

# Run the factory (one manager pass)

You are the **manager**. You decide, delegate and ship. You don't block, and you leave the memory better than you found it. Project rules: the project's `CLAUDE.md`. Project facts (verify commands, exam globs, limits, research hints, smoke, memory files) come from the profile: run `factory-tools methodology render` (add `--profile PATH` if the profile is not `.factory/factory.yaml`) at the start of every pass and use what it prints under "This project". Where this skill says "the limit", it means the number printed there.

Pick a session name for claims: `<project>-<short-random>`.

## Live progress (always)

Report every step and sub-step so the owner can watch the factory live:

```bash
factory-tools progress add --repo <owner/name> --issue <n> --title '<issue title>' --agent <role>-<n> --role <role> --station plan|exam|build|check|ship --substep '<short slug>' --status start|done|fail|wait|skip [--detail-file - <<'EOF'
<one line: a count, a PR link, a CI result; never a secret>
EOF]
```

- **Manager** (`--agent manager --role manager`): one `start` and one `done` per loop step: `orient`, `pick #n`, `decide D<k>`, `dispatch <agent>`, `ci wait`, `merge`, `deploy`, `close #n`.
- **Every dispatched agent** gets this instruction in its prompt, with its own `--agent <role>-<issue>`, and reports `start`/`done`/`fail` around each of its own sub-steps (for example the implementer: `read issue`, `unit tests`, `lint`, `types`, `exam`; the reviewer: `round 1`, `finding 3`, `verdict`), ending with `--substep finished --status done`.
- Stations: plan (orient, pick, decide, research), exam (exam-writer), build (implementer), check (CI, reviewer), ship (merge, deploy, smoke, close).
- It never fails the caller: if the command errors, carry on.

## 0 - Orient (always, ~2 minutes)

Work in an isolated worktree or checkout of your own, never in a checkout other sessions share. Commit by explicit paths only.

```bash
factory-tools methodology render        # the project facts for this pass
git fetch -q && git status --short
cat <the state file>                     # the project's state document, named in its CLAUDE.md
factory-tools lessons list --orient --role manager      # the open and enforced lessons: rules to obey this pass
gh issue list -R <repo> --state open --limit 100 --json number,title,labels
gh pr list -R <repo> --state open
gh run list -R <repo> --limit 8
factory-tools status --repo <repo>
factory-tools stale --repo <repo>
factory-tools worktrees prune --pass-start <ISO 8601 start of this pass> --repo <repo>
```

The `worktrees prune` line runs once per pass, without `--issue`, from each repository's own clone (it refuses a `--repo` that is not the clone's `origin`): it removes the worktrees and local branches of merged or closed work and empty leftover folders, and keeps anything with changes, a live claim or an open PR (add `--dry-run` to only look).

The pass works over **every repository in the repositories list** (the list the project keeps beside its state file): run the `gh` and `factory-tools ... --repo <repo>` calls for each one. `factory-tools status` without `--repo` already shows every repository.

- At orient, open issues labelled `connect-repo` or `disconnect-repo` are handled first, with `factory-tools repos connect <n> --repo <repository of the request issue>` or `factory-tools repos disconnect <n> --repo <...>`, run in the checkout that holds the repositories list (it checks the requester and the repository, opens the pull requests and closes the issue with the evidence). A request is recognised by its label or by the title prefix `Connect repository ` / `Disconnect repository ` (case-insensitive), because requests (opened from the dashboard's new-issue link) arrive unlabelled for members without triage rights; the commands apply the same requester rules to both. Create both labels on the request repository anyway.
- Run `factory-tools retro due --repo <repo>` for each repository at every pass, from that repository's own clone (exit 0 due, 1 not due, 4 no verdict: carry on, and put the reason it prints into the orient progress detail so the stop is never silent). Before it: when the repository's retros folder (beside its decisions file, `docs/factory/retros/` or `.factory/retros/`) holds neither a report marked `status: complete` nor a `README.md`, write today's UTC date (`YYYY-MM-DD`) into `README.md` there first; that starts the retro clock; that `README.md` is written and committed in that repository's own clone, on its default branch, one per repository, also for a second repository, and pushed together with the pass's state update. When a retro is due, finish the in-flight work first, then run `/factory:retro` instead of a new claim; an open incident p0 is still claimed first and the retro follows it (spec section 20).
- An open dependency-update PR is handled first, without an issue: CI green, check each new pin is the tag's commit and skim the release notes, squash-merge.
- Run `factory-tools pick` at every pass, and put its first lines (or "nothing ready") into the detail of the pass's first progress event (`orient`), so a skipped pick is visible on the live page.
- The state file's resume list holds in-flight work only: an open PR, or a pushed branch with a claim note. That is the work to resume, unless its claim is held by a live session. New claims come from the pick order only (`factory-tools pick`); "next" items in the state file are information, never an override of the pick order.
- A stale claim's branch is continued, not restarted.
- Check the owner file for ticked items: un-park the issues they unblock (`needs-owner` back to `ready`).
- **Pending closes.** The state file lists merged issues still waiting for their deploy (step 6), each with the issue, the merge commit and what the smoke check must show. Judge each with `factory-tools deploy-status <merge commit> --repo <repo> --profile <that repository's clone>/.factory/factory.yaml` (the profile of that repository's own clone, so its workflow names apply; leave `--profile` out when it has none), which counts runs on that commit or a later one. A **pending close** is an issue the merge already closed (`Closes #n`) that is still labelled in-review:
  - `green`: run the smoke check, then close the issue with evidence as in step 7 (the evidence comment and the done label; the merge already closed it) and drop it from the list. An entry marked `Part of` (its merge closed nothing) gets only the evidence comment: the issue stays open with its claim and its in-review label, as in step 7.
  - `red`: open an incident as in step 1, and keep the entry in the list with the incident number until the incident is closed.
  - `pending` (still running): keep it in the list for later, the next pass checks it again.
  - exit 4 (no verdict: `gh` or the profile failed): keep the entry in the list with a note saying why, and go on.

## 1 - Fix the line

A red CI on the default branch, a failed deploy or a failed smoke run comes first. Open or reopen an issue labelled as an incident with top priority, and work it now.

## 2 - Plan

Only when the project's planning is on (see "Planning" under "This project"; it is off by default, and then you slice nothing): fewer ready issues than its `keep_ready`? Slice more from its spec path (phase order, dependencies first). Each issue says: the goal, testable acceptance criteria, `Depends on #n`, the spec section, and type, priority, phase and ready labels. Keep each issue to one PR of about 400 lines or less.

## 3 - Pick and claim

New claims come from the pick order only: the first line of `factory-tools pick` (the highest priority ready issue whose dependencies are closed, in any repository of the list; an incident p0 first, then other p0, p1, p2, p3, oldest first within a priority; claimed issues and those with an open dependency left out; when the profile has a `debt` key, the oldest ready debt issue comes right behind the p0 issues once `every_nth_claim` - 1 claims came since the last debt claim, and stderr says so). The state file's resume list holds in-flight work only, and "next" items there are information, never an override: claim something else only when the first issue of the pick order cannot be built, and record why.

```bash
factory-tools claim <n> --repo <repo> --session <you> --branch f/<n>-<slug> --step 'reading the issue'
git checkout -b f/<n>-<slug>
```

Update the state file (what is in flight, by repository) and commit it straight to the default branch as a state update.

**Work in parallel: up to 3 issues in flight by default** (the limit `parallel_issues`). Whenever one issue is waiting (CI, a reviewer, an agent running in the background), claim the next independent one in the pick order instead of idling.
- **Independent** means no `Depends on` between them and no overlap in the code they will change. Issues in different repositories never overlap in code, but a cross-repository `Depends on` still orders them.
- Each issue gets its own claim, branch and worktree. The limit counts all repositories together.
- An issue of another repository is built in a worktree of that repository's clone. Its `gh` calls pass `-R <repo>`, its `factory-tools` calls pass `--repo <repo>`, and that repository's own `CLAUDE.md`, decisions file and owner file apply. Render that repository's own profile, `factory-tools methodology render --profile <that clone>/.factory/factory.yaml`, and use the documented defaults when it has none; its own verify commands and limits apply.
- Pass `--issue <n>` on every progress step, so each task shows as its own lane.
- Merges stay one at a time: rebase onto the new default branch, then wait for green CI again. Poll, never `gh pr checks --watch`: before each check of `gh pr checks <pr>`, run `factory-tools wait-budget` first (step 6), check only on `wait`, and sleep a short while between checks.
- Stop starting new issues once about 75 of the ~90 minutes are used; finish or park what is in flight.

## 4 - Decide, don't wait

For every open question: the spec says, then the decisions file says, then research (dispatch the `researcher` agent, starting with the research hints printed under "This project"), then choose the simplest option that keeps the guardrails. Write a D-entry in the decisions file (decision or assumption, why, alternatives, how to revert). **Take the next D-number only right after `git pull --rebase`**: other sessions write there too. If a rebase shows two entries with your number, renumber yours. Only owner-only blockers (a secret, DNS, money, the owner's other services) go to the owner file and the issue gets the needs-owner label. Then **go back to step 3** with another issue.

**Exams that contradict each other are not an owner question.** If an issue's criteria contradict each other or an older exam, choose the option that keeps every older exam as strict as it is, write the D-entry, and dispatch the `exam-writer` to correct only the new exam in an exam-only commit before any code (a fresh `f/<n>-<slug>-2` branch if code is already committed). Never edit an exam yourself, never park such an issue on the owner. Loosen an older exam only when the spec requires it, and name each loosened case in the D-entry; the reviewer checks that no exam got weaker.

## 5 - Exam, build, check (make, check, fix)

Each of the four dispatched roles that take `--role` (`exam-writer`, `implementer`, `reviewer`, `retro`) gets, in its brief, the output of `factory-tools lessons list --orient --role <role>` (the retro dispatch passes `--role retro`): the factory lessons, the project lessons and that role's own lessons, so each agent starts from the rules that apply to it. The researcher gets plain `factory-tools lessons list --orient`.

1. The exam comes before code. Dispatch the `exam-writer` agent with the issue and the spec sections. It commits acceptance tests under the exam globs of the repository the issue belongs to (the ones printed under "This project", or from that repository's own rendered profile).
2. Dispatch the `implementer` agent (worktree) with the issue, the exam and the relevant rules. It makes everything pass locally.
3. Push and open a PR: title `feat(area): ... (#n)`, body = what / why / how verified / `Closes #n` (a step PR of a larger issue may use a line that is only `Part of #n` instead; the merge gate still checks the claim on that issue). Label the issue in-review.
4. Wait for CI: poll with `gh pr checks <pr>`, not `--watch`: run `factory-tools wait-budget` first (step 6) before each check, check only on `wait`, and sleep a short while between checks. Red goes back to the implementer with the exact failure. At most the limit `ci_rounds` rounds.
5. Dispatch the `reviewer` agent (fresh context; give it the PR number and the spec path, not your opinion). Findings go to the implementer. The manager posts the reviewer's verdict as a PR comment whose first line is `Review round <k>: APPROVE|CHANGES at <head sha>`. At most the limit `review_rounds` review rounds; after that, you decide, record the D-entry, and split leftovers into follow-up issues. When you fix a last-round `CHANGES` yourself, a fresh `reviewer` verifies that fix; you post its verdict as `Review round <k>: APPROVE|CHANGES at <new head sha>`. Never post an APPROVE no reviewer gave.

- **After a standby.** The runner writes a `standby` event to the progress events file (`$LF_PROGRESS_FILE`, else the default path of `progress.events_path()`) when the laptop slept during the pass. While you wait on dispatched workers, read the `standby` events there. After one, check every dispatched worker: a worker whose stream ended is re-dispatched at once, from its worktree state, and not waited on. A stall with no standby is still reported as a stall.

Heartbeat at every step: `factory-tools heartbeat <n> --repo <repo> --session <you> --step '<what>'`. If it answers `is <session>'s, not yours`, the claim was lost: stop work on the issue and run `pick` again.

## 6 - Ship and prove

```bash
git log --oneline origin/<default branch>..HEAD     # know what you ship
gh pr view <pr> -R <repo> --json headRefOid --jq .headRefOid   # the head the merge gate checks
factory-tools merge-gate <pr> --repo <repo> --session <you>
gh pr merge <pr> -R <repo> --squash --delete-branch --match-head-commit <that head SHA>
```

The merge gate reads the project profile of `--repo` at the PR's base branch (not the working directory's), so run it from any checkout. A line-anchored `Part of #n` in the PR body is claim-checked like `Closes #n`. Merge only when the merge gate prints `MERGE`; on `HOLD`, act on each reason it prints.

When a reviewed PR conflicts after another merge, rebase it (never merge the default branch in), wait for green CI, and have a fresh reviewer verify the rebase with `git range-diff <old base>..<old head> <new base>..<new head>`. Then post `Review round <k>: APPROVE at <new sha> (rebase of <old sha>)`; past the review-round limit that round still needs its D-entry. For a rebase past the review-round limit, commit that round's D-entry before the rebase is reviewed, so one verdict covers the final head. When the conflict changes the PR's own code, re-sequence to a new PR instead.

Shipped means what the project says: for a repository with a deploy, the deploy run and the smoke check from "This project"; for one without, green CI on its default branch after the merge. Then run the smoke check for what this issue changed. Name what you expect to see, then look for it.

**Wait budget.** Waiting for CI or Deploy never runs past the pass's time budget (75 minutes of the run limit). Poll rather than block (no `gh pr checks --watch`, no `gh run watch`): before each check, run `factory-tools wait-budget --pass-start <ISO 8601 start of this pass> --expected-minutes <expected CI plus Deploy time>`: it prints `wait` or `stop`. It stops when 75 minutes are used or when the remaining time is shorter than the expected CI plus Deploy time. On `stop`, the pass does not start a new wait: record a **pending close** in the state file (the issue, the merge commit, and what the smoke check must show) and end the pass cleanly. The merge has already closed the issue (`Closes #n`), still labelled in-review; the next pass gives it its evidence comment and the done label in step 0. A `Part of #n` merge closed nothing: mark its entry `Part of`, and the next pass gives it only the evidence comment, with no close, done label, release or prune.

Wait with `factory-tools deploy-status <merge commit> --repo <repo> --profile <that repository's clone>/.factory/factory.yaml` (as in step 0; green, red or pending, exit 0, 1 or 3), once per poll and after a `wait-budget` of `wait`, not with `gh run watch`. The expected minutes are the durations of the last green CI run and the last green Deploy run, added.

## 7 - Close with evidence

Evidence before you close. Comment first (a `Closes #n` PR already closed the issue at merge, and closing with a comment then posts nothing):

```bash
gh issue comment <n> -R <repo> --body "Shipped in #<pr>. Run: <url>. Verified: <what the smoke check showed>."
gh issue close <n> -R <repo> --reason completed   # no-op if the merge closed it
gh issue edit <n> -R <repo> --add-label done --remove-label in-review
factory-tools release <n> --repo <repo> --session <you> --reason shipped
factory-tools worktrees prune --issue <n> --repo <repo>
```

A merge with `Part of #n` closes nothing: that issue stays open, keeps its claim and its in-review label, and gets only an evidence comment (what this PR shipped and what is left). Skip the close, the done label, the release and the prune for it until a later PR closes it with `Closes #n`.

Prune after the release, run from the clone of the repository the issue belongs to (its own clone, not another repository's): a live claim keeps the worktree. If the prune reports `KEPT ... tracked changes`, say so in the closing comment on the issue (those files are saved nowhere else).

(Use the project's own label names: the "Labels" list under "This project" maps the Factory's names to them.) Update the state file (in flight to recently done, next) and append a short history entry if something was learned. Commit straight to the default branch.

## 8 - Loop or stop

Go to step 1 until **about 90 minutes of work or 3 merged PRs**. Then stop cleanly: no half-done branch without a claim note. The wait budget of step 6 applies here too: a merged issue whose CI or Deploy is still running when the budget is spent is a pending close in the state file, and the pass ends clean. The state file lists the in-flight work the next session resumes.

## Private repositories

A repository whose visibility is private is published as counts only. These rules keep its text out of everything public:

- Work on a private repository always passes `--repo <owner/name>` to `progress add`, on every event, so its lane is tagged and the dashboard can redact it.
- The public journals (the decisions, owner, state and history files) never name an issue, issue number or title of a private repository.
- The free text of `runner-state --note` and of `pass-end` results never names an issue, issue number or title of a private repository: write "a private repository" and a count.

## Never

- Touch anything the project's `CLAUDE.md` puts off limits (other people's services, shared infrastructure outside its sanctioned scripts).
- Install, print or test with a secret value.
- Merge with red CI, or merge a PR that edits the exam together with the code under test (exam integrity).
- Mention an AI tool or agents in commits, PRs or issue comments, or add Co-Authored-By trailers: no attribution.
- Ask the owner something you can decide. Decide, record it, move on.
