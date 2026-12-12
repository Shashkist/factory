# factory-tools: the commands

`factory-tools` is the command line of the `factory_tools` package. Every command also runs as `python -m factory_tools <command>`. No command reads, prints or stores a token value; `gh` and git use the credentials already on the machine.

## `factory-tools profile`

The project profile (`.factory/factory.yaml`); see [profile.md](profile.md).

```
factory-tools profile check
```

### `factory-tools profile check`

Validate a profile. The optional argument is the path (default `.factory/factory.yaml`). Prints `ok` and exits 0, or one `<key path>: <message>` line per problem and exits 1 (2 when the file cannot be read).

```
factory-tools profile check .factory/factory.yaml
```

## `factory-tools methodology`

### `factory-tools methodology render`

Print the manager skill's project section (verify commands with their cwd, exam globs, limits, planning, label map, research hints, smoke, protected paths, required checks, decisions and owner files) filled from the profile. `--profile PATH` (default `.factory/factory.yaml`). A key the profile leaves out prints its documented default from [profile.md](profile.md): exam `**/tests/acceptance/**`, ci_rounds 5, review_rounds 2, parallel_issues 3. A missing or invalid profile prints one `<profile path>: <key path>: <message>` line per problem and exits 2 (unreadable) or 1 (invalid), with no traceback.

```
factory-tools methodology render --profile .factory/factory.yaml
```

## `factory-tools claim`

Take an issue, or fail if someone live holds it. Takes the issue number and `--session NAME`.

Options: `--session` (this session's name), `--repo` (owner/name, when not this repository), `--branch` (required), `--worktree`, `--step`, `--steal` (take a held claim; needs `--reason`), `--reason`, `--stale-after` (minutes before a claim counts as quiet), `--agent` and `--host` (the runner identity written into the claim as `runner`; else the environment variables `FACTORY_RUNNER_AGENT` and `FACTORY_RUNNER_HOST`; defaults `claude` and `host-` plus 8 random hex characters, generated once and kept in the file `host-label` of `%LOCALAPPDATA%\factory-tools` (Windows) or `$XDG_CONFIG_HOME/factory-tools` (default `~/.config/factory-tools`); an unusable folder gives a fresh label for that run and a note on stderr; an empty or invalid file (not a label, not UTF-8) is replaced atomically (a temporary file in the same folder, then a rename) by a fresh label with one stderr line saying it was invalid and replaced, and the next run is silent; a valid file is never rewritten; the machine name is never used or written). The comment, `status` and `stale` show it as `<agent>@<host>` (`unknown` for a claim without `runner`); `heartbeat` keeps it. A `claim` always posts a new comment (a repeated `claim` by the same session edits its own live comment; a quiet own comment is not edited, a new one is posted); it never edits another session's comment and never reuses a released one. `--steal` posts a new comment with `stolen_from` and leaves the old one as it is; `status` and `stale` hide a claim only when a live claim with a higher comment id names its session in `stolen_from` (so a steal-back leaves exactly one holder). A claim with no comment id sorts last. A loser that cannot see its own comment reads once more and retracts by the id found; the host label file is created exclusively. After its write, `claim` reads the claims back: the live claim with the lowest comment id wins (the clock and the session name do not decide); a loser retracts only its own comment, prints `Stood down` naming the winner and exits 1. A write that lands after the other side's read-back is not seen until the next heartbeat, which says the claim is the other's and exits 1. `release` keeps `runner` and `stolen_from` in the released comment, so the claim it replaced stays hidden, and it retracts every older unreleased comment of the session (so does a claim that wins); a `heartbeat` after the release finds no claim. When no live claim of another session remains, `release` removes `status:in-progress`, and puts `status:ready` back only on an open issue whose only `status:` label was `status:in-progress` (a closed, parked or in-review issue, or one whose labels cannot be read, gets no `status:ready`). A plain `claim` over another session's quiet claim records `stolen_from` too.

```
factory-tools claim 12 --session lf-a1b2 --branch f/12-claims --step build
```

## `factory-tools heartbeat`

Say you are still here and what you are doing.

Options: `--session`, `--repo`, `--step`, `--worktree` (for the heartbeat hook; default the working directory), `--blocked` (waiting on someone off this machine; `stale` will not offer a steal), `--unblocked` (the wait is over).

Claim hooks (D165, D166): the hooks come from the profile in the `clone` of the repository's entry in the repositories list (an entry without clone, a missing folder or no profile means no hooks; the working directory's profile, or `--profile`, applies when the list has no entry). Hooks run with stdin, stdout and stderr closed; the 60 s timeout can be changed with the environment variable `LF_CLAIM_HOOK_TIMEOUT` (seconds, a float). When the profile has `claim_hooks` (see `docs/profile.md`), `claim` runs `claim_hooks.claim` after its own comment is posted and withdraws the claim (exit 1) if the hook fails; `heartbeat` and `release` run their hooks afterwards and only print `claim hook <name> failed: exit <n>` on stderr when one fails; `pick` runs `claim_hooks.status` per candidate and leaves out an issue that exits 1 or fails.

A heartbeat that answers `is <session>'s, not yours` means the claim was lost to another runner: stop work on the issue and run `pick` again.

```
factory-tools heartbeat 12 --session lf-a1b2 --step check
```

## `factory-tools release`

Hand the issue back.

