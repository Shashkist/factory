# Project profile: `.factory/factory.yaml`

A project tells the Factory how it works through one file, `.factory/factory.yaml`. The Factory reads and validates it; commands in it are data and are never run by the loader. Unknown keys and duplicate keys are errors at every level. Strings that name something (`methodology`, commands, workflow, spec, owner files) must not be empty. Check a file with:

```
factory-tools profile check [path]
```

The default path is `.factory/factory.yaml`. Each problem prints as `<key path>: <message>` (list items as `[i]`); a problem with the document itself prints as `(file): <message>`; exit 0 means ok, 1 means problems, 2 means the file cannot be read, is not valid YAML or is nested too deeply. Area globs are checked against the repository root (the parent of `.factory/`, else the current directory).

Only `methodology` is required.

## `methodology`

String, required. The version of the Factory methodology the project follows.

```yaml
methodology: "0.1"
```

## `verify`

Mapping of area name to a command group `{cwd, run}`. `run` is a non-empty list of command strings; `cwd` is a string, default `"."`. Default: `{}`.

```yaml
verify:
  manager:
    cwd: labs/manager
    run: [uv run pytest -q, uv run ruff check .]
```

## `exam`

Non-empty list of globs: the acceptance tests. Default: `["**/tests/acceptance/**"]`.

```yaml
exam:
  - "labs/**/tests/acceptance/**"
```

## `protected_paths`

List of globs the Factory must not change on its own. Default: `[]`.

```yaml
protected_paths:
  - ".github/workflows/**"
```

## `required_checks`

List of CI check names that gate a merge. Default: `[]`.

```yaml
required_checks: [manager, web]
```

## `labels`

Mapping of the Factory's label name to the project's label name. Default: `{}` (the Factory's own names). The keys are open for now (the Factory's label set is fixed later), so a typo in a key is not caught yet. Read so far: `ready`, `p0` to `p3` and `incident` (`pick`), `debt` (`pick`, `retro collect`), and `in-progress`, `in-review`, `needs-owner`, `blocked` (`status`, `stale`, `unpark`); defaults are the `status:*`, `priority:*` and `type:incident` names.

```yaml
labels:
  ready: "status:ready"
```

## `limits`

Mapping of positive integers (a boolean is not an integer). Defaults: `ci_rounds: 5`, `review_rounds: 2`, `parallel_issues: 3`.

```yaml
limits:
  ci_rounds: 6
  review_rounds: 3
  parallel_issues: 4
```

## `models`

Mapping of role (`manager`, `exam-writer`, `implementer`, `reviewer`, `researcher`, `retro`) to a non-empty model id. Any other key is an error. Default: `{}`.

```yaml
models:
  manager: opus
  implementer: sonnet
```

## `smoke`

Optional. `null` by default. A mapping with exactly one of `run` (string, with optional `cwd`, default `"."`) or `workflow` (string, a workflow file name).

```yaml
smoke:
  workflow: smoke.yml
```

## Shipping

### `ship`

Optional. A mapping naming the workflows that decide a commit has shipped (read by `factory-tools deploy-status`). Any other key is an error.

- `ci`: the CI workflow's name, a non-empty string. Default `CI`.
- `deploy`: the Deploy workflow's name, a non-empty string. Default: none, meaning the repository ships without a deploy and CI alone decides.

```yaml
ship:
  ci: CI
  deploy: Deploy
```

### `heavy_check` and `changes_check`

Optional, non-empty strings naming CI checks, read by `factory-tools merge-gate` from the profile of `--repo` at the PR's base branch (or from the file `--profile` names). Absent means no rule.