Options: `--session`, `--repo`, `--reason`, `--force` (release a claim that is another session's).

```
factory-tools release 12 --session lf-a1b2 --reason merged
```

## `factory-tools status`

Who holds what, across repositories.

Options: `--json` (machine-readable rows), `--repo` (owner/name, repeatable: only these), `--repos-file` (a list file with `- repo: owner/name` lines), `--profile PATH` (label names, default `.factory/factory.yaml` of the working directory; a missing file means the defaults). Claims are read on the open issues labelled in-progress, in-review, needs-owner or blocked (profile `labels` keys `in-progress`, `in-review`, `needs-owner`, `blocked`; defaults `status:in-progress`, `status:in-review`, `status:needs-owner`, `status:blocked`) and on issues updated in the last 15 minutes (D109).

```
factory-tools status --repo Shashkist/factory --json
```

## `factory-tools stale`

Claims whose session has gone quiet, with the branch to continue from.

Options: `--older-than` (minutes of silence), `--repo` (repeatable), `--repos-file`, `--profile PATH` (as for `status`). It reads the same issues as `status`, so a quiet claim on a parked or in-review issue is named too.

```
factory-tools stale --older-than 60 --repo Shashkist/factory
```

## `factory-tools progress`

Live progress of the factory. The sub-commands below take their own options; the events file is `$LF_PROGRESS_FILE`, else `~/.lf-factory/progress.jsonl`. Nothing here fails the caller.

```
factory-tools progress add --issue 14 --agent implementer-14 --role implementer --station build --substep "unit tests" --status start
```

### `factory-tools progress add`

Record one sub-step. Required: `--agent`, `--role`, `--station`, `--substep`, `--status`. Optional: `--issue`, `--repo` (owner/name), `--title`, `--detail-file` (a file, or `-` for stdin).

```
factory-tools progress add --issue 14 --agent implementer-14 --role implementer --station build --substep lint --status done
```

### `factory-tools progress hook`

Record a Claude Code hook event read from stdin (allowlisted fields only). Does nothing unless `$LF_PROGRESS_FILE` is set.

```
factory-tools progress hook < hook-event.json
```

### `factory-tools progress pass-start`

Mark the start of a manager pass. Options: `--pass-no`, `--budget`.

```
factory-tools progress pass-start --pass-no 3 --budget 40
```

### `factory-tools progress pass-end`

Mark the end of a manager pass. Option: `--result` (default `done`).

```
factory-tools progress pass-end --result done
```

### `factory-tools progress runner-state`

Set the runner state. Options: `--state` (required: `idle`, `paused`, `budget` or `running`), `--note`.

```
factory-tools progress runner-state --state idle --note "nothing ready"
```

### `factory-tools progress render`

Build the public live view from the events. Option: `--out` (required, the output file).

```
factory-tools progress render --out live.json
```

The repository list of every `progress` command (lanes, default repository, privacy) is found as `claims` finds it: `$LF_REPOS_FILE`, else `docs/factory/repos.yaml` of the working directory, and the built-in pair (Learning Factory and factory) only when neither exists. A named or present file that is unusable also gives the built-in pair, with one line on stderr.

When `$LF_REPOS_FILE` marks a repository private (any `visibility` other than `public`; no key is public), the issue titles, step details and agent names of its events are left out of the output (agents show as `private-1`, `private-2`), and their substep text becomes `private` (only `finished` is kept). Crew nodes carry no repository, so their titles and labels are blanked for every node unless the repositories list (`$LF_REPOS_FILE`, else `docs/factory/repos.yaml` in the working directory) was read and marks nothing private: no list at all, or a named but missing, oversized or unparsable one, blanks them too (a publisher started outside the checkout cannot see the list the claims read, so set `$LF_REPOS_FILE` there). An empty `visibility:` is not public. Type, state, tool and times stay. With no `default: true` entry in the list, a step saved with no repository is treated as private, and so is such a step when the list is named or present but unusable at render time (oversized, unparsable, not a list, a named file that is missing); with no list at all the built-in pair applies (set `$LF_REPOS_FILE` for a publisher outside the checkout).

Privacy has one source, the one the dashboard uses: `progress render` asks `gh repo view <name> --json visibility` once per listed repository name per render (a name the list marks private is not asked; `progress add` never asks). The check fails closed (a failed call, output that is not JSON, a `visibility` that is not a clear `PUBLIC`, and any answer that is not a JSON object or exactly `[]` all mean private). A repository that is private by the list or by the answer, the stricter side, gets the step redaction above, and any private answer also blanks every crew title and label. A JSON object without a `visibility` key, and `[]`, leave the list in charge.

The view also carries a public `source` object, `{"agent", "host"}`, the runner identity of the claims: `FACTORY_RUNNER_AGENT` else `claude`, `FACTORY_RUNNER_HOST` else the random `host-<8 hex>` label kept in the local config folder (empty means unset). A value outside `[A-Za-z0-9._-]{1,32}` becomes `unknown`. A runner that publishes a second lane may also set `FACTORY_RUNNER_REPO` (`owner/name`, owner up to 39 and name up to 100 characters; the repository it works on) on the publish command only, `FACTORY_RUNNER_REPO=<owner>/<name> factory-tools progress publish ...`, not in the whole runner environment: a valid value adds `repo` to `source`, and the page labels that runner's issues of the default repository (`repo` empty) with it; any other value is left out. The runner install does not write these variables; set `FACTORY_RUNNER_AGENT` and `FACTORY_RUNNER_HOST` in the runner's environment. The schema number stays 1.

### `factory-tools progress publish`

Push the rendered live view with a key that can write only that file. Options: `--key` (required, the key file), `--host` (required), `--force`, `--min-age` (seconds since the last push).

`progress publish` renders first, so it asks the visibility question too (`gh repo view <name> --json visibility`, once per listed name per render, before the `--min-age` check), with the same fail-closed rule as `progress render`; each `gh` call times out after 10 seconds.

```
factory-tools progress publish --key KEYFILE --host root@HOST --min-age 30
```

The page reads `live.json` as the first lane, headed from its `source`. It also reads an optional `feeds.json` beside it: a plain JSON list of file names that match `^live-[a-z0-9-]{1,24}\.json$` (duplicates and anything else ignored, at most 4). Each valid feed is polled like `live.json` and shown as its own lane headed `<agent> @ <host>`; a missing or failing feed hides nothing else. All feed values are shown as text. The owner's steps for a second runner are item O3 in `docs/factory/OWNER.md`.

## `factory-tools ci-paths`

CI path rules: which commits are docs-only and which pull requests need the heavy jobs. Runs as `python -m factory_tools.pipeline.paths` and as a plain file with the same arguments. Prints `true` or `false`; fails loudly on an unknown revision.

```
factory-tools ci-paths deploys TAG HEAD
```

### `factory-tools ci-paths deploys`

`true` when a green CI for `<tag>` may deploy: the tag is on `<head>` (main) and only docs changed since.

```
factory-tools ci-paths deploys v1.2.0 origin/main
```

### `factory-tools ci-paths heavy`

`true` when the pull request (`<base>...<head>`) touches a heavy path; both sides of a rename count (a heavy file moved to a light path is heavy).

```
factory-tools ci-paths heavy origin/main HEAD
```

## `factory-tools incident-gate`

Decide whether a failed workflow run should raise an incident. Prints `raise` or `skip`: a single failed scheduled `Factory dashboard` run is noise and raises only when the previous scheduled run failed too; everything else raises. Runs as `python -m factory_tools.pipeline.incident_gate` and as a plain file.

Options: `--workflow` (required, the workflow name), `--event` (required, the triggering event), `--previous` (the previous run's conclusion; default empty).

```
factory-tools incident-gate --workflow "Factory dashboard" --event schedule --previous failure
```

## Reusable incident workflow

`.github/workflows/incident.yml` opens (or comments on) the issue `Incident: <workflow> failed`, labelled `type:incident`, `priority:p0`, `status:ready`, in the repository whose workflow failed. Here it runs on `workflow_run` of `CI` (a red push to `main`). A client repository calls it with `uses: Shashkist/factory/.github/workflows/incident.yml@<commit-sha>` from a job triggered by `workflow_run` and passes three inputs: `workflow-name` (the watched CI workflow, used in the title), `run-url` (the failed run) and `conclusion` (only `failure`, `timed_out` and `startup_failure` raise an incident). The calling job must grant `permissions: issues: write` (and `contents: read`), and the three labels must exist in the caller. The caller chooses which runs to send (branch, event).

The incident tool is fetched from the Factory at the pinned commit of the workflow into its own path, never from the caller's tree, and runs with the caller's `GITHUB_TOKEN` and `GH_REPO` set to the caller's repository. If the fetch or the tool fails, a plain `gh issue create` still files the incident.

## `factory-tools unpark`

Hand a parked issue back (D109): `factory-tools unpark <n> --session <s> [--repo owner/name] [--profile PATH] [--force]`. The issue must carry the needs-owner or blocked label, else exit 1 with `not parked` and nothing is written. Every unreleased claim is released first (the comment and the output say `un-parked; continue branch <branch>`, or `(no branch recorded)`), then the parked labels are removed and the ready label added; other labels are left alone. Another session's fresh claim is refused (exit 1, the holder named, nothing written) unless `--force`; with no claim it only relabels and says `no claim`. The branch stays reserved: a later `claim` of another branch is refused, naming the branch, unless `--steal --reason`; an ordinary `release` reserves nothing.

```
factory-tools unpark 9 --session lf-a1b2 --repo owner/name
```

## `factory-tools merge-gate`

Decide whether a pull request may merge, from facts only, read-only. Prints `MERGE` (exit 0) or one `HOLD: <reason>` line per reason (exit 1). Takes the PR number, `--session NAME` and, when not this repository, `--repo owner/name`; `--author LOGIN` is who may give the review verdict (default: the PR author); `--exam-gate NAME` renames the exam gate check (default `acceptance / gate`, exact name); `--workflows-repo owner/name` is the repository whose pinned `junit-gate.yml` and `exam-integrity.yml` must back the exam checks (default `Shashkist/factory`); `--exam-paths GLOB...` and `--ci-paths GLOB...` (repeatable, values split on white space, as in `exam_integrity`) replace the exam and CI-surface rules for nested layouts, and when either is given a PR that changes the exam together with the CI surface also holds (D34); `--decisions PATH` is the file the D-entries are read from (any path, inside or outside the repository; default: the repository path of the decisions file in the current directory; a missing file has no D-entries) that lets a PR past the review-round limit (D36). The repository path of the decisions file is another thing: it is `owner_files.decisions` of the project profile at the PR's base branch (never the head's), `.factory/DECISIONS.md` when that profile leaves it out and `docs/factory/DECISIONS.md` when the base has no profile or it cannot be read, normalised once to a repository-relative POSIX path (`./` segments, `x/../` and backslashes removed). A commit that touches only that path is decisions-only (it neither counts as a CI round nor breaks the verdict coverage of D98), whatever `--decisions` says (D131, #294). Each commit of the PR is fetched once per gate run and classified once (its file names with previous names, exam-only, decisions-only); the verdict coverage and the CI round count share that result, and a read error is kept as an error. A merge commit is never decisions-only, and neither is a commit whose parent is not the commit before it in the PR's list, a commit answer with no `parents` key, an empty commit or a rename into the file; each of them stops the coverage walk. `--profile PATH` is the project profile to read instead of the default, which is the `.factory/factory.yaml` of `--repo` (else the checkout's repository) at the PR's base branch, read with `gh api repos/<repo>/contents/.factory/factory.yaml?ref=<base>` (D83; the working directory's file is never read; not found means no rule, any other failure holds, and so does a missing or broken `--profile` file): with its `heavy_check` key set, a PR that changes a workflow file holds unless every leg of that check concluded SUCCESS, and a profile that cannot be read holds the PR (#190). A leg of the heavy check (its name, or that name plus ` (` and a leg) counts only when it comes from the workflow named by the profile's `ship.ci` (default `CI`; #223, D120): the gate lists `.github/workflows/` at the base branch and reads each file to find those whose `name:` equals `ship.ci`; a leg with a details URL must be a run of one of those files at the PR head (read with `gh api repos/<repo>/actions/runs/<id>`), and a run that cannot be read holds. A commit status never counts, and a same-named check of another workflow stays in the every-check-passes rule: it never satisfies the heavy rule, and a HOLD line names the workflow it came from. A leg is also bound to its Actions job (`gh api repos/<repo>/actions/jobs/<id>`: the job's run, head, name and conclusion must match the leg's, else it holds), a same-named check whose details URL is not an Actions job is foreign, and a run of the `ship.ci` file at another head is named as such in the HOLD line (#365).

It holds unless: every check passed, `exam-integrity` succeeded and the exam gate check concluded SUCCESS (skipped, neutral, missing or any other conclusion holds, with a reason naming it; other checks may be neutral or skipped); the latest `Review round <k>: APPROVE at <sha>` verdict is for the current head and the review round is at most 2, or, past the limit (D36), every round above it has a D-entry (a `## D<n>` section of the decision log with a line that starts with `Decides: #<n> round <k>`, `<n>` the PR or an issue it closes; prose elsewhere counts for nothing; the issues it closes are the `closingIssuesReferences` and the `Closes #n` lines, and a `Closes owner/name#n` line with this repository counts while another repository's does not, as the reference is read by repository and number), every verdict from round 2 up to the latest is a CHANGES verdict, round numbers past the limit strictly increase, and the latest verdict is APPROVE at the head (D38 amendment 1) (the gate then prints one `D<n> decides round <k>` line per matched entry before `MERGE`; otherwise `HOLD:` names each undecided round); at most 5 commits changed code; no commit changes `tests/acceptance/` together with code; the PR is not cross-repository; and the session holds the claim on every issue the PR closes. A line that is only `Part of #n` (spaces around it allowed, any case, one number) counts like `Closes #n` for this claim check, so a step PR of a larger issue may use it; it counts only on its own line (up to three leading spaces, plain spaces between the words, nothing else on the line), so not inside a sentence, a blockquote or list line, indented code (four spaces or a tab), a fenced block (backtick or tilde, CommonMark closing rules, an unclosed fence runs to the end) or an HTML comment; nothing is stripped inside a line, so a code span never creates a match. The form qualified with the PR's own repository (`Part of owner/name#n`) counts, another repository's does not. `Part of` never decides a review round: the `Decides: #<n> round <k>` references stay the PR number and the issues it closes with `Closes`. A `Part of` merge leaves the issue open (the manager skill gives it only an evidence comment).

The exam gate check and every `<caller> / exam-integrity` check count as SUCCESS only when they come from the pinned reusable workflows (D29), otherwise one `HOLD:` line names the check and the failed condition:

1. it is a check run, never a commit status (a bare `exam-integrity` has no caller part and never counts);
2. its details URL is a job of a workflow run of the PR's repository (`https://github.com/<repo>/actions/runs/<id>/job/<id>`) whose `path` is `.github/workflows/ci.yml` and whose `head_sha` is the PR head;
3. the run's `referenced_workflows` lists `<workflows repo>/.github/workflows/junit-gate.yml@<sha>` (respectively `exam-integrity.yml`) with a `sha` on the workflows repository's `main` (`compare/main...<sha>` is `behind` or `identical`);
4. the head's `ci.yml` has exactly one job shown (its `name:`, else its id) under the part of the check name before ` / `, its `uses:` is exactly that referenced `path@sha`, and no job is shown under the full check name; a `uses:` that is not a string holds. The file is read in its raw form and refused when a YAML key repeats.

The line names the first failed condition in this order. Because GitHub evaluates expressions in a job's `name:` and shows a job that calls a local workflow as `<caller> / <called job>`, the file itself also holds, with one line per job, when a job's `name:` contains `${{` or a job's shown name contains ` / ` (D29 amendment 1).

Two more rules (D109). Only the newest run of a check is judged: check runs are grouped by workflow and name, commit statuses by `context`, and the run with the greatest `startedAt` (else `completedAt`) decides; runs that cannot be put in order (equal, missing, unreadable or null timestamps; gh's null time `0001-01-01T00:00:00Z` is a missing time) are all judged, and the check holds with `<name> has runs that cannot be put in order` when their results differ (amendment 1: unordered runs with the same result do not hold on their own). A run that has not completed is never dropped as older. A name that the head's `ci.yml` expands into k matrix legs keeps its k newest completed runs, so green legs with distinct start times merge, and a leg whose newest run failed still holds. A newer skipped or neutral run does not hide an older failure of the same check: all its runs are judged and the failure holds. `unpark` names and releases only claims that no later claim replaced (a take-over): after a take-over the branch of the newest claim is named and stays reserved, even though that claim was released in the ordinary way, so a claim on another branch is refused unless `--steal --reason`; the replaced claim is released without being named. The PR's real commit count is read with `gh api repos/<owner>/<repo>/pulls/<n>` (field `commits`); more commits than `pr view` lists (it lists at most 100), or a count that cannot be read, holds with a `HOLD:` line naming the count. Every commit's files are read with `gh api --paginate`; a commit whose files, on any page, cannot be read (the call fails, the answer is empty, a page is not a JSON object, a page has no `files` list (only an explicit `"files": []` is a commit with no files), a file entry is malformed (its `filename` is not a string with a non-blank character, or it has a `previous_filename` that is not such a string), the parents are malformed (present but not a list of objects; an empty list is allowed), or 3000 or more files are listed, because a full list cannot be told apart from a cut one; D116) holds with `commit <short sha> files cannot be read: <cause>`, and such a commit never counts as decisions-only (#222).

The gate reads each run, the head's `ci.yml` and each compare once per PR. Without `--repo` the run is read both in the checkout's repository and under the repository its URL names; run ids are unique on GitHub, so both succeed only when the URL names the PR's repository.

Rebase marker (D95): an APPROVE verdict may end with ` (rebase of <sha>)` (exactly one space before the parenthesis, 7 to 40 hex digits, nothing after the `)`): `Review round <k>: APPROVE at <new sha> (rebase of <old sha>)`. A marker on a CHANGES verdict, or a malformed marker, makes the line no verdict. Past the limit, an APPROVE followed by an APPROVE whose marker names the same commit (one sha a prefix of the other) is not held as `was not a CHANGES verdict, more followed`; two APPROVEs of the same round, both with a marker naming the same base, the second at a later commit of the PR, are one re-approved verdict (not `not strictly after it` either; a third verdict of that round still holds). An APPROVE at commit X also counts for a head whose only later commits (by position in the PR's commit list) change only the decisions file (#291); every other rule above is unchanged.
D141 (#295) completes the same-base re-approval of D98: when neither sha of a same-round, same-base APPROVE pair is in the commit list (a later rebase replaced both), the pair still counts as one re-approval if the second APPROVE was posted after the first and the very next verdict is an APPROVE whose rebase marker names the second sha. With one sha still listed, the D98 position rule is unchanged.

D159 (#449) amends D141: the gate never ties the shas of a re-approval pair to the PR's commits. The reviewer's `git range-diff`, named in the verdict comment (D95 rule 3), ties the second sha to the old head. The gate adds two rules: the pair's two shas must differ (neither a prefix of the other), listed or not, and both verdicts must come from one PR (two replaced PRs' verdicts, or a replaced PR's verdict (D134) and this PR's, never form a pair). A D95 re-approval across rounds may cross a replaced PR (D99), but its two shas must differ too: an APPROVE whose rebase marker names its own sha (or a prefix of it) re-approves nothing. A refused pair prints the repeated-round lines (`review round <k> was not a CHANGES verdict, more followed` and `review round <k> follows round <k>, not strictly after it`).

Replaced PRs (D134, amends D38 amendment 2): a PR body line that is only `Replaces #<n>` (the same line rules as `Part of #n`: up to three leading spaces, any case, one number, nothing else; not in fenced or indented code, an HTML comment, a quote or a list item; one or more lines) names a PR whose verdicts count as earlier rounds, so a PR rebuilt on a new branch can pass a past-limit round without copying verdicts. The named PR counts only when it is of this repository, closed, not merged, and closes the same issue. The verdicts of the counted PRs (by the author only), ordered by those PRs' `createdAt`, each PR's in posting order, come before this PR's own, and the rules above apply to the combined list; the latest APPROVE must still be this PR's, at its head. A `Decides:` line naming only a replaced PR decides nothing. Only a counted `Replaces` line names a PR for the rule below; any other `Replaces` reference (open, merged, another repository, another issue) is ignored: the gate prints one line naming it and why, on HOLD as well as before `MERGE`, and it is not a HOLD reason. A replaced PR that cannot be read (the call failed, or the answer is malformed: no `state`, `comments` not a list, a comment or its author or body of the wrong type, a verdict with no readable `createdAt`) holds, naming its number, only when this PR's own verdicts are past the review-round limit (any own verdict labelled above the limit); within the limit it adds no reason and prints no line (D134 amendment 1). Issues are compared by repository and number (a reference with no repository is this repository's), and a PR named twice is read once. The `Replaces` lines of a replaced PR are not followed, so every replaced PR must be named in this PR's body. D151 (#427): a replaced PR's verdicts count only up to its `closedAt` (a verdict posted exactly then counts, a `closedAt` that is missing or not an ISO 8601 time makes the replaced PR unreadable, D154); each later verdict is reported on its own line and does not count. Past the limit, every closed, unmerged PR that closes the same issue must be named by a `Replaces` line, or the gate holds naming it. The gate also holds when that list of closed PRs cannot be read: the call failed, the answer is malformed, or the list is cut off at the limit of 1000 rows.
Without a `Replaces` line nothing changes and no other PR is read.

Heavy job change (D146, #360): when the profile names a `heavy_check`, the gate reads the `ship.ci` workflow file at the base branch and at the PR head and holds with `the PR changes the <heavy> job in <path>; a decision line "Heavy job: #<pr>" must name it` when, compared as parsed YAML (formatting and comments do not count): a heavy job of the base file (shown name is the heavy check or starts with it plus ` (`) or a job it needs, directly or through other jobs, differs at the head or is missing; a head job that is new or differs from the base job of the same id (an existing job renamed, say) is, or may be, the heavy check (its name is it, or an expression that no matrix expands to other names, in whichever file is `ship.ci`); or a workflow-level `env`, `defaults`, `permissions` or `concurrency` differs (absent equals absent). Job names are compared after white space is normalised (stripped, inner runs as one space), and a name that is empty after that is shown as the job id (D146 amendments 6 and 7); scalars are compared by their YAML source form as well as their value, so `true` to `yes` or `"true"`, or `30` to `0x1e`, is a change. Both copies are parsed with one loader, so an unchanged file never holds. A file that cannot be read, is not a mapping or has a duplicate key holds too. The hold lifts only for a line that starts with `Heavy job: #<pr>` followed by a space, a period or the end of the line, anywhere in the `--decisions` file (whole-file reading, not only inside D-entries; a file that is not UTF-8 counts as unreadable and the hold stays). The manager writes it on the default branch after a reviewer read the change, never in the PR itself; run the gate from the default branch. It lifts only this hold, not the older exam-check holds. Not covered: a local action, reusable workflow or repository script the heavy job runs (repository code, the reviewer's job).

CI rounds (D89): a round is a run of the CI workflow (`ship.ci` of the profile at the PR's base branch, the same profile the heavy-check rule reads, with `--profile` winning; default `CI`; the working directory's profile is not read) on a distinct head SHA of the PR's branch, read with `gh api --paginate "repos/<owner>/<repo>/actions/runs?branch=<headRefName>&per_page=100"`. Re-runs of one SHA are one round. A run on an exam-only commit (the default exam globs `tests/acceptance/**`, or `--exam-paths`) never counts, and a run counts only when the commits since the previous run include one that is neither exam-only nor decisions-only (it touches only the repository path of the decisions file, from the base profile's `owner_files.decisions`, D131). More than 5 rounds holds with `ci round N is over the limit of 5`; runs that cannot be read, an answer that is not a runs listing, or a PR with no head branch hold with `ci rounds cannot be read: <cause>`.

CI rounds, follow-ups (D89 amendment 1): when no run of the CI workflow carries the PR's head SHA, or the runs answer holds no page (empty), the gate holds with `ci rounds cannot be read` instead of counting 0 rounds. D131 (#294) amends the rest of this amendment: the repository path that makes a commit decisions-only comes from the base profile (see above), normalised once, and the CI round counter and the D98 verdict coverage use the same path. `--decisions` only names the file the D-entries are read from, so a `--decisions` path outside the working directory (another worktree, for example) no longer turns a decisions-only commit into a round. Runs on SHAs that are no longer in the PR's commit list (after a force-push) are not counted.

```
factory-tools merge-gate 9 --repo owner/name --session lf-a1b2
```

## Reusable workflow `exam-integrity.yml`

Called from a client's pull-request CI with `uses: Shashkist/factory/.github/workflows/exam-integrity.yml@<commit-sha>`. It refuses a PR in which one commit changes the exam together with code, the exam changes after code, or the PR changes the exam together with the CI surface. The judge is `python -m factory_tools.ci.exam_integrity <base> <head> [--bootstrap] [--exam-paths GLOB ...] [--ci-paths GLOB ...]`, standard library only, also runnable as a plain file.

Inputs (all strings, all optional):

- `base-ref`: the base branch; empty means the base of the calling PR.
- `exam-paths`: globs naming the exam files, replacing the default (top-level `tests/` except `tests/unit/`, plus pytest configuration files outside `tests/unit/`). For a nested layout: `labs/*/tests/acceptance/**`.
- `ci-paths`: globs naming the CI surface, replacing the default (`src/factory_tools/ci/` and `.github/workflows/ci.yml`). A client lists its own workflow and scripts here, for example `.github/workflows/lf-ci.yml`.

Several globs go in one string, separated by whitespace or newlines (a YAML `|` block with one glob per line). They are split without shell expansion, so a glob is never matched against the runner's files. Globs are fnmatch style against the repo-relative path, and `*` and `**` both match across `/`. Empty inputs mean the defaults, exactly as before.

Each input reaches the judge as one argument and is split on whitespace there, so an input can never become a flag. Globs are normalised: a leading `./` is dropped and a trailing `/` means `<dir>/**` (`tests/acceptance/` is `tests/acceptance/**`; a bare `tests/acceptance` matches only a file of that name). The pytest configuration files (`conftest.py`, `pytest.ini`, `.pytest.ini`, `tox.ini`, `setup.cfg`) outside a `tests/unit/` path always count as exam, whatever `exam-paths` says (with the defaults only the top-level `tests/unit/` is exempt; with `exam-paths` any `tests/unit/` folder is, so the client's exam command must not collect a unit folder, or `exam-paths` must name that folder's `conftest.py`). `*.pth` files, `sitecustomize`/`usercustomize` modules (`.py`, `.pyw`, `.pyc`, `.pyd`, `.so`, with any cache or ABI tag in between, so `__pycache__/sitecustomize.cpython-312.pyc` too), a bare `sitecustomize` or `usercustomize` entry (a symlink to a package) and anything under a `sitecustomize/` or `usercustomize/` directory, at any path, always count as exam too. The "top-level `tests/` is never code" exception applies only with the default exam rules.

The caller workflow's inputs come from the PR's own tree, so a PR can edit `exam-paths` or `ci-paths` in the caller workflow itself. A client should therefore list its caller workflow in `ci-paths` (it then counts as a reviewed path: a PR cannot change it together with the exam) and have it reviewed like any CI file.

```
exam-integrity:
  uses: Shashkist/factory/.github/workflows/exam-integrity.yml@<commit-sha>
  with:
    exam-paths: "labs/*/tests/acceptance/**"
    ci-paths: |
      .github/workflows/lf-ci.yml
      ci/**
```

## `factory-tools worktrees`

The local worktrees and branches of finished work.

```
factory-tools worktrees prune
```

### `factory-tools worktrees prune`

Remove the worktrees, and their local branches, whose work is finished: the PR merged and nothing was committed after the merge, or the PR closed and the branch tip is on the server; a subagent worktree (`.claude/worktrees/agent-*`) idle longer than 90 minutes and older than this pass whose tip is on a remote branch; empty leftover folders under `.claude/worktrees/`. A worktree that holds another worktree or any `.git` file or folder below its top level is kept, with the nested path named. Anything with tracked changes, a live claim, an open PR, no PR, a lock, or an unreadable `git status` is kept. Untracked and ignored top-level names are printed before a worktree is removed. The main worktree and the one the command runs from are never touched. A folder the OS reports busy is skipped, never forced. `gh` is only read.

One line per worktree or folder: `<STATUS> <path> <reason>`, STATUS `REMOVED`, `KEPT` or `SKIPPED`. Exit 0 whenever the command could do its job. Run it from the clone of the repository named by `--repo`: when `origin` is a GitHub URL naming another repository it exits 2 with both names and removes nothing, also under `--dry-run`. A local-path `origin` is accepted.

Options: `--dry-run` (print the same lines, change nothing), `--issue` (only the worktree of `f/<n>-...`, no leftover sweep), `--pass-start` (ISO 8601 start of this pass; subagent worktrees are kept without it), `--repo` (owner/name `gh` is aimed at).

```
factory-tools worktrees prune --pass-start 2026-11-25T08:00:00Z --repo owner/name --dry-run
```

## `factory-tools deploy-status`

Has a commit shipped. Prints `green`, `red` or `pending` on the first line (then one line per workflow). Read-only. The workflows come from the `ship` key of the profile: the CI workflow (default `CI`) and optionally a Deploy workflow (default none: CI alone decides). Runs are looked up per workflow on the default branch of the repository named by `--repo`, newest first, page by page, up to 10 pages of 100 (the scan stops after 10 pages of 100, and at the first run of an older commit). Only runs whose head repository is the asked repository count, so a fork's runs are ignored, and pull request runs are ignored. The newest completed run that is on the commit or a later commit of the default branch decides (cancelled and skipped runs prove nothing); a Deploy run of a later commit counts only if it was created at or after the completion of the CI run that made the commit green, and a `workflow_run` Deploy counts only if the newest CI run created before it is at the commit or a later one and had completed green by the Deploy's creation (when no CI run was created for the Deploy's head, the newest CI run created before the Deploy stands in for it; a Deploy skipped as stale by the freshness check proves nothing; a Deploy whose gate step ended `success` without deploying, for example because the server values are missing, still counts as green; a Deploy also has to be fresh: a Deploy titled `Deploy <full sha>` is decided by its title alone, which must name a commit at or after the head of the newest CI run created before the Deploy (D123), and an untitled one needs the CI run that completed last by its creation to be the newest CI run created for its head, so a stale rerun of an older commit's CI, whose Deploy carries the head of main, does not count; a Deploy that does not count is skipped and the next older one decides, see D91). The workflow list is read 100 to a page; a configured workflow that is not found answers exit 4 (`workflow <name> not found`). Red if any workflow is red, green if all are green, else pending. A `workflow_dispatch` Deploy whose run title is `Deploy <sha>` (7 to 40 hex characters) counts only when the named commit is the asked commit or a descendant of it; one naming an older, diverged or unknown commit (failed compare) stops the scan with pending, so a manual rollback does not make main's head green even over an older green Deploy; a dispatch Deploy whose title names no commit counts by its head as before, and dispatch inputs are not read (D94). One rule closes the gaps of that one (D94 amendments 2 and 3, #275): a green Deploy D of the asked commit decides only when no rival exists. A rival is a Deploy run R, other than D, that (a) may have deployed a commit that is neither the asked commit nor a descendant of it, and (b) is unfinished (queued, waiting, in progress), or last started after D started, or ended after D ended. For (a), the commit R may have deployed is the commit named by the title of a dispatch titled `Deploy <sha>`, and otherwise its `head_sha`, judged with the same compare call (a failed compare counts as not a descendant). A rival gives pending whatever its conclusion (success, failure, cancelled; a skipped run deployed nothing): a failed or cancelled run may have deployed part of the older commit. Runs start and end by `run_started_at` (else `updated_at`) and `updated_at`, not `created_at`, so a re-run of an older Deploy or rollback after D began is a rival, while a re-run of D, a run of the asked commit or a descendant, and a run that started and ended before D are not. The runs read are every run of the Deploy workflow on the default branch (pull request runs ignored) and every `workflow_dispatch` run from any branch (one more `gh api` call, filtered by event); other events on other branches are ignored. Limits: each listing is read up to 10 pages of 100 (GitHub lists at most 1000 runs for a filtered listing), so a re-run of a run older than that reach goes unseen; an old dispatch waiting for an environment approval holds every answer pending until it ends; a dispatch from another branch naming a descendant of the asked commit (unmerged code) is not a rival, because it is not older. Compares are cached per commit within one answer. Finding rivals reads the rest of the listing (up to 10 pages) whenever the answer would be green.

```
factory-tools deploy-status <sha> [--repo OWNER/NAME] [--profile PATH]
```

Arguments: `sha` (the commit), `--repo` (owner/name, default this checkout's), `--profile` (default `.factory/factory.yaml`; with no `--profile` and no such file the defaults apply; an explicit profile that cannot be read is exit 4).

Exit codes: 0 green, 1 red, 3 pending, 4 no verdict (the profile cannot be read, `gh` is missing or fails, a configured workflow is not found; nothing is printed that looks like a verdict), 2 usage error.

## `factory-tools wait-budget`

May the pass keep waiting for CI or Deploy. Prints `wait` or `stop` on the first line. Stops when the elapsed time reaches the budget, or when the time left (run limit minus elapsed) is shorter than the expected minutes.

```
factory-tools wait-budget --pass-start 2026-11-29T08:00:00Z --expected-minutes 40
```

Arguments: `--pass-start` (required, ISO 8601 with `Z` or an offset), `--expected-minutes` (required, expected CI plus Deploy time, finite), `--now` (ISO 8601, default the current time), `--budget-minutes` (default 75), `--run-limit-minutes` (default 110).

Exit codes: 0 wait, 1 stop, 4 bad input (bad timestamp, a clock before the start, a non-finite number), 2 usage error.

## `factory-tools repos`

Connect or disconnect a repository from a request issue (the dashboard's Connect repository button opens one). Run it in the checkout that holds `docs/factory/repos.yaml`.

```
factory-tools repos connect 12 --repo Shashkist/factory
```

The list pull request goes to this checkout's own `origin`. Only an open issue with the label `connect-repo` or `disconnect-repo` is handled, and only when its author is the owner or listed in `docs/factory/members.yaml`. Every handled outcome exits 0. The repository the requests live in must have both labels (`gh label create connect-repo -R <repo>`, the same for `disconnect-repo`): GitHub drops an unknown label from the dashboard's new-issue link, and members without triage rights lose it too. An unlabelled issue whose title starts with `Connect repository ` (or `Disconnect repository `, case-insensitive) is therefore handled like a labelled one. A re-run resumes a half-done connect: the factory's own open list, disconnect or profile pull request (its exact title, opened by the account running the command), or a branch an earlier run pushed (one commit with one parent, the factory's title, exactly the files and bytes it would write now), is reused, never duplicated; a branch or pull request from anyone else, or any when that account cannot be read, is refused and left alone. A comment equal to the newest comment on the issue is not posted again. `members` in `members.yaml` must be a list of strings; any other value, a file that is not a mapping or cannot be parsed, or an item that is not a string, is ignored with one line on stderr naming the file, so only the owner (and the valid items) are allowed. A name for which `f/connect-<name>` is not a valid branch name (`git check-ref-format --branch`, for example `a/b..c` or `a/x.lock`) is refused with a comment before anything is cloned; a repositories list that cannot be parsed is refused with a fixed comment (the detail goes to stderr only) and exit 1. The new tab appears on the dashboard once the list pull request is merged; the owner (or a member with write access) reviews and merges it (it has no `Closes` line, D51). The labels (`status:*`, `priority:*`, `type:*`) are created directly on the target repository with `gh label create`, not through a pull request.

### `factory-tools repos connect`

Options: `--repo` (the repository the request issue lives in, default `Shashkist/factory`), `--clone-root` (where clones go, default next to this checkout), `--owner` (the owner's login, default `Shashkist`).

```
factory-tools repos connect 12 --repo Shashkist/factory --clone-root ..
```

Reads `repo: owner/name` and `ship: main-ci|deploy-smoke` from the issue body, clones the repository next to the checkout (or reuses the clone), adds an entry to the list in a pull request cut from the fetched default branch (never forced), opens a starter-profile pull request on the new repository when its default branch has no `.factory/factory.yaml`, creates the factory labels and closes the issue. The entry records `visibility: public` or `private` (lower case, from `gh repo view`). A private repository is connected like a public one, and the public dashboard shows only its name and two counts (open, in progress); a private repository's CI minutes are limited by GitHub's plan. A missing or read-only repository, an existing branch of the same name, or a clone folder that belongs to another repository is refused with a comment and the issue stays open.

For a private repository, authorize it once so the dashboard can read its two counts: on the dashboard click Authorize repository (shown when the App is configured), install the read-only App on the owner's account and choose the repository. Until then its tab says "n/a", and it stays "n/a" for an owner the factory has no minting step for yet (the factory's owner adds it, see the workflow example below). The App can be removed at any time in the owner's GitHub settings, under Applications. No token is needed from you.

### Private repositories on the dashboard

`python -m factory_tools.dashboard build` reads `visibility` per entry of the list (no key means public). For a private repository it publishes only the name and two counts, shown in its tab as "private repository, N open / N in progress". Reading them needs the environment variable `FACTORY_PRIVATE_READ_TOKEN`, a read-only token the owner installs as a secret and the job passes by reference (`${{ secrets.FACTORY_PRIVATE_READ_TOKEN }}`); it is set as `GH_TOKEN` only for `gh` calls that name that repository, and is never an argument, a log line or a published file. Without it (unset, empty or blank) the tab says "private repository, n/a", no call names the repository, and the build still succeeds.

Since #434 (D136, D138) the preferred way is a read-only GitHub App (Metadata, Issues, Pull requests, Checks; webhook off) that each owner installs on chosen repositories. The Actions variables are `FACTORY_APP_ID` and `FACTORY_APP_SLUG`; the private key is the Actions secret `FACTORY_APP_PRIVATE_KEY`. The build reads two environment variables: `FACTORY_APP_SLUG`, written into the built `index.html` as the "Authorize repository" link (`https://github.com/apps/<slug>/installations/new`, new tab; only a slug of ASCII letters, digits and hyphens, otherwise no button), and `FACTORY_APP_TOKENS`, one JSON object that maps an owner login (matched in any case) to that owner's installation token. An owner's installation token wins over `FACTORY_PRIVATE_READ_TOKEN` for that owner's repositories. A private repository with no token for its owner (missing, empty or a malformed map) shows "private repository, n/a", no `gh` call names it, and the build prints one warning on stderr that names the repository and says no installation was found, never a token or any part of the map. No `gh` child process sees `FACTORY_APP_TOKENS`, `FACTORY_PRIVATE_READ_TOKEN` or `FACTORY_APP_PRIVATE_KEY`; one call gets one token, as `GH_TOKEN`.

Only the minting step references `FACTORY_APP_PRIVATE_KEY`; it comes before the build step, and the build step receives the short-lived installation tokens alone (one minting step per owner, merged into the map). Every action is pinned by a full SHA.

```yaml
steps:
  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
  - id: mint
    if: ${{ vars.FACTORY_APP_ID != '' }}
    continue-on-error: true
    uses: actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc
    with:
      app-id: ${{ vars.FACTORY_APP_ID }}
      private-key: ${{ secrets.FACTORY_APP_PRIVATE_KEY }}
      owner: acme
      permission-metadata: read
      permission-issues: read
      permission-pull-requests: read
      permission-checks: read
  - run: python -m factory_tools.dashboard build --repos docs/factory/repos.yaml --out site
    env:
      GH_TOKEN: ${{ github.token }}
      FACTORY_APP_SLUG: ${{ vars.FACTORY_APP_SLUG }}
      FACTORY_APP_TOKENS: ${{ format('{{"acme":"{0}"}}', steps.mint.outputs.token) }}
      FACTORY_PRIVATE_READ_TOKEN: ${{ secrets.FACTORY_PRIVATE_READ_TOKEN }}
      FACTORY_HUB_URL: ${{ vars.FACTORY_HUB_URL }}
      FACTORY_HUB_PUBLISHABLE_KEY: ${{ vars.FACTORY_HUB_PUBLISHABLE_KEY }}
```

Hub sign-in (#438): when `FACTORY_HUB_URL` (the Supabase origin, `https://<ref>.supabase.co`) and `FACTORY_HUB_PUBLISHABLE_KEY` (a key of the form `sb_publishable_...`) are both set as Actions variables (not secrets), the build writes the two `<meta>` tags `factory-hub-url` and `factory-hub-key` into `index.html` and adds `connect-src 'self' <origin>` to the page's Content-Security-Policy. The page then offers Sign in with GitHub or Google and lists the signed-in member's own projects. Unset, empty or unsafe values (another scheme, a path, a secret or JWT-shaped key) mean no tags and today's page exactly (byte-identical `index.html`, no extra request).

Absence is a supported state: the minting step is skipped when `FACTORY_APP_ID` is unset, and `continue-on-error` lets the job go on when minting fails (the App is not installed for that owner, or the key is missing). Either way `steps.mint.outputs.token` is empty, the map holds an empty token, and the build shows "private repository, n/a" with a warning for that owner's repositories. (At the pinned v3.4.0 the `app-id` input, which is what `FACTORY_APP_ID` holds, is marked deprecated in favour of `client-id`, which wants the App's client ID instead; switching means a variable holding the client ID.) The example has one minting step per owner. A guest who only installs the App on their own account does not add one: until the factory's owner adds a minting step for that owner (one more step with its `owner:`, merged into the map), that owner's repositories stay "n/a".

Without the App variables nothing changes: the `FACTORY_PRIVATE_READ_TOKEN` path above, and "n/a" without it.

Visibility is also checked at build time: for each name the list calls public, the build runs `gh repo view <name> --json visibility` once. The check fails closed: a failed call, output that is not JSON, and a `visibility` that is null, empty or anything but `PUBLIC` (any case) all make the repository private. Only a JSON object without a `visibility` key, or exactly `[]`, leaves the list in charge. The live steps and crew labels (`progress render`, `live.json`) follow the same answer, asked once per name per render. A name is private in every spelling (`A/B`, `a/b`) when any entry of it is private. One parser reads the list for the dashboard and for progress events (which read `docs/factory/repos.yaml` when `$LF_REPOS_FILE` is unset). A list of just `[]` counts as read: it marks nothing private, so crew titles stay; only a missing, oversized or non-list file counts as not read and blanks them.

### Retro Health row on the dashboard

For each repository the build reads the newest two `retros/<date>.facts.json` files committed beside the retro reports (the `retros/` folder beside the decisions file of the repository's profile, `owner_files.decisions`; `.factory/retros/` then `docs/factory/retros/` for a profile without that key, `docs/factory/retros/` then `.factory/retros/` without a profile; a decisions path counts as unset unless it is relative and every `/`-separated segment matches `[A-Za-z0-9._-]+` and is neither `.` nor `..` (so `%2e%2e`, `..;`, `\`, `?`, `#`, empty segments and drive letters fall back); the facts files are fetched as bytes and decoded strictly as UTF-8 per file (a file that is not UTF-8 is skipped with one line, as with `--fixtures`); a listing failure stays silent only when gh's own error text says `HTTP 404`; a present `ci.runs_on_main` that is not a number is a missing run count (`ci.runs` is the fallback only when the key is absent); with `--fixtures`, `<fixtures>/<owner>__<name>/retros/`) and shows a "Retro health" row of eight tiles: review rounds per PR, red CI on main, pass timeouts, flakes, lead time per issue, open retro actions, lessons open and lessons enforced. Each tile shows the newest value and an arrow (up, down or flat) against the previous retro, or an en dash with one retro or when a number is missing (a facts file without the `lessons` key, a run count of 0). A repository with no facts has no row. A private repository shows the same numbers, read only with `FACTORY_PRIVATE_READ_TOKEN`, and nothing else of its facts. The values are defined in D128.

### `factory-tools repos disconnect`

Removes the entry (and its heading comment) in a pull request cut from the fetched default branch. The clone is left in place. The default repository is refused.

Options: `--repo`, `--clone-root`, `--owner`, as for connect.

```
factory-tools repos disconnect 13 --repo Shashkist/factory
```

## `factory-tools setup`

Make a repository factory-ready in one pull request. The plugin skill `/factory:setup` drives it.

```
factory-tools setup [PATH] [--pin SHA] [--pin-tag TAG] [--test-command CMD]
```

`PATH` is the repository (default: the current directory), with a remote `origin`. It never prompts and never touches the checkout: it fetches `origin <default>` and works in a temporary worktree of what it fetched, so a stale or missing local default branch and unpushed local commits change nothing. It checks, in this order, `git` and a git repository, `gh`, `gh auth status`, the right to push (on the repository `origin` names), `uv`, Issues and the git `user.name` and `user.email`; the first missing one is exit 2 with one line on how to fix it, and nothing is written. A `CLAUDE.md` that is not UTF-8 stops the run the same way, before any label is created.

It writes the files the default branch lacks, commits them on the branch `factory/setup`, pushes that branch (replacing a leftover one only when every commit on it is setup's own, with a lease on its tip; otherwise it stops, exit 2, naming the branch and the delete command), then creates the missing labels (`status:*`, `priority:*`, `type:*`, `phase:1`; present ones are left alone) and opens one pull request. A `pyproject.toml` without a `[project]` table gets `uv run --no-project` commands, and the exam command is `uv run --no-project --with pytest pytest tests/acceptance -q --junitxml=acceptance.xml`; an invalid `pyproject.toml` stops the run with one line; a Node exam command passes one quoted glob per extension found (`.test.mjs`, `.test.cjs`, `.test.js`, at any depth under `tests/acceptance/`, for example `'tests/acceptance/**/*.test.cjs'`), which Node 21 or newer expands, so the gate's Node must be 21+ (D92 amendment 2); pull requests from forks never count as setup's own; a kept `.github/workflows/ci.yml` named other than `CI` is left alone with a warning, since `factory-incident.yml` listens for a workflow named `CI` and would not fire (D92, D125). A kept `ci.yml` that lacks the `exam-integrity` and `acceptance` jobs is also left alone (a job counts only when its shown name, its `name:` or else its id, is `exam-integrity` and it calls the pinned `exam-integrity.yml`, or is `acceptance` and calls the pinned `junit-gate.yml`: the gate binds each required check to the job by that name), with a warning, and a line in the pull request body, naming both jobs to add (the profile requires their checks). When the old kit's `.github/workflows/factory.yml` exists, setup writes no `ci.yml` and warns, and says in the pull request body, to rename `factory.yml` to `ci.yml`, name it `CI` and point `factory-incident.yml` at `CI` (D125). The files: `.factory/factory.yaml` (inferred from `pyproject.toml` and `package.json`, validated as `profile check` does, never rewritten when it exists), `.factory/DECISIONS.md`, `.factory/OWNER.md`, a section in `CLAUDE.md` between `<!-- factory:begin -->` and `<!-- factory:end -->`, and the CI workflows `.github/workflows/ci.yml` and `.github/workflows/factory-incident.yml` that call the [reusable workflows](ci.md). The pull request body lists the files, the pin and the labels created. Prints the pull request URL.

The exam gate runs `uv run --with pytest pytest tests/acceptance -q --junitxml=acceptance.xml` (Python, or a repository with neither file), or for a repository with only `package.json` `node --test` with the JUnit reporter writing `acceptance.xml` (after `npm ci` when `package-lock.json` exists). On a fresh repository (nothing under `tests/acceptance`, no `--test-command`) the pull request has two commits: first one that adds only a starter acceptance test (`tests/acceptance/test_factory_ready.py`, or `tests/acceptance/factory-ready.test.mjs`) that checks `.factory/factory.yaml` exists, so the gate is green, then the kit.

On a fresh repository the pull request body carries a note: the reusable `exam-integrity.yml` at the pinned release cannot yet tell a first setup apart, so `exam-integrity` fails once on the whole-PR rule (exam together with the CI surface) and the pull request is merged by hand; the note appears only when the pull request holds both the starter commit and a `.github/workflows/` path. Shashkist/factory [#161](https://github.com/Shashkist/factory/issues/161) makes the reusable workflow pass the judge's `--bootstrap` when the base branch has no `.factory/factory.yaml`, and the note goes with the next release.

Running again changes nothing: with the pull request still open it prints its URL; after it merged it prints `already set up: nothing to do`.

Options: `--pin` (the full 40-character commit SHA of the reusable workflows; default the commit of release `v0.2.0`; anything else is refused), `--pin-tag` (the release tag written in a comment next to the pin; default `v0.2.0`), `--test-command` (the exam command, written verbatim into the workflow; no starter test is added).

```
factory-tools setup ../my-repo --pin 29a613e65389cbee2dc646cec25e71863d00064c --pin-tag v0.2.0
```

## `factory-tools export`

Write the methodology in another agent's formats, from the plugin only (`plugin/` under the current directory), so the two cannot drift.

```
factory-tools export --agent opencode --out DIR [--check] [--siblings]
```

`--agent opencode` (the only value) writes under `DIR` (required, so nothing lands in the repository root by default): `AGENTS.md`, `opencode.json` (instructions and permissions), `.opencode/skills/<name>/SKILL.md`, `.opencode/agents/<role>.md` (the plugin roles as subagents, plus the primary `manager`), `.opencode/commands/factory-<skill>.md` (one per skill), and `.opencode/FACTORY-GUARD.md`, which lists the guard rules OpenCode cannot enforce and the plugin fields it does not carry over. The exam globs come from the profile key `exam` in `DIR/.factory/factory.yaml`, the target project's own profile (the working directory's is never read; a missing file or key means the judge's defaults: the implementer may edit `tests/unit/` but not pytest configuration (`conftest.py`, `pytest.ini`, `tox.ini` and the like) below a nested `*/tests/unit/`, and `.pytest.ini`, `pytest.toml`, `.pytest.toml`, `*.pth` and the `sitecustomize` and `usercustomize` start hooks are exam). With a profile `exam` list, the globs are normalised as the judge does (`specs/` is `specs/**`, `./` dropped) and the pytest configuration files and start hooks stay exam; a profile whose top level is not a mapping is refused with exit 2. An exam glob with a character class (`[`) is refused with a non-zero exit, naming the glob, and nothing is written, also for `--check`; `?` and `**` are accepted. `--siblings` also allows the absolute parent directory of `DIR` (`<parent>/*`, forward slashes) as an external directory, followed by `<parent>/.*` denied (dot entries such as `.ssh` stay closed; `--siblings` is refused with exit 2, the parent named, nothing written, also for `--check`, when the parent is your home folder, contains it, is a filesystem root, is a folder of homes (`/home`, `/Users`, `C:/Users` in any spelling, or the parent of your home), or sits directly inside one, so another user's home is never reachable; the home is checked both as written and resolved, by folder identity, so any spelling of the same folder and a link to the home inside the parent count, and a home that cannot be determined (a literal `~`) is refused too; the folder-of-homes checks work on path text, so nothing needs to exist), so the agents can read and edit in sibling worktrees; without it the external directory permission is `{"*": "deny"}` (the former relative `../*` allow is gone: OpenCode never resolved it) and the output holds no machine path (the committed copy is exported without it), and `--check` takes the same flag. Edit rights follow each role's `tools` and `disallowedTools`. Output is deterministic. `--check` writes nothing and exits 1 naming each stale, missing or extra file (under the generated trees) by its path under `DIR`; a write removes the extra files. The committed copy is `plugin/opencode/`; regenerate it with `factory-tools export --agent opencode --out plugin/opencode` after a change in `plugin/`.

## `factory-tools lessons`

The lessons ledger (D73): one Markdown file per repository, `<folder of the profile's decisions file>/LESSONS.md` (`.factory/LESSONS.md` without a profile); `--file PATH` overrides it. Each entry is a `## L<n> · <title>` heading and one `key: value` line per field (`date`, `cause`, `root cause`, `what happened`, `links`, `rule`, `enforced by`, `status`, `count`); unknown keys and the rest of the file are kept.

### `factory-tools lessons add`

```
factory-tools lessons add --cause SLUG --title T --what W --root-cause R --rule RULE --enforced-by E --link L [--link L ...] [--date D] [--layer LAYER] [--about SLUG] [--file PATH] [--factory-file PATH]
```

`--layer` is one of `factory`, `project` (default), `manager`, `exam-writer`, `implementer`, `reviewer`, `retro`; it is written as a `layer:` line, and an unknown value is refused (exit 2, nothing written), also on a recurrence, which keeps the existing entry's layer. `--about SLUG` writes an `about:` line. A new cause is refused (exit 2, ledger unchanged, the message names the other entry, for example `L3`) when an overlapping entry of a different cause conflicts with it. Considered are the `open`, `enforced` and `verified` entries of the ledger and the `layer: factory` entries of the factory ledger (`--factory-file`, default the ledger bundled with the tools, used only when `--file` is not given); `retired` entries never conflict. Layers overlap when one is `factory`, both are equal, or one is `project` and the other a role; two different roles never overlap. The conflict is the same `about:` key, or exact opposite rules: lowercased, whitespace collapsed, trailing punctuation dropped, one rule equals the other with a leading `never `, `do not ` or `don't ` in front, or with `always ` replaced by `never `. The same cause is a recurrence first, never a conflict. No model is called.

Appends the next `L<n>` right after the last entry (in a ledger with no entry yet: before the first free block that follows the first `## ` heading's block; the closing block stays last; in a `# Lessons` / `## Summary` shape the first entry goes after the first `## ` block) (`open`, or `enforced` when `--enforced-by` is not `prose only`; `count: 1`). A known `cause` adds no entry: it adds 1 to `count`, appends the links, reopens a `verified` or `retired` entry and prints `L<n> recurred (count <k>)`. A `--link` with a comma, a blank `--rule` or `--enforced-by`, a value with a newline, or a ledger with an unclosed code fence is refused (exit 2, ledger untouched). Lines in a fenced code block (three backticks or tildes, indented at most three spaces) are text, keys included, and `check` reports an unclosed fence: a `## L<n>` there is not an entry for `add`, `list` or `check`. The ledger is encoded to UTF-8 before anything is written and replaced through a temp file, so a value that cannot be encoded (a lone surrogate) exits 2 with a one-line error and leaves the ledger as it was (none is created). A recurrence of a known cause ignores a blank `--rule` / `--enforced-by` (a new cause still refuses them), and trims new links before comparing them with the stored ones: stored links first, then the new ones, without duplicates. Entries hold no secret, personal data or raw error text (the reviewer checks).

### `factory-tools lessons list`

```
factory-tools lessons list [--orient [--cap N] [--role ROLE]] [--file PATH] [--factory-file PATH]
```

Prints `L<n> [<status>] <rule> (enforced by: ...; seen <count>x)`. With `--orient` only `open` and `enforced` entries, open first, then highest count, then number, at most `--cap` (default 15), followed by `... <k> more: factory-tools lessons list`. An entry without a `layer:` line is `project`. With `--orient` the `layer: factory` entries of the factory ledger (`--factory-file`, default the one shipped inside the package as `factory_lessons.md`, used only when `--file` is not given) are listed too, with `[factory]` after the id; `--role ROLE` adds the local entries of that role's layer (other roles' never appear, and without `--role` no role lesson does); `--role` without `--orient` is refused (exit 2, one line on stdout). The order is the factory entries first, then the role's, then the project's, each group open first, then highest count, then number; a factory entry whose `cause` equals a live local entry's (of any layer, a local `layer: factory` entry included) is shown once, as the local entry, which stands in the first (factory) group, without the `[factory]` mark, so the cap never cuts it before project lessons. Everything counts toward the one `--cap`, so the project entries are what the cap cuts. `check` also reports an unknown `layer` value.

### `factory-tools lessons check`

```
factory-tools lessons check [--file PATH]
```

Exits 1 and prints `L<n>: ...` for each entry with no valid link, an empty rule or `enforced by`, an unknown status, a count that is not a positive integer, or a duplicate cause or number; a missing ledger is valid.

## `factory-tools pick`

What to claim next. Prints the ready issues of every repository, best first. Read-only (`gh issue list` and `gh issue view`, each with `-R`). A new claim is the first line; the state file's "next" items never override it.

```
factory-tools pick [--repo OWNER/NAME ...] [--profile PATH] [--limit N]
```

One line per issue: `owner/name#n<TAB>pK<TAB>title`, `pK` being `p0` to `p3` (an incident is `p0` too) or `-` without a priority label. Order: incident p0, p0, p1, p2, p3, no priority label; oldest first within a priority. Left out: issues without the ready label (`labels.ready` of the profile, default `status:ready`), claimed issues (any unreleased claim comment, as `status` finds it) and issues with an open dependency. A dependency is a line starting `Depends on` with `#n` or `owner/name#n`; `Depends on none` is none, and prose such as "no longer depends on #3" is not one.

Options: `--repo` (repeatable; default every repository of `docs/factory/repos.yaml`), `--profile` (default `.factory/factory.yaml`; missing or without the key means `status:ready`), `--repos-file` (the list, default as `status`: `LF_REPOS_FILE`, else `docs/factory/repos.yaml`), `--limit` (only the first N lines, a positive integer). The priority and incident label names (`p0` to `p3`, `incident`) come from the `labels` map of the profile too, default `priority:p0` to `priority:p3` and `type:incident`.

Tech-debt budget (D118, only when the profile has a `debt` key; see `docs/profile.md`). A debt issue is an open issue with the debt label (`labels.debt`, default `type:debt`) or a title containing `(review of #<n>)` or `(from #<n>)`, case-insensitive. K is the number of claims since the last debt claim across all the picked repositories, with one anchor: the newest debt event, that is the newest completed debt closure (`stateReason` COMPLETED, by `closedAt`; `gh issue list -R <repo> --state closed --limit 50 --search sort:updated-desc`, the 50 closed issues updated last, because closing bumps `updatedAt` and the plain list sorts by creation) or the newest live claim on a debt issue (by when the issue was first claimed: a takeover resets `claimed`, so the time is the earliest time along the claim's `stolen_from` chain in the issue's claim comments, read by `createdAt` and through retractions; the chain ends at a `stolen_from` that is not a string and at the stealer's release (a released comment that keeps `stolen_from` and whose reason is not `superseded`; a stood-down retraction, which has no `stolen_from`, and a superseded one, written when the same session claims again, do not end it), so a plain claim after it counts from its own time). The anchor can drop out of the 50-issue window while the real K is smaller, because later updates of old closed issues also take window slots; accepted, the budget only reorders the pick. K counts the completed non-debt closures and the live claims on non-debt issues after that anchor (all of them when there is no debt event); a live claim on an issue the closed list holds counts once, a non-debt claim whose time cannot be read is not counted, and when no debt event has a readable time K is 0. The `claimed` time is the claiming machine's clock and `closedAt` is GitHub's, so a claim taken seconds after a debt closure on a machine whose clock is behind may not count. When K is at least `every_nth_claim` - 1, the oldest ready, unclaimed, dependency-free debt issue goes first, but never before an incident p0 or a p0, and a `debt budget:` line on stderr names it and K. The count is read from GitHub each time, so every machine and session gets the same answer. Without the key, or with an invalid `debt` block (one `warning:` line) or an unreadable closed list (a `warning:` line), the order is the one above and no closed list is read in the first case.

Exit codes: 0 every repository was read (also with nothing ready, then nothing is printed), 1 a repository could not be read (it is named on stderr; the others are still printed) or no repository is known (empty list and no `--repo`), 2 usage error.

## `factory-tools retro`

### `factory-tools retro due`

Is a retrospective due for a repository (spec section 20). Read-only; the only `gh` call is `issue list -R`.

```
factory-tools retro due --repo OWNER/NAME [--profile PATH] [--today YYYY-MM-DD]
```

Run in the checkout. The retros folder is read from the repository root of the profile (the parent of `.factory/`, else the working directory), not from the repository named by `--repo`, so a pass over several repositories runs it in each repository's own clone. The last retro is the newest report in the retros folder (beside the decisions file of the profile: `docs/factory/retros/` here, `.factory/retros/` without one) whose first 15 lines say `status: complete`; the date is the one in the file name (`<date>.md`, then `<date>-2.md`). Closed issues since = issues closed on or after that date (the count is asked with `gh issue list -R <repo> --state closed --search "closed:>=<date>"`). With no complete report the first date in the folder's `README.md` starts the clock; with neither, a retro is due at once. A newest report marked `status: unfinished` is due (resume it). Defaults: 15 issues or 3 days, set by the profile key `retro: {every_issues, every_days}`; `retro: off` is never due. Days and dates are UTC; `--today` (a `YYYY-MM-DD`; bad values are a usage error) replaces the clock.

Prints one line with the counts. Exit codes: 0 due, 1 not due (or off), 4 no verdict (gh failed, the profile is invalid, or the README.md start date is missing or unreadable; reason on stderr, nothing on stdout; the orient step puts that reason into its progress detail). It never writes the `README.md`; the orient step writes the start date and commits it with the state update. `--profile` is resolved to an absolute path first, so `--profile factory.yaml` run from inside `.factory/` also takes the parent as the repository root. A `gh` reply that is not a JSON list is no verdict. So is an empty reply (exit 0, nothing printed) and JSON nested too deeply to read. A list entry without a string `closedAt` is no verdict. `closedAt` is read whole in GitHub's form, `YYYY-MM-DDTHH:MM:SS[.fraction](Z|+HH:MM|-HH:MM)`, and its UTC date counts; a date-only value, trailing junk, an impossible time or an empty value gives no verdict, one bad entry among good ones spoils the verdict, and a bad value is never echoed (the reason gives a count). The reasons name the README relative to the repository root (`docs/factory/retros/README.md`), never an absolute path; a profile whose `owner_files.decisions` is absolute or leaves the repository root is refused (D160), so that label always stays inside the repository. A profile problem line (exit 4) names the profile relative to the repository root when the file lies under it (`.factory/factory.yaml`, `sub/p.yaml`), else by its file name only; the `--profile` argument is never echoed as given, so neither an absolute path nor a `..` appears. A symlinked `.factory` is followed, so the root is the parent of the real folder when that is named `.factory`, else the working directory. There is one README per repository, in the retros folder of that repository: the orient step writes and commits it in that repository's own clone, on its default branch, also for a second repository (D142, D160).

### `factory-tools retro collect`

The deterministic numbers of a retrospective (spec section 20, Inputs). Read-only: the `gh` calls are `issue list|view`, `pr list|view`, `run list|view`, `api repos/<repo>` (the default branch) and `api repos/<repo>/issues/<n>/events`; the progress file and the repository are read.

```
factory-tools retro collect --since YYYY-MM-DD|last --repo OWNER/NAME [--profile PATH] [--out DIR] [--today YYYY-MM-DD]
```

Run in the checkout. `--since last` is the date of the newest `status: complete` report in the retros folder, else the first date of its `README.md` (as for `retro due`). The window runs from `since` 00:00 UTC to the end of `--today` (default: today, UTC). Writes exactly `retro-facts.json` (stable keys, sorted, trailing newline) and `retro-facts.md` (a `| Metric | Value |` table, one row per number, dotted key path) into `--out` (default: the working directory, created when missing). The keys, with their exact definitions, are pinned in the exam `tests/acceptance/test_issue_169_retro_collect.py`: `issues`, `prs`, `ci`, `passes`, `incidents`, `decisions`, `owner`, `needs_owner`, `errors`, `debt` (`{max_age_days, open, over_age: [{issue, title, age_days}]}`: the open debt issues of the repository, the ones older than `max_age_days` by calendar date, oldest first, titles scrubbed; whatever the window) and `previous_retro` (the actions of the previous retro with their `Verify by:` metric evaluated now). `ci.slowest_jobs` reads the jobs of the newest 50 runs in the window only (by creation time, ties by run id, newest first) and `ci.slowest_jobs_runs` says how many runs that was (at most 50); every other CI count covers all runs in the window. The runs are listed one UTC day at a time (`gh run list -R <repo> --created <YYYY-MM-DD> --limit 1000`, 8 days at a time, merged by run id), because GitHub returns at most 1000 results for a filtered listing; `ci.runs_capped` is `true` when a day returned 1000 runs (that day may hold more), else an explicit `false`. Issues and merged PRs are read with search qualifiers over the window, not one newest-1000 list: `issue list --state closed --search closed:>=<since>`, `issue list --state all --search created:<since>..<until>`, `issue list --state open --limit 1000` (merged with the first two by number) and `pr list --state merged --search merged:<since>..<until> --limit 1000`. `issues.capped` and `prs.capped` are `true` when one of those lists returned 1000 items (possibly cut off), else `false`. Search results come from GitHub's search index, which can lag a few minutes behind live data. An action of the previous retro whose issue is in none of the listings has its state read with `gh issue view <n> -R <repo> --json state` (`unknown` when that fails). An action of another repository is written `<owner>/<name>#<n>`, is read only on a line under the `## Actions` heading of the previous report, and always has its state read with `gh issue view <n> -R <owner/name> --json state` (`unknown` when that read fails); owner and name start with a letter or digit and the reference starts a token (`x@o/n#5` is no reference). Each action in `previous_retro.actions` carries `repo`; an action twice in the report (same repository ignoring case, same issue) is one action, read once. A bare `#<n>` is the report's own repository. Booleans show in the Markdown table as `true` or `false`. Independent `gh` calls (job reads, issue events, per-branch run lists) run 8 at a time, results kept in input order. Token-shaped strings and email addresses are replaced by `[redacted]` in everything written or printed: both are found on the original text, overlapping or touching spans merge, and each merged span is replaced once, so an address is replaced whole. The decisions and owner files are compared with their copy at the last commit before `since` (git); a failing git call (not a checkout, a shallow clone without that commit, a root below the top level, git missing) gives exit 4 with `no verdict`, and only a file missing from that commit (or no commit before `since` in a full checkout) is an empty baseline. A baseline is read only for a file that exists now (decisions, owner); with no current file every count of it is 0 and git is not asked. Amendments are counted at a line start: a heading (`##` to `######`) `D<n> amendment`, or, with an optional `>` or `- ` before, `**D<n> amendment`, `**Amendment` and `**Amended` (D122); reverts count only in the form `Reverts: D<n>` for now; a `Decides: #<n>` inside such a line counts once (D122). `prs.items[].past_limit` uses the profile `limits.review_rounds` (default 2); `ci.red_runs_on_main` counts the default branch of the repository. `ci.flake_candidates` counts distinct (workflowName, headSha) pairs with a `failure` run and a later `success` run, plus every pair with a re-run (`attempt` > 1, asked of `gh` in the listing) that ended `success`, whose earlier attempt ended `failure` (read with `gh api repos/<repo>/actions/runs/<id>/attempts/<n-1>`; an unreadable attempt counts, with one stderr line naming the run) and with no later run of the pair that ended `failure`; a record without `attempt` reads attempt 1 (D140, amended by D156). `flaky scan` lists its runs with the same per-day helper.

Exit codes: 0 facts written, 2 usage error (bad date, missing `--since`), 4 no verdict (gh failed, the profile is invalid, or `--since last` finds no complete report and no README start date; reason on stderr, nothing written).

### `factory-tools retro report`

The retro report (spec section 20, Agenda and Outputs). The retro role writes the prose; these commands hold the structure.

#### `factory-tools retro report init`

```
factory-tools retro report init --repo OWNER/NAME --date YYYY-MM-DD --facts retro-facts.json [--flaky FILE] [--profile PATH] [--dry-run]
```

`--flaky FILE` is the `--json` file of `flaky scan`; it fills item 4 (the retro role runs the scan first and passes it). A file whose `tests` is not a list of objects is a usage error: exit 2, one stderr line naming `--flaky`, no report written. The role passes it only when this run's scan exited 0 or 1 (on exit 4 item 4 says "no verdict" with the scan's reason). `init` writes the skeleton to `<retros folder>/<date>.md` (`-2`, `-3` when one exists for that day) and prints its path. Header: `status: unfinished`, then `head: <40 hex>` (the `git rev-parse HEAD` of the repository under the `--profile` root, none outside a git checkout; the next `retro security --since <sha>` starts from it). Then the nine agenda headings (`## 1. Previous retro actions` to `## 9. Improvements to the factory itself`); under item 1 one list line per action of `previous_retro.actions` with `<owner>/<name>#<issue>` for an action of another repository than the one passed as `--repo` (ignoring case) and `#<issue>` for the report's own, the metric, its current value, `target: <metric> <op> <value>` and `working`, `not working` or `unknown`. Item 1 says `target:`, never `Verify by:`, so the next `retro collect` does not read these lines again as new actions. Item 5 lists the facts' `errors.open` when the key is there (one line per open error issue, `#<n> <age> days, count <c>: <title>`, or "No open error issues."); the other items of 3 to 8 say "Not yet automated" until their checks exist. `--dry-run` prints the report and writes nothing. Exit 2 for an unreadable or invalid `--facts`, a bad `--date` or no `--repo`.

#### `factory-tools retro report check`

```
factory-tools retro report check FILE
```

`check` exits 0 for a valid report: a `status: complete` or `status: unfinished` line in the first 15 lines, the nine headings in order (any heading level, the text after the number compared case-insensitively), and a link in every list item under heading 2 (`#<n>`, an `http(s)://` URL, `D<n>` or `L<n>`). Exit 1 with every problem on stderr, 2 when the file cannot be read.

#### `factory-tools retro report lessons`

```
factory-tools retro report lessons --ledger PATH [--ledger PATH ...] --since YYYY-MM-DD
```

Lists the lessons of the ledgers dated on or after `--since`, one heading line `## <layer>` per layer in the order `factory`, `project`, `manager`, `exam-writer`, `implementer`, `reviewer`, `retro` (empty layers skipped; an entry with no `layer:` line is `project`), and under it one `L<n> <title>` line per lesson. The retro uses it to decide which layer each new lesson belongs to. The retro runs it at the end of its ledger step, so the report lists the lessons the retro itself adds. In the Shashkist/factory repository a `factory` lesson is added with `lessons add --file src/factory_tools/factory_lessons.md` (the bundled ledger clients read); in a client repository a lesson for the method becomes a `methodology` action candidate in the retro report rather than only a local `layer: factory` entry. Exit 2 without `--ledger` or `--since`, or for an unreadable file.

### `factory-tools retro drift`

The declared design against the code (retro agenda item 3). Offline and read-only.

```
factory-tools retro drift [--profile PATH] [--spec PATH] [--decisions PATH] [--report PATH]
```

Run in the checkout. One line per finding, sorted; `no drift` when clean:

- `drift area-import <file>:<line> <from> -> <to> <module>`: a static import between two areas of the profile's `areas` globs. A dotted name resolves to a `*.py` file by path suffix at a segment boundary (nested source roots and namespace packages work); `from mod import name` resolves `mod` first and targets `mod.name` only when a file or package `name` sits inside the package folder `mod` resolved to (or the namespace folder), else `mod` itself. A top-level name never resolves to a submodule of a regular package (a folder with `__init__.py`), except in the importer's own folder. A standard-library name is skipped unless the repository root or a `src/` folder holds a module or package of that name. Among several matching files the importer's own folder wins, then its own area; candidates in more than one area (files in no area do not count) are a tie and report nothing. Relative imports and unindexed names are ignored.
- `drift missing-module <path>`: a path in the spec's `Module map` that is not in the tree.
- `drift unmapped-module <path>`: a `*.py` file (not `__init__.py`) directly in a folder that holds a mapped file, but not listed in the map.
- `drift decision D<n> <path>`: an in-force decision whose `Subject:` file is gone.

Input formats, which a team adds to its own files (no real decisions file or spec has them until then):

- In the decisions file (`owner_files.decisions`, or `--decisions`), a `Subject: <path>` line inside a `## D<n>` entry whose status line (the first non-empty line after the heading) starts with `in force`.
- In the spec (`planning.spec`, or `--spec`), a `Module map` heading (any level) followed by a fenced block with one repository-relative path per line (`#` lines are comments).

Absolute paths and paths with `..` are skipped. Without a spec or a decisions file that check is skipped. `--report PATH` rewrites only the body of agenda section 3 of a retro report (`No architecture drift.` when clean), keeping the file's line ending and every other byte; a heading inside a fenced block is text.

Exit codes: 0 clean, 1 drift found, 2 usage or `--report` errors (unreadable file, no section 3 heading, an unclosed code fence in section 3; nothing is written), 4 no verdict (invalid profile, unreadable `--spec` or `--decisions`).

### `factory-tools retro actions`

Opens the action issues of a retro (at most 7) and records them in the report.

```
factory-tools retro actions --repo OWNER/NAME --candidates FILE --report FILE [--visibility public|private] [--dry-run]
```

`FILE` is a JSON list of `{"title", "priority" (p0|p1|p2), "verify_by" ("<metric> <op> <value>"), "body", "repo"}`; `repo` defaults to `--repo`, a methodology fix names `Shashkist/factory`. Candidates are ranked by priority, ties in file order. A candidate whose exact title is an open `from:retro` issue of its repository (read with `gh issue list --label from:retro --limit 1000`), or an earlier candidate of the same file, is skipped. A candidate whose exact entry (`- <title> (<priority>, <repo>; <verify_by>)`, as this command writes it) is already under `## Watched` is skipped too (but an open `from:retro` issue of that title is adopted first, so a create that failed after GitHub made the issue is listed on the rerun), and so is one for a repository that is neither `--repo` nor `Shashkist/factory` (refused: a stderr line, not opened; D86 amendment 3). The cap of 7 counts the items already under `## Actions` (and the candidates already open, when a killed run made them before listing them): of the rest at most 7 minus that number are opened, in rank order, with `gh issue create -R <repo> --label from:retro --label priority:<p>`, the body ending in `Verify by: <metric> <op> <value>`; each prints `opened <repo>#<n> <title>`. Before the first create in a repository the label is created with `gh label create from:retro --color 5319e7 --description ...` (no `--force`: an existing label keeps its color); a failure there (the label exists, or no triage access) is only a warning on stderr. The opened issues are listed under an `## Actions` heading after item 9 of the report (one line each: `#<n> (<priority>) Verify by: ...`, so the next `retro collect` finds them; the line is written right after each create, atomically, at the end of that section even when another heading follows it; a later run adds to the same section). An issue of another repository is written `<owner>/<name>#<n>`; `retro collect` reads it back and resolves its state in that repository (`unknown` when that read fails), and item 1 of the next report names the repository (D86 amendment 2); the own repository is compared case-insensitively. Candidates over the 7, and a candidate whose `gh issue create` fails, go under a last `## Watched` heading; after a failed create the later candidates are still opened and the command exits 1 (issues may have been opened: read the `opened` lines). The ledger is not touched. Exit 2, nothing posted or written, when a candidate has no valid `verify_by` or priority, or a `title`, `priority`, `kind`, `body`, `repo`, `public_title` or `public_body` that is not a string (the message names the candidate and the field; titles, candidate and open-issue alike, are stripped), a file is unreadable or the duplicate listing fails. A report that cannot be written exits 1 with one line. `--dry-run` makes no `gh` write and writes no file; it prints `would open <repo> <title>`.

Labels (D139): an issue opened in `--repo` (compared case-insensitively) carries `from:retro`, the priority label (profile `labels.p0`..`labels.p3` read as `pick` reads them, default `priority:<p>`), the ready label (profile `labels.ready`, default `status:ready`) and one type label, so `factory-tools pick` lists it; an issue sent to another repository keeps only `from:retro` and `priority:<p>`. The type label comes from the optional candidate key `type` (a string, `null` is no key; any other value, or a name that is a status or priority key of the profile (`ready`, `in-progress`, `in-review`, `needs-owner`, `blocked`, `p0`..`p3`): exit 2, nothing posted, stderr names the candidate and `type`): the name is looked up in the profile `labels` map, else it is `type:<name>`; without the key it is `feature`, which is `labels.feature`, default `type:feature`. A missing `from:retro` label fails the create, because the duplicate check reads it. A missing priority label in the own repository (`--repo`) fails the create too (D153): the candidate goes under `## Watched`, the later candidates are still opened and the command exits 1. A missing ready or type label, or a missing `priority:<p>` in another repository, is one `warning` line on stderr (the label name as spelled in the profile) and the issue is still opened with the other labels; labels are never created, except `from:retro`.

A candidate may carry `"kind": "methodology" | "code"` (any other value: exit 2, nothing posted or written, stderr names the candidate). `methodology` is filed in `Shashkist/factory`, `code` in `--repo`, whatever `repo` says; with no `kind` the `repo` rule above holds. `--visibility` is the visibility of the `--repo` repository, default `private` (exit 2 for another value). Privacy follows the target repository: a candidate aimed at `Shashkist/factory`, by `kind: methodology` or by `repo`, is a methodology issue. For a public client a `kind: methodology` candidate keeps its `title` and `body` and the body gains `Retro: https://github.com/<client>/blob/HEAD/<report path>`, the report path relative to the repository root with `/` (a report outside the root: exit 2, nothing posted); a candidate aimed there by `repo` alone keeps its `title` and `body` unchanged, with no `Retro:` line (factory#338). Under the default private visibility it is built only from `public_title` and `public_body` plus the `Verify by:` line: no `Retro:` line, no link, nothing of the candidate's `title` and `body`; a candidate without both (non-empty), or whose copied text names the client (`owner/name`, the name or the owner, any case), stops everything (exit 2, stderr names the candidate; `names the client`). Every field copied into the factory issue is leak-checked: `public_title`, `public_body`, `verify_by` and `priority`, not only title and body. The check folds text with Unicode NFKD first (so canonically equivalent forms fold the same), then spells every remaining non-ASCII letter by its Unicode name: a `LATIN SMALL|CAPITAL LETTER|LIGATURE <X> [WITH ...]` letter, or a small capital, becomes `<X>` (`ø`, `ǿ`, `ǽ`, `ɓ`, `ŧ`, `ǥ`, `ɨ`, `ƶ`, `ᴀ`, `𝚤`), plus a short table for letters whose name is not their spelling (`ß` ss, `þ` th, `ð` d, `ı` i, `ŋ` n). The result is lowercased and reduced to ASCII letters and digits, on the client names and on the candidate text alike, so accents, fullwidth, circled and mathematical look-alike letters, punctuation and zero-width characters do not hide a name. Fail closed: when a copied field still holds a non-ASCII letter or decimal digit that folds to nothing (Cyrillic, Greek, Hebrew, CJK), the candidate is refused like a leak (exit 2, nothing posted; `<title>: the public text has letters that cannot be checked against the client name`); ordinary accented Latin text passes (factory#338). A `code` issue keeps its own title and body. The `would open` and `opened` lines and the duplicate check use the title that is sent. The cap of 7 and the Watched list count both repositories together.

### `factory-tools retro promote`

Which root causes recur (feedback into the methodology). Read-only: no `gh` call, no file written.

```
factory-tools retro promote --ledger FILE [--ledger FILE ...]
```

Each `FILE` is a lessons ledger (#167). Entries are keyed by `cause`; `status: retired` entries are left out. A cause is a candidate when the sum of its `count` over all ledgers is at least 2 (in two ledgers, or twice in one). One line each, `promote <cause> seen <n>x in <k> ledger(s)`, highest `n` first, then by cause; none: `no promotion candidates`. A ledger given more than once (by resolved path) counts once. Entries marked `enforced` are listed too, not only `open` ones. Nothing else of an entry (title, text, link, ledger path) is printed. Exit 0; exit 2 for no `--ledger` or an unreadable file.

### `factory-tools retro security`

The security pass of a retrospective (spec section 20, item 6). Offline: it reads the commits with `git`, never starts `gh` and needs no scanner. It writes only when `--facts` or `--candidates` is given (`retro-facts.json`, the `retro-facts.md` beside it, and the candidates file); a write that cannot happen is exit 2 with one fixed line.

```
factory-tools retro security --since REF|YYYY-MM-DD [--visibility public|private] [--audit FILE] [--guard-log FILE] [--facts FILE] [--candidates FILE]
```

Run in the checkout. The window is the commits reachable from `HEAD` and not from a base, merges included: `--since` a git ref is its own base; a date's base is the newest commit on `HEAD`'s first-parent line committed (UTC) before that date, so a branch commit dated earlier but merged inside the window is scanned. For a merge commit only what the merge adds over every parent (a conflict resolution) is judged. Only lines (and workflow facts) added in the range are judged. A rename is read as a delete and an add (rename detection is off), so a renamed file's old content can be reported again; a binary file is read as text (lossy) and scanned like any other.

Output, one record per line, each field one word (no tab, no trailing white space): `<kind> <file>[:<line>] <rule>` with kind `secret` (any commit of the range, even one later removed; never the value, a part of it or a hash; the commit messages and the added paths are scanned too, and then the file field is the placeholder `commit-message` or `redacted-path`), `workflow-permissions` (`write-all`, `<scope>-write`, `permissions-removed` when a top-level `permissions` block is deleted and the jobs do not set their own, or a job that had `permissions` loses them while the top level has none), `unpinned-action` (`owner/repo@<x>` or a `docker://` image, `<x>` not 40 hex, a docker image without a `@sha256:` digest), `pull-request-target`, `new-secret-ref` (a `secrets.NAME`, `secrets['NAME']` or `secrets: inherit` (rule `inherit`) or a use of the whole context such as `${{ toJSON(secrets) }}` (rule `all-secrets`) absent from the workflows at the start; `GITHUB_TOKEN` is built in and ignored) and `dependency <package> <vuln id>` (from `--audit`, a pip-audit JSON file; descriptions are not echoed). `--guard-log` (JSON lines `{at, decision, rule}`) adds `guard-denial <file> <rule> count=<n>` per rule and `guard-denials total=<n>` for `deny` lines on or after the start date. Then one `route <issue|advisory-draft> <finding>` line per finding: `--visibility` (default `public`) `public` sends `secret` and `dependency` to `advisory-draft` and the rest to `issue`; `private` sends all to `issue`.

Secret rules (the rule name is the third word): `github-token` (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_` + 36), `github-fine-grained-token` (`github_pat_` + 82), `anthropic-api-key` (`sk-ant-` + 40 or more), `openai-api-key` (`sk-proj-` + 20 or more), `google-api-key` (`AIza` + 35), `stripe-live-key` (`sk_live_` or `rk_live_` + 16 or more), `aws-access-key` (`AKIA`/`ASIA` + 16), `slack-token` (`xox[abprs]-`), `private-key` (a PEM `PRIVATE KEY` header).

Workflow checks read parsed YAML (`yaml.safe_load`) of the version at each commit and compare it with the parent's: workflows (`.github/workflows/*.yml|yaml`) and composite actions (`.github/actions/**/action.yml|yaml`), flow and block style, quoted keys and values, `secrets.A || secrets.B`. A file that does not parse is not judged (it gets a `not-judged` line). Text taken from the repository (paths, action names, secret names, audit names) is replaced by `redacted` or `redacted-path` when it looks like a secret, and white space in it becomes `_`.

A gitlink (submodule) path or the message of an annotated tag made strictly after the start of the window and not after HEAD's committer time (its tagger date; a tag on a tag is read through to the end) that looks like a secret is a `secret` finding with the file field `redacted-path` or `tag-message`, never the value. A workflow that changed in the window and does not parse, and a local composite action outside `.github/actions/` that changed in the window, give one `not-judged <path>` line (`redacted-path` for a token-shaped path): not a finding, no `route` line, no count.

Two opt-in flags write files (without them nothing is written). `--since` takes the `head:` sha of the previous retro report, so content that arrived by a fast-forward is inside the window; a date stays the fallback. `--facts FILE` merges `security` into the JSON object in FILE (created when missing, other keys kept, keys sorted, trailing newline): `{head: <sha of HEAD>, counts: {secret, workflow_permissions, unpinned_action, pull_request_target, new_secret_ref, dependency}}`, the number of distinct finding lines of each kind (advisory-routed too; `not-judged` lines and guard denials are not counted), so `security.counts.<key>` is a metric `retro collect` and `retro actions` accept; the counts are findings added since the recorded head, not findings left in the tree. After the merge every `previous_retro.actions` entry in FILE whose `verify_by` metric starts with `security.` is judged again (`current` and `met` from the merged counts, as `retro collect` does); other actions are untouched. When FILE is named `retro-facts.json` and a `retro-facts.md` lies beside it, that table is rewritten with the merged `security.counts.*` rows, as `retro collect` writes them. A FILE that is not a JSON object, or a security action without a usable `op` and `value`, is exit 2 and left as it was. `--candidates FILE` writes a candidates list for `retro actions --candidates`: one object per kind with at least one `route issue` finding (none for a kind that routes only to an advisory draft; `[]` when none), a title that does not change with the count (`security: no new <kind> findings in the next period`), `verify_by` `security.counts.<key> == 0`. Neither file holds a secret value, a path or a vulnerability id.

Exit codes: 0 the scan ran (with or without findings), 2 usage error or an unusable `--facts` file, 4 no verdict (unknown ref, bad date, unreadable audit or guard log; a fixed reason on stderr, never git's text or the argument, nothing on stdout).

## `factory-tools flaky`

### `factory-tools flaky scan`

Finds flaky tests from CI history and opens one issue per test that reaches the threshold (spec section 20, item 4).

```
factory-tools flaky scan --since YYYY-MM-DD --repo OWNER/NAME [--profile PATH] [--today YYYY-MM-DD] [--json FILE] [--dry-run]
```

The window is `--since` to `--today` (default: today, UTC), both days whole, by the UTC date of a run's `createdAt`. A test is named `<workflow> / <job>`. A flake is a (workflow, SHA, event, job) where a run has the job `failure` and a later run of the same workflow, SHA and event has it `success`; failures on different SHAs, or success then failure, are not flakes, and a `pull_request` run and a `push` run of one SHA are never one history. The SHA of a `workflow_run` run (a Deploy) is the commit it deployed: the first whole word of 7 to 40 hex digits in its title, else its `headSha`; a `workflow_dispatch` run titled `Deploy <sha>` is grouped by that SHA likewise. A failure that only repeats another job's is skipped: in the same run attempt a job it (transitively) `needs` failed, by the `needs` of the run's workflow file at its head SHA (read with `gh api repos/<repo>/actions/runs/<id>` for its `path` and `gh api repos/<repo>/contents/<path>?ref=<sha>`, cached per path and SHA, a failed read too); a job that only started after another's failure, jobs that failed side by side and a gate failing alone are counted. A job shown in a run maps to a workflow job through its `name:` when it has one (each `${{ ... }}` in it matches any text, and a matrix ` (...)` suffix, a called-workflow ` / ...` suffix, or both in that order may follow), and through its id only when it has no `name:`; a shown name can map to several workflow jobs, its candidates. Each pair of failed jobs A and B is judged over their candidates: A is a repeat of B when every candidate of A needs every candidate of B, and not a repeat of B when no candidate of A needs any candidate of B. When the file cannot be read or parsed, when either job maps to no workflow job, or when the candidates disagree, the timing stands in for that pair: another job failed and completed at or before this job started (jobs without timestamps are counted). Two failed jobs of one attempt that map to the same calling job through the ` / ` suffix (inner jobs of a called workflow, for example `acceptance / exam` and `acceptance / gate`) are compared only when their shown names share the same call instance: the calling job's shown name, matrix values included, up to its ` / ` (the prefix the calling job's name matched, so a `name:` containing ` / ` stays whole). Matrix instances are separate (`acceptance (3.11) / exam` and `acceptance (3.12) / gate` are never a repeat of each other), and so are different calling jobs. Within one call instance the `needs` of the called workflow's file decide, the same way over the inner jobs: the `uses:` of the calling job, a local `./path` read in the repository and at the ref of the file that names it, a remote `owner/repo/path@ref` in that repository at that ref (the ref URL-encoded; a mutable ref such as `@main` or `@v1` is read as of the scan, so it may differ from what the run used). Nested calls recurse: when both inner names map to the same single inner job that itself calls a workflow, that file decides, one level down, by the same rules. Each file is read once per repository, path and ref per scan. When a file cannot be read (a read error is never "no needs") or parsed (a value PyYAML cannot build, such as an impossible date, counts as unparsed, never a crash), an inner job maps to nothing, or a `uses:` is malformed (no owner, repository and path, or not a string), the timing rule decides; an inner name that maps to several inner jobs is judged over its candidates as above (timing when they disagree). Matrix siblings (no ` / `) are never a repeat. A closed issue labelled `type:incident` and `flake`, closed in the window, with a line `Test: <name>` counts as one more flake of that test, unless its body links (`/actions/runs/<id>`) a run of a flake already counted for that same test. Reads: `gh repo view <repo> --json defaultBranchRef` (when it fails: no verdict), one `gh run list -R <repo> --created <YYYY-MM-DD> --limit 1000` per UTC day from `--since` to `--today` (fields include `event` and `displayTitle`; the days are merged before grouping, so a SHA that spans two days is one history), `gh run view <id> --json jobs` (only for the runs of a SHA that has a re-run, or a failed run followed by another run), `gh run view <id> --attempt <k> --json jobs` for every earlier attempt of a re-run run, and `gh issue list --state open --search 'in:title "flaky:"'` (title search, so the duplicate check never depends on how many issues are open). A run that was re-run is listed once, with its latest attempt; the scan treats attempts 1..N of it as earlier runs of the same SHA, so a job that failed in an earlier attempt and passed in a later one is a flake whose runs are that run's id. When one day's listing is full (1000 runs), runs of that day may be missing: no verdict (exit 4, a stderr line with `truncated` naming the day, nothing written). Any other day, however busy, gives a verdict (D140).

A test with 2 or more flakes gets one open issue `flaky: <test>` with labels `type:bug` and `priority:p1` (a flake whose failing run is on the repository's default branch, or whose workflow is the profile's `ship.deploy`, default `Deploy`) or `priority:p2`; the body holds the test name, the run ids and incident numbers, never log text. An open issue with that exact title means no new one. With the profile key `flaky.quarantine` a test at the threshold is `quarantined` and the issue names the marker; such a quarantine (open `flaky:` issue whose body names the marker) that has outlived 2 complete retro reports (reports in the retros folder beside the decisions file, dated after the day the issue was created and not after `--today`, one retro per date) is raised as a retro action candidate. Prints `opened <repo>#<n> <title>` per issue; `--dry-run` makes no write and prints `would open <title>`. `--json` writes `{repo, since, until, tests: [{test, flakes, runs, blocked, priority, action, issue, quarantined}], failed, retro_actions: [{title, priority, verify_by}]}`; `tests` is what `retro report init` reads as the facts key `flaky`, and `retro_actions` is a candidates list for `retro actions --candidates` (priority `p1`, `verify_by` `ci.flake_candidates <= 0`). Test names are scrubbed like the retro facts and capped at 100 characters before they reach a title or body. Exit 2 for a bad date or a missing `--repo`/`--since`, 4 without a verdict (a `gh` read failed, or a day's listing was truncated: reason on stderr, nothing opened), 1 when an `issue create` failed (the later tests are still opened, the failed one has action `failed` in `--json`, the reason is on stderr).

The test-level path (a flake inside a job, read from the JUnit reports CI uploads) is out of scope: the scan reads job conclusions only, and does not scan JUnit files.

## `factory-tools docs`

### `factory-tools docs check`

Finds documentation that no longer says what the code does.

```
factory-tools docs check [--root DIR] [--profile PATH]
```

Scans every Markdown file git tracks under the root (`git ls-files '*.md'`) except files under a `retros/` folder and the dated records: the profile's `owner_files.decisions` and `owner_files.owner` (the profile's defaults when it names none) and any file named `STATE.md` or `history.md`, in any case. One line per finding on stdout, sorted by file then line: `<file>:<line>: <kind>: <target>`; a last line `docs check: <n> finding(s)` or `docs check: no drift`. Kinds:

- `missing-command`: in inline code or a fenced block, `factory-tools <word>` in command position only (line start, after `$ `, `&&`, `||`, `;`, `|` or `(`, optionally after `NAME=value` prefixes and `uv run`) where the word is not a top-level subcommand (read from the real parser); `python`, `python3` or `uv run [python]` with a relative `.py` path, and `bash` or `sh` with a relative `.sh` path (it contains `/`), that does not exist under the root; `./<path>` at the start of a line of a fenced block that does not exist; `python -m <module>` under a package of the root (or `src/`) with no file or package.
- `dead-link`: a Markdown link to a relative target that does not exist, resolved from the linking file's folder (`#anchor` and `?query` ignored; `http:`, `https:`, `mailto:` and `#` links are not checked).
- `missing-file`: an inline-code token that is a repository path (contains `/`, no space, none of `<>*?{}[]$`, no `://`, first segment exists at the root) and does not exist. A trailing `:line`, `:line:col` or `#anchor` is dropped before the check (the anchor is not checked).

Region markers keep client-repository paths out of the report: a line that is exactly `<!-- docs-check: off -->` (not indented) turns checking off until a line `<!-- docs-check: on -->` or the end of the file. Nothing between them is reported, line numbers stay real, the comments are invisible on GitHub, and other files are not affected. There is no per-token marker.

The profile key `docs_check` (default `report`) decides the exit code: `report` exits 0 with findings, `enforce` exits 1. `--profile` defaults to `.factory/factory.yaml` in the current folder. Exit 2 when the root is not a git repository or the profile is invalid (the only usage errors), and, in `enforce` mode, when an unexpected error stops the run (one line on stderr). Any other git failure (for example a corrupt index or `safe.directory`) prints one line on stderr with git's message (its last `fatal:` line) and exits 0 in `report`, 2 in `enforce`.

Lines are split on a line feed only, as editors do. The device name `NUL` in a path is skipped. Report mode never fails (also with stdout closed at start): an existence check that raises (a name over the file system limit, an embedded NUL) counts as missing; unencodable characters in the output are replaced, whatever the console encoding; a closed pipe (`| head`) ends the output quietly; any unexpected error prints one line on stderr and exits 0. File names from git are decoded as UTF-8, so Hebrew or non-UTF-8 names are checked like any other. A Markdown file, link, script or module path reached through a symlink or a Windows junction, or resolving outside the root (`../`, a drive or an absolute path), is skipped and never stat'ed. Control characters in a target are escaped, so a finding is always one line.

## `factory-tools sense`

Write-time sensors: deterministic checks on files, offline, no model (D127). The sensors are listed in `docs/methodology.md`; the profile key `sensors` (`docs/profile.md`) adds project ones.

```
factory-tools sense [--kind issue|pr] PATH [PATH...]
factory-tools sense --hook
factory-tools sense --staged
```

One line per finding on stdout: `<path>:<line>: <sensor id> <advisory|blocking>: <message>` (the path as given, line 0 for a whole-file finding). `--kind` forces the issue or PR body sensor on any file name. The profile is `.factory/factory.yaml` in the current folder, when it exists.

- `--hook`: reads one Claude Code PostToolUse event as JSON on stdin (`tool_input.file_path` or `tool_input.filePath`). Blocking findings go to stderr and exit 2 (the tool result tells the model); advisory findings go to stdout, exit 0. No file path, empty or non-JSON input, or a path that does not exist exits 0 silently. A bad profile prints the problem on stderr and exits 4 (does not block).
- `--staged`: in a git repository, the staged exam files together with any staged file outside `docs/` and outside the exam give one blocking `exam-and-code` finding (path `(staged)`). Outside a git repository: exit 4.

Exit 0: no findings or only advisory ones. Exit 2: any blocking finding. Exit 4: a missing file or a bad profile (one line per problem, no traceback), also when other paths had findings.

### Wiring the hook by hand

The hook is not installed by the plugin. A member adds a synchronous PostToolUse command hook to the project's Claude Code settings:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [{"type": "command", "command": "factory-tools sense --hook"}]
      }
    ]
  }
}
```

Keep it synchronous: an asynchronous hook cannot block. Each write then costs one process start (seconds on Windows, D42), which is why it is not on by default.

## `factory-tools signals`

### `factory-tools signals poll`

Turns production errors into deduplicated issues (spec section 20, item 5). Sentry is the only source.

```
factory-tools signals poll --repo OWNER/NAME [--source sentry] [--dry-run]
```

Configuration comes from the environment only: `FACTORY_SENTRY_URL` (default `https://sentry.io`), `FACTORY_SENTRY_ORG`, `FACTORY_SENTRY_PROJECT` and `FACTORY_SENTRY_TOKEN` (a read-only token, sent as `Authorization: Bearer`; never printed, never posted). Without a token (unset or empty) the source is off: it prints `sentry: off`, makes no request and no `gh` call, and exits 0. The only request is `GET <URL>/api/0/projects/<org>/<project>/issues/`; the first page is read, no pagination.

The fingerprint of an error is the Sentry `id`; the issue body holds the line `Signal: sentry:<id>`, and the dedupe reads `gh issue list --state all --label source:sentry --limit 10000`, open and closed. A new error opens an issue with labels `type:error`, `source:sentry` and one `priority:p0|p1|p2` chosen by count alone (under 100 is `p2`, 100 to 999 `p1`, 1000 and up `p0`; error text never counts). At most 3 issues are opened per rolling hour (counted over the `source:sentry` issues created in the last 60 minutes); the rest are printed as `deferred <id>` and picked up by a later poll. A known error whose count is higher than the newest `Count:` line of its issue gets a comment with the new `Count:` and `Release:`; a closed issue whose release differs from its newest `Release:` line is reopened and gets that comment (the cap does not apply to comments and reopens). Prints `opened <repo>#<n> <title>`, `commented <repo>#<n> count <c>`, `reopened <repo>#<n>`; `--dry-run` makes no write and prints `would open <title>`.

Only the error class (`metadata.type`, else the text before the first colon, and only when it is a plain exception type name that scrub leaves unchanged; otherwise the word `Error`), counts, release, first and last seen and the Sentry link are posted, scrubbed like the retro facts; the body says the text is untrusted data. Messages, stack traces, culprits, file names, tags, users and addresses are never read into a post. The state the tool decides from (the count to beat, the release) is read only from text it wrote: the issue body, which it keeps up to date with `gh issue edit`, and the comments whose author is the login `gh api user` reports; a `Count:` of more than 18 digits is ignored. The token goes only to the configured origin: a redirect is refused (no verdict, exit 4), and `FACTORY_SENTRY_URL` must be `https` (plain `http` only for loopback; otherwise exit 2). A release that GitHub would turn into a mention or a cross-reference is posted in backticks, and a link that is not a plain `https` URL is not written. The labels `type:error` and `source:sentry` are created with `gh label create --force` just before the first issue of a poll. Exit 2 for a missing `--repo`, an unknown `--source` or a missing organization or project, 4 without a verdict (the Sentry read or `gh issue list` failed: reason on stderr, no write), 1 when a `gh` write failed (the later errors are still handled). `retro collect` lists the open `type:error` issues as the facts key `errors`, which fills item 5 of the retro report.

## `factory-tools runner`

One headless manager pass, started by the operating system's scheduler.

### `factory-tools runner once`

```
factory-tools runner once [--repo OWNER/NAME ...] [--repo-dir PATH] [--max-minutes N] [--lock PATH] [--agent claude|opencode]
```

Runs `claude -p` (naming the `factory:factory` skill, working directory `--repo-dir`, default here) only when there is work; with `--agent opencode` (default `claude`) the pass is `opencode run --agent manager <prompt>` instead, the prompt naming the `factory` skill and the manager agent that `export --agent opencode` writes, with the same lock, work check, time limit and exit codes (no sign-in exit code 3, a missing `opencode` is exit 1). Work is: an unclaimed ready issue (as `pick` decides), an open pull request on an `f/` branch, an open `status:in-progress` issue whose claim is older than the stale limit, a closed issue still labelled `status:in-review`, or an open `connect-repo` or `disconnect-repo` request (by label, or by a title starting `Connect repository ` / `Disconnect repository `, case-insensitive). The repositories are the `--repo` ones, else `docs/factory/repos.yaml` under `--repo-dir`; with none, it prints `no repository: pass --repo` and exits 1.

One pass at a time: the lock is an OS lock held on an open handle for the whole pass (the pid in the file is information only: a leftover file whose pid is alive counts as a holder only when that process started before the file's modification time (within 2 s), so a reused pid does not block); a second `once` prints `another pass is running` and exits 0, and the lock goes when the pass ends or the runner dies. `--max-minutes` (default 110) kills the pass and everything it started (a job object on Windows, the process group elsewhere, also when the runner is interrupted); the pass is asked to stop 20 minutes earlier.

Every result line and the pass output are appended to `runner.log` beside the lock (default folder: `%LOCALAPPDATA%\factory-tools` on Windows, `$XDG_STATE_HOME/factory-tools` or `~/.local/state/factory-tools` elsewhere), because a scheduler discards what is printed. `runner.log` is capped at 1 MiB: above that it becomes `runner.log.1` (one older generation, replaced each time) and a fresh file starts; on Linux and macOS it is created with mode 0600. A pass interrupted by a signal (or Ctrl+Break) writes its partial output and an `interrupted` line, then the runner exits non-zero with the lock released. The claim comments are read once per tick; a failed read is `gh failed`. When the limit is below a minute the prompt says seconds. On Windows, if the job object refuses the pass, the time limit falls back to `taskkill /T`.

Progress events: the time limit counts awake time. `once` appends `{"kind":"pass-start","at":...}` when the agent has started, so `progress.current_pass` and the retro see the pass. A tick of the wait loop whose gap on the wall clock (`time.time()`) or on the monotonic clock (`time.monotonic()`) is 5 minutes or more over the tick length (0.5 s) is a standby (on Windows the monotonic clock counts sleep, so both jump): `once` appends `{"kind":"standby","at":...,"asleep_minutes":...}` at once, one per standby, and the gap does not count toward the limit. After the pass it appends one `{"kind":"pass-end","at":...,"result":"done"|"timeout"|"failed","wall_minutes":...,"awake_minutes":...}` (awake leaves the gaps out; none when the agent could not start, exit 127). All times are UTC. A run that starts no pass writes none of these. The manager re-dispatches workers whose streams broke across a standby.

Exit codes: 0 pass done, no work, lock held, `gh` failed (the next tick retries) or a pass with no output (a warning line); 1 the pass failed or no repository; 3 signed out (`sign in again`, only when the pass failed); 124 time limit; 2 usage error.

### `factory-tools runner install`

```
factory-tools runner install [--os windows|macos|linux] [--every MINUTES] [--repo-dir PATH] [--agent claude|opencode] [--max-minutes N] [--dry-run]
```

Adds a Task Scheduler task `FactoryRunner` (Windows), the launchd agent `dev.factory.runner` (macOS) or the systemd user timer `factory-runner.timer` with its service (Linux) for `--os` (default: this machine), every `--every` minutes (default 30), running the pass in `--repo-dir`. `--dry-run` prints the entry (`# file: <path>` before each file) and changes nothing. The launchd agent and the systemd service carry the installer's `PATH`, so `claude` and `gh` are found; the Windows task inherits the user's environment. Only launchd's stderr (a traceback) goes to `launchd.log` beside `runner.log` (stdout goes to `/dev/null`; a real install creates the file with mode 0600 before it loads the job, and tightens an existing one), the plist and the systemd service carry `XDG_STATE_HOME` set to the installer's state base, the Windows task runs the quoted `pythonw.exe` beside the interpreter (no console window each tick; `python.exe` when there is none), `install` and `once` exit 1 naming a `--repo-dir` that does not exist, and a re-install runs `launchctl bootout` first (a failure because the job is not loaded is ignored). In the systemd service `%` in `WorkingDirectory=` is written `%%`, and `\`, `"` and `%` in the `PATH` value are escaped. A systemd user timer runs only while the user is logged in unless you run `loginctl enable-linger $USER` once. One machine has one entry (task name `FactoryRunner`); to work several repositories list them in `docs/factory/repos.yaml`.

`--agent opencode` (Linux only; with `--os macos|windows` it exits 1 naming linux) installs the entry for the OpenCode pass: `runner once --agent opencode --repo-dir DIR --max-minutes N`, `--max-minutes` defaulting to 110. It is the systemd user timer above (same `factory-runner` names, so one runner per user) when `systemctl --user` works, otherwise one cron line `*/<every> * * * *` added through `crontab -l` and `crontab -` (every other line kept, a re-install leaves exactly one factory line; `--every` of 60 or more is refused on the cron path). A path or argument with a line break is refused (exit 1, nothing written), `%` is written `\%` in the cron line, a missing `crontab` or a failing `crontab -l` (other than "no crontab") exits 1, and on the systemd path a line says when lingering is off (`loginctl enable-linger`). It refuses to run as root (effective uid 0, also with `--dry-run`) and writes nothing then. The entry holds no token: the pass inherits the environment the owner set up. Cron has no `uninstall` or `status` yet, and the cron line carries no `PATH` (put `opencode` and `gh` where cron finds them).

OpenCode pass environment: `runner once --agent opencode` adds `OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1` and `OPENCODE_DISABLE_EXTERNAL_SKILLS=1` to the inherited environment. Together they drop the `.claude/skills` and `.agents/skills` folders at both the home and the project level (OpenCode 1.19.6, `packages/opencode/src/skill/index.ts:185-203`), so OpenCode does not load personal skills. The factory method comes from the export, personal skills are noise and a leak path, and a skill whose front matter OpenCode cannot parse fails the whole pass. The scheduled entries (systemd timer, cron line) run the same `runner once --agent opencode`, so they get it too. `OPENCODE_DISABLE_CLAUDE_CODE` is not set (project `CLAUDE.md` files still load); a value the caller sets passes through. A team that wants its `.claude` skills runs `opencode run` itself, or removes the switch in a fork of the runner; the runner has no opt-out flag. OpenCode has no switch for `~/.config/opencode/skills` (its docs list only permission rules per skill), so keep that folder free of skills the pass should not see.

### `factory-tools runner uninstall`

```
factory-tools runner uninstall [--os windows|macos|linux] [--dry-run]
```

Removes that entry (`--os`, default this machine). `--dry-run` prints what it would remove.

### `factory-tools runner status`

```
factory-tools runner status [--os windows|macos|linux]
```

Prints `installed` or `not installed` and exits 0; a second line `pass running (pid N)` follows when a pass holds the lock. The skill `run` runs one pass right now.

## `factory-tools plan`

### `factory-tools plan check`

Checks a design and the plan made from it, offline (it never calls `gh`).

```
factory-tools plan check [--design PATH] [--issues PATH]
```

`--design` defaults to `docs/design.md`. Files are read as UTF-8 (a byte order mark is ignored). A claim is a list item (`-`, `*`, `+`, `<n>.` or `<n>)`) outside fenced code; it must carry `[source: X]` with X one of `user`, `assumption`, `README`, `code map`, `spec §<n>` or `file <path>`, else the line `<design>:<line>: untagged claim: <text>` is printed. Fenced code follows CommonMark: an opener is up to three spaces and three or more backticks or tildes (a backtick fence's info string has no backtick), and a fence closes only on the same character with at least the opener's length; a fence that never closes is reported as `<design>:<line>: unclosed fence`. A requirement is a list item starting `R<n>:`; one defined twice is reported as `duplicate requirement R<n>`. With `--issues`, a JSON file holding a list of `{number, title, body}` (what `gh issue list --json number,title,body` prints; pass only the issues the plan created, and give `gh` an explicit `--limit`), each issue cites requirements on exactly one body line `Design: R1, R3` (the form `Design: R<n>(, R<n>)*`, outside fenced code); the output adds `issue #<n> cites no design section`, `issue #<n> has a malformed Design line` (any other text on a `Design:` line, or a second `Design:` line), `issue without a number`, `issue #<n> cites unknown requirement R<k>` and `uncovered requirement R<n>` (coverage is the union of the cited ids). Exit 0 when clean, 1 with one line per gap, 2 with one line when the design cannot be read or decoded, the issues file cannot be read, decoded or parsed, or `--issues` is empty.