- `heavy_check`: the check a `.github/workflows/` change needs (for example `docker`). Every check named so, or `name (` followed by a matrix leg, must conclude `SUCCESS` on a PR that changes a workflow file (either side of a rename, in any commit); skipped, missing or pending holds the PR. A leg counts only when its check run comes from the `ship.ci` workflow (default `CI`, read from the base profile) and a workflow of that name exists on the base branch (a file under `.github/workflows/` whose `name:` is `ship.ci`); a same-named leg of another workflow is ignored and the HOLD line names its workflow. A commit status never counts. A leg with a details URL is bound to its Actions run (a file of the base branch named `ship.ci`, at the PR head) and to its job (the job's run, head, name and conclusion match the leg's), through that URL; a same-named check whose details URL is not an Actions job is foreign and ignored; an unreadable run or job holds. A check run with neither `workflowName` nor `detailsUrl` (an older `gh`) is counted as before. Without a workflow change a `SKIPPED` heavy check holds unless `changes_check` concluded `SUCCESS`.
- `changes_check`: the path-filter check (for example `changes`) whose success makes a skipped heavy check believable. It never excuses a skipped heavy check on a workflow change (D83 amendment 1).

The gate reads the profile at the base branch, and a profile it cannot read holds every PR. Install a newer factory-tools before a new profile key is added to the base branch.

```yaml
heavy_check: docker
changes_check: changes
```

## Retrospective

### `retro`

Optional. When the retrospective is due (spec section 20, `factory-tools retro due`). Either the word `off`, which turns the trigger off, or a mapping; any other key is an error.

- `every_issues`: closed issues since the last retro, a positive integer. Default 15.
- `every_days`: days since the last retro, a positive integer. Default 3.

```yaml
retro:
  every_issues: 15
  every_days: 3
```

### `debt`

Optional. The tech-debt budget (D118): a mapping; any other key is an error. Without the key `pick` keeps its priority order and `retro collect` uses the defaults below.

- `every_nth_claim`: every Nth claim is a debt issue, a positive integer. Default 5.
- `max_age_days`: an open debt issue older than this many days is listed by `retro collect`, a positive integer. Default 21.

```yaml
debt:
  every_nth_claim: 5
  max_age_days: 21
```

A debt issue carries the label `labels.debt` (default `type:debt`) or has `(review of #<n>)` or `(from #<n>)` in its title.

### `flaky`

Optional. Opts in to quarantine for `factory-tools flaky scan`. A mapping; any other key is an error.

- `quarantine`: the name of the marker the project's test runner skips or isolates (a non-empty string). With it, a test that reaches the flake threshold is reported `quarantined` and its issue names the marker. Without the key nothing is quarantined.

```yaml
flaky:
  quarantine: lf_quarantine
```

### `docs_check`

Optional. Whether `factory-tools docs check` fails on findings: `report` (the default, also when the key is absent) prints them and exits 0, `enforce` exits 1 when there are any. Any other value is an error. The check does not scan the decisions and owner files named under `owner_files` (or their defaults), nor any `STATE.md` or `history.md`.

```yaml
docs_check: report
```

### `sensors`

Optional. A list of project write-time sensors (D127) that `factory-tools sense` runs beside its built-in ones. Each entry is a mapping with exactly these keys, any other key is an error:

- `id`: lower case letters, digits and hyphens; it must not be a built-in sensor id (`issue-body`, `pr-body`, `private-text`, `decision-revert`, `exam-and-code`).
- `pattern`: a glob of the files it checks (`*.md` matches by file name only; a pattern with `/` is matched against the whole path, as given or relative to the working directory, also after any leading folders, and there `*` matches `/` too).
- `mode`: `advisory` (printed, exit 0) or `blocking` (exit 2).
- `forbid`: a regular expression; one finding per line that matches it. Or `require`: a regular expression; one whole-file finding when no line matches it. Exactly one of the two.

Ids must be unique. A problem is reported as `sensors[<i>]...` and makes `sense` exit 4. A catastrophic regular expression (one that backtracks without end) is not stopped by the hook watchdog's soft limit: keep `forbid` and `require` patterns simple. Default: `[]`.

```yaml
sensors:
  - {id: no-todo, pattern: "docs/*.md", mode: advisory, forbid: "TODO"}
  - {id: has-title, pattern: "docs/*.md", mode: blocking, require: "^# "}
```

### `claim_hooks`

Optional (D165). For a repository that has its own issue-claim system: commands the Factory runs next to its own claim, so the two systems agree on who holds an issue. A mapping with these optional keys, each a command template (a non-empty string); any other key is an error:

- `claim`: runs after the Factory's own claim comment is posted. A non-zero exit, a timeout or a command that cannot start means the repository says the issue is taken: the Factory withdraws its own claim, prints one line and `claim` exits 1.
- `heartbeat`: runs after `factory-tools heartbeat`; a failure is one stderr line, `claim hook heartbeat failed: exit <n>`, and nothing else changes.
- `release`: runs after `factory-tools release`; a failure is one such stderr line and the release stands.
- `status`: `factory-tools pick` runs it for each candidate issue before listing it: exit 0 keeps the issue, exit 1 leaves it out, any other exit, a timeout or a command that cannot start leaves it out with one stderr line (fail closed). Name the repository with `--repo` so the hook is asked about that repository's issues only.

A template is split into arguments first, with POSIX `shlex` rules, then the placeholders `{issue}`, `{session}`, `{branch}`, `{worktree}`, `{step}` and `{reason}` are filled into each argument. The command runs without a shell (a step text with quotes or `;` stays one argument), in the repository clone (the folder above the profile's `.factory` folder), and is stopped after 60 s. A placeholder the command has no value for is the empty string (for example `{reason}` on `claim`). `{worktree}` is the new `--worktree` argument of `claim` and `heartbeat`, by default the working directory. An unknown placeholder, an empty or non-string value is a `profile check` problem on `claim_hooks.<key>`; the profile loader never runs a hook. Without the key nothing changes.

```yaml
claim_hooks:
  claim: "python scripts/issue_lock.py claim {issue} --session {session} --branch {branch} --worktree {worktree} --step '{step}'"
```

## `research_hints`

List of strings: places to look when a design question needs research. Default: `[]`.

```yaml
research_hints: [KodeKloud, Killercoda]
```

## `areas`

Mapping of area name to a non-empty list of path globs. Each glob must be relative (no leading `/`, `\` or drive letter) and have no `..` segment; `.` means the whole repository. Each glob must match something under the repository root. Default: `{}`.

```yaml
areas:
  manager: ["labs/manager/**"]
  web: ["labs/web/**"]
```

## `planning`

Optional. `null` by default (planning off). A mapping with `spec` (string, required) and `keep_ready` (positive integer, default 5).

```yaml
planning:
  spec: docs/spec.md
  keep_ready: 5
```

## `owner_files`

Mapping with `decisions` (default `.factory/DECISIONS.md`) and `owner` (default `.factory/OWNER.md`): the decisions and owner files.

`decisions` must be a path relative to the repository root that stays inside it (D160): an absolute path (POSIX `/...`, a drive `C:...`, a backslash or UNC root) or one whose `..` segments leave the root (`../x/DECISIONS.md`, `docs/../../x/DECISIONS.md`) is one problem on `owner_files.decisions`, from `profile check` and from every command that loads the profile. A `..` that stays inside (`docs/../docs/factory/DECISIONS.md`) is accepted. Each repository's retros folder sits beside its decisions file in that repository's own clone, so a decisions file outside the repository has no use.

```yaml
owner_files:
  decisions: docs/factory/DECISIONS.md
  owner: docs/factory/OWNER.md
```

# Full example

```yaml
methodology: "0.1"
verify:
  manager:
    cwd: labs/manager
    run: [uv run pytest -q, uv run ruff check ., uv run mypy app]
  web:
    cwd: labs/web
    run: [npm test -- --run, npm run build]
exam: ["labs/**/tests/acceptance/**"]
protected_paths: ["scripts/laptop/**", ".github/workflows/**"]
required_checks: [manager, web, exam-integrity]
labels:
  ready: "status:ready"
  done: "status:done"
limits:
  ci_rounds: 6
  review_rounds: 3
  parallel_issues: 4
models:
  manager: opus
  implementer: sonnet
smoke:
  workflow: smoke.yml
ship:
  ci: CI
  deploy: Deploy
retro:
  every_issues: 15
  every_days: 3
research_hints: [KodeKloud, Killercoda, iximiuz Labs, Instruqt]
areas:
  manager: ["labs/manager/**"]
  web: ["labs/web/**"]
planning:
  spec: docs/superpowers/specs/2026-11-14-lab-platform-design.md
  keep_ready: 5
owner_files:
  decisions: docs/factory/DECISIONS.md
  owner: docs/factory/OWNER.md
```
