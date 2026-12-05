# Decisions

Every decision and assumption made while building the Factory. When two documents disagree, this file settles it. Each entry: number, title, status line, the decision, why, alternatives, how to revert. Take the next number only right after `git pull --rebase origin main`.

## D1 · Home, builder and migration order (owner, 2026-11-23)
in force · owner · 2026-11-23

**Decision.** The Factory lives in this public repository. Until v0 is done it is built by the Learning Factory manager, which takes issues from here as a second repository (its first multi-repository step, made in `Shashkist/Learning_factory`). v0 moves LF's methodology here; LF keeps only its project profile and continues labs development through this repository's methodology. `factory.shashkist.com` moves here as well. Spec section 17.

**Why.** The owner wants the factory as its own product with LF as client #1; a public repository keeps CI free at the factory's pace.

**Alternatives.** A private repository (paid Actions minutes); a `factory/` folder inside LF, extracted later.

**Revert.** Archive this repository; LF keeps its own copy of the methodology until the switch issue ships.

## D2 · Owner pre-approvals for #6 (dashboard publish) and #7 (runner switch)
in force · owner · 2026-11-23

**Decision.** #6: the owner approves giving this repository's `production` environment what it needs to publish `factory.shashkist.com`, with no value read, printed or committed. GitHub secrets cannot be read back, so LF's values are not copied. Instead an owner script generates a new key `factory-dashboard`, limited on the server by a forced command to writing the dashboard's web root, and sets the environment secrets by piping. The owner runs it; the factory never does. #7: the owner pre-approves switching LF's laptop runner to this repository's plugin and tools. The factory prepares the exact change and the switch-back step; an interactive owner session applies it.

**Why.** The owner's answer on 2026-11-23. Least privilege: a second public repository gets no root key to a shared server.

**Alternatives.** Reuse LF's root deploy key (impossible to read back, and it widens what this repository can do on the server).

**Revert.** Remove the `factory-dashboard` key line from the server and the environment secrets; the runner switch has its own documented switch-back.


## D3 · CI foundation layout: what is the exam, where the gates live, how the incident step is faked (#1)
assumption · manager · 2026-11-23

**Decision.**
- The exam is every file under `tests/acceptance/**`, plus pytest configuration files (`conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg`) anywhere outside `tests/unit/`. Pytest is configured in a root `pytest.ini` (part of the exam), never in `pyproject.toml`, so a code commit cannot change how the exam runs. Code is every path outside `tests/` that is not the exam (`src/**`, `pyproject.toml`, workflows, ...). The CI surface (changed together with the exam only in bootstrap mode) is `src/factory_tools/ci/**` and `.github/workflows/ci.yml`.
- The gates are stdlib-only modules: `src/factory_tools/ci/exam_integrity.py`, `src/factory_tools/ci/junit_gate.py`, `src/factory_tools/ci/incident.py`, each runnable as `python -m factory_tools.ci.<name>` and as a plain file (`python path/to/file.py`), so CI can run the base branch's copy of `exam_integrity.py` with `git show`, as LF does. With no copy on the base branch, CI runs the PR's copy with `--bootstrap` (this first PR); every later PR runs the base copy normally.
- `python -m factory_tools.ci.incident --workflow <name> --run-url <url>` comments `Failed again: <url>` on the open issue titled `Incident: <name> failed` labelled `type:incident`, or opens it with labels `type:incident,priority:p0,status:ready`. It calls `gh` through the command prefix in the environment variable `FACTORY_GH` (a JSON array, default `["gh"]`), so a test can point it at a fake written in Python on any OS.

**Why.** The issue leaves the gate location and the fake `gh` open. Keeping the gates stdlib-only keeps LF's "run the base copy" trick; a root `pytest.ini` closes the gap where `[tool.pytest.ini_options]` in `pyproject.toml` could skip exam cases from a code commit.

**Alternatives.** Gates under `scripts/ci/` as in LF (outside the package, not type-checked by `mypy src`); the incident logic inline in the workflow shell (untestable with a fake `gh` on Windows).

**Revert.** Move the modules and update `ci.yml`; nothing else depends on the paths yet.

**D3 amendment 1 (2026-11-23, review of #9).** (a) The exam is every path under `tests/` outside `tests/unit/` (as in LF), plus the pytest configuration files (`conftest.py`, `pytest.ini`, `.pytest.ini`, `tox.ini`, `setup.cfg`) anywhere outside `tests/unit/`; round 1 showed a `tests/.pytest.ini` from a code commit deselecting exam cases. (b) CI runs the exam with `-c pytest.ini -o addopts="" --confcutdir=tests` and `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, and the JUnit gate from the base branch's copy. (c) Correction: a code commit cannot change how the exam runs *through pytest configuration*; code that runs inside the pytest process (for example `src/sitecustomize.py`) still can, and review stays the guard (#11 closes the known case).

## D4 · Project profile schema, loader and CLI (#2)
in force · factory · 2026-11-23 · revertible

**Decision.** The spec leaves the exact `factory.yaml` schema to the builder (section 14). For #2:
- **Parser and model.** `yaml.safe_load` from PyYAML, the package's first runtime dependency (`types-PyYAML` in dev); never `yaml.load`. The model is frozen dataclasses in `src/factory_tools/profile.py` with a hand-written validator, so every problem carries its key path (`verify.manager.run`) and no further dependency is needed.
- **API.** `load_profile(path, root=None) -> tuple[Profile | None, list[Problem]]`; a `Problem` has `path` (dotted key path, list items as `[i]`, the empty string for the document itself) and `message`. Area globs are checked against `root` only when a root is given; the CLI passes the repository root (the parent of `.factory/` when the file sits there, else the current directory).
- **CLI.** `factory-tools profile check [path]` (console script `factory-tools = "factory_tools.cli:main"`, also `python -m factory_tools profile check`); default path `.factory/factory.yaml`. One line per problem, `<key path>: <message>`, exit 1 when there is any; `ok` and exit 0 when there is none; exit 2 when the file cannot be read or is not valid YAML.
- **Fields and defaults.** `methodology` (string, required). `verify`: mapping area name to `{cwd: string = ".", run: non-empty list of strings}`, default `{}`. `exam`: list of globs, default `["**/tests/acceptance/**"]`. `protected_paths`: list of globs, default `[]`. `required_checks`: list of strings, default `[]`. `labels`: mapping of the Factory's label name to the project's label name, default `{}` (the same names). `limits`: `{ci_rounds: 5, review_rounds: 2, parallel_issues: 3}`, positive integers (a boolean is not an integer). `models`: mapping role (`manager`, `exam-writer`, `implementer`, `reviewer`, `researcher`) to a model id, default `{}`. `smoke`: `null` (default) or a mapping with exactly one of `run` (string, with optional `cwd`, default ".") or `workflow` (string). `research_hints`: list of strings, default `[]`. `areas`: mapping name to a non-empty list of globs, default `{}`. `planning`: `null` (default, off) or `{spec: string (required), keep_ready: positive integer = 5}`. `owner_files`: `{decisions: ".factory/DECISIONS.md", owner: ".factory/OWNER.md"}`. Unknown keys are errors at every level.
- **Docs.** `docs/profile.md` has one `## \`<field>\`` heading per top-level field, in model order, each with its type, default and an example; a full example closes the page.
- The Learning Factory example profile is `tests/fixtures/learning_factory.yaml` (part of the exam under D3 amendment 1).

**Why.** Key paths need a validator that walks the document; dataclasses keep the model typed for `mypy --strict` without pydantic. PyYAML is the common YAML reader and `safe_load` constructs only plain data, which is what criterion 4 asks.

**Alternatives.** pydantic (error paths built in, a heavy dependency for one file); TOML through the standard library `tomllib` (no dependency, but the spec names `factory.yaml`).

**Revert.** Revert the #2 squash commit; nothing else reads the profile yet.

## D5 · #3 is sliced into three issues; module and command names of the tools package
in force · factory · 2026-11-23 · revertible

**Decision.** #3 ports five scripts and their tests (several thousand lines), far over one reviewable PR. It is sliced, each slice one PR, and #3 closes when all three are merged:
- **#12 claims**: `issue_lock.py` → `src/factory_tools/claims.py`, command `factory-tools claim|release|heartbeat|status|stale` (criteria 1, 2 and 5 of #3 for claims).
- **#13 progress and crew**: `factory_progress.py`, `_hook_io.py`, `factory_crew.py` → `src/factory_tools/progress.py`, `hook_io.py`, `crew.py`, command `factory-tools progress add|hook|pass-start|pass-end|runner-state|render|publish` (criteria 1, 3, 4 and 5 for progress). The port starts from LF's copy after LF #558 (bounded publish, LF D147).
- **#14 CI paths, incident gate and docs**: `ci_paths.py`, `incident_gate.py` → `src/factory_tools/ci/paths.py`, `ci/incident_gate.py` (stdlib-only, runnable as files, like the D3 gates); `docs/tools.md` for every command of the three slices.
All commands hang off the one CLI `factory_tools.cli:main` that #2 creates (`factory-tools profile check`), so each slice depends on #2. LF's tests for a ported script are ported by the exam-writer, with only import and path changes, into `tests/acceptance/ported/` (they are that slice's exam); every other change to a test is listed in the PR. LF keeps its own copies until #7 switches it over (spec G8).

**Why.** A port of this size cannot be reviewed in one PR; three slices follow the scripts' own seams (claims, live view, CI). One CLI module avoids three PRs racing to create it.

**Alternatives.** One PR for all of #3 (too large to review); one CLI per module (three console scripts instead of one `factory-tools`).

**Revert.** Close #12 to #14 and reopen #3 as one piece.

**D4 amendment 1 (2026-11-23, review round 1 of #15).** (a) `models` keys must be one of the five roles; an unknown role is an error at `models.<key>`. (b) An area glob that is absolute (`/x`, `C:/x`) or has a `..` segment is an error at `areas.<name>[i]`, with or without a root; `.` and `./` mean the whole repository and match when the root exists; a glob the path library cannot handle is reported (`invalid glob`), never a traceback. (c) A duplicate key in any mapping is an error at its path; input nested too deeply is a fatal problem (exit 2). (d) `exam` must be a non-empty list, and `methodology`, every `verify` command, `smoke.run`, `smoke.workflow`, `planning.spec` and both `owner_files` values must be non-empty strings. (e) A problem with the document itself prints as `(file): <message>`. (f) `labels` keys stay open for now (the Factory's own label set is fixed by the plugin issue, #4), so a typo there is not caught yet. (g) The exam must be harmless even when the code under test is wrong: its "nothing runs" strings only create marker files, never delete. Because (g) and the new cases change the exam after code was committed, #2 is rebuilt as `f/2-project-profile-2`: an exam-only commit first, then the code commit with the fixes (LF D103).

## D6 · #2 merges after review round 2 on the manager's own fix
in force · factory · 2026-11-23 · revertible

**Decision.** Review round 2 of #16 had one blocking finding: the duplicate-key walk followed YAML aliases with no visited set, so a 354-byte file took 54 s to load. The manager fixed it (e2a6962: each container is visited once, plus a unit test where an 8-level alias file loads in under 5 s), CI passed, and #16 merges without a third round, as Learning Factory does after two rounds (LF D145). The round-2 non-blocking findings go to a follow-up issue: compare constructed keys, not raw text (`1` vs `"1"`, `yes` vs `true`); backslash area globs behave differently on Windows and Linux; an empty glob is reported only with a root; Windows absolute globs only in unit tests, not the exam.
**Revert.** Revert the #2 squash commit.

## D7 · #12 review round 1: no fallback to one owner's repository; rebuilt with an exam-first commit
in force · factory · 2026-11-23 · revertible

**Decision.** Review round 1 of #18 (#12) asked for changes. Fixes, all in the code commit:
- (a) With no `origin` and every repository unreadable, `status` and `stale` exit 1 (they printed "No issues are claimed." with exit 0, the false reassurance that invites a double claim).
- (b) No fallback to `Shashkist/Learning_factory` when there is no repository in the current directory: without an origin, only the list file's entries are used (no repository inserted, no warning); with no file and no `--repo`, exit 1 and say "pass --repo". `claimed()` uses the current repository, not LF's hard-coded one.
- (c) The default repository is the one `gh` itself targets (`gh repo view --json nameWithOwner`), so a fork checkout with an `upstream` remote never mislabels rows; `origin` is the fallback when that call fails.
- (d) With `--repo` and no explicit list file, the default list file is still read when it exists, silently, only for clone paths, so `stale` keeps printing LF's `git -C <clone>` take-over line (spec G8).
- (e) Repeated `--repo` values are de-duplicated case-insensitively, keeping order.
The exam gains cases that a wrong port passed: heartbeat and release on a repository that is not the fake's default; every named repository unreadable gives exit 1; `status` in a checkout with an origin and no `--repo` reads that repository. Because the exam changes after code was committed, #12 is rebuilt as `f/12-claims-2`: the original exam, an exam-only commit with the new cases, then the code (D4 amendment 1, LF D103). #18 is closed for the new PR.

**Why.** A tool every client installs must not read one owner's repository by default, and must never report "no claims" when it could read nothing.

**Revert.** Revert the #12 squash commit; LF's `scripts/issue_lock.py` is unchanged.

## D8 · #13 review round 1: plain-file run, watchdogs on every entry point, a distrustful repository list
in force · factory · 2026-11-23 · revertible

**Decision.** Review round 1 of #19 (#13) asked for changes. Fixes for the code commit:
- (a) `progress.py` runs as a plain file with only the standard library, as LF's script does: the `src` path is set before the package imports when run as a script, PyYAML is imported only when `LF_REPOS_FILE` is set, and `crew` is imported lazily inside the crew render, as in LF.
- (b) The hook watchdog (LF #230) and the publish watchdog (LF #558, LF D147) start on every entry point: a `run(argv)` starts them for `hook` and `publish` and then calls `main`; the plain-file `__main__`, `python -m factory_tools.progress` and `factory-tools progress` all go through `run`. `main()` itself starts no watchdog, so in-process tests are not killed.
- (c) The repository list is not trusted: a file over 64 KB is refused; only string `repo` values matching `owner/name` (`^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$`) count, deduplicated without regard to case; any parse problem, including `RecursionError` and `MemoryError`, falls back to the built-in pair with one stderr line. Values are never expanded with `str()` on arbitrary objects (alias bombs).
- (d) The list is loaded once per process, keyed on path, size and modification time.
- (e) Events store the full canonical repository name (the default's name when no `--repo` is given); only `render` maps the default repository to the `""` lane. If a ported LF test pins the stored `""`, the implementer keeps LF's stored form and the manager amends this entry.
The exam gains cases that wrong code passed: a listed name with a dot (`re.escape` dropped), the lookalike `Shashkist/factory.evil.com`, both watchdogs through `python -m factory_tools progress`, the plain-file run under an interpreter without the package or PyYAML (`-S`), and bad repository files (alias bomb, deep nesting, oversized, invalid entries) that must fall back within seconds. #13 is rebuilt as `f/13-progress-2`: the original exam, an exam-only commit with the new cases, then the code (D4 amendment 1, LF D103). #19 is closed for the new PR. Scrub gaps carried over unchanged from LF (unscrubbed runner note and pass result, `ftp://`, `//host`, UNC paths, short `AKIA` keys, double-encoded dots) go to a follow-up issue in both repositories; they are not regressions.

**Why.** The live page is public: its publisher must stay bounded on every entry point and must not let a malformed list widen what it publishes.

**Revert.** Revert the #13 squash commit; LF's scripts are unchanged.

**D7 amendment 1 (2026-11-24, review round 2 of #20).** Round 2 had one blocking finding: in-process calls of `cmd_status`, `cmd_stale` and `claimed()` asked the real `gh` for the default repository, ignoring the injected runner (16 real calls from the ported "no network" tests; 12 ported tests failed outside a git checkout). Fixed in 6ae19f3: only the command-line handlers resolve the scope; a direct call keeps LF's behaviour; `claimed()` names every repository with `-R`; an explicitly named unreadable `--repos-file` warns; the `origin` fallback drops `scheme://userinfo@` before matching (rule 7). The ported exam passes from an exported copy outside any checkout (185 passed). As in D6, #20 merges on green CI without a third round. The remaining exam gap (the fake's `gh repo view` always equals `origin`) is #21.

## D9 · #14: the CI path classifier and the incident gate live in `factory_tools.pipeline`, not under `factory_tools.ci`
in force · factory · 2026-11-24 · revertible

**Finding.** #14's scope names `src/factory_tools/ci/paths.py` and `src/factory_tools/ci/incident_gate.py`, and its exam (first try, branch `f/14-ci-tools`, exam c920fc2) imports `factory_tools.ci.paths` and `factory_tools.ci.incident_gate`. D3 makes all of `src/factory_tools/ci/**` the CI surface, and exam integrity refuses a PR that changes the exam together with the CI surface (the #1 exam pins this with `src/factory_tools/ci/gate.py`). So no PR can carry #14's exam and its code: `exam_integrity origin/main HEAD` says `PR changes the exam together with the CI surface`.
**Decision.** Keep the #1 rule as strict as it is. The two modules go to a new package `src/factory_tools/pipeline/` (`paths.py`, `incident_gate.py`), run as `python -m factory_tools.pipeline.<name>` and as plain files; CLI commands stay `factory-tools ci-paths` and `factory-tools incident-gate`. The exam is corrected in an exam-only commit on a fresh branch `f/14-ci-tools-2` (module paths only; every case stays), then the code follows. The first branch `f/14-ci-tools` (pushed, no PR) is deleted.
**Alternatives.** Narrow the CI surface to the gate scripts (`exam_integrity.py`, `junit_gate.py`, `incident.py`): loosens an older exam's rule. Land the code before its exam: breaks exam-first.
**Revert.** Move the modules back under `ci/` once the CI surface is narrowed by its own decision.

## D10 · #4 is sliced into three issues
in force · factory · 2026-11-24 · revertible

**Decision.** #4 (the methodology as a Claude Code plugin) ports one skill and four agents, adds a profile-driven renderer and a methodology document: more than one reviewable PR. It is sliced, each slice one PR, and #4 closes when all three are merged:
- **#27** `plugin/.claude-plugin/plugin.json` and the four role agents, generic (criteria 1 and 2 of #4, and criterion 3 for the agents).
- **#28** the manager skill with project facts rendered from the profile (`factory-tools methodology render`), criterion 4, and criterion 3 for the skill. Depends on #27.
- **#29** `docs/methodology.md`. Depends on #28.
**Why.** The agents are small and self-contained and establish the plugin layout and the validation test; the skill depends on that layout and needs the renderer; the document describes both.
**Alternatives.** One PR for #4 (skill, agents, renderer, docs and the paragraph checklist together are too large to review well); skill first (the validation and forbidden-words tests would land with the larger piece).
**Revert.** Close #27 to #29 and build #4 as one piece.

## D11 · #22: issue titles on the live page are capped at 120 characters, not 90
in force · factory · 2026-11-24 · revertible

**Finding.** #22's exam keeps a listed repository link on both sides of each removed form in the issue title. For the longer forms that is about 105 characters; with the 90-character cap the second link is cut mid-URL and redacted to `<url>`, so no implementation can pass the exam.
**Decision.** `progress add` caps the title at 120 characters (as the runner note already is). Scrubbing runs in `render` on the stored, already capped text, so a cut can only remove more, never leak a half form. No older exam pins 90.
**Alternatives.** Shorten the exam's cases (weakens the "listed link next to a removed form" guard for titles); scrub before the cut (a cut could then split a listed link anyway).
**Revert.** Set the cap back to 90 in `progress.py` and drop the six title cases of `test_a_listed_link_next_to_a_removed_form_is_kept` in an exam-only commit.

**D11 amendment 1 (review round 1 of #30, 2026-11-24).** "A cut can only remove more" was wrong: cutting at the cap before scrubbing left the head of a form that its rule no longer matched (a 19-character key id, a 31-character token, three IP octets). `clean` now scrubs the whole text first, then cuts, and a cut inside a word drops that partial word before the ellipsis (a cut that lands right after whitespace, or right before it, keeps every whole word); `render` scrubs again. The 120-character title cap stays.

## D12 · #6 publishes through Learning Factory's existing publisher: no new key, no owner step (owner, 2026-11-24)
in force · owner · 2026-11-24 · revertible · supersedes the #6 half of D2

**Decision.** The owner asked for #6 sooner and without an owner step. This repository gets **no** production secrets and no server key, and the owner script from D2 is not written. The dashboard's code moves here: the page, the snapshot builder for every connected repository, and their tests. Learning Factory's existing `factory-dashboard.yml` keeps the only publish credentials and publishes, split in two:
- a **build job with no secrets** checks out this repository at a commit SHA pinned in LF (a pin change is an LF PR), reads both repositories' public GitHub data, and builds the site as an artifact;
- the **publish job** (LF's `production` environment) only downloads that artifact and copies its files. It runs no code from this repository, so nothing here can reach LF's key.

**Why.** No new key on a shared server and no owner step; the owner's request of 2026-11-24. Running this repository's code only without secrets keeps D2's least-privilege intent.

**Alternatives.** The D2 owner script (a new forced-command key and environment secrets here): needs the owner. A reusable workflow called with `secrets: inherit`: hands LF's root key to code from another repository.

**Revert.** Go back to D2: the owner script, this repository's own `production` environment, and LF stops publishing.

## D13 · #6: the dashboard is the package `factory_tools.dashboard`, built by `python -m factory_tools.dashboard build`
in force · factory · 2026-11-24 · revertible

**Decision.** The factory-side half of #6 (criteria 1, 3 and 4) is one PR; the Learning Factory half (criteria 2 and 5: the pinned checkout in LF's `factory-dashboard.yml`) is a paired LF issue that depends on #6.
- Code: `src/factory_tools/dashboard/` holds the snapshot builder ported from LF's `labs/factory-dashboard/build_snapshot.py` and the page (`index.html`, `app.js`, `styles.css`, `theme.js`) under `static/` as package data.
- Entry point: `python -m factory_tools.dashboard build --repos <repos.yaml> --out <dir> [--fixtures <dir>] [--now <iso>]` writes `<dir>/snapshot.json` and copies the page next to it. `--repos` reads LF's `docs/factory/repos.yaml` format (a list of `- repo: owner/name`; other keys ignored). It needs no secret: only public GitHub data through `gh` with the token the job already has.
- Per repository, `DECISIONS.md` and `OWNER.md` are read from `docs/factory/` of that repository's default branch through the public contents API (in fixtures mode from `<fixtures>/<owner>__<name>/`). `STATE.md` is never read: the public build never published it (LF D14).
- The snapshot keeps LF's current shape, and every lane, issue row, PR, run, decision and owner item carries `repo`; counts are also given per repository. The page shows a repository tag on every lane and issue row.
- The PR is larger than the ~400-line guide because most of it is LF code moved as is; the reviewer compares it with LF's source.

**Why.** One importable package with its page as package data is what a pinned checkout can run in a job with no secrets (D12); the contents API keeps the build to public data without checking out every repository.

**Alternatives.** A top-level `dashboard/` folder outside the package (the page and builder would version apart); checking out every connected repository in the build job (more checkout steps in LF's workflow for two small files each); splitting the page and the builder into two PRs (the page test needs the new snapshot shape).

**Revert.** Delete `src/factory_tools/dashboard/`; LF keeps building from `labs/factory-dashboard/`.

## D14 · #22: round-2 findings are fixed by the implementer and verified by a fresh reviewer, no third full round
in force · factory · 2026-11-24 · revertible

**Decision.** Review round 2 of PR #30 (at 2a050b6) found four blocking items (Unicode-aware lookarounds in the scheme, token and IP rules; a raw worker id; event `at` copied raw and able to crash `render`) and one nit. Each has a concrete failing input and a one- or two-line fix. The implementer applies them, adds each failing input as a unit test (not an exam change), and a fresh reviewer checks only those fixes; its verdict is posted as `Review round 2: APPROVE|CHANGES at <new head>` (as LF D148 amendment 3). On CHANGES, the leftovers become a follow-up issue and #30 waits.
**Why.** The findings are narrow and mechanical; a third full review round would re-read 600 lines to check five regexes. The limit of two rounds stays.
**Alternatives.** Merge now and open a follow-up (ships known leaks to a public page); a third full round (breaks the two-round limit).
**Revert.** Close the fix commit's PR head back to 2a050b6 and treat the five items as a follow-up issue.

**D14 amendment 1 (2026-11-24).** Round-2 finding 3 asked to keep a worker id only when it is exactly 8 hex characters. The older ported exam `test_pass_start_compared_as_datetimes_not_strings` uses the ids `early` and `late` and expects them shown as is, so that rule would weaken nothing but would break an older exam. The id is kept when it is 1 to 12 lowercase ASCII letters or digits (`[a-z0-9]{1,12}`), and hashed with `short_id` otherwise. That still hashes the round-2 leaks (`name.surname`, a `ghp_` value: a dot, an underscore or more than 12 characters). The scheme lookbehind is `(?<![a-z+.-])` (no digits), so `1sftp://host/x` is redacted too.

**D14 amendment 2 (2026-11-24).** The verification of ab981da found a regression the fix itself introduced (an IP followed by a full stop passes whole) and the rest of finding 9 (a naive event time still makes `render` raise). Merging #30 and fixing later would ship the regression to the public page, so the leftovers (A, B and nit C of the verification comment) are fixed on #30's own branch, each failing input as a unit test, and one more fresh reviewer verifies only them. #30 merges only on that APPROVE.

**D13 amendment 1 (review round 1 of #32, 2026-11-24).** `snapshot.json` keeps `lanes` (in-progress and in-review issues per repository: repository, number, title) although the page draws its lanes from the laptop's `live.json`: #6's exam requires it, and every field in it is already shown on the page in the queue and issue rows. This is the one named exception to LF D14's "only what the page shows". `repos` (per-repository counts) is rendered in the counts card.

## D15 · #29: the README's install command assumes the marketplace name `factory` until #7 adds the manifest
assumption · factory · 2026-11-24 · revertible

**Decision.** The repository has `plugin/.claude-plugin/plugin.json` (plugin `factory`) but no `marketplace.json`. #29 asks for the install command in the README, so it reads `/plugin marketplace add Shashkist/factory` then `/plugin install factory@factory`, with one line saying the marketplace manifest arrives with the plugin switch (#7). #29 adds no manifest.
**Why.** A manifest decides how clients install and update the plugin; that belongs to #7, where the first client switches and can test it end to end.
**Alternatives.** Add a minimal `marketplace.json` in #29 (untested install path in a docs PR); leave the command out (fails #29's criterion).
**Revert.** #7 writes the real marketplace name into the README; if it differs, the README line changes there.

## D16 · #35: a PR that closes an issue in another repository holds, as in Learning Factory
in force · factory · 2026-11-24 · revertible

**Decision.** #35 says the session must hold "the claim on every issue the PR closes, in every repository". The port keeps LF's gate behaviour: a closing keyword naming an issue in another repository holds with the reason "another repository", and every same-repository issue the PR closes needs this session's claim.
**Why.** GitHub closes only same-repository issues on merge, so a cross-repository `Closes` line is a mistake or an attempt to borrow another repository's claim; holding is the stricter reading and matches the ported exam.
**Alternatives.** Look up the claim in the other repository and merge if held (more `gh` reads, and the issue still would not close on merge).
**Revert.** Teach `merge-gate` to read the claim in the named repository and drop the hold.

## D17 · #35: the exam's fake `gh api` resolves a full repository path without `-R`, as the real `gh` does
in force · factory · 2026-11-24 · revertible

**Decision.** The real `gh api` has no `-R`/`--repo` flag; it takes the repository from the path (`repos/<owner>/<repo>/commits/<oid>`) or fills the `{owner}/{repo}` placeholder from the current checkout (or `GH_REPO`). The first exam of #35 (`tests/acceptance/fake_gh_merge_gate.py`) only resolved a commit when the call carried `-R`, so the first build had to call the full path and then fall back to the placeholder plus `-R`, a call that fails on the real `gh`. The exam-writer corrects only the fake in an exam-only commit: an `api` call with a full `repos/<owner>/<repo>/...` path resolves to that repository with or without `-R`; the placeholder still resolves to `-R` or the default repository. The `-R` in the criteria stays on `pr view` and `issue view`, which have it. The code then calls the full path only, with no fallback. #35 is rebuilt as `f/35-merge-gate-2` (exam commit, exam-only fix, code), because exam integrity refuses an exam commit after code (LF D103).
**Why.** An exam that rewards a call the real tool rejects proves nothing; the fix makes the fake match the real `gh` and does not loosen any case (no case asserts `-R` on `api`).
**Alternatives.** Keep the fallback (dead code on the real `gh`, and a hidden second read path); pass `GH_REPO` in the environment (the fake ignores it, the same exam change is needed).
**Revert.** Restore the fake's `-R`-only resolution and the fallback call.

## D18 · #42: how Learning Factory's page exams are ported, and which cases stay behind
in force · factory · 2026-11-24 · revertible

**Decision.** The page cases LF removed in #571 (LF D150) are ported to `tests/acceptance/ported/` from LF commit 29e3bf3, changing only paths and names, with these adaptations and omissions:
1. **Harness.** The #51, #68 state and #68 lanes cases run on `tests/acceptance/dashboard/dom_harness_6.js` (the #68 harness plus snapshot and page output). #481 keeps a copy of LF's `dom_harness_481.js`, which serves `snapshot.json` per step. Node is required, never skipped.
2. **Worker ids in the #51 fixtures.** The package reducer hashes a worker id that does not match `[a-z0-9]{1,12}` (D14 amendment 1), LF's did not. The fixture ids `w-mgr`, `w-exam`, `w-impl`, `w-rev` become `wmgr`, `wexam`, `wimpl`, `wrev`; every assertion is unchanged.
3. **Reducer-only and script-only cases are not ported** (#68 state: 9; #68 lanes: 2; #487: 2; #504: 4; #551: 3 redaction cases): the reducer is checked by `ported/test_factory_progress.py` and #22's redaction exam. Deploy cases (#51: 3 nginx cases; #19 and #18: installer, nginx, builder and workflow cases) test LF's deployment, not this page.
4. **Three LF #18 builder cases are added** (LF D150 amendment 1): in-progress claim wins over in-review, fallback to an in-review claim, open-incident throughput. They run `python -m factory_tools.dashboard build --repos --fixtures --now` on LF's `issue18` fixtures copied to `ported/fixtures/issue18/`; assertions unchanged (the package adds `repo` to the claim, which they ignore).
5. **Repository tags.** No case needed adapting: with no `repos` in the snapshot the page falls back to an empty repository prefix, so lane labels stay `#86`. The `factory#7` form stays covered by #6 c3.
Every ported file starts with a "Ported from ... 29e3bf3" comment listing what was left out. The page passed every ported case, so no page fix follows.
**Why.** The live page at factory.shashkist.com had no behaviour exam since LF #571; the cases are ported where the page lives.
**Alternatives.** Port LF's #51 and #68 harnesses as well (three near-identical fake browsers); port the reducer cases a second time (duplicates `ported/test_factory_progress.py`).
**Revert.** Delete the ported page files and `dom_harness_481.js`.

## D19 · #45: how the per-repository dashboard is addressed and split
in force · factory · 2026-11-24 · revertible

**Decision.** The exam of #45 (a683711) fixes these choices:
- The bar is a `<nav>` with one tab per repository in data order; the selected tab carries `aria-current`; each tab shows a count.
- The address is the hash `#/<short name>` (for example `#/factory`); a click sets it, a reload keeps it, back returns. No hash, or an unknown name, opens the host repository, which is the first repository listed in the data (the data names no host; the page already took the first key as host).
- The laptop runner's state (running or idle, pass, last check) sits outside `<main>`, on every view.
- Every block inside `<main>` shows the selected repository only, including throughput (lead time per repository) and the pipeline claim (per repository). The snapshot keeps its top-level `claim` for the older #6 exam and adds the per-repository data next to it.
- #44 (an idle runner still shows live lanes) is not folded in; it stays its own issue.
**Why.** A hash address works on a static page with no server routing; the first-listed host matches today's page; per-repository throughput and claim follow from "every block shows only the selected repository".
**Alternatives.** `?repo=` (a reload refetches the page, no gain); a host flag in `repos.yaml` (a data change for one bit the order already gives); fold #44 (a larger PR for a separate defect).
**Revert.** Drop the bar and the hash routing; the page shows both repositories mixed as before #45.

**D19 amendment 1 (build of #45, 2026-11-24).** Four #6 exam cases assert the mixed page #45 replaces: `test_c3_every_queue_row_shows_its_repository`, `test_c3_every_lane_shows_its_repository`, `test_c3_every_issue_row_in_the_stations_view_shows_its_repository` (each wants both repositories' rows on one page, tagged `factory#7`) and `test_c3_the_two_repository_snapshot_renders_without_errors_or_unsafe_markup` (renders the mixed page). The owner's issue #45 says the per-repository view "replaces today's one page that mixes both repositories (#6)" and drops the prefix inside a view, so these cases are loosened as the issue requires: an exam-only commit rewrites them to the per-repository form (each repository's view shows every one of its own queue rows, lanes and station rows, and none of the other's; every repository's view renders without errors or unsafe markup). No other #6 case changes. Exam integrity refuses an exam commit after code, so the PR is built as `f/45-repo-tabs-2`: the #45 exam a683711, the exam-only rewrite, then the code 6276b51.

**D19 amendment 2 (review round 1 of #51, 2026-11-24).** The SHAs above are from before the rebase: on PR #51 the #45 exam is 8127e13, the #6 rewrite 6cc3c6e, the code c7e31b5. Round 1 (CHANGES at c7e31b5) found two blocking defects the exam missed: a malformed address (`#/%`) throws and leaves a blank page that mixes both repositories, and the Live block keeps the other repository's agent sub-steps, log rows and crew nodes with the prefix dropped. Exam integrity refuses an exam commit after code, so the PR is rebuilt as `f/45-repo-tabs-3`: the two exam commits, an exam-only commit for findings 1-4 (malformed address opens the host; shared live data is split per repository; per-repository counts; a repository entry without `throughput` still renders), then c7e31b5 with the fixes for findings 1-5, 7 and the nits. Two repositories with the same short name under different owners share one address; that limit is accepted for now (each member sees only their own projects), and `#/owner/name` is the fix if it ever happens.

**D19 amendment 3 (merge of #45, 2026-11-25).** The rebuilt PR is #53 (squash c28cd6d): exams ed7a11c, 0852da0, the round-1 exam-only commit f266cf5, then the code e8752dc (cherry-pick of c7e31b5) with the round-1 fixes b4ac815 and 3a82b1f. An agent's earlier sub-step details, which the #45 exam requires in `<main>`, are shown in its lane, because the ported #481 case keeps the agent card unchanged. Review round 2 APPROVE at 3a82b1f; its non-blocking findings (worker matching, crew titles, lane detail length, the view with no snapshot, unused code) are #54. Learning Factory's live page shows #45 only after its pin moves (LF #583).

## D20 · #47: the round-1 fixes are rebuilt on a new branch, and the prune refuses a `--repo` that is not the clone's `origin`
in force · factory · 2026-11-25 · revertible

**Decision.** Review round 1 of PR #55 (CHANGES at 49a57e0) found two blocking defects the exam missed: removing a finished worktree also deletes a worktree or repository nested inside it, and `--repo` is never checked against the clone the command runs in. Exam integrity refuses an exam commit after code, so the PR is rebuilt as `f/47-worktree-prune-2` (as D17, D19): the #47 exam b5289ec, an exam-only commit for the review's exam gaps 8-12 (dry run with a prunable worktree, dry run that would need a fetch, index mtime under dry run, nested worktree or `.git` below the top level is kept with a reason naming it, `--repo` not matching `origin` exits non-zero and removes nothing), then the three code commits with the fixes for findings 1-6. A worktree is kept when another `git worktree list` entry, or any `.git` file or directory below its top level, lies inside it. The skill says to run the prune from each repository's own clone. #55 is closed pointing at the new PR.
**Why.** A nested worktree holds another session's uncommitted work; keeping the parent is the only safe choice without inspecting every level. Refusing a mismatched `--repo` prevents judging a live worktree by another repository's claims.
**Alternatives.** Recurse into nested worktrees and judge each (more code, same outcome for the parent); infer the repository from `origin` and drop `--repo` (breaks the shared CLI shape with `issue_lock`).
**Revert.** Drop the nested check and the `origin` comparison; the PR returns to 49a57e0's behaviour.

**D20 amendment 1 (before the PR, 2026-11-25).** The review of Learning Factory's twin script (LF #586 round 1, LF D153) reproduced data loss on Windows: removing a worktree that holds a directory junction empties the junction's target outside the worktree. Since `f/47-worktree-prune-2` was not pushed yet, its exam gained two more exam-only commits before the code: fe2fa02 (the round-2 gone-folder case no longer requires git to keep an empty `.git/worktrees`, which git deletes with the last entry) and one for links (junction or symlink inside a finished worktree, a link back into its own worktree, a nested bare repository, and a `--repo` mismatch with a prunable worktree present). The code keeps a worktree when any entry below its top level is a link, a `.git` entry or a bare repository, or cannot be read.

## D21 · #54: a crew title moves to another repository only when the short name stands right before the reference
in force · factory · 2026-11-25 · revertible

**Decision.** Review round 1 of PR #58 (CHANGES at 5847b49) showed that criterion 2 read literally ("a title that names a repository short name as a whole word") moves host crew nodes into the factory view whenever a Learning Factory title mentions the factory ("Implement #583 factory package pin", "Fix #26 Factory dashboard incident", "Learning-factory #4"), a mixed view as common as the one it fixes. A crew title is placed in another repository's view only when that repository's short name stands directly before the reference, optionally with `PR` or `issue` between: `factory #53`, `factory PR #53`, `factory issue #53` (case-insensitive, whole word on the left). An empty short name never matches. As in D20, exam integrity refuses an exam commit after code, so the PR is rebuilt as `f/54-dashboard-repo-followups-2`: the #54 exam, an exam-only commit with the new cases (host titles that mention the factory elsewhere stay in the host view; `Learning-factory #4` stays in the host view; an empty short name in live data does not capture titles), then the code. The unrepositoried workers row (round-1 finding 2) goes to a follow-up issue.
**Why.** The spec allows no mixed view; the adjacent form is how the factory's own titles name a second repository's item, and it keeps every exam case of #54 as strict as written ("Review round 2 of factory PR #53" still moves).
**Alternatives.** Whole word anywhere in the title (the PR's first version; misplaces host work about the factory); require the `owner/name#n` prefix only (breaks the #54 criterion 2 case).
**Revert.** Return `crewRef` to the whole-word match and drop the new exam cases.

## D22 · #5: reusable CI workflows ship in four slices, and the judge code is fetched at `job.workflow_sha`
in force · factory · 2026-11-25 · revertible

**Decision.** #5 is sliced into four issues of one PR each: (A) #5, the reusable `exam-integrity.yml` and `junit-gate.yml` (`on: workflow_call`); (B) #61, this repository's `ci.yml` calls them; (C) #62, the reusable incident workflow; (D) #63, `docs/ci.md` and the tag `v0.1.0`. A reusable workflow fetches the judge code (`factory-tools`) from `job.workflow_repository` at `job.workflow_sha`, the GitHub contexts for the workflow that defines the running job (GitHub changelog, August 2026), so a caller pinned to a tag or SHA runs exactly that commit's judge and never `main` or its own PR's code. Dogfooding (B) calls the workflows by a full SHA of `main`, which the #1 pinning case requires and Dependabot keeps current; on a PR this runs main's judge, the same "base branch copy decides" property `ci.yml` has today.
**Why.** One PR for all of #5 is well over the ~400-line limit, and a PR cannot call a reusable workflow that is not on `main` yet, so A must land before B. `job.workflow_sha` needs no extra input from the caller and no `id-token: write`; a caller-supplied ref input could drift from the pinned `uses:` ref.
**Alternatives.** A required `factory-ref` input the caller sets to its pin (can disagree with the `uses:` ref); the OIDC `job_workflow_sha` claim (needs `id-token: write` in every client); a local `uses: ./.github/workflows/...` for dogfooding (runs the PR's own copy of the judge).
**Revert.** Merge the four issues back into #5, and replace `job.workflow_sha` with a `factory-ref` input.

## D23 · #5 review round 1: the JUnit gate runs in its own job, exam paths become #65, and the PR is rebuilt
in force · factory · 2026-11-25 · revertible

**Decision.** Review round 1 of PR #64 (CHANGES at 6ebc057) found that PR code run by the caller's exam command can replace the JUnit judge or its interpreter before the gate step, that exam integrity's extra `git fetch` fails on private callers, that the exam misses several weakened versions, and that the issue's exam-paths input is missing. (1) `junit-gate.yml` becomes two jobs: `exam` (caller checkout, the exam command, report uploaded as an artifact with a per-call name) and `gate` (`needs: exam`, `if: ${{ !cancelled() }}`; checks out only the judge at `job.workflow_sha`, downloads the report, runs `/usr/bin/python3 -I`). (2) Exam integrity verifies `origin/<base>` exists (full-history checkout) instead of fetching, and refuses a non-PR event loudly. (3) The exam-paths input and the judge change it needs are split into #65; the workflow header states the top-level `tests/` limit until then. (4) As in D17, D19 and D20, exam integrity refuses an exam commit after code, so the PR is rebuilt as `f/5-reusable-exam-workflows-2`: the #5 exam (a978b10), an exam-only commit for the round-1 exam gaps, then the code. `timeout-minutes` becomes an input.
**Residual risk (accepted).** PR code still writes the report, so it can forge the report's content; no design closes that while the report comes from a process running PR code. The split guarantees that the pinned judge, not PR code, reads it.
**Why.** A judge that shares a job with the code it judges can be rewritten by it (files, `$GITHUB_PATH`, `$GITHUB_ENV`); a separate job starts clean. Most clients are private repositories.
**Alternatives.** Check out the judge after the tests in the same job (PR code can still plant `.git` hooks and `$GITHUB_ENV` lines); add exam paths in this PR (a judge change on top of two workflows, over the size limit).
**Revert.** Fold the two jobs back into one and restore the fetch; close #65 into #5.

## D24 · #5 review round 2: the manager's fixes close the round, each verified narrowly; exam cases for them go to #67
in force · factory · 2026-11-25 · revertible

**Decision.** Review round 2 of PR #66 (CHANGES at 76b7366) asked for one line (`gate` job `if: ${{ always() }}`) and two nits. The manager fixed them on the branch (Learning Factory D145), and each fresh verifier found one more small hole in the same job: an empty download name fetches every artifact of the run (fixed with a `'no-exam-report'` fallback, dcc725b) and the gate ignored `needs.exam.result` (fixed: the gate is red unless the exam job succeeded, e2ff05f). Round 2 closes after a verifier that checks only the e2ff05f diff and the whole `gate` job once more; any further item becomes a follow-up issue, not another round. The exam cases for all round-2 hardening (judge last and `/usr/bin/python3 -I`, `always()`, non-empty name, exam result, autoload default) are #67, because exam integrity refuses an exam commit after code on this branch (D23).
**Why.** The fixes are one to six lines each and only tighten the gate; a third rebuild of the branch for exam-before-code costs a pass and protects nothing that #67 does not.
**Alternatives.** Rebuild as `-3` with the new exam cases first (another full CI and review cycle); leave the holes for #67 (ships a gate that can pass a red exam).
**Revert.** Reopen the review with a round 3 on PR #66, or move #67's cases into a rebuilt branch.

## D25 · #61: CI calls the reusable workflows by a full SHA of `main`, the inline jobs and bootstrap go, and the gates accept `<caller> / exam-integrity`
in force · factory · 2026-11-25 · revertible

**Decision.** (1) `ci.yml` keeps its `checks` job and replaces the inline `acceptance` and `exam-integrity` jobs with calls to `Shashkist/factory/.github/workflows/junit-gate.yml@<sha>` (job `acceptance`, the same exam command and runtime defences as today) and `.../exam-integrity.yml@<sha>` (job `exam-integrity`, `if: github.event_name == 'pull_request'`), `<sha>` a full commit of `main` (34f9188 to start). No inline fallback stays: the pinned judge is main's commit, which is the stronger form of today's "the base branch copy decides", and bootstrap mode is no longer needed because `main` already has the judge. (2) The #1 exam cases that read `ci.yml` are corrected by the exam-writer in an exam-only commit before any code, case by case: `test_ci_workflow_runs_all_checks` keeps ruff, mypy, pytest, `tests/unit` and `tests/acceptance`, `--junitxml`, and reads `junit_gate`/`exam_integrity` as calls to `junit-gate.yml@<40 hex>` and `exam-integrity.yml@<40 hex>`; `test_ci_workflow_exam_integrity_runs_on_pull_requests` reads the calling job's `pull_request` condition; `test_bootstrap_mode_is_a_fallback_documented_in_a_comment` (loosened, named) is replaced by "the judge is not run from the PR's tree: both calls are pinned to a full SHA and `ci.yml` runs no `exam_integrity.py`/`junit_gate.py` from the checkout". (3) Check names become `acceptance / exam`, `acceptance / gate` and `exam-integrity / exam-integrity`. The merge gate (Learning Factory #605, which ships first, and this repository's `factory_tools.pipeline.merge_gate` copy in this PR) counts a check named `exam-integrity` or ending in ` / exam-integrity` as exam integrity, with the same SUCCESS rule. Branch protection is off on `main`, so nothing else names the checks.
**Why.** Issue #61 criteria 2 and 3; a reusable-workflow check is always named `<caller job> / <called job>`, so no caller name keeps the bare `exam-integrity`.
**Alternatives.** Keep the inline jobs as a fallback (two judges to keep in step); a local `uses: ./...` call (runs the PR's own judge, D22); require the exact new name only (breaks every caller that names its job differently).
**Revert.** Restore the inline jobs from 34f9188's `ci.yml` and the #1 cases from before the exam commit; the gates' suffix match can stay (harmless).

## D26 · #61 ships as three PRs, because one PR may not change the exam and `ci.yml` together
in force · factory · 2026-11-25 · revertible

**Decision.** Amends D25 point 2. Exam integrity refuses a PR that changes the exam together with the CI surface (`ci.yml`), and the #1 cases pin today's inline `ci.yml`, so #61 cannot ship as one PR. It ships as three, each `Part of #61` except the last: (A) exam only: the three #1 cases named in D25 accept either today's inline form or the SHA-pinned reusable calls (a transitional loosening for the window between A and C, named here); (B) code and CI only: `ci.yml` calls the reusable workflows, the merge gate counts `<caller> / exam-integrity` (no exam change, so no exam-integrity conflict); (C) exam only, `Closes #61`: the #61 exam (`test_issue_61_dogfood_ci.py`) and the #1 cases in their final D25 form, which only the reusable form passes. The first build (`f/61-dogfood-reusable-ci`, exam 929c184 and code ff57dac/a2cff55) is the source: B and C reuse its commits.
**Why.** The rule is right: a PR must not move the exam and the CI that runs it at the same time. Splitting keeps every PR within it, and after C the exam is as strict as D25 says.
**Alternatives.** Run with `--bootstrap` (not possible: the reusable judge has no bypass, and it would weaken the rule); keep the old strings in `ci.yml` comments so the old cases pass (games the exam); drop the three #1 cases in A (looser than accept-either for the window).
**Revert.** Merge C's cases back into A's form, or restore 34f9188's `ci.yml` and #1 cases.

## D27 · #65 ships as two PRs: the judge change first, then its exam unchanged
in force · factory · 2026-11-25 · revertible

**Finding.** #65 changes `src/factory_tools/ci/exam_integrity.py`, which D3 makes CI surface, and its exam (`tests/acceptance/test_issue_65_exam_path_inputs.py`, written first as ff7fa47 on `f/65-exam-path-inputs`, 10 cases red against main) cannot ride in the same PR: `exam_integrity origin/main HEAD` says `PR changes the exam together with the CI surface`. Unlike D9 the code cannot move out of `ci/`: the change is the judge itself. An exam-only PR first cannot merge either: its new cases are red until the judge changes, and the JUnit gate refuses skips.
**Decision.** Keep the #1 rule as strict as it is. (A) PR `f/65-judge-globs`, `Part of #65`: the code commit only (judge options `--exam-paths`/`--ci-paths`, `exam-integrity.yml` inputs `exam-paths`/`ci-paths` through `env:`, docs, unit cases). The exam stays the one written first: the reviewer runs ff7fa47's exam file against A's head and the PR body shows the result. (B) PR `f/65-exam-path-inputs`, `Closes #65`: the exam commit ff7fa47 unchanged, rebased onto main after A. Exam-first holds in authorship (the exam was committed before the code and the code was built against it); only the merge order is code first.
**Alternatives.** Narrow the CI surface to exclude `exam_integrity.py` (loosens the #1 rule); `--bootstrap` (the reusable judge has no bypass); mark the new cases xfail until A (the gate refuses skipped and xfail is a weaker exam).
**Revert.** Revert A's squash commit; B is exam only.

## D28 · #76: the merge gate requires the exam gate check to succeed; `--exam-gate` names it
in force · factory · 2026-11-25 · revertible

**Decision.** The merge gate holds unless the exam gate check concluded SUCCESS. Its name is `acceptance / gate` by default (the `junit-gate.yml` call in `ci.yml`, D25) and is set with a new CLI option `--exam-gate "<name>"`, next to `--author` and `--repo`; the match is exact. SKIPPED, NEUTRAL, any other conclusion or a missing check holds with a `HOLD:` line naming the check. Every other check keeps today's rule (SUCCESS, NEUTRAL and SKIPPED pass) and exam integrity keeps its own. The #61 case `test_exam_integrity_call_does_not_steer_the_checked_range` is tightened: this repository's `exam-integrity` call has an empty `with:` block, so a `ci.yml`-only change can no longer add `exam-paths`/`ci-paths` (criterion 3; stricter, nothing loosened). The #76 exam harness adds a SUCCESS `acceptance / gate` to every non-empty #35 world that lacks one, so the #35 and ported cases keep testing their own rules unchanged.
**Why.** #76 criteria 1 to 3: a PR that skips its own `acceptance` job skips both the exam and the JUnit gate, and the exam that pins `ci.yml` runs inside that skipped job. The gate runs outside the PR, so it is the place to refuse it. The check *name* is not outside the PR's control: a `ci.yml` change can add a job named `acceptance / gate` that always succeeds, or a commit status of that name; that gap (also for `exam-integrity`) is #80, which ties the result to the pinned reusable workflow. An option, not a profile value, because the gate already takes its configuration on the command line.
**Alternatives.** Require every check to be SUCCESS (breaks path-scoped jobs a client skips by design, Learning Factory D98); a suffix match (`* / gate`) (a lookalike job could stand in for it); a profile field (no profile reaches the gate today).
**Revert.** Drop the exam-gate rule and the option from `merge_gate.py`; the #61 case may stay strict.

## D29 · #80: the gate binds the exam gate and exam-integrity checks to the pinned reusable workflow by the run, the head's `ci.yml` and `main`
in force · factory · 2026-11-25 · revertible

**Finding.** A workflow run's `referenced_workflows` lists every reusable workflow its file calls, also from a job that was skipped (main CI run 45624202389 lists `exam-integrity.yml@34f9188` while its `exam-integrity` job is skipped). A run-level check alone therefore does not stop spoof 1 of #80 (caller renamed to `acceptance-real` with `if: false`, a plain job named `acceptance / gate`). No jobs or check-run API field names the called workflow of a job.
**Decision.** For each of the two protected checks (the exam gate, default `acceptance / gate`, option `--exam-gate`; exam integrity, a check named `exam-integrity` or ending in ` / exam-integrity`), the gate counts a SUCCESS only when all hold, otherwise `HOLD:` with a line naming the check and the failed condition:
1. it is a check run of the status rollup (`__typename` `CheckRun`), never a commit status (`StatusContext`);
2. its details URL names a workflow run of the PR's repository (`/actions/runs/<id>/job/<id>`); that run (`gh api repos/<repo>/actions/runs/<id>`) has `path` `.github/workflows/ci.yml` and `head_sha` equal to the PR head;
3. the run's `referenced_workflows` has `<workflows repo>/.github/workflows/junit-gate.yml@<sha>` (respectively `exam-integrity.yml`) whose `sha` is on the workflows repository's `main` (`gh api repos/<workflows repo>/compare/main...<sha>` says `behind` or `identical`); the workflows repository is `Shashkist/factory` by default, option `--workflows-repo`;
4. the head's `ci.yml` (`gh api repos/<repo>/contents/.github/workflows/ci.yml?ref=<head>`) has exactly one job whose shown name (`name:` or the job id) is the part of the check name before ` / `, that job's `uses:` is exactly the referenced `path@sha` of point 3, and no job of the file is shown under the full check name.
**Why.** #80 criteria 1 to 3. Points 2 and 3 tie the check to a real run of the pinned judge at a reviewed commit; point 4 ties the job to the caller, which the run-level data cannot. The file read is the head's own, which is what ran.
**Out of scope.** A caller that keeps the pinned `uses:` but passes a `test-command` that writes a fake JUnit file (the judge's inputs, tracked by #10); matrix names.
**Alternatives.** Run-level `referenced_workflows` only (fails spoof 1, see Finding); hold every PR that changes `ci.yml` (blocks every pin move); a required-workflow ruleset on the repository (owner setting, and the gate must work without it).
**Revert.** Drop the four conditions from `merge_gate.py`; D28's exact-name rule stays.

**Amendment 1 (2026-11-25, review round 1 of PR #83).** GitHub evaluates expressions in `jobs.<id>.name`, and a job that calls a local workflow shows as `<caller> / <called job>`, so a shown name in the file is not always the name of the check. Point 4 also holds when (a) any job of the head's `ci.yml` has a `name:` containing `${{`, or (b) any job's shown name contains ` / `; and when (c) a job's `uses:` is not a string (a HOLD line, never a traceback). Today neither repository's `ci.yml` has such a name, so no real PR is held. The `ci.yml` read takes only the raw form (no base64 branch) and refuses duplicate YAML keys; the PR's repository comes from `pr["url"]`; the HOLD line names the first failed condition in the order 1 to 4, "on main" being part of 3. Delivered by a rebuilt branch `f/80-gate-pinned-workflows-2` (D103 of Learning Factory: exam commits first, then code), which replaces PR #83.

**Amendment 2 (2026-11-25, review round 2 of PR #84; manager decision after two rounds).** (a) Point 4 also holds when a job's shown name has leading, trailing or repeated white space (GitHub may show it trimmed, as another job's name); unit cases in `tests/unit/test_merge_gate.py` (commit 05d671b), no exam edit, as in Learning Factory D145. (b) Point 2 is tied by the details URL only: a PR that adds a job creating a check run through the Checks API with a details URL into the same run can pass, if GitHub keeps a caller-supplied `details_url` (not confirmed). The fix, reading `actions/jobs/<id>` and requiring the run, head and name to match, needs an exam case first, so it goes to #86 (p1, next in this repository). #84 merges without it because it is strictly stronger than `main` (which checks the name only), the route needs a visible Checks API job in the PR's own `ci.yml` diff, and a third rebuilt branch costs more than it finds now. (c) The "PR's repository from `pr["url"]`" part of amendment 1 is not in #84; it moved to #85 (two ported fixtures name another repository). (d) Round 2 nit 3 (the exam pins the HOLD order and the expression cases by the job id) goes to #86 with (b).
**Revert of amendment 2.** Drop the white-space hold; (b) to (d) are scope notes and end when #85 and #86 close.

**Amendment 3 (#86, closes 2(b) and 2(d)).** Point 2 also holds unless the Actions job named by the details URL (`gh api repos/<repo>/actions/jobs/<job id>`, read once per job id, cached like the run reads; without `--repo` under both the placeholder and the URL's repository) has an integer `run_id` equal to the URL's run, a `head_sha` equal to the PR head and a `name` equal to the check name. An unreadable job (404, error, missing or mistyped fields) holds. The job is checked after points 2 to 4, so the HOLD line still names the first failed condition in the order of amendment 1. This stops a check run created through the Checks API whose details URL points into a real run of the pinned caller. Criterion 5 of #86: whether GitHub overrides a caller-supplied `details_url` for check runs created with `GITHUB_TOKEN` is not confirmed; the job read stays as defence in depth either way.
Review round 1 of PR #88 added: the job must also have `status` `completed` and `conclusion` `success`, otherwise a forged SUCCESS check pointing at the real but failed (or skipped, or unfinished) job would pass. A missing `run_id` and a missing `name` are separate HOLD lines.
**Revert of amendment 3.** Drop `job_reason` and its call from `merge_gate.py`.

## D30 · #63: `v0.1.0` is today's green `main` (95753bb), and its existence is checked at close, not in the exam
in force · factory · 2026-11-25 · revertible

**Decision.** The tag `v0.1.0` points at 95753bb (`main` with #61, #62, #65 and #76 merged; main CI 45624202389 green). It is created at the start of #63, so `docs/ci.md` can pin every example to `95753bb72e9c5d885376311efea91db7272f9d16 # v0.1.0`. The exam checks criterion 1 offline (every input each reusable workflow declares under `on.workflow_call.inputs` is named in its section of `docs/ci.md`, every `uses: Shashkist/factory/.github/workflows/...` line in the document is pinned by a 40-hex SHA with a `# v<semver>` comment); criterion 2 (the tag exists and its commit's CI is green) is checked with `gh` by the manager and cited in the closing comment, because the exam runs offline and a CI checkout has no tags.
**Why.** #63 criteria 1 and 2; an exam that calls the network would be flaky and could not run in a cloud session.
**Alternatives.** Tag the merge commit of the docs PR (the docs could not name its SHA before it exists); a release workflow that tags (more surface than one tag needs).
**Revert.** `git push origin :refs/tags/v0.1.0` and re-tag; the document's pins follow the tag.

## D31 · #67: the exam for criteria 1 to 6 closes #67; criteria 7 to 9 move to #91
**Decision.** PR #90 is the exam for #67's original criteria 1 to 6 (exam-only; the hardening shipped in #66). Criteria 7 to 9, which the owner added in a comment on #67 after the verification of #66, move to #91: criterion 8 needs a code change (the gate exits 1 when `job.workflow_repository` or `job.workflow_sha` is empty), so it needs its own exam-first, then-code sequence (D23), and criterion 9 is a docs change. #67 closes when #90 merges, with a link to #91.
**Why.** One issue, one exam-only PR stays small and reviewable; mixing a code change into it would break the exam-first order. The review of #90 round 1 found the split was missing, not wrong.
**Alternatives.** Keep #67 open across two PRs (an issue that stays half-done between passes); put the code for criterion 8 into #90 (an exam and the code it tests in one PR).
**Revert.** Close #91 and reopen #67 with criteria 7 to 9.

## D32 · #67: a third round on PR #90 for the realistic criterion-5 holes; far-fetched leftovers go to #92
**Decision.** Review round 2 of #90 found realistic edits that still let the gate go green after a failed exam job: the `exit` moved under a nested `if`/`elif`, `EXAM_RESULT` reassigned, or an early `exit 0`/`trap`. The same exam-writer fixes those, the criterion 2 `startswith` and nested-exit gap, and the safe spellings criterion 5 refuses, in one more exam-only commit. A fresh reviewer then verifies it as round 3 (D145, D148). The far-fetched leftovers (criterion 1: non-literal exit codes, heredoc swallowing, interpreter flag tricks, `defaults.run.shell`; criterion 6: `env -i`, `unset ${!PYTEST_*}`; a job-level `continue-on-error`) go to #92 at p3.
**Why.** Criterion 5 is the hole round 2 of #66 was about. Merging an exam that still accepts it would pin nothing. The other items need deliberate obfuscation, so a static check of shell text has diminishing returns there.
**Alternatives.** Merge after round 2 and move everything to #92 (criterion 5 would stay unpinned). Replace the text checks with running the step in a sandbox (much larger, needs a runner-like environment).
**Revert.** Fold #92 back into a new round on the #67 exam.

## D33 · #67: criterion 5 gets a behaviour case; the static checks keep a depth-0 rule
**Decision.** Review round 3 of #90 showed that the static parser accepted the result check at any depth. A check nested under `if [ ! -f report ]`, behind an opt-in `if`, or a body that exits 0 first, all stay green. So the #67 exam gets one behaviour case for criterion 5: it extracts the gate step's script from `junit-gate.yml`, runs it under bash in a temp dir with `EXAM_RESULT=failure` and a passing report present (the judge stubbed by the same path the step calls), and expects a non-zero exit. With `EXAM_RESULT=success` the same setup must exit 0. The static checks for criteria 2 and 5 accept the matched `if` or the `||` line only at depth 0 and run the early-exit rule over every statement up to the counted `exit`. Round 3's safe spellings are accepted (step `if: success()` among them). Round 3's far-fetched items go to #92. A fresh reviewer verifies this as round 4. This overlaps #91 criterion 1 (the same behaviour from the exam side), which then only needs its job-level case.
**Why.** Three rounds showed that a static reading of shell text has no end of spellings. Running the script is the only check that the spelling cannot fool.
**Alternatives.** Merge after round 3 with the hole left to #91 (the reviewer did not approve, D148). Keep extending the parser (round 4 would find the next spelling).
**Revert.** Drop the behaviour case; the static checks stand alone as in round 3.

## D34 · #75: the merge gate takes the judge's `--exam-paths` and `--ci-paths` as options; with neither given it behaves as today
**Decision.** `factory-tools merge-gate` gets the same two options as the exam-integrity judge, `--exam-paths GLOB...` and `--ci-paths GLOB...` (repeatable, each value split on whitespace, the judge's `_globs`). `--exam-paths` is passed to `_is_exam`/`_is_code` for both the per-commit exam-and-code hold and the CI-round count (an all-exam commit is not a round). With `--ci-paths` (or `--exam-paths`) given, the gate also holds, like the judge without `--bootstrap`, when the PR changes the exam together with the CI surface. With neither option, the gate keeps today's defaults and adds no CI-surface hold, so every existing gate case stays as it is. The gate does not read the profile itself: the manager passes the values its client's exam-integrity call uses (for Learning Factory, the profile's `exam` globs).
**Why.** The criteria ask for options with today's values as defaults or the profile; options mirror the judge exactly, so one set of strings serves both calls. Adding the CI-surface hold only when globs are given keeps criterion 2's "defaults keep every case".
**Alternatives.** Read `.factory/factory.yaml` in the gate (a second source of truth beside the CI call; a profile has no CI-surface field yet). Always apply the CI-surface hold (changes default behaviour).
**Revert.** Drop the two options; the gate classifies with the judge's defaults again.

## D35 · #82: three pieces, and this repository's own CI pin follows a release tag (amends D25, like D26)
**Decision.** #82 ships as PR #96 (criterion 1: `ci.yml` calls `junit-gate.yml` and `exam-integrity.yml` at the `v0.2.0` commit 29a613e, tag in a comment), a scratch caller for criterion 2 (draft #97, closed; its evidence is on the issue), and the exam-only PR #99 (criterion 3). Each PR body says `Part of #82`; the issue closes with the last of them. D25's rule "the pin is a full SHA of `main`" now reads: a full SHA of a release tag's commit on `main`, moved by a PR when a new tag is cut.
**Why.** The exam change and `ci.yml` may never share a PR (the exam-integrity CI-surface rule), as in D26. Pinning to a release is what `docs/ci.md` tells clients, so our own CI runs exactly what they run.
**Alternatives.** Keep following an arbitrary `main` SHA (our CI would test something no client pins). One PR (refused by exam integrity).
**Revert.** Move the pin back to any full `main` SHA; D25 as written.

## D36 · Review rounds past the limit: allowed when each extra round is decided and a fresh reviewer approves (owner, O27)
in force · owner · 2026-11-26 · revertible

**Decision.** The owner delegated O27 to an owner session, which chose option (b). The merge gate may merge a PR whose review rounds exceed the profile limit only when all of these hold:
- every round past the limit was asked for by a CHANGES verdict and has a D-entry in which the manager decides what that round fixes;
- the latest verdict is APPROVE from a fresh reviewer on the exact head commit;
- all required checks on that head are green;
- the usual exam-integrity rules hold.

Otherwise the round limit still holds the PR. Moving commits to a new PR to reset the count stays refused. factory PR #90 (#67) met every condition (rounds 3 and 4 backed by D32 and D33, round 4 APPROVE at e9874e1, 4 checks green) and was merged by the owner session under this rule.

**Why.** The round limit stops endless review loops; it should not park a decided, approved, green PR on the owner.

**Alternatives.** (a) The owner merges each such PR by hand: it comes back every time.

**Revert.** Drop the exception from the gate; the limit holds again.

## D37 · #91: the #67 step harness learns the two workflow ref fields (exam edit across issues, recorded)
**Decision.** #91 criterion 2 puts a fail-closed first step in the gate jobs of `junit-gate.yml` and `exam-integrity.yml` that reads `job.workflow_repository` and `job.workflow_sha`. The #67 exam runs every `run` step of the gate job through `substitute()`, which knows only `inputs.junit-file` and asserts on any other expression, so five #67 behaviour cases failed on the guard with "the exam cannot evaluate an expression". An exam-only commit on the #91 branch, before the code, gives that harness realistic non-empty values for the two fields. No #67 assertion changes; the "cannot evaluate" assertion still refuses every other expression; the #91 exam keeps both empty cases.
**Why.** Every older exam stays as strict as it was; the issue's criterion needs the guard, and the only conflict was the harness's table of known expressions.
**Alternatives.** Put the guard in a step the harness does not run (not first: fails criterion 2); read the fields through a shell variable the runner sets (GitHub sets none for these two).
**Revert.** Drop the two entries from the harness together with the guard step.

## D38 · #102: the merge gate reads D-entries from `--decisions` (default `docs/factory/DECISIONS.md`); the approving round past the limit also needs its D-entry
**Decision.** `factory-tools merge-gate` gets `--decisions PATH`, default `docs/factory/DECISIONS.md` relative to the working directory; a missing file means no D-entries. A D-entry is one `## D<n>` section (to the next `## ` heading). It decides round k of a PR when that one section names `#<pr>` or `#<issue the PR closes>` (word boundary, so `#90` is not `#9`) and `round <k>` (case-insensitive, word boundary). Past the limit, every extra round needs a matching D-entry; every extra round except the latest must be CHANGES; the latest must be APPROVE at the exact head. The gate prints the matched D-entries. D36 says every extra round "was asked for by a CHANGES verdict": we read that as the round before each extra round being CHANGES, which is what PR #90 did (round 4 was the APPROVE, backed by D33). Criterion 4 (a new PR with the same commits) is covered as far as one PR can be seen: D-entries naming another PR do not count; a new PR that closes the same issue can still match through the issue number.
**Why.** The smallest contract that matches how D32 and D33 named #90's rounds, testable without the network.
**Alternatives.** A structured `rounds:` field in each D-entry (stricter, but no existing entry has it); reading DECISIONS.md from the PR's base commit through the API (more moving parts).
**Revert.** Drop the option and the exception; the round limit holds as before.

**D38 amendment 1 (review round 1 of #108, CHANGES at 895a063).** The loose match ("names `#<ref>` and `round <k>` anywhere in the section") let unrelated entries back rounds: on the real log, D38 backed round 4 of #108 itself, D33 backed rounds 3 and 4 of any PR closing #92, and D24's Revert line backed round 3 for #5, #66 and #67. The contract becomes:
- **Bound marker.** A D-entry decides round k of a PR only through a line of its own that starts with `Decides: #<n> round <k>` (exact words, one reference and one round per line, the line ends there or goes on after a space or a period), where `<n>` is the PR number or the number of an issue the PR closes. Several such lines may sit in one section. Text anywhere else in the section counts for nothing. No entry written before this amendment carries the marker; the only PR that used the old wording (#90) is merged.
- **Latest verdict.** Past the limit, the latest verdict in posting order must be APPROVE at the exact head; a later CHANGES on any sha holds.
- **Asked for by CHANGES.** Every verdict from round `MAX_REVIEW_ROUNDS` up to (not including) the latest must be CHANGES, so the round at the limit counts too (an approved PR that was changed again cannot buy an extra round).
- **Strictly increasing.** Round numbers past the limit must strictly increase in posting order; a repeated or backward number holds.
- **PR number.** The gate takes the PR number from `gh pr view --json number`, so a URL or `#108` argument works past the limit.
The local decisions file (finding 5) stays as D38 chose; reading it from the default branch is a follow-up. A new PR that restarts at round 1 is still invisible to the gate (D38).
The exam gets these cases in an exam-only commit on #108 before the code fix.

**D38 amendment 2 (review round 2 of #113, D145 fixes 387dd31 and 3dee2f8).** Round labels alone cannot be trusted past the limit. The span that asks for the extra rounds starts at the first verdict labelled at the limit or the verdict just before the first extra round, whichever comes first; every verdict in it but the latest is CHANGES, and labels strictly increase across it. An extra round as the first verdict on the PR holds (nothing on this PR asked for it), so a new PR for the same issue cannot ride the old PR's D-entry after one review. Repeated or backward labels hold (the safe side). Label-only counting below the limit and the `docs/tools.md` wording are in #114.

## D39 · #11: site hooks count as exam; items 2 and 3 of #11 are closed as obsolete
**Decision.** `exam_integrity.py` classifies `sitecustomize.py`, `usercustomize.py` (any directory) and any `*.pth` file as exam files, so they follow the exam-first order: mixed with code, after code, or with the CI surface (without `--bootstrap`) they are refused; a hook committed alone before any code passes like any exam file. The issue's line "a commit adding only `src/sitecustomize.py` fails" is read in that sense (the attack it describes is a code-only commit adding the hook). Item 2 (which gate copy ran; the PR-copy fallback) is obsolete: since #67 and #91 the judge is checked out from `job.workflow_repository` at `job.workflow_sha`, and a missing `origin/$BASE_REF` fails the job; there is no fallback left. Item 3 (a comment in `incident.yml` saying the `|| gh issue create` fallback can open a duplicate incident when `gh issue comment` fails) is not yet covered by the existing fail-open comment; PR B adds that sentence.
**Why.** Site hooks change how the exam runs, exactly like a `conftest.py`; treating them as exam keeps one rule for everything that steers the exam.
**Alternatives.** Refuse site hooks outright (would forbid a legitimate test helper); count them as CI surface (needs `--bootstrap` for every such change).
**Revert.** Drop the site-hook patterns from the classifier.

**D39 amendment 1 (CI on #107).** The judge is CI surface (D3), so exam integrity refused #107 with `PR changes the exam together with the CI surface`. #11 ships as D27 did for #65: (A) #107, `Part of #11`, the code only (the PR head; first cut 14a1668, rebased as 15b1785); the reviewer runs the #11 exam file from 70ce5cb against A's head (39 passed). (B) a second PR, `Closes #11`, with the exam commit 70ce5cb unchanged, rebased onto main after A.

**D39 amendment 2 (review round 1 of #107, CHANGES at 15b1785).** Site hooks include the package form (a directory part exactly `sitecustomize` or `usercustomize`) and compiled forms (the stem plus `.pyw`, `.pyc`, `.pyd`, `.so` or an extension-module suffix), since `site` runs `import sitecustomize`. The fix goes into A with unit cases; the frozen #11 exam keeps its near-misses green. PR B may add exam cases for these forms in its own exam-only commit.

## D40 · #10: items 1 and 2 are obsolete since D29; item 3 (required checks on main) is an owner step (O1)
**Decision.** Item 1 (the bootstrap fallback steered from `ci.yml`) no longer exists: since #67 and #91 the judge is checked out from `job.workflow_repository` at `job.workflow_sha` (D29, D39), and `exam_integrity.py` runs with `--bootstrap` only when a caller passes it, which no workflow does. Item 2 (a "CI surface changed" summary line) is covered by the merge gate: exam checks count only when they come from the pinned reusable workflows (D29), a PR that changes the exam together with the CI surface holds (D34), and a PR here that changes `.github/workflows/` also needs this repository's own gate to print `MERGE` (LF D177 amendment 1). Item 3 is a repository setting, so it goes to the owner as O1 with the exact command. #10 closes with this entry.
**Why.** The attack in #10 was a PR choosing its own judge; with the judge pinned outside the PR there is nothing left to steer, and a summary line would repeat what the gate already refuses.
**Alternatives.** Add the summary line anyway (a change to the pinned reusable workflow, a new tag and a re-pin in every caller, for a line no gate reads); let the factory set the branch protection itself (a repository setting is the owner's, FACTORY.md).
**Revert.** Reopen #10 for item 2 and add the line to `exam-integrity.yml`.

## D41 · #109: two #65 exam cases that call a caller workflow plain code by default are re-pointed, in an exam-only PR before the judge
**Finding.** Item 2 of #109 makes everything under `.github/workflows/` CI surface by default. Two cases of `tests/acceptance/test_issue_65_exam_path_inputs.py` assert the opposite: `test_caller_workflow_is_plain_code_without_ci_paths` and `test_defaults_do_not_treat_a_caller_workflow_as_ci_surface` (an exam commit, then `.github/workflows/lf-ci.yml`, passes without `--ci-paths`). With the judge change (PR A, f/109-surface 6cd037c) both fail, so PR A cannot be green; and the corrected cases cannot ride with the judge (D27).
**Decision.** Ship #109 items 2 and 3 as three PRs: (0) exam-only, the two #65 cases keep their meaning ("a caller file that no rule names is plain code") but use a caller CI file outside `.github/workflows/`, so they hold on main and after A; (A) the judge, code only; (B) the #109 exam (ffd2d59) unchanged, which pins that defaults refuse a workflow with the exam. Nothing gets weaker once B lands: the old "workflow is code by default" claim is replaced by the stricter #109 cases, and the #65 cases still test that an unnamed caller file is code. Item 2 is the owner-directed scope (LF D178, LF #21).
**Why.** The newer rule is stricter and was asked for; the only way to keep CI green at every merge is to move the two cases off the path the new rule claims before the judge lands.
**Alternatives.** Delete the two cases (loses the "unnamed caller file is code" check); keep workflows other than `ci.yml` out of the surface by default (contradicts #109 item 2).
**Revert.** Restore the two cases' path from main before PR 0 and drop item 2 from the judge.

**D41 amendment 1 (review of #115).** The #109 exam reverses the defaults case but nothing pins an exam plus a workflow under `--exam-paths` alone (the dropped `test_caller_workflow_is_plain_code_without_ci_paths` ran that way): a judge that ignored the workflow default whenever `--exam-paths` is set would pass every judge exam. Before PR B lands, the #109 exam gets that mode (as the #11 exam does with its mode ids) in an exam-only commit on `exam/109-surface`, and the #65 file docstring is corrected to name `.github/workflows/` as the default CI surface.

**D41 amendment 2 (review round 1 of #119).** #109 closes with items 2 and 3 (judge #116, exam #119). Item 1 (a recorded exam commit, refused history rewrites, `docs/ci.md` names the marker) moves to #120, p2, with its own exam. Before #119 lands, its exam gets exam-only cases for the native `[tool.pytest]` table, `pytest.toml` and `.pytest.toml` with code (defaults and `--exam-paths`), and a pyproject pytest-table change followed by a workflow change (refused as CI surface), so no rule #116 added rests on unit tests alone.

## D42 · #117: the progress hooks run in the background (`"async": true`), and the hook imports only what it needs
in force · factory · 2026-11-26

**Finding (measured on the owner's laptop, 2026-11-26).** One `factory-tools progress hook` call: 2.8 to 3.3 s idle, 7 to 15 s under pass load. Interpreter start alone (`python -P -c pass` of the tool environment) is 1.3 to 2.7 s idle, and even `cmd /c exit 0` takes 1.4 to 5.2 s, so process creation dominates; the imports of the whole CLI tree add about 0.22 s (`-X importtime`: `factory_tools.cli` 220 ms cumulative, `factory_tools.progress` alone 16 ms). No code change alone brings a call under load inside 5 s.
**Decision.** Two parts. (1) Code: `python -m factory_tools progress hook` takes a fast path that does not import the CLI tree (exam: at most 5 `factory_tools.*` modules, no `yaml`, `profile`, `methodology`, `claims`, `worktrees`, `pipeline`). (2) Budget: the progress hooks in a member's hooks file get `"async": true`. Claude Code documents it for command hooks: the hook runs in the background without blocking the tool call, and `timeout` is not enforced on it; a progress hook never needs to block or decide anything. The guard hook stays synchronous with its own budget (owner infrastructure, unchanged). For Learning Factory the hooks file is the owner's (a protected path of its runner), so the change there is an owner step (LF OWNER.md O30).
**Why.** Async removes the timeout loss without adding seconds to every tool call (a 15 s synchronous budget would cost up to 30 s per tool call under load, once before and once after); the import trim makes each background process lighter.
**Caveats.** Each hook call is still its own process; in `-p` mode a background hook still running when the session ends is cancelled, so the last event or two of a pass can be lost; events can land a little out of order (each carries its own time).
**Alternatives.** A progress-only timeout of about 15 s (blocks tool calls for the whole wait); a long-lived collector process the hook talks to (new moving part).
**Revert.** Drop `"async": true` from the progress hooks; the fast path can stay.

## D43 · #120: the exam commit is recorded in a first, unedited PR comment `exam-commit: <sha>`; the judge checks it is an ancestor and the exam has not moved since
in force · factory · 2026-11-27 · revertible

**Decision.** (1) **Marker.** Right after the exam commit is pushed, the manager comments on the PR with a body whose first line is exactly `exam-commit: <40-hex sha>`. Only the **first** such comment counts, and only when its author's `author_association` is `OWNER`, `MEMBER` or `COLLABORATOR` and it was never edited (`updated_at` equals `created_at`); a later marker, an edited one or one by another account is ignored with a log line (an edited first marker is refused, since it could have re-pointed the record). A comment lives outside the branch, so a force-push cannot rewrite it. (2) **Judge.** `exam_integrity.py` gains `--exam-commit SHA`. With it, the judge also refuses when the SHA is not an ancestor of the head (`git merge-base --is-ancestor`) and when any file that is exam under the current rules differs between the SHA and the head (`git diff --name-only <sha> <head>` filtered by the exam predicate); the per-commit check runs as today. Without it, today's behaviour plus one log line (`no exam-commit marker: per-commit check only`). (3) **Workflow.** `exam-integrity.yml` gets a step before the judge that reads the PR's issue comments with the job token (`gh api --paginate`), picks the marker by the rule in (1) and passes `--exam-commit`; the reusable workflow asks for `pull-requests: read` besides `contents: read`. An API failure fails the job (closed), not "no marker". (4) **Shipping (D27).** PR A (`Part of #120`): judge, workflow, `docs/ci.md` (names the marker and how the manager writes it), unit cases; PR B (`Closes #120`): the exam, written first on its own branch. (5) **Callers.** A caller that moves its pin to a tag with this change must grant `pull-requests: read` to the job that calls `exam-integrity.yml` (Learning Factory's `ci.yml` grants only `contents: read` today); the re-pin issue carries that line.
**Why.** The issue's scope; the first-unedited-trusted rule stops a later or edited comment from re-recording the exam after a rewrite, and failing closed on the API keeps a broken token from silently turning the check off.
**Alternatives.** A git note or trailer (rewritable with the branch); a check run or commit status written by the manager (needs a token with `checks: write` on the laptop and a second channel to trust); the PR body (editable by design).
**Revert.** Revert PR A; callers on older tags are unaffected.

**Amendment 1 (PR A built, f951867 on `f/120-judge`).** `tests/acceptance/test_issue_5_reusable_workflows.py::test_criterion_5_no_secret_and_no_github_token[exam-integrity.yml]` forbids `github.token`, `GITHUB_TOKEN` and `secrets.` in every reusable workflow; D43 (3) needs the job token to read the PR comments (an unauthenticated API call shares the runner's IP rate limit and fails for private callers). The two exams contradict each other for that one file. **Decision:** loosen only that case, only for `exam-integrity.yml`, and only as far as #120 requires: there, `github.token` may appear once, as `GH_TOKEN` in the `env:` of the marker step (the step that runs `gh api` on the PR comments), and nowhere else; `secrets.`, `GITHUB_TOKEN` and a `secrets:` block stay forbidden in every file, and the other files keep the full check. `test_criterion_5_no_job_level_permission_grants_write` stays as it is, so the token stays read-only (`contents: read`, `pull-requests: read`). Loosened case, named: `test_criterion_5_no_secret_and_no_github_token` for `exam-integrity.yml`. **Order (D27, D41):** PR 0 (exam-only, `Part of #120`): the #5 case as above, green on main and against PR A's files; then PR A (the judge, f951867, rebased); then PR B (the #120 exam, 4a393e6 on `f/120-exam-commit`, `Closes #120`).

**Amendment 2 (review round 1 of PR A #125, finding 4).** A rebase gives the exam commit a new SHA; the first marker is then not an ancestor, a later marker is ignored, and only deleting the comment recovers (and delete-and-repost re-points the record unguarded). **Decision:** a later trusted, unedited marker supersedes the earlier one only when every exam file is identical (same blobs, same exam paths) at both SHAs; the judge then checks the latest such marker. A later marker whose exam differs is refused with a log line naming both SHAs, so the exam still cannot move after it was recorded. Deleting a marker needs write access to the repository (another account's comment can only be deleted by a maintainer), so a delete is a trusted reset, as an edit is not; the judge logs every marker it saw and which one it used, so a reset is visible in the run log. Simplest form for PR A: `pick()` returns the chain of trusted, unedited, format-valid markers in order; the judge accepts the newest whose exam equals each earlier one's. The other round-1 fixes (no file in the workspace, `"
"`-only split, strict `exam-commit: [0-9a-f]{40}` format) are code fixes in PR A and need no decision. **Revert:** drop the chain rule; the first marker alone counts again.

## D44 · #7 criterion 4 is measured as written and is not met yet: re-measured over the latest three plugin passes until it holds
in force · factory · 2026-11-27 · revertible

**Finding.** Criterion 1 holds: three consecutive Learning Factory passes on the plugin each merged at least one PR (lf-j5w3: factory#116, #119, #121; lf-h2k9: LF #654; lf-q8r3: LF #664, factory#123). Criterion 4, over the same three passes against the three before (lf-v6n8, lf-n4t2, lf-r8c4), counting merged PRs in both repositories and completed `CI` runs on `pull_request` in each pass window: merges 6 vs 6 (2.00 per pass both); PR CI green 10/13 = 77% vs 11/12 = 92%. All three red runs were Learning Factory #651 branches (`f/651-runsc-suid-ci` twice, `f/651-runsc-suid-2`): an older exam contradicting the new one (D185 there) and the runner case (D181 amendment 1), not a tooling fault.
**Decision.** Take the criterion as written: the CI-green rate is lower, so #7 stays open and #615 does not start. Each later plugin pass re-measures over the latest three plugin passes (same method, script in the pass notes) and closes #7 when both rates are at least the "before" values (2.00 merges per pass, 92% green).
**Alternatives.** Exclude runs caused by exam contradictions (a judgement per run, easy to bend); close on criterion 1 alone (ignores criterion 4).
**Revert.** Close #7 on criterion 1 with the numbers stated.

## D45 · #125 after the review limit: earlier marker commits are fetched by SHA before the chain check; fixed on #125, verified by a fresh reviewer
in force · factory · 2026-11-27 · revertible

**Finding.** Review round 2 of #125 (CHANGES at 468c68e): after a rebase and force-push, the earlier marker commit is not in the CI checkout (`fetch-depth: 0` fetches branch, tag and PR refs only), so the D43 amendment 2 chain check fails with "not a commit of this checkout" and a rebased PR stays stuck until the first marker is deleted. It fails closed. Round 2 is the review limit (`review_rounds: 2`).
**Decision.** Fix on #125: (1) before the chain check, the judge fetches each marker SHA that is not in the checkout by its id (`git fetch --no-tags --depth=1 origin <sha>`; GitHub serves a commit of the repository by SHA while it is stored), then checks again; still missing fails closed, and the message says to delete the earlier marker comment after a rebase when its commit is gone (D43 amendment 2: a deleted marker is a trusted reset). A unit case runs the chain in a `git clone --no-local` where the earlier commit is unreachable but fetchable from the origin, and one where it is not fetchable. (2) One shared validator for the 40-hex and `cat-file -e` checks (non-blocking finding 2). (3) A trailing `\r` on the marker's first line is stripped before matching (finding 3). Finding 4 (a live run of the marker step) stays the gate before any re-pin, as in round 1. A fresh reviewer verifies the fix; the manager posts its verdict as round 2 at the new head.
**Alternatives.** Document "delete the earlier marker after a rebase" only (the case amendment 2 is for keeps failing); compare exam blobs through the API (a second code path and more token use).
**Revert.** Revert the fix commit; the chain check goes back to failing closed on an unreachable earlier marker.

## D46 · #120 review round 1: the exam also pins two marker behaviours the decisions leave open
in force · factory · 2026-11-27

**Assumption.** Review round 1 of #128 (PR B of #120) found that the marker selection, the marker module and the workflow wiring rested on unit tests alone (the D41 amendment 2 objection); an exam-only commit (38b484f) adds them. Two of its cases pin behaviour that D43 does not state, taken from the code shipped in #125: (1) an edited marker of an untrusted author is ignored with exit 0 (untrusted markers never count, edited or not; only an edited trusted marker fails the run); (2) a repeated SHA stays in the marker chain (the same exam twice passes the identical-exam check trivially).
**Why.** Both follow from D43 (1) and amendment 2 and are the safe reading: neither lets an untrusted comment or a repeat weaken the check.
**Alternatives.** Leave both unpinned.
**Revert.** Drop the two cases in an exam-only commit.

## D47 · #120 after the review limit: the round-2 exam gaps are closed in an exam-only commit on #128, verified by a fresh reviewer
in force · factory · 2026-11-27

**Decision.** Review round 2 of #128 (the last round) asked for changes at 38b484f: (1, blocking) the issue's scope addition is not in the exam: a commit that deletes a `pyproject.toml` with a pytest table together with code, and an unparsable `pyproject.toml` changed together with code, must each be refused; (2) the jq projection that feeds the marker module is not pinned (`author_association`, `created_at`, `updated_at`, first line by `split("\n")[0]`); (3) the marker module is run only as `python -m`, while the workflow runs it as a plain file under `-I`. All three are closed in one exam-only commit appended to `f/120-exam-commit-2` (no `src/` change); a fresh reviewer verifies it, and the manager posts that verdict as round 3 at the new head. Finding 4 (weaker duplicate cases in the first file, duplicated helpers) becomes a p3 follow-up.
Decides: #128 round 3

**Why.** The PR is exam-only, so the fix keeps it exam-only and does not loosen anything; the judge already refuses both cases (checked by hand by the reviewer), so the new cases pass on main.
**Alternatives.** Merge as is and move findings 1 to 3 to a follow-up (leaves "Closes #120" with the issue's own scope addition unexamined).
**Revert.** Drop the added cases in an exam-only commit.

## D48 · #139 review round 1: new exam cases re-sequence to `f/139-matrix-job-names-2`
in force · factory · 2026-11-30 · revertible
Decides: #142 round 1

**Context.** Round 1 of PR #142 (CHANGES at 59ac79f) found that an expression-named job with `uses:` whose matrix value expands to a caller name can stand in for a skipped exam caller (MERGE without the exam), that a skipped matrix job (GitHub shows one SKIPPED check with the raw `${{ matrix.<key> }}` name, as Learning Factory's `docker` job on light PRs) still holds on `<leg> has not run`, that a leg can hide behind another check of the same name, that legs with the same expanded name collapse, and that `1 == True` in exclude matching drops the wrong leg. Exam integrity refuses an exam change after code, and these holes need exam cases.
**Decision.** As D4 amendment 1 and LF D224: `f/139-matrix-job-names-2` = exam a8caf0d cherry-picked unchanged, ONE exam-only commit with cases for findings 1-5, then ONE code commit = 59ac79f + the fixes. Behaviour: (1) caller checks count raw and expanded shown names together; (2) a SKIPPED check run whose name equals the raw job name stands for all its legs (skipped as a whole, as GitHub reports it); (3) an expanded name equal to another job's shown or expanded name holds; only check runs of the workflow's own run count; (4) the number of check runs per expanded name must cover the number of legs with that name; (5) exclude matches compare type and value. Finding 6 (YAML 1.1 scalars such as `on`, `010`, `1_000`, and matrix jobs with `uses:`) keeps the expression hold: a value that is not a plain string or int, or a matrix job with `uses:`, is not expanded. New PR closes #142 in its favour; its review is round 2, the last.
**Why.** New exam cases come before the code they judge; no older case is loosened.
**Alternatives.** Fix in code only and file the cases as a follow-up (finding 1 is an exam bypass: its case must ship with the fix).
**Revert.** Close the `-2` PR and reopen #142.

**D48 amendment 1 (review round 2 of #143, APPROVE at 5e0d3d7).** Decision (3) shipped narrower than written: commit statuses never count as legs, but legs (and the raw-name SKIPPED stand-in) are not yet tied to the ci.yml run. Accepted for the merge: existing legs are always judged, so no red leg can hide; only a leg the expansion predicts but GitHub never created could be covered by a same-named check run from another run. Tying legs to the run, YAML 1.2-only numbers and a single substitution pass are follow-up #144.

## D49 · #138: the exam's `green` helper drops the repository its case names; re-sequence to `f/138-wait-budget-2`
in force · factory · 2026-11-30 · revertible

**Context.** The implementation of #138 (192e4db on `f/138-wait-budget`) passes 65 of the 66 exam cases. The 66th, `test_only_the_named_repository_is_read`, calls `world.green(S1, "CI", "Deploy", repo=OTHER)`, but the exam's own helper `World.green(sha, *workflows)` takes no `repo`, so the case raises a TypeError in its setup before any product code runs. No implementation can pass it. Exam integrity refuses an exam commit after code.
**Decision.** As D48: `f/138-wait-budget-2` = exam b541644 unchanged, ONE exam-only commit in which `green` takes a keyword-only `repo` (default the case's own repository) and passes it to `run_on`, no assertion changed, then the code commit 192e4db cherry-picked unchanged. The PR closes #138; `f/138-wait-budget` is never pushed.
**Why.** The case's intent (runs in another repository leave this one pending) is clear from its name and assertion; only the helper's signature is wrong. No case is loosened.
**Alternatives.** Drop the case (loses the cross-repository check); fix the helper in the code commit (refused by exam integrity).
**Revert.** Revert the exam-only commit; the case then fails again in setup.

## D50 · #138 review round 1 (PR #145, CHANGES at ad553c9): the exam's run model is wrong; re-sequence to `f/138-wait-budget-3`
in force · factory · 2026-11-30 · revertible
Decides: #145 round 1

**Context.** Round 1 found that the exam's fake gives each run its *workflow* name in `name`, but the REST `name` is the run name (Learning Factory's `deploy.yml` sets `run-name: Deploy <sha>`), so the code never finds a real Deploy run; a `workflow_run` Deploy whose `head_sha` is a later main head counts for a commit whose own Deploy is still running; the exam cannot tell an ignored `--repo`; only 100 runs are read. Exam integrity refuses exam commits after code.
**Decision.** `f/138-wait-budget-3` = exams b541644 + 7464132 (D49) cherry-picked, ONE exam-only commit, then ONE code commit (ad553c9 + fixes). Contract changes: (1) runs are looked up per workflow by its name (`actions/workflows`, then that workflow's runs on the default branch, paged until a decisive completed run or runs older than the commit); the fake keeps run name and workflow name apart, with a case whose run name differs; (2) a Deploy run whose `head_sha` is not the commit counts for it only if the commit is an ancestor of that head and the run was created at or after the completion of the CI run that made the commit green; (3) a case with runs only on another repository than `--repo` answers pending; (4) a missing or unstartable `gh` and a non-finite `--expected-minutes` give exit 4; (5) with no `--profile` and no `.factory/factory.yaml` in the working directory, the documented defaults apply (`ship.ci: CI`, no deploy: green on CI alone); an explicit `--profile` that cannot be read stays 4. Skill: step 0 passes `--profile` of that repository's clone and keeps an entry on exit 4 with a note; a pending close is an issue the merge already closed, still labelled in-review, which gets its evidence and done label in step 0; step 6 waits with `deploy-status` and the PR CI waits in steps 3 and 5 check `wait-budget` first; the expected minutes are the durations of the last green CI and Deploy runs. `docs/tools.md` gets a heading per command. The `ship` key: spec 5.2 gains `ship`; it stays in the `ShippingProfile` subclass so the #2 field list is unchanged (named here, not hidden). Criterion 5 moves to follow-up #148 (measured after Learning Factory switches on `ship`); the new PR closes #138 and #145 is closed in its favour; its review is round 2, the last.
**Why.** New exam cases come before the code they judge; no older case is loosened.
**Alternatives.** Fix in code only (the wrong fake would keep 66/66 green with a broken command); `Part of #138` (the merge gate holds on a missing `Closes`).
**Revert.** Close the `-3` PR and reopen #145.

## D51 · #129 review round 1 (PR #146, CHANGES at 87e16d1): the list lives in the running checkout; re-sequence to `f/129-connect-repo-2`; private repositories split to #147
in force · factory · 2026-11-30 · revertible
Decides: #146 round 1

**Context.** Round 1 found that the exam puts the repositories list in a checkout of Shashkist/factory and its entries under `path:` (quoted), while the real list lives beside the state file of the repository that runs the factory (Learning Factory) with `clone:` unquoted, read by `claims.read_repos`; web-form bodies carry CRLF; branches were cut from HEAD and force-pushed; a clone-folder name collision acts on the wrong repository; the owner's criteria 6 and 7 (private repositories) are not covered.
**Decision.** `f/129-connect-repo-2` = exam 1e7bed6 cherry-picked, ONE exam-only commit, then ONE code commit (87e16d1 + fixes). Contract changes: (1) the list is `docs/factory/repos.yaml` of the checkout the command runs in; its PR targets that checkout's `origin`; the request issue is read from `--repo`; the list PR body refers to the request as `<issue repo>#<n>` and never says `Closes`; (2) entries are `repo`, `clone` (unquoted), `ship`, `default`, readable by `claims.read_repos`; (3) CRLF bodies parse; two `repo:` lines are refused with a comment; (4) the issue must be open and carry the label of the verb, otherwise nothing is done; (5) owner and member logins compare case-insensitively, as does "already connected"; an open list PR for the same repository counts as already requested; (6) branches are cut from `origin/<default>` (fetched), never force-pushed; an existing remote branch of that name is a refusal with a comment, issue left open; the profile check reads the default branch; (7) an existing clone folder whose `origin` is another repository, or a clone path already in the list, is refused with a comment, issue left open; (8) a private repository is refused with a comment naming #147, issue left open; (9) labels also include `type:incident`, `status:needs-owner`, `status:blocked`, created without `--force`, "already exists" is fine; (10) public comments name the clone by folder name, not the full local path; (11) the slug must start each part with a letter or digit and refuse `.`, `..`, `.git`. The owner's criteria 6 and 7 move unchanged to #147 (p1, depends on #129); the new PR closes #129 and #146 is closed in its favour; its review is round 2, the last.
**Why.** The command must work against the real list and leave other people's branches and folders alone; private repositories need redaction work of their own.
**Alternatives.** Keep criteria 6-7 in this PR (doubles its size past one PR); `Part of #129` (the merge gate holds on a missing `Closes`).
**Revert.** Close the `-2` PR, reopen #146, move criteria 6-7 back.

## D52 · #149 and #150 after the review limit: the blocking round-2 findings are fixed in one code commit each, verified by a fresh reviewer as round 3
in force · factory · 2026-11-30 · revertible
Decides: #149 round 3
Decides: #150 round 3

**Context.** Round 2 (the last) of both PRs was CHANGES with small code-only blocking findings: #149 (#138) compared every older run while CI ran (about 370 API calls per call on Learning Factory) and counted a fork's pull request from its own `main` as a main run; #150 (#129) let a fork's PR from a branch named `f/connect-<name>`, or another owner's same-named repository's list PR, close a request and be linked as its list PR. The other findings need exam amendments or are text.
**Decision.** As D47: the manager fixes the blocking findings in code only, with no exam change. #149: b0d23aa (stop the scan at the first `behind`; skip `pull_request`/`pull_request_target` runs; step 6 passes `--profile`; spec 5.2 names `ship`). #150: 8422393 + bb09978 (only same-repository list PRs whose title names the slug count; the clone path is written and cloned as named, lowered only to compare; a unit test). A fresh reviewer verifies each fix as round 3; the manager posts its verdict and merges on APPROVE. The rest goes to #151 (p1, #149 items 3, 5, 7-10; #148 depends on it) and #152 (p2, #150 items 3-9).
**Why.** Small, local fixes with existing exams green; the follow-ups need exam amendments that are not worth another re-sequence of a working change.
**Alternatives.** Re-sequence again (a third exam round trip for code-only fixes); merge with the findings open (a stranger-triggered close, an API-limit drain).
**Revert.** Revert the fix commits; the findings reopen as round-2 CHANGES.

## D53 · #131 is built before #130: setup does not need the marketplace install
in force · factory · 2026-11-30 · revertible

**Context.** #131 (`/factory:setup`) says "Depends on the install issue" (#130, the marketplace manifest, p2, open). The pick order (D225 in Learning Factory) puts #131 first among ready p1 issues.
**Decision.** Treat the dependency as ordering for the README, not for the code. Setup is a plugin skill plus a `factory-tools` command; it runs the same whether the plugin was installed from the marketplace or loaded with `--plugin-dir`. Its exam uses a fixture repository, a fake `gh` and a temporary git repository (criterion 1), so it needs nothing from #130. #130 still documents the install route; #134 (the trial) depends on both.
**Why.** Keeps the p1 queue moving; the two share no file.
**Alternatives.** Build #130 first (p2 ahead of p1, and its criterion 3 needs a clean Claude Code config by hand).
**Revert.** Mark #131 blocked on #130 again; nothing in #131's code depends on the order.

## D54 · #150 rebased onto #149: the conflict resolution is verified by a fresh reviewer as round 4
in force · factory · 2026-11-30 · revertible
Decides: #150 round 4

**Context.** #150 had round 3 APPROVE at bb09978, but #149 (f7fe715) merged first and both add a command to `cli.py` and a section to `docs/tools.md` (and a bullet each to `SKILL.md`, auto-merged). The PR became CONFLICTING.
**Decision.** The manager rebased `f/129-connect-repo-2` onto f7fe715, keeping both sides (both imports and `add_commands` lines; the `deploy-status`/`wait-budget` sections followed by the `repos` sections), head e51f0f6. Local: ruff, mypy clean; unit 454 passed; acceptance `-k "129 or 138 or skill or methodology or tools or 28 or 29 or 14_ or 18"` 368 passed. A fresh reviewer verifies only the rebase (`git range-diff`) as round 4; the manager posts its verdict and merges on APPROVE with green CI.
**Why.** The gate ties a verdict to a head; a rebase makes a new head, and the round-3 verdict cannot be carried over by the manager.
**Alternatives.** Merge main into the branch (same new head, messier history); re-post round 3 at the new head (a verdict no reviewer gave for that head).
**Revert.** Revert the squash commit of #150.

## D55 · #131 exam contract choices
in force · factory · 2026-11-30 · revertible

**Context.** The #131 exam (137a14c, 92 cases) fixes choices the issue leaves open.
**Decision.** (1) `factory-tools setup [PATH] [--pin SHA] [--pin-tag TAG]`, never prompts; the skill asks the user and passes flags. (2) No ship-mode key is inferred: the profile has none yet (the `ship` key of #149 is optional and defaults apply). (3) The CI kit is two workflows, `factory.yml` and `factory-incident.yml` (the incident one needs `workflow_run`). (4) One branch `factory/setup`; a rerun with that PR still open, or after it merged, writes nothing. (5) The default pin is a built-in release SHA with its tag in a comment, never `@main`. (6) An existing `.factory/factory.yaml` is never rewritten. (7) A missing prerequisite is exit 2 with one line naming the fix.
**Why.** The simplest contract that meets the three criteria and keeps setup safe to rerun.
**Alternatives.** Interactive prompts in the command (untestable, and the skill already talks to the user); one workflow file (the incident trigger cannot share it).
**Revert.** An exam-only amendment of `test_issue_131_setup.py` and a code change.

## D56 · #150 re-sequenced to a new PR after the rebase (amends D54)
in force · factory · 2026-11-30 · revertible

**Context.** D54 had a fresh reviewer verify #150's rebase as round 4 (APPROVE at e51f0f6). The merge gate then held: "review round 3 was not a CHANGES verdict, more followed". Past the limit, every extra round must answer a CHANGES; a rebase after a past-limit APPROVE has no path through the gate.
**Decision.** As D48 and D50: close #150 and open a new PR from the same branch `f/129-connect-repo-2` (head e51f0f6, unchanged), linking #150's four rounds. A fresh reviewer reviews the whole change as round 1 of the new PR; merge on APPROVE with the gate's MERGE. The gate gap goes to a new issue.
**Why.** The gate stays strict; the code was already approved three times, so a full fresh review is the cheapest honest verdict for the new head.
**Alternatives.** Merge on a manual reading of the gate (never: merge only on MERGE); delete the round-3 or round-4 comment (rewrites the review record).
**Revert.** Close the new PR and reopen #150.

## D57 · #131 exam: two impossible cases fixed exam-only before the code commit
in force · factory · 2026-11-30 · revertible

**Context.** The #131 implementer stopped before committing: (1) `test_pr_body_lists_the_files_the_pin_and_the_labels` requires the PR body to list `CLAUDE.md` and also refuses any `claude` (case-insensitive) in the body; (2) `test_a_missing_prerequisite_exits_2` holds literal backspace bytes where `\b` was meant (the writer's string escaping), so no line can match.
**Decision.** The exam-writer fixes only those: the attribution check ignores the listed kit paths (still refuses `Claude`, `Co-Authored`, `Generated with`, `AI` elsewhere, case-insensitive), and the backspace bytes become `\b`; every other case stays as strict. Exam-only commit on `f/131-setup` before the code commit (the code is not committed yet, so no re-sequence).
**Why.** Both are writing defects, not contract changes.
**Revert.** Revert the exam-only commit.

## D58 · #131 round 1: a fresh repository gets a green gate; setup re-sequenced to `f/131-setup-2`
in force · factory · 2026-11-30 · revertible

**Context.** Review round 1 of #156 (CHANGES at 9846548) found the generated `acceptance / gate` red by construction on a fresh repository (no acceptance test: pytest exits 4 or 5; Node writes no JUnit and never runs `npm ci`), plus an Actions expression with a double-quoted string, a kit built from a stale local default branch, and no `ci-paths` for exam integrity. The #131 exam pins ONE commit and an exact file list, so the fix for the red gate contradicts it.
**Decision.** (1) When the exam folder `tests/acceptance` holds no file and no `--test-command` is given, the setup PR has TWO commits: first an exam-only commit adding a starter acceptance test (Python: `tests/acceptance/test_factory_ready.py`; Node: `tests/acceptance/factory-ready.test.mjs`, `node:test`) that checks `.factory/factory.yaml` exists, then the kit commit. Otherwise one commit, as before. (2) Default exam commands: Python (a `pyproject.toml`, or neither `pyproject.toml` nor `package.json`) `uv run --with pytest pytest tests/acceptance -q --junitxml=acceptance.xml`; Node (only `package.json`) `npm ci && ` when `package-lock.json` exists, then `node --test --test-reporter=junit --test-reporter-destination=acceptance.xml tests/acceptance/*.test.mjs`. (3) New flag `--test-command CMD`, written verbatim; no starter then (the user owns the exam); the setup skill asks once when the defaults do not fit. (4) Strings inside Actions expressions are single-quoted, `'` doubled. (5) Setup runs `git fetch origin <default>` and builds from `origin/<default>` before any label is created; a stale or missing local default branch and unpushed local commits change nothing. (6) `exam-integrity` gets `ci-paths: ".github/workflows/**"`. Exam integrity in the factory repository refuses exam commits after code, so #131 is re-sequenced (D48 shape): `f/131-setup-2` from main, the exam commits 2b9c8cd and dd59d2d, an exam-only amendment for (1) to (6), then ONE code commit; #156 closes in favour of the new PR, whose first review is the issue's last round (round 2).
**Why.** A setup PR must be green on the checks its own profile requires, or merging it files an incident. The exam-only first commit keeps the user's exam integrity intact (`ci-paths` refuses an exam and CI change in one commit). Every older #131 case stays as strict except the one-commit and exact-file-list cases, which become "one commit, or two with the starter first".
**Alternatives.** Leave the gate red and say so in the PR body (merging files an incident); put the starter test outside the exam paths (the gate would judge a non-exam file); an `if:` that skips the gate with no tests (a gate that can be skipped is no gate).
**Revert.** Revert the exam amendment and the code commit; the kit goes back to one commit.

## D59 · #147: private repositories connect; the #129 refusal case is loosened
in force · factory · 2026-11-30 · revertible

**Context.** #147 criterion 3 says `repos connect` accepts a private repository. The #129 exam case `test_c2_a_private_repository_is_refused_with_a_comment_that_names_147` pins the refusal D51 item 8 put in place until #147 ships, so the two contradict each other.
**Decision.** The issue requires it, so that ONE older case is loosened: it becomes "a private repository is connected like a public one, its entry records `visibility: private`" (the #129 module docstring line about the refusal changes with it). Every other #129 case stays as strict. The change is exam-only, committed together with the new #147 exam before any code (no code is committed on `f/147-private-repos`, so no re-sequence). Choices for the #147 contract: the read token's env var is `FACTORY_PRIVATE_READ_TOKEN`; `visibility` is written lowercase (`public`/`private`) in `repos.yaml`; the placeholder reads "private repository, N open / N in progress"; without the token the counts show "n/a" and the build succeeds. The "issue form" of the issue is the connect request body the dashboard link pre-fills (there is no `.github/ISSUE_TEMPLATE`): that text says private repositories are shown as counts only and that their CI minutes are limited by GitHub's plan.
**Why.** D51 item 8 was a stop-gap naming #147; the owner's criteria replace it.
**Alternatives.** Leave the #129 case and pin #147 without criterion 3 (the issue would ship without its main criterion).
**Revert.** Revert the exam and code commits of #147; the refusal comes back with the #129 case.

## D60 · #133 portable runner contract
in force · factory · 2026-11-30 · revertible

**Context.** The #133 exam (141ccb5, 36 cases) fixes choices the issue leaves open.
**Decision.** (1) `factory-tools runner once|install|uninstall|status`. (2) `once` runs ONE headless pass (`claude -p <prompt naming factory:factory>`, argv list, no shell, cwd `--repo-dir`) only when a listed repository (the `--repo` ones, else `docs/factory/repos.yaml`) has an unclaimed `status:ready` issue or an open `f/` PR; a failing `gh` skips the pass (exit 0) and the next tick tries again. (3) Lock file with the holder's pid: live pid = "another pass is running" (exit 0), dead or unreadable = stale, taken over; removed however the pass ends. (4) Exit codes: 0 done / no work / lock held / gh failed / silent pass (a "no output" warning); 1 pass failed; 3 sign-in expired ("sign in again", LF's patterns); 124 time limit (`--max-minutes`), the whole process tree killed. (5) `install --dry-run` prints the entry, never writes: Windows `schtasks /Create` task `FactoryRunner`; macOS plist `dev.factory.runner`; Linux `factory-runner.service` + `.timer`; default every 30 minutes. `uninstall --dry-run` prints what it removes; `status` says `installed`/`not installed`. (6) Skill `plugin/skills/run/SKILL.md` runs one pass now by loading the `factory` skill. Not in #133: LF's switch to the runner (a separate LF issue, criterion 3), progress hooks (#117), keep-awake, the PAUSE file.
**Why.** The smallest portable core that carries LF's runner lessons (one at a time, time limit with no orphans, sign-in expiry, no-output alert) and is testable on Linux CI with fakes.
**Alternatives.** Port the PowerShell runner as-is (Windows only); a long-running daemon instead of the OS scheduler (one more process to keep alive).
**Revert.** Revert the #133 exam and code commits.

**D59 amendment 1 (the #147 exam, 0e1547a).** An entry with no `visibility` key is public. "N in progress" counts open issues labelled `status:in-progress`. With the token, every `gh` call naming the private repository runs with `GH_TOKEN` set to it (never in an argument); without it, no `gh` call names that repository. Published for a private repository: its name and the two counts only. The live view (`progress render`) drops issue titles, step details and agent names of its events; crew nodes from transcripts carry no repository and are not covered.

**D60 amendment 1 (review round 1 of #157).** The exam commit is a9638c9 (141ccb5 rebased, same content). "Is there work?" also counts: an open `status:in-progress` issue whose claim is older than the stale limit (a pass stopped before its PR), a closed issue still labelled `status:in-review` (a pending close), and an open `connect-repo` or `disconnect-repo` request. The lock is an OS lock held on an open handle for the whole pass (`msvcrt.locking` / `fcntl.flock`); the pid in it is information only. On Windows the runner puts the pass in a kill-on-close job object; on POSIX it kills the process group in a `finally` and on SIGTERM, SIGHUP and SIGINT. `once` appends its result line and the pass output to `runner.log` beside the lock; scheduler entries carry the installer's PATH. The prompt asks the pass to stop 20 minutes before the kill.

## D61 · #157 round 2 (the last): the manager fixes the one blocker; a fresh reviewer verifies it as round 3
in force · factory · 2026-11-30 · revertible

**Context.** Round 2 of #157 (#133) was CHANGES at 8a0cbdd: all six round-1 blockers verified fixed, one new blocker (macOS: `install` never creates the state folder that the plist's `StandardOutPath` points into, so launchd never starts the job). The review limit is 2.
**Decision.** The manager fixes it in one commit (`install` creates `state_dir()` before writing the entry, with a unit test); a fresh reviewer verifies only that fix as round 3 and the verdict is posted as `Review round 3: ...`. The seven non-blocking items of round 2 go to one follow-up issue.
**Why.** A one-line fix with a test; the skill's rule for last-round CHANGES.
Decides: #157 round 3

**Revert.** Revert the fix commit.

**D59 amendment 2 (review round 1 of #158).** Amendment 1's "crew nodes carry no repository and are not covered" is withdrawn: it narrowed the owner's "no crew names" criterion. When any connected repository is private, the live view blanks the `title` and `label` of every crew node (type, state, tool and times stay), and a private repository's step events also lose their `substep` text (only `finished` is kept). The read token is owner item O2; Learning Factory's dashboard workflow wires it by reference (an LF issue).

## D62 · #159 round 2 (the last): the whole-PR exam rule on a fresh repository's setup PR is a recorded gap; the manager fixes the rest; a fresh reviewer verifies it as round 3
in force · factory · 2026-11-30 · revertible

**Context.** Round 2 of #159 (#131) was CHANGES at 5876f80: all four round-1 blockers verified fixed, one new blocker. On a fresh repository the setup PR holds the exam-only starter commit (D58) and the workflows, which `ci-paths: ".github/workflows/**"` (D58 item 6) makes CI surface, so the pinned judge (29a613e) fails the whole-PR rule "PR changes the exam together with the CI surface". The judge has `--bootstrap` for exactly this case, but the reusable `exam-integrity.yml` at the pin cannot pass it, and the #131 exam pins both the starter commit and the `ci-paths`. No change to setup alone fixes it at the current pin. The review limit is 2.
**Decision.** (1) Gap, not a re-sequence: the fix belongs in the reusable workflow (run the judge with `--bootstrap` exactly when the base branch has no `.factory/factory.yaml`) and a release that setup's default pin then names: **#161** (p1). (2) Until then the setup PR body says, when it holds a starter commit, that `exam-integrity` fails once on that PR by design, why, that the per-commit rules still hold, and names #161. (3) The manager makes ONE fix commit: that note, and `-R <owner/name>` on every `gh` call setup makes after `gh repo view` (round 2 non-blocking 1: in a fork clone they could act on another repository). (4) A fresh reviewer verifies only that commit as round 3; the verdict is posted as `Review round 3: ...`. (5) Non-blocking 2 to 5 go to **#162** (p2). Setup is part of the unreleased v0.5 kit, and the #134 trial waits for #161.
**Why.** Setup did not exist before #131: shipping it with one documented, owner-visible red check on a fresh repository's first PR is better than a third re-sequence for a rule only a new release can fix.
**Alternatives.** Drop `ci-paths` (loses the exam-and-CI protection for good); an `if:` that skips exam integrity on the setup branch (any PR could take the branch name); push the starter straight to the default branch (pushes to the user's default branch, fails under branch protection); a starter-only PR first and the kit on a rerun (a third re-sequence of the exam, D58 shape).
**Revert.** Revert the fix commit; the gap stays with #161.
Decides: #159 round 3

## D63 · #151 deploy-status follow-ups: contract changes and the two older #138 cases they replace
in force · factory · 2026-11-30 · revertible

**Context.** #151 (from review rounds 2 and 3 of #149) finds that a `workflow_run` Deploy whose own deploy step was skipped still ends `success` and so counts as deployed, that a configured workflow name that is not found answers pending forever, and that the skill's waits can block on `gh pr checks --watch` with no budget check. Two #138 cases pin the old behaviour.
**Decision.** Contract changes to D50: (1) a `workflow_run` Deploy counts for a commit only if the newest CI run on the default branch created before that Deploy is at that commit or a later one (the commit is an ancestor of its `head_sha`) and completed green at or before the Deploy's `created_at`; otherwise it does not count (pending, or an older decisive run). This replaces the #138 case `test_the_commits_own_deploy_counts_whenever_it_began` for a Deploy created before its own CI completed: that Deploy now answers pending. (2) `actions/workflows` is read with `per_page=100`; a configured CI or Deploy name not found answers exit 4 with `workflow <name> not found`; this replaces the #138 case `test_workflow_names_come_from_the_profile`'s pending answer for a name that does not exist (its "names come from the profile" part stays). (3) Runs count only when `head_repository.full_name` is the asked repository (covers fork `main` runs and the `workflow_run` event filter); pull request runs stay ignored. (4) Skill steps 3, 5 and 6 never wait on `gh pr checks --watch` without a budget: poll without `--watch` and run `factory-tools wait-budget` before each check. (5) Step 0: a red pending close keeps its entry with the incident number. (6) `docs/tools.md` says pull request runs are ignored, a missing workflow answers exit 4, and the scan stops after 10 pages of 100. The new exam cases come first, in an exam-only commit (`f/151-deploy-status-followups`), with the two older cases changed only as named above; every other #138 case stays as strict.
**Why.** The issue's own rules; a Deploy whose deploy step skipped proves nothing, and a wait that cannot end breaks the pass's time limit.
**Alternatives.** Read the Deploy job's steps to see whether the deploy step ran (one more API call per run and a project-specific step name).
**Revert.** Revert the #151 exam and code commits; D50 stands as written.

## D64 · #158 round 2 (the last): crew redaction fails closed; the manager fixes it; a fresh reviewer verifies it as round 3
in force · factory · 2026-11-30 · revertible

**Context.** Round 2 of #158 (#147) was CHANGES at 3e94863. Round 1's blocking items were verified fixed, but one new blocker was found. `render_crew` blanked crew titles and labels only when `$LF_REPOS_FILE` was set and readable. With it unset, or with an oversized or unparsable file, crew nodes naming private work were published. Meanwhile `claims`, `pick` and `runner` read `docs/factory/repos.yaml` by default. The review limit is 2.
**Decision.**
1. The manager makes one commit. Crew titles and labels stay only when the repositories list was read and marks nothing private. The list is `$LF_REPOS_FILE`, or else `docs/factory/repos.yaml` in the working directory, as the claims read it.
2. A named but missing, oversized, non-list or unparsable file blanks them.
3. When neither file exists there is no list, only the built-in public pair, so nothing is blanked.
4. Step-event redaction is unchanged: an unusable list falls back to the built-in pair, which already drops other repositories' events.
5. The commit adds a unit test and the `docs/tools.md` text (round 2 nit 2).
6. A fresh reviewer verifies only that commit as round 3, and the verdict is posted as `Review round 3: ...`.
7. Non-blocking items 3 to 6, and round 1's items 7, 8 and 10, go to **#164** (p2). The PR body is updated.
**Why.** The owner's criterion is "no crew names". A privacy filter that depends on an environment variable nothing guarantees must fail closed.
**Alternatives.** Blank crew nodes whenever no list was read (this hides the crew view on every machine without a list, including the public pair's own); make the runner always set `LF_REPOS_FILE` (owner infrastructure, and it would still fail open elsewhere).
**Revert.** Revert the fix commit.
Decides: #158 round 3

## D65 · #158 round 3: no list read also blanks crew nodes (amends D64 item 3); a fresh reviewer verifies it as round 4
in force · 2026-11-30 · revertible

**Context.** Round 3 (CHANGES at ccc24ab) reproduced a leak D64 item 3 left open: the default `docs/factory/repos.yaml` is looked up in the publishing process's working directory, and Learning Factory's live publisher runs in the runner's own process (outside the worktree, `LF_CREW_DIR` set, `LF_REPOS_FILE` never set). The claims, made inside the worktree, can see a private entry the publisher cannot, so crew titles of private work would be published.
**Decision.**
1. D64 item 3 is replaced: when no list is read at all (no `$LF_REPOS_FILE` and no `docs/factory/repos.yaml` in the working directory), crew titles and labels are blanked. The alternative D64 rejected is taken, because the only cost (a blank crew view on a machine without a list) is visible and safe, and the leak is not.
2. An empty `visibility:` (YAML null) counts as private: only a missing key is public (round 1 item 5, round 3 nit 2).
3. The manager makes the one fix commit (code, its unit test, `docs/tools.md`); a fresh reviewer verifies only it as round 4, posted as `Review round 4: ...`.
4. Round 3 nit 3 (one parser for the list) joins **#164**.
5. Consumers that publish from outside the checkout set `LF_REPOS_FILE` to the list. For Learning Factory that is the laptop runner (owner infrastructure): it rides with the owner's next pin bump to a factory release holding #147, as one owner item there.
**Why.** A privacy filter must not depend on the publisher's working directory.
**Alternatives.** Resolve the default list from the git top level (still the publisher's directory); keep crew titles when every stored step event names only the built-in pair (more code, and the store can be older than a newly connected private repository).
**Revert.** Revert the fix commit; D64 item 3 applies again.
Decides: #158 round 4

## D66 · #140 (OpenCode as a factory agent) ships in five steps, one PR each
in force · factory · 2026-12-01 · revertible

**Context.** #140 is the first p1 on the pick list. Its scope (an agent-neutral export, an OpenCode runner, runner identity in claims, a second live-view lane, guard rules in OpenCode's permission config, two owner trials) is several times the one-PR size the methodology asks for, and it touches `methodology`, `runner`, `claims`, the dashboard and `setup` at once.
**Decision.** #140 stays one issue and is delivered as five PRs, each `Part of #140` with its own exam file `tests/acceptance/test_issue_140_<step>.py`, in this order:
1. `export`: `factory-tools export --agent opencode` writes `AGENTS.md`, OpenCode agents for the five roles and commands, generated from the plugin sources, plus a drift test (criterion 1). The guard deny rules go into OpenCode's permission config in the same output, with a plain list of rules OpenCode cannot enforce (criterion 5).
2. `runner`: `runner install --agent opencode` on Linux (systemd user timer or cron), one pass at a time with a time limit, refuses root, `--dry-run` prints the entry (criterion 2).
3. `claims`: a claim carries the runner identity (host plus agent); two runners racing for one issue leave exactly one claim (criterion 3).
4. `live`: a second runner's events form their own lane labelled with agent and host; its own publish key, installed by the owner (criterion 4). The key goes to OWNER.md, absence is a supported state.
5. `trials`: the two owner trials (criterion 6) become one owner item once steps 1-4 are merged; the last PR says `Closes #140` only after the owner records them.
Steps 1, 2 and 3 touch different modules and may run side by side; 4 depends on 3 (the label comes from the claim identity).
**Why.** One PR per reviewable change keeps each review round inside its limit and lets the owner start trial (a) as soon as 1-3 ship.
**Alternatives.** Five new issues (more tracking for one owner request); one large PR (past every review limit).
**Revert.** Merge the remaining steps into one PR; this entry then only records the order.

## D67 · #140 step 1: what `export --agent opencode` writes
in force · factory · 2026-12-01 · revertible

**Context.** Research for D66 step 1 (OpenCode docs, v1 and v2 pages; npm `opencode-ai` latest 1.19.6 uses the v1 config format, and v2 reads v1 config). OpenCode reads `AGENTS.md` and ignores a directory's `CLAUDE.md` when an `AGENTS.md` is there. It loads skills natively from `.opencode/skills/<name>/SKILL.md` (and `.claude/skills/`). Agents live in `.opencode/agents/<name>.md` (frontmatter `description`, `mode`, `permission`), commands in `.opencode/commands/<name>.md` (`$ARGUMENTS`), permissions in `opencode.json` under `permission`: per tool, glob patterns, the last matching rule wins, values allow/ask/deny. Permissions see one tool call: no content inspection and no view of a whole commit.
**Decision.**
1. `factory-tools export --agent opencode [--out DIR] [--check]` writes, from `plugin/` only: `.opencode/skills/<name>/SKILL.md` for each plugin skill (body as is); `.opencode/agents/<role>.md` for the four roles (`mode: subagent`) and a `manager` agent (`mode: primary`) whose body loads the `factory` skill; `.opencode/commands/factory-<skill>.md` for the user-invocable skills (`run`, `setup`); `opencode.json`; and an `AGENTS.md` that tells the agent to read the project's `CLAUDE.md` (and `opencode.json` lists `CLAUDE.md` under `instructions`), so a project's own rules are never hidden.
2. Format: the v1 config (`permission` map). Each generated file carries a "generated from plugin/..., do not edit" line. `--check` exits non-zero and names the file when the output differs from what is on disk. The drift test of criterion 1 runs it against a committed copy under `plugin/opencode/`.
3. Permissions: `"*": "allow"` first, then deny rules (last match wins). Bash denies: account switching in `gh auth`, the `gh` secret and variable commands, destructive or settings `gh repo` subcommands (delete, edit, archive, rename), force pushes without a lease (`--force` and `-f` in leading and trailing positions, with `--force-with-lease` allowed after them), the remote-shell and copy tools (`ssh`, `scp`, `sftp`, `rsync`), and pushes to `main` for every agent except the manager. `edit` denies the profile's exam globs for the implementer and non-exam paths for the exam-writer. `external_directory` and `doom_loop` deny (a headless `ask` has no one to answer).
4. Rules OpenCode cannot enforce (secret values in output, exam and code in one commit, a force push through `git -C` or a compound command, shell writes to protected paths, the config itself being editable by the pass) are listed in a generated `.opencode/FACTORY-GUARD.md`, and stay with CI exam integrity, the merge gate and the reviewer. A `tool.execute.before` guard plugin and an owner-installed system-level config are follow-ups, not step 1.
**Why.** One source (the plugin) and a `--check` drift test is criterion 1; explicit deny rules plus a written gap list is criterion 5, without pretending a glob list is a guard.
**Alternatives.** The v2 `permissions` array (not yet the released format); a JavaScript guard plugin now (larger, unverified for subagent calls).
**Revert.** Delete the export command and `plugin/opencode/`; the Claude Code plugin is untouched.

## D68 · #181 round 1 (#166): how section 20 settles the eleven findings; re-sequenced to `f/166-retro-spec-2`
in force · factory · 2026-12-01 · revertible

**Context.** Round 1 of #181 was CHANGES at d06ab7d: six blocking findings (a profile key the validator refuses today, an undefined "last retro", no incident exception, privacy holes in a public repository, "watched" contradicting #167, a weak exam) and five non-blocking ones. Exam integrity refuses an exam commit after code, so the corrected exam needs a fresh branch (as D48).
**Decision.** Section 20 and `docs/retro.md` say:
1. The profile key `retro: {every_issues, every_days}` is added by #168; until then the defaults apply and the docs say the key is not accepted yet (no copy-paste example in `docs/retro.md`).
2. "The last retro" is the newest report marked complete (`status: complete` in its header). A retro that runs out of its pass leaves its report marked `status: unfinished`; the next pass of that repository resumes it before any new claim. After a complete retro the rest of the pass works as usual.
3. A retro is due per repository and replaces the next new claim of that repository. An open incident p0 is still claimed first; in-flight work finishes first.
4. Privacy covers reports, ledger entries and issues: no secret, no personal data, no raw error text. Vulnerability details go only to a private security advisory (#173); the owner file and any issue say only that an advisory is waiting. A data-exposure action follows the same path. An action filed in a public repository (Shashkist/factory) for a private client holds no name, link or detail from that client.
5. Action items past the cap of 7 go to a "Watched" list inside the report, not to the ledger; the next retro may promote them. #167's ledger statuses stay as #167 defines them.
6. The exam is corrected in an exam-only commit on `f/166-retro-spec-2`: each point is checked inside its own subsection; the cap phrase (at most 7 action items), "in-flight work finishes first", the p0/p1/p2 rule, the privacy clauses inside the privacy subsection, and the numbers (15, 3, 7) agreeing between section 20 and `docs/retro.md`; the agenda order is searched only inside the agenda subsection; the decisions above are checked.
7. The report folder sits beside the profile's decisions file: `<folder of the decisions file>/retros/<date>.md` (Learning Factory and this repository: `docs/factory/retros/`; a default client: `.factory/retros/`). A second report on one day gets `-2`, `-3`.
8. Each action issue carries one line `Verify by: <metric> <op> <value>`, the metric named as in #169.
9. The nine agenda items are `####` headings, so each has its own anchor.
10. With no complete report, the clock starts at the first pass that runs a methodology holding section 20; that pass writes the start date into `<retros folder>/README.md`. `docs/retro.md` carries every rule of section 20.
11. A `### Ledger` subsection for #167 to link: a lesson counts once it is enforced (a test, a check or a guard rule); a lesson that stays prose for two retros becomes an action item.
#181 is closed in favour of the new PR, whose first review is round 2 (the last).
**Why.** Each finding names a real failure for a later issue or for a public repository; the cheapest fix is to settle it in the design now.
**Alternatives.** Keep "watched" in the ledger and amend #167 (two issues change instead of one); keep the report folder fixed at `docs/factory/retros/` (splits a default client's memory).
**Revert.** Revert the docs commit of the new PR; D68's items then stand only as notes for #167-#173.
Decides: #181 round 1

## D69 · #161 ships as an exam-only PR, then the code PR; the #5 round-1 "no --bootstrap" case is narrowed, not dropped
in force · factory · 2026-12-01 · revertible

**Context.** #161's code changes `.github/workflows/exam-integrity.yml`. The repository's own exam-integrity check refuses a PR that changes the exam together with the CI surface, so the exam (9dbaa5c) and the code cannot share one PR. That is the case #161 fixes for fresh repositories, but it is not this repository's case. The older case `test_issue_5_reusable_workflows_round1.py::test_round1_no_or_fallback_and_no_bootstrap_on_a_judge_run` forbids the literal `--bootstrap` in any judge run step. #161 criterion 1 requires the judge to get `--bootstrap` exactly when the fetched base has no `.factory/factory.yaml`. The first code attempt passed the flag through an environment variable, which keeps that case's text but not its intent.
**Decision.**
1. Two PRs, as LF D229 did: first an exam-only PR (`Part of #161`) with the #161 exam and an amendment of the #5 case, then the code PR (`Closes #161`) rebased on it.
2. The #5 case is narrowed and named here as loosened. A judge run may pass `--bootstrap` only by a value set in one place: a step that tests the fetched base `origin/$BASE_REF` for `.factory/factory.yaml` and runs before the judge. No literal `--bootstrap` may appear in the judge step except through that value. The `||` fallback ban and every other #5 case stay as strict as they are. #161's own cases hold the rest of the guard: a base with a profile, including a PR that deletes it, still fails the whole-PR rule.
**Why.** The spec (#161 criterion 1) requires the flag on a fresh base, so the older case must change. Narrowing it keeps its purpose, which is that nothing else switches the check off.
**Alternatives.** Keep the environment-variable route without touching the #5 case (the guard is then met only in letter); one PR with the exam (refused by the check this repository runs on itself).
**Revert.** Revert both PRs; the #5 case returns to its old text.

**Amendment 1 (2026-12-01).** Item 1 is reversed in merge order, as D for #65 did. An exam-only PR cannot be green while its #161 cases are red without the code.
- **(A) Code first.** `f/161-exam-integrity-bootstrap-code`, `Part of #161`: the code commit only.
  - The reviewer runs the #161 exam (9dbaa5c) and the narrowed #5 case (e69bf0d) against A's head, and the PR body shows the result.
  - On A, the old #5 case passes because the flag reaches the judge through `BASE_PROFILE_FLAG`. That is the gap B closes.
- **(B) Exam second.** `f/161-exam-integrity-bootstrap-exam` (9dbaa5c and e69bf0d unchanged, rebased after A), `Closes #161`.
- **Exam-first holds in authorship.** The exams were committed before the code was built against them.
- **Release prerequisite.** This repository has no `.factory/factory.yaml`, so once its own `ci.yml` pins a release holding #161, every PR here would bootstrap. The whole-PR rule would then be off for the Factory itself.
  - The pin in this repository's `ci.yml` moves to that release only after the repository carries a `.factory/factory.yaml`.
  - That is a p1 follow-up (#186), and part of criterion 3's release step.

## D70 · #183 round 1 (#140 step 1): how the export settles the findings; re-sequenced to `f/140-opencode-export-2`
in force · factory · 2026-12-01 · revertible

**Context.** Round 1 of #183 was CHANGES at 7e51da2. The reviewer checked OpenCode v1.19.6 source:
- last match wins;
- `*` crosses `/`;
- a trailing ` *` also matches without the tail;
- each parsed command of a compound command is checked on its own.

The blocking findings:
1. `.env` reads and credential-printing `gh auth` forms are silently allowed, because `"*": "allow"` overrides OpenCode's default ask.
2. Force pushes are missing: `+ref`, a force flag between other arguments, combined short flags.
3. `--check` misses deleted and extra files.
4. The unenforceable list is wrong both ways.

The exam could not see 1, 2 or 4, so its cases must change first. Exam integrity refuses an exam after code, so the work moves to a new branch (as D48 and D68).

**Decision.** D67 is amended:
1. `read` gets `"*": "allow"` and then denies for `*.env` and `*.env.*`, with `*.env.example` allowed after them. Bash denies the `gh auth` token subcommand and status with its show-token flag, in every form a glob can express.
2. Force-push denies added: any `+` refspec (`git push *+*`) and a force flag in any position (`git push * --force *`, `git push * -f *`). `--force-with-lease` stays allowed. Combined short flags such as `-fu` are listed as a gap.
3. `--check` also reports every file under the generated trees (`.opencode/agents`, `.opencode/skills`, `.opencode/commands`) that is not in the build. `write` removes such files.
4. `FACTORY-GUARD.md` is rewritten to match OpenCode's real matching. Compound commands are checked and are not a gap. The gaps are:
   - `bash -c`, `sh -c` and `eval`;
   - an environment variable in front of the command;
   - `git -C`;
   - quoted refspecs;
   - `--all`, `--mirror`, and a bare push while on main;
   - combined short flags;
   - shell writes to protected paths;
   - secret values in output;
   - exam and code in one commit;
   - the config being editable by the pass.
5. `question: deny` for every agent.
6. `--out` is required, so nothing is written into the repository root by default.
7. The exam globs come from the profile when one exists (`exam_paths`), else the judge's defaults including the pytest config files. The exam-writer may edit exactly those.
8. `external_directory`: allow under the parent folder of the start directory (worktrees sit beside the checkout, the `C:\projects\<name>-<n>` pattern), deny elsewhere. The plugin's `isolation: worktree` and `model` are written into `FACTORY-GUARD.md` as "not carried over", with what the manager does instead: it creates the worktree itself before dispatch. Edit rights are derived from each plugin agent's `tools` and `disallowedTools`, not from its name.
9. The exam-writer adds exam-only commits on `f/140-opencode-export-2` (from main, with 7c318cc cherry-picked):
   - The permission model includes the top-level `*` key and OpenCode's defaults.
   - Cases for items 1-3, 5-8.
   - Pushes to `main` in their other forms.
   - Each deny of D67 item 3 one by one.
   - `FACTORY-GUARD.md` names each gap of item 4 and does not call compound commands a gap.
10. The implementer then makes one code commit.
11. #183 is closed in favour of the new PR. Its first review is round 2, the last.
12. Item 10 of the review (redundant patterns) is left as is.

**Why.** Item 1 is a credential leak path; items 2-4 make the guard look stronger than it is; the rest make the output follow the plugin it claims to come from.
**Alternatives.** A JavaScript guard plugin now (D67 kept it a follow-up; it is still unverified for subagent calls). Keep `external_directory: deny` and run OpenCode passes without worktrees (the methodology requires them).
**Revert.** Revert the new PR; D67 stands as written.
Decides: #183 round 1

## D71 · #192 (#140 step 1) merges at its approved head without a rebase, on the Learning Factory gate
in force · factory · 2026-12-01 · revertible

**Context.** #192 (`Part of #140`, D66 step 1) has round 2 (the last) APPROVE at e180aca and green CI. Two things stand between it and a merge: (1) `factory-tools merge-gate` holds any PR without `Closes #n` (gap #188), while D66 ships #140 as five `Part of #140` PRs; (2) #189 merged meanwhile (81c1e44), so the head is one commit behind main, and a rebase gives a head that no reviewer approved.
**Decision.** (1) As for #185 (D69 amendment 1), the merge is judged by the Learning Factory gate (`scripts/merge_gate.py 192 --repo Shashkist/factory --exam-gate "acceptance / gate"`), which accepts a line-anchored `Part of #n`; it prints MERGE. `factory-tools merge-gate` has no other reason to hold. (2) No rebase: #189 changed only `tests/acceptance/test_issue_161_exam_integrity_bootstrap.py` and `tests/acceptance/test_issue_5_reusable_workflows_round1.py`, which #192 does not touch and which do not read any file #192 changes; the squash applies cleanly. Factory main CI after the merge judges the combination; a red run is an incident.
**Why.** A rebase would cost a CI run and a past-limit review round for a commit-graph change only.
**Alternatives.** Rebase plus a fresh reviewer on the new head (round 3, past the limit, needs its own `Decides:` entry); wait for #188.
**Revert.** Revert #192's squash commit.
Decides: #192 merge

## D72 · #140 step 3: a claim carries the runner identity, and a racer whose claim was overwritten stands down
in force · factory · 2026-12-01 · revertible

**Context.** D66 step 3 (criterion 3): two runners on different machines (the laptop with Claude Code, a VPS with OpenCode) share one repository. Today a claim holds the session, branch, worktree, times and step, and the race rule is read-after-write with the earliest `claimed` (then the session name) winning. Two gaps: the claim does not say which runner holds it, and a racer that finds only a released claim comment reuses it by id, so two racers can PATCH the same comment. Then each reads back only one live claim; the loser's write is gone, it sees no rival and both proceed.
**Decision.**
1. `factory-tools claim` (and `heartbeat`, which keeps it) writes `runner: {"agent": ..., "host": ...}` into the claim JSON. `agent` comes from `--agent`, else the environment variable `FACTORY_RUNNER_AGENT`, else `claude`. `host` comes from `--host`, else `FACTORY_RUNNER_HOST`, else a short label derived from the machine name (`host-` plus the first 8 hex characters of its SHA-256), so the raw machine name is never written into a public issue comment.
2. The human line of the claim comment and the `status` and `stale` rows name the runner as `<agent>@<host>`. A claim without `runner` (older claims) reads as `unknown`, and every rule treats it as before.
3. After the write, the claimant reads the claims back. If its own live claim (its session) is not among them, its write was overwritten by a racer: it stands down with exit 1 and the message `... was claimed by <session> at the same moment ... Stood down.`, without writing anything. Otherwise the existing tie-break applies unchanged (earliest `claimed`, then session name), so both sides still reach one verdict without talking.
4. A live claim from another runner is respected exactly as a live claim from the same machine; a stale one is taken over by the usual `--steal --reason` rule. The stale age stays the claim's heartbeat age; skew between two clocks is accepted (the age threshold is 90 minutes).
5. `pick` already leaves claimed issues out; the loser of a race runs `pick` again and gets another issue. No new pick rule.
**Why.** Criterion 3 asks that exactly one claim wins and the other runner moves on; the overwrite case is the only path today where both proceed. A hashed host label keeps a machine name out of public comments while still telling two runners apart.
**Alternatives.** Order by GitHub's comment `createdAt` (a reused comment keeps its old date, so it would favour whoever edited the released comment); always post a new comment (a stack of claim comments per issue); write the raw host name (personal data in a public repository).
**Revert.** Drop the `runner` field and the read-back check; older claims never had them.
**Amendment 1 (2026-12-01, #197 round 1).**
1. The stand-down of item 3 applies only when a rival live claim is in the read-back (a read-back with no live claim at all is a lagging read, not an overwrite), and it applies to `--steal` too. The `stolen_from` session never counts as the rival. With this, every interleaving where the overwrite lands before the read-back has exactly one winner, steals included.
2. Accepted risk: an overwrite that lands after the other side's read-back (one `gh` round trip wide) is not seen by read-back, and both sides proceed for a while. The loser learns it at its next `heartbeat`, which already refuses with `is <session>'s, not yours`. The skill and `docs/tools.md` say so: that answer means the claim was lost; stop work on the issue and run `pick` again. The `now()` docstring stops claiming the verdict is always single.
3. `release` keeps the `runner` field in the released payload.
4. Follow-up (not this PR): never PATCH another session's comment for a fresh claim, always post a new one and order live claims by the server-assigned comment id, which closes item 2's window; and replace the unsalted host hash with a random per-machine label kept in local config (a 32-bit unsalted hash of a guessable machine name is a pseudonym, not anonymisation).

## D73 · #167 (lessons ledger): file, format, commands and the two PRs
in force · factory · 2026-12-01 · revertible

**Context.** #167 asks for one ledger per repository, `factory-tools lessons add|list|check`, an orient view of open and enforced entries within a cap, recurrence that increments instead of duplicating, and a migration of Learning Factory's lessons. Spec section 20 ("Ledger") says a lesson counts once enforced, and one that stays prose for two retros becomes an action item (that is the retro's job, #168/#169).
**Decision.**
1. The ledger sits beside the profile's decisions file: `<folder of the decisions file>/LESSONS.md` (this repository and Learning Factory: `docs/factory/LESSONS.md`; a client without a profile: `.factory/LESSONS.md`, as D68 item 7). `--file PATH` overrides it.
2. Format: Markdown, one entry per `## L<n> · <title>` heading, followed by one `key: value` line per field: `date` (YYYY-MM-DD), `cause` (a kebab-case slug naming the root cause; the recurrence key), `root cause` (one sentence), `what happened`, `links` (comma-separated; each is `#<n>`, `<owner>/<repo>#<n>`, `D<n>` or an `https://` URL), `rule`, `enforced by` (a skill step, guard rule, tool check, exam, profile key, or `prose only`), `status` (`open`, `enforced`, `verified` or `retired`), `count` (a positive integer). Unknown keys are kept as they are.
3. `lessons add --cause SLUG --title ... --what ... --root-cause ... --rule ... --enforced-by ... --link L [--link L ...] [--date D]` appends `L<next>` with `status: open` (or `enforced` when `--enforced-by` is not `prose only`) and `count: 1`. When an entry with the same `cause` exists, it adds 1 to `count`, appends the new links, sets `status: open` if it was `verified` or `retired`, prints `L<n> recurred (count <k>)`, and adds no entry.
4. `lessons check` exits 1 and names each entry (`L<n>: ...`) that has no valid link, an empty rule, an empty `enforced by`, an unknown status, a count that is not a positive integer, or a duplicate `cause` or number; a valid ledger exits 0. A missing ledger file is valid (no lessons yet) and says so.
5. `lessons list` prints one line per entry `L<n> [<status>] <rule> (enforced by: <...>; seen <count>x)`. `lessons list --orient [--cap N]` (default cap 15) prints only `open` and `enforced` entries, `open` first, then by count, highest first, then by number; past the cap one last line `... <k> more: factory-tools lessons list`. The skill's step 0 runs `factory-tools lessons list --orient` beside the state file.
6. Privacy as spec 20: entries hold no secret, personal data or raw error text; `check` does not try to detect that (the reviewer does).
7. Two PRs: the tool, the skill line and docs here (`Part of #167`); then the Learning Factory migration (criterion 4, at most 25 entries, the rest summarised in one closing paragraph of the ledger) as a Learning Factory PR that names `Shashkist/factory#167`. #167 closes with evidence after the second merges and `lessons check` passes on Learning Factory's ledger.
**Why.** A slug is a deterministic recurrence key; comparing free-text root causes is not. Placing the file beside the decisions file follows D68's choice for retro reports, so one profile key moves both.
**Alternatives.** YAML or JSON ledger (harder to read in a pull request diff); matching recurrence by root-cause text similarity (non-deterministic); one PR across both repositories (not possible).
**Revert.** Remove the `lessons` command and the skill line; the ledger files stay as plain documents.
**Amendment 1 (2026-12-01, #195 round 2, the last).**
Decides: #195 round 3
1. Round 2 found a regression in the round 1 fix: a `## ` heading that is not `L<n>` hid every later entry from `check`, `list` and `add`. A `## L<n> ·` heading always starts an entry. Any other `## ` heading starts a free block that lasts until the next `## ` heading; a free block before the first entry belongs to the preamble, and free blocks after entries keep their place. `add` inserts a new entry right after the last entry, before any free blocks that follow it.
2. `add` refuses a `--link` that `check` would reject (exit 2), as it already does for `--cause`. The profile error names the profile file.
3. The manager has the fix made past the review limit; a fresh reviewer verifies only that fix and its verdict is posted as `Review round 3`.
4. Item 1's path for this repository (`docs/factory/LESSONS.md`) holds once #186 gives it a profile; until then the tool resolves `.factory/LESSONS.md` here, and no ledger is created in this repository before #186.

## D74 · #186 waits for #193 item 3, and its exam must not need git history
in force · factory · 2026-12-01 · revertible

**Context.** PR #196 (#186, the repository's own `.factory/factory.yaml`) went red in CI run 46572890621 for two reasons. (a) `export.py` `_exam_globs()` reads `.factory/factory.yaml` from the working directory, which is #193 item 3. Once this repository has a profile, the committed OpenCode copy goes stale (`stale or missing: .opencode/agents/exam-writer.md`), and the #140 export exam's permission cases (`test_issue_140_export.py:460`, `:466`) see the profile's globs instead of the judge's defaults. (b) The #186 exam asserts that the #161 merge commit 81c1e44 is in the clone, but CI checks out with depth 1.
**Decision.**
1. #186 depends on #193. Item 3 of #193 (read the profile from `--out`, and translate or refuse character classes) lands first; #186 is rebased on it, and the export copy is regenerated if it still differs.
2. The #186 exam is corrected in an exam-only commit on a fresh branch `f/186-own-profile-2` (D48), before the code commit 15cf502 is cherry-picked. The criterion 2 cases that need ancestry build their own small repository in a temporary folder. On the real repository, a pinned SHA unknown to the clone falls back to the tag-comment rule (`# vX.Y.Z` at v0.3.0 or later holds #161). No case may require a commit to be present in a shallow checkout.
3. PR #196 stays open as a draft until the `-2` branch replaces it. Its round 1 review counts as round 1 of the issue.
**Why.** Keeping the profile's exam globs equal to the export defaults would only hide #193's bug. Ordering by the bug fix keeps both exams as strict as they are.
**Alternatives.** Regenerate the OpenCode copy with the profile's globs in #186 (the permission cases still expect the judge's defaults, so it would loosen #140's exam); deepen the CI checkout (a test environment detail, and a client's CI would still be shallow).
**Revert.** Drop the dependency; #186 then merges with a regenerated export once the #140 exam is amended.
**Amendment 1 (2026-12-01, #196 round 1).** Item 2's rule must fail closed: an unknown pin with no tag comment counted as not holding #161. The `-2` exam lists the known pre-#161 release SHAs (v0.1.0 `95753bb`, v0.2.0 `29a613e`) as not holding; any other pin holds unless its `# vX.Y.Z` comment is older than v0.3.0; no git lookups. The code commit also takes the round 1 non-blocking items: verify runs `uv run pytest tests/unit -q` and CI's acceptance command once (CLAUDE.md line to match), and the exam globs skip `tests/unit/` (no `**/conftest.py`). `ci.yml` passes no `exam-paths`, so the judge in CI keeps its defaults; the profile's globs feed `--bootstrap`, the export, `methodology render` and connect-repo only.

## D75 · Until #188, a `Part of #n` PR merges when the gate's only reason is the missing `Closes #n` line
in force · factory · 2026-12-01 · revertible

**Context.** D66 and D73 ship #140 and #167 as several `Part of #n` PRs. `factory-tools merge-gate` holds any PR without `Closes #n` (gap #188). D69 amendment 1 and D71 judged such PRs with Learning Factory's `scripts/merge_gate.py`, which Learning Factory #804 (its #739) deleted.
**Decision.** Until #188 ships, a `Part of #n` PR merges when `factory-tools merge-gate <pr> --repo Shashkist/factory --session <you>` prints exactly one reason, `PR body has no \`Closes #n\` for the issue it ships`. The gate collects every reason (checks, exam integrity, rounds, verdicts at the head, `Decides:` entries), so the others are judged as usual. The one check the missing line skips, that the session holds the claim on #n, is done by hand with `factory-tools status --repo Shashkist/factory` and named in the merge comment. Applies first to #195 (#167 PR 1) and #197 (#140 step 3).
**Why.** The replacement gate already judges everything else, and keeping the old script alive only for this would bring back retired code.
**Alternatives.** Restore the old script from history for each merge; write `Closes` and reopen the issue after every step merge (noisy, and it closes the issue between steps).
**Revert.** Delete this entry once #188 merges; the gate then accepts a line-anchored `Part of #n`.
Decides: #195 merge
Decides: #197 merge

## D76 · #140 step 2: the OpenCode runner reuses `runner once`, on systemd or cron, never as root
in force · factory · 2026-12-01 · revertible

**Context.** D66 step 2 (criterion 2): `runner install --agent opencode` on Linux, one pass at a time with a time limit, refuses root, `--dry-run` prints the entry. The #133 runner already has the lock, work check, time limit and process-tree kill, for `claude` only. Exam f3e9a5e (`tests/acceptance/test_issue_140_runner.py`, 49 cases) pins the choices below.
**Decision.**
1. `runner once` and `runner install` take `--agent claude|opencode`, default `claude`; any other value is an argparse error (exit 2). With no `--agent` every output stays byte-for-byte what it was.
2. The OpenCode entry runs `runner once --agent opencode --repo-dir DIR --max-minutes N`, so the #133 pass wrapper is the only one. `install --max-minutes N` sets N (a number above 0).
3. The pass is `opencode run --agent manager <prompt>`, with the manager agent D67 writes and one prompt naming the `factory` skill, run in `--repo-dir`. The implementer checks the flag form against `opencode run --help` and the OpenCode CLI docs; a different documented form is an exam correction, not a code workaround.
4. Exit codes follow #133. A missing `opencode` is exit 1 naming it, with the lock freed. No sign-in exit code in this step.
5. The Linux entry is a systemd user timer when `systemctl --user` works (same `factory-runner.service`/`.timer` names as claude, so one runner per user), otherwise one cron line `*/<every> * * * *`, installed through `crontab -l` and written back; a re-install leaves exactly one factory line. The claude Linux path never uses cron.
6. Install refuses an effective uid of 0 for `--agent opencode` on Linux, with `--dry-run` too, writing nothing (least privilege, criterion 7). Root for the claude install is unchanged.
7. `--agent opencode` with `--os macos|windows` exits 1 naming linux.
8. No token value appears in any entry, file or log; the pass inherits the environment the owner set up (the token stays the owner's to install).
**Not in this step.** Cron uninstall and status, schedules of 60 minutes or more, PATH in the cron line, an OpenCode sign-in failure code. Follow-ups if the trials need them.
**Why.** One pass wrapper keeps the lock and time-limit rules in one place; cron covers VPS images without a user systemd session.
**Alternatives.** A separate OpenCode wrapper script (two lock implementations); systemd only (fails on hosts without lingering user sessions).
**Revert.** Drop `--agent` from `runner`; older entries never had it.
Decides: #140 step 2

## D77 · #193: what the export follow-ups do, and one #140 export case moves its profile to `--out`
in force · factory · 2026-12-01 · revertible

**Context.** Exam f93fe60 (`tests/acceptance/test_issue_193_export_followups.py`, 96 cases) for #193's three items. `test_exam_globs_come_from_the_profile` in `test_issue_140_export.py` writes the profile into the working directory, which is what #193 item 3 and D74 stop the export from reading.
**Decision.**
1. Siblings (item 1): an opt-in `--siblings` flag (also on `--check`) adds `<absolute parent of the resolved --out, forward slashes, drive letter kept>/*` as an external-directory allow. Without it the output is unchanged (`{"*": "deny", "../*": "allow"}`), so the committed copy holds no machine path. Whoever exports into a target passes `--siblings`.
2. The judge's defaults (item 2): the implementer may edit `tests/unit/*` and `*/tests/unit/*` (the exam-writer may not); near misses (`tests/units/`, `tests/unit_extra/`, `tests/acceptance/unit/`) stay exam. Added exam globs: `.pytest.ini`, `pytest.toml`, `.pytest.toml`, `*.pth`, `sitecustomize*`, `usercustomize*`, top level and nested. `pyproject.toml` stays code.
3. Profile (item 3): read only from `<--out>/.factory/factory.yaml`; missing file or no `exam` key means the defaults; same for `--check`; the export never writes the profile. An exam glob with `[` is refused (non-zero exit, the glob named, nothing written); `?` and `**` stay accepted.
4. The older case `test_exam_globs_come_from_the_profile` moves its profile from the working directory to the `--out` folder in an exam-only commit before any code, assertions unchanged (its docstring's `<cwd>` line follows). This is a relocation required by D74 item 1, not a loosening; the new exam carries the same assertions as `test_exam_globs_come_from_the_out_profile`.
**Why.** Reading the target's own profile is what lets a repository with a profile (#186) keep its committed export; refusing character classes is safer than a translation OpenCode might match differently.
**Alternatives.** Read `--out` first and fall back to the working directory (keeps the #186 breakage); always write the sibling pattern (puts a machine path into the committed copy); translate `[...]` classes.
**Revert.** Drop `--siblings` and the profile lookup; move the #140 case's profile back.
Decides: #193 exam

**Amendment 1 (2026-12-01, #202 review round 1).** Item 1 gains two guards: right after the sibling allow, the export writes `"<parent>/.*": "deny"` (no sibling worktree is a dot entry, and the home folder's `.ssh`, `.aws`, `.config`, `.claude` live there), and `--siblings` is refused with exit 2, nothing written, when the resolved parent is the user's home folder or a filesystem root. Also in this PR: with a profile, the judge's start hooks and pytest config rules stay in force (as `exam_integrity.py` applies them), a profile whose top level is not a mapping is an `export:` error with exit 2, and profile globs are normalised the way the judge does (`specs/` means `specs/**`, `./` dropped). Nested `*/tests/unit/` pytest config, LF's character-class profile and the dead `project(exam=...)` helper go to a follow-up issue (they need an exam change or an LF profile change).
Decides: #202 round 1

**Amendment 2 (2026-12-01, #206, PR #208 review rounds 1-2).** The `--siblings` refusal of amendment 1 becomes: the parent of `--out` is a filesystem root, or it is or contains the home folder, decided by folder identity (`os.path.samefile` against the home folder and each of its parents, besides the text check), for the home folder both as written (`Path.home().absolute()`) and resolved. Round 1 showed text comparison misses `\\?\` and UNC spellings (and case variants on macOS); round 2, the last, showed a home that is itself a junction or symlink leaves the folder that holds it unchecked, because agents and OpenCode use the home path as written. The round 2 fix was made by the manager past the review limit and is verified by a fresh reviewer before merge. A parent that does not exist or cannot be reached is allowed (it cannot hold the existing home). The base `../*` allow and folders of other users' homes are #210.
Decides: #208 round 2

## D78 · #187: three older exam cases follow the new base-ref and setup-note rules; one PR, exam first
in force · factory · 2026-12-01 · revertible

**Context.** Code PR #203 (`Part of #187`, code 1a4ba27) ran the whole exam in CI (run 46640623750): 12 older cases fail, each because #187's criteria change what they pin. `test_issue_67_hardening_pins.py` pins the judge line and the base check with the text `"origin/$BASE_REF"` (criterion 1 makes it `refs/remotes/origin/$BASE_REF`); `test_issue_5_reusable_workflows.py::test_criterion_3_no_moving_or_caller_ref_for_the_tools` refuses any `--branch[ =]\S+` as an unpinned clone, and criterion 1 and the #187 exam (39b71c2) require `git check-ref-format --branch "$BASE_REF"`; `test_issue_161_exam_integrity_bootstrap.py::test_fresh_repository_setup_pr_carries_the_note_naming_the_issue` wants the D62 note in a fresh repository's setup PR, which criterion 3 drops (the profile is among that PR's files).
**Decision.**
1. #67: the pinned lines change their text to the `refs/remotes/origin/$BASE_REF` spelling, still matched exactly. A relocation, not a loosening.
2. #5: the unpinned-clone pattern stops matching exactly `git check-ref-format --branch` (a read-only name check, no fetch); every other `--branch` form and every `git clone` still fail. A narrow loosening of that one case, named here.
3. #161: the fresh-repository case is inverted per #187 criterion 3: the note is absent when `.factory/factory.yaml` is among the PR's files; the kept-note wording is pinned by the #187 exam. A requirement change from the #185 review, not a loosening of the rule the note explains.
4. Shipping: this repository's main has no profile and ci.yml pins exam integrity at v0.2.0, so the per-commit rule is the one in force (as #201 and #202 show). #187 ships as one PR `f/187-bootstrap-followups-2` with `Closes #187`: exam 39b71c2, then the exam-only corrections above, then the code 1a4ba27. #203 is closed in its favour.
**Why.** The criteria change exactly what these cases pin; keeping the old text would make #187 unbuildable.
**Alternatives.** Validate with `git check-ref-format "refs/heads/$BASE_REF"` to keep #5 untouched (accepts `HEAD`, and the #187 exam and criterion name `--branch`); two PRs code-first (red on the older exams).
**Revert.** Revert the exam correction commit together with the #187 code.
Decides: #187 sequencing

## D79 · #140 step 4: a second runner publishes its own feed file, and the page shows it as its own lane
in force · factory · 2026-12-01 · revertible

**Context.** D66 step 4 (criterion 4): a second runner (OpenCode on a VPS) must show on the live page as its own lane, labelled with its agent and host, without the laptop's publish key. Today `progress publish --key K --host H` pushes the rendered live view on stdin; the server side of that key has a forced command that writes stdin to `live.json` and nothing else. So the key, not the publisher, decides which file is written. The page polls `live.json` only, and the rendered view does not say which runner produced it.
**Decision.**
1. `progress render` (and so `publish`) adds a public `source` object to the view: `{"agent": ..., "host": ...}`, from the same identity as claims (D72 item 1: `FACTORY_RUNNER_AGENT`, else `claude`; `FACTORY_RUNNER_HOST`, else the hashed `host-<8 hex>` label). Both values are scrubbed and limited to `[A-Za-z0-9._-]{1,32}`, anything else becomes `unknown`. The raw machine name never appears. The schema number stays 1 (an added field; older pages ignore it).
2. The second runner gets its own key, installed by the owner, whose forced command writes stdin to `live-<name>.json` (`<name>` matches `[a-z0-9-]{1,24}`). `publish` itself does not change: no new flag, no path chosen by the client. The owner step goes to OWNER.md with the exact line form; with no second key the page shows only the laptop, a supported state.
3. The page reads an optional `feeds.json` beside `live.json`: a JSON list of extra feed file names, each matching `^live-[a-z0-9-]{1,24}\.json$`; any other entry is ignored, a missing or broken `feeds.json` means no extra feeds. At most 4 extra feeds are read. Each feed is polled like `live.json` and validated the same way (`schema == 1`); one failing feed does not hide the others.
4. Each extra feed is rendered as its own lane (its own runner line, agents and issues), headed `<agent> @ <host>` from its `source`; the laptop's `live.json` stays the first lane, labelled from its own `source` when present. Every value from a feed is untrusted text, rendered with `textContent` like `live.json` today.
5. `feeds.json` is written by the owner on the server (one line in the same OWNER.md item); nothing in the kit writes it.
6. The exam scans the rendered view, the page sources and the docs touched for secret-like strings and the raw machine name (criterion 4).
**Why.** The key already decides the file, so a second key with its own forced command gives the second runner its own channel with no shared secret and no client-side path (nothing a compromised VPS could aim at `live.json`). An optional list keeps the page static.
**Alternatives.** One shared `live.json` merged on the server (needs a server-side merge program and lets one runner overwrite the other); a `--feed` flag on `publish` (the client would pick the path; the forced command makes it moot); a directory listing (static hosting cannot list).
**Revert.** Drop `source` from render and the feeds code from the page; `live.json` alone keeps working.
Decides: #140 step 4

**Amendment 1 (2026-12-01, #140 step 4 build).** The exam case `test_c4_html_in_a_feed_injects_no_element` asserts that no `img`, `script`, `iframe`, `object`, `embed` or `svg` element exists anywhere on the page, but the page always holds the `<script src="app.js">` tag and the run-history sparkline `svg`, without any feed. It fails for every implementation. The exam-writer corrects only this case, exam-only, before the code: the elements of that set found on the page with the HTML-looking feed must be no more than on the same page with a plain feed (or none inside the feed's lane). Every other injection check (no `on*` attribute, no `innerHTML`, `pwned` unset, literal text shown) is unchanged, so the rule is as strict as D79 item 4 asks; no older exam changes. The branch restarts as `f/140-live-lanes-2` (D79, exam, correction, then the code cherry-picked).
Decides: #140 step 4 exam correction

**Amendment 2 (2026-12-01, PR #211 CI run 46665399119: 4 failed, 3320 passed).** Two older cases pin exactly what D79 changes, and one new case has a matching bug. Corrected exam-only, before the code, each as strict as before:
1. `tests/acceptance/ported/test_factory_progress.py::test_live_json_has_schema_and_no_unknown_fields` pins the exact top-level key set of the view. D79 item 1 adds `source`: the pinned set gains exactly `source`, still compared with `==`. A respelling of the whitelist, not a loosening.
2. `tests/acceptance/test_issue_129_connect_repo.py::test_c1_submitting_opens_the_prefilled_github_issue_and_nothing_else` lets the page fetch only `snapshot.json` or `live.json`. D79 item 3 adds `feeds.json` and the listed `live-<name>.json` feeds: the allowed names gain exactly `feeds.json` and `live-[a-z0-9-]{1,24}.json`, still relative (no `://`), anchored to the file name. A narrow extension of the whitelist, named here.
3. `tests/acceptance/test_issue_140_live.py::test_c4_publish_pushes_the_view_with_its_source_and_names_no_file` (skipped on Windows, so it first ran in CI) refuses any argument containing the substring `live`, which `ServerAliveInterval` and `ServerAliveCountMax` contain. It now refuses an argument naming a feed file (`live.json`, `live-*.json`, `feeds.json`) or any path ending in `.json`, which is what D79 item 2 means by "no path chosen by the client".
The branch is rebuilt in the order exam, exam corrections, D79 and amendments, code.
Decides: #211 CI round 1

**Amendment 3 (2026-12-01, PR #211 review round 1).**
1. O3 key shape: the second runner's forced command is the first key's shape, `restrict,command="head -c 262144 > <web-root>/live-<name>.json.tmp && mv -f <web-root>/live-<name>.json.tmp <web-root>/live-<name>.json"`, same account. A byte cap and a rename into place, so a compromised machine cannot fill the disk and a poll never reads half a file. Step 4 also names `--host <account>@<server>` and, for a private repository, `LF_REPOS_FILE` on that machine so private titles are redacted.
2. A feed lane shows its agents (role, latest sub-step, state) as text only, inside that feed's own lane, as D79 item 4 says.
3. Non-blocking items done: feed issues of a repository other than the selected tab's keep their short repository name in the label; a failed `feeds.json` fetch keeps the last good name list (only a well-formed non-list means no feeds). Not done: `pollLive` keeps its own fetch (it compares raw text and must keep the last good state; reusing `getJson` is not worth the risk).
4. Noted, not changed: the default host label is an unsalted short hash, already public in claim comments since D72.
Decides: #211 round 1

## D80 · #212 merged past a "ci round 6" hold: the gate counts commits, not CI runs
in force · factory · 2026-12-01 · revertible

**Context.** `factory-tools merge-gate 212` (v0.3.0, and main has the same rule) held with "ci round 6 is over the limit of 5" and the known `Part of` reason (D75). The gate counts every commit that is not exam-only as a CI round. #212 is #211 rebuilt exam first: four exam commits, four decision commits (D79 and amendments 1-3, which the exam-integrity judge counts as code and must come after the exams), one feature and one fix commit. Real CI runs for #140 step 4: 46665399119 (#211, red, corrected exam-only), 46673493846 (#211, green), 46716998249 (#212, green): three, under the limit.
**Decision.** Merged #212 (ffedcf5) by hand: the review limit was kept (round 2 APPROVE at cff977a), CI was green on the head, the claim was the merging session's, and the only reasons left were the commit-count artifact and the `Part of` line. The gate learns to count CI runs per head in #214.
**Alternatives.** Squash the decision commits into the code commit (the judge then sees the decisions as code before the exams only if re-ordered; and it rewrites a reviewed head); open a third PR (no new information, one more CI run).
**Revert.** None needed for the merge; if #214 decides commit counting is intended, re-sequenced branches fold decision commits into one.

## D81 · #210: the export drops the relative `../*` allow and refuses folders of homes for `--siblings`
in force · factory · 2026-12-01 · revertible

**Context.** The OpenCode export wrote `external_directory: {"*": "deny", "../*": "allow"}` since #140 (3f3d8f7), meant as "allow the parent of the start folder, where worktrees sit". OpenCode does not resolve relative patterns: its matcher (anomalyco/opencode `packages/core/src/util/wildcard.ts`, `match()`) normalises `\` to `/`, turns `*` into `.*` across `/`, and tests the anchored pattern against the request text; the docs (https://opencode.ai/docs/permissions/) say external-directory resources are canonical absolute boundaries and expand only a leading `~`/`$HOME`. So `../*` never matched a canonical path, and would match everything below the parent (dot folders included) if a relative resource ever reached it. With `--siblings`, the absolute parent allow reached another user's home when the parent was a folder of homes or a home inside one (`/home/<user>` while the runner's home is `/var/lib/x`); the dot deny does not cover `AppData` or `Library`.
**Decision.**
1. Drop `"../*": "allow"`. Without `--siblings` the external-directory rule is `{"*": "deny"}`; sibling worktrees are reached only through `--siblings` (absolute parent allow plus the parent dot deny, as before). The committed `plugin/opencode` copy still holds no machine path.
2. `--siblings` is refused (exit 2, the parent named, nothing written) when the resolved parent of `--out` is, contains, or sits directly inside a folder of homes: `/home`, `/Users`, `C:/Users` (any spelling) and the parent of the runner's own home (as written and resolved). The #206 refusals stay.
3. The #208 leftovers ride along: a link to the home inside the parent while HOME is the real folder is refused; a home `Path.home()` cannot resolve (a literal `~`) refuses with exit 2 instead of a traceback; `docs/tools.md` says the home is checked as written and resolved.
4. Older exam cases corrected exam-first (no case loosened in strictness): #193 `test_without_the_flag_no_absolute_path_is_written` and `test_committed_copy_holds_no_machine_path` now expect `{"*": "deny"}`; #140 `test_external_directory_allows_sibling_worktrees_only` keeps its `bad` half on the default export, and its `good` half (sibling worktrees allowed) moves to a `--siblings` export, while the default export now denies the former relative sibling paths.
**Alternatives.** Guard `../*` like `--siblings` (code to protect an entry that matches nothing); keep it and document it (leaves a latent allow of the whole parent, dot folders included); deny `AppData`/`Library` explicitly under the parent (a list that never ends; the folder-of-homes refusal removes the case instead).
**Revert.** Restore `"../*": "allow"` in `_config()` and the three older cases; drop the folder-of-homes check in `build()`.

**D81 amendment 1 (2026-12-01, `Decides: #217 round 3`).** Review round 2 (the last) of #217 came back CHANGES on process only: the exam fix 0a155db sat after code commits (the exam-integrity judge refuses that), and D82 on main conflicted with D81. The manager rebuilt the branch on main with every exam commit first (D81 placed before D82) and took two small round 2 items in the same rebuild: a parent of `--out` that cannot be read is refused (exit 2) instead of a traceback, and a link inside the parent to a folder of homes counts as that folder, like a link to the home. Left for a follow-up issue: run the Windows UNC `Public` exam cases with `--check`, so a wrong export can never write into the Windows public profile folder (D4(g)); the drive and UNC cases run only on Windows machines, because CI is ubuntu-only. A fresh reviewer verifies the rebuild.

## D82 · #168: the retro clock, and the contract of `retro due`
in force · factory · 2026-12-01 · revertible

**Context.** Spec section 20 (Cadence, D68 point 10) says the retro clock starts at the first pass that runs a methodology holding the section, which writes the start date into `README.md` of the retros folder. The exam of #168 (criterion 2) says a retro is due when no retro exists yet. Round 1 of the review found that nothing wrote the start date, so `retro due` said "due" for ever on a repository with no report and no README.
**Decision.** The first pass that finds in the retros folder neither a report marked `status: complete` nor a `README.md` writes today's UTC date into `<retros folder>/README.md` (a step of the skill's orient, not of the command, which stays read-only), and only then runs `retro due`. Criterion 2 is read as: due once the started clock has passed its threshold, or at once when the README does not exist. Contract choices: the first 15 lines of a report are its header; "today" and every day count are UTC; the boundary is inclusive (closed on or after the retro's day counts; the days limit is reached at N whole days); the closed count asks `gh issue list -R <repo> --state closed --search "closed:>=<date>" --limit 1000`, with the dates filtered again in Python; a README that cannot be read, has no `YYYY-MM-DD` or has an impossible date gives no verdict (exit 4, reason on stderr), and a bad `--today` is a usage error; the retros folder is resolved from the profile's repository root (the parent of `.factory/`, else the working directory), so a pass over several repositories runs the command in each clone. Until #170 adds `/factory:retro`, the skill line says: if the retro skill is not installed, note it and claim as usual.
**Alternatives.** The command writes the README itself (breaks "read-only"; the exam checks that nothing is written); a retro due at once for ever on a missing README (the clock never starts); take the start date from git history (CI checks out with depth 1).
**Revert.** Drop the README step from the skill line and make `retro due` start the clock itself; remove the `/factory:retro` guard when #170 lands.

## D84 · #215: a feed names its runner's repository in `source.repo`, only when the runner says so
in force · factory · 2026-12-01 · revertible

**Context.** #215 criterion 2: an issue of a second runner's own default repository is rendered with `repo: ""` and the page labels it with the page's first repository. The issue suggests carrying the default repository in `source`. Older exams pin the view exactly: `source == {"agent", "host"}` (#140 live), the top-level keys of `live.json` (ported progress test) and `repo: ""` on default-repository events (#13). The #215 exam pins the page reading `source.repo` (a full `owner/name`).
**Decision.**
1. `render_source()` adds `repo` only when `FACTORY_RUNNER_REPO` is set to a valid `owner/name` (the same character rule as the other source values, one `/`); otherwise `source` stays `{agent, host}`, so every older exam keeps its exact shape. The schema stays 1; no new top-level key; issue and event `repo` values stay as they are.
2. The page labels a feed issue with `repo: ""` by the feed's `source.repo` when it is a valid `owner/name`, else as before (the page's first repository). Junk values change nothing.
3. A runner that publishes a second lane sets `FACTORY_RUNNER_REPO` on the publish command only: `FACTORY_RUNNER_REPO=<owner>/<name> factory-tools progress publish ...` (`docs/tools.md` says so); publish renders the view itself. It is not set runner-wide: the #140 live exam clears only `FACTORY_RUNNER_AGENT` and `FACTORY_RUNNER_HOST`, and with the variable set in the whole environment its `test_c4_*` cases fail (amended in round 1 of #228). `FACTORY_RUNNER_AGENT` and `FACTORY_RUNNER_HOST` stay environment variables; no kit code writes them today, so the owner sets them for trial (a); the runner install writing them is left to #140.
4. `source.repo` accepts an owner of up to 39 and a repository name of up to 100 characters (GitHub's limits), in `progress.py` and `app.js` alike (amended in round 1 of #228). While `feeds.json` fails, the page keeps the last good feed name list, so lanes do not reorder.
**Alternatives.** Fill each default-repository issue's `repo` in the renderer (contradicts the #13 exam's `repo: ""`); a new top-level key (contradicts the ported key whitelist); derive the repository from `git remote` at render time (a hidden input that changes the view of every older test world).
**Revert.** Drop `repo` from `render_source()` and the `source.repo` read in `app.js`; the exam's criterion 2 red case goes back to red.

## D85 · #169: `retro collect` reads job durations from the newest 50 runs and runs its calls side by side
in force · factory · 2026-12-01 · revertible

**Context.** Criterion 3 of #169: under 2 minutes on Learning Factory's history. Measured on LF (`--since 2026-11-24`): 1000 in-window CI runs, one `gh run view <id> --json jobs` per run (about two REST calls each, so about 2000 calls, past the 5000 per hour budget on a second try), one events call per issue overlapping the window (~400) and one `run list --branch` per merged PR (~86), all sequential: over 10 minutes. A thread pool alone brought it to 4m13s and broke the exam, whose fake `gh` rewrote its state file without a lock.
**Decision.**
1. `ci.slowest_jobs` is computed from the newest 50 runs in the window (by `createdAt`, ties by run id, newest first); only those get a `run view --json jobs` call. The facts add `ci.slowest_jobs_runs`, the number of runs read (at most 50). Every other CI count (`runs`, red runs on main, flake candidates) still covers every run in the window.
2. Independent `gh` calls of the same shape (job reads, issue events, per-branch run lists) run in a pool of 8 threads; results are put back in input order, so the facts do not depend on timing.
3. The exam's fake `gh` is made safe for concurrent calls (a lock around its state file) in an exam-only commit before the code; its answers do not change. No GraphQL: the call shapes stay those the fake serves.
**Alternatives.** One GraphQL query per page for runs, check runs and timelines (about 25 calls; the fake would need a GraphQL server, a larger exam change for one criterion); jobs for runs on the default branch only (drops the slow PR jobs a retro wants to see); fetch every run's jobs and accept the rate limit (fails on a second run within the hour).
**Revert.** Read jobs for every run again (drop the 50 bound and `slowest_jobs_runs`) and call `gh` sequentially; the lock in the fake can stay.

## D87 · #160: runner lock pid tolerance, a capped runner.log, launchd stdout to /dev/null
in force · factory · 2026-12-02 · revertible

**Context.** #160 hardens the runner: a reused pid must not block the lock, the log must not grow without bound, and the macOS agent must not keep a second full copy of the log. Review round 1 found that `say()` prints every line, which launchd sends to `StandardOutPath`: pointed at a file, that is an unrotated copy of `runner.log`.
**Decision.**
1. A live pid in a leftover lock file counts as a holder when its process started before the file's mtime plus 2 s (process start times have a one-second resolution on Linux and macOS). A start time that cannot be read counts as a holder: a pass is never started twice because of a failed read.
2. `runner.log` is capped at 1 MiB: above that it becomes `runner.log.1` (one older generation, replaced each time) and a fresh file starts. The log is opened 0600 and `fchmod` to 0600 on POSIX, so an older 0644 log is tightened on its next write. Rotation is not done under the runner lock, because lines are written after the lock is released; two writers rotating at once can at worst put one line in `.1` or replace the older generation early (`os.replace` is atomic, no line is torn). A comment in `say()` says so.
3. The macOS plist sets `StandardOutPath` to `/dev/null` (the runner writes `runner.log` itself) and `StandardErrorPath` to `launchd.log` (tracebacks only), with `Umask` 63 (0600 files). *Amended by D115 (#235): the `Umask` is dropped; `runner install` creates `launchd.log` 0600 before loading.*
4. Items 7 and 10 of #160 stay open. Item 7 (`pythonw.exe` and an `/XML` task definition for the Windows task, so no console window opens and the task also runs on battery) is marked "consider" in the issue and changes how the scheduled task of an installed runner is created; it waits for a Windows install trial. Item 10 offers keeping the documented one-entry-per-machine rule, and that rule stays as documented. The exam pins neither.
**Alternatives.** Rotate `launchd.log` as well (a second rotation to keep correct for text that is almost always empty); take the runner lock around every log write (restructures `once` for a race with no lasting effect); treat an unknown start time as not a holder (can start two passes).
**Revert.** Point `StandardOutPath` back at `launchd.log` and drop `Umask`; drop the 2 s tolerance; remove the cap and `fchmod` from `say()`.

## D89 · #214: a CI round is a CI run on a distinct head SHA whose commit is not exam-only
in force · factory · 2026-12-02 · revertible

**Context.** #214: the merge gate counts every commit that is not exam-only as a CI round, so a branch with decision, code and docs commits holds with "ci round 6" after one or two CI runs (#212, D80; factory PRs #229 and #230, pass lf-k3p9). The #214 exam (c466c7e) pins runs, not commits. The older #75 exam case `test_without_the_option_six_nested_commits_are_over_the_ci_round_limit` holds six nested-exam commits without `--exam-paths` and `test_all_nested_exam_commits_are_not_ci_rounds_with_the_option` lets them through with it; a pure run count cannot satisfy both.
**Decision.** Keep every older exam as strict as it is:
1. A CI round is a run of the PR's CI workflow (`ship.ci`, default `CI`) on a distinct head SHA of the PR's branch; re-runs of one SHA are one round; runs of other workflows or branches never count.
2. A SHA whose commit is exam-only under the gate's exam globs (the default `tests/acceptance/**`, or `--exam-paths`) never counts, even when it has a run: an exam-first push is not a fix round. So the #75 cases keep their meaning: without the option the nested commits are code and their runs count; with it they are exam and do not.
3. Commits without a run never count. A run counts as a round only when the PR commits after the previous run's SHA, up to and including its own, hold at least one commit that is neither exam-only nor decisions-only (the decisions path is the gate's `--decisions` setting): a push that only adds a D-entry is no round, even with its own run; code that precedes an exam-only run is counted by the next run.
4. Rounds of a PR named in the body as "Replaces #n" are not counted; the review-round limit already follows rounds across PRs through D-entries.
5. If the runs cannot be read, the gate holds with a reason naming the CI rounds.
6. The message shape "ci round N is over the limit of 5" stays.
Exam correction (exam-only commit, before any code): the shared fake's default for older exams gives every commit that is not exam-only under the root `tests/acceptance/**` rule one CI run (today it skips any path containing `tests/acceptance/`, which drops the nested commits' runs), so the #75 case without the option still sees six runs.
**Alternatives.** Count runs only and rewrite the #75 case with explicit runs (loosens an older exam without a spec reason); keep counting commits but skip decision-only commits (the #212 shape still holds with 2 code commits plus docs commits).
**Revert.** Count non-exam commits again in `_commit_reasons` and drop the run listing.

## D88 · #152: which open PR or pushed branch counts as the factory's own when a connect request is resumed
in force · factory · 2026-12-02 · revertible

**Context.** #152 item 1: a run of `repos connect` that failed half way (list PR open, profile PR or comment missing) must be resumed, not answered "Already requested". The #152 exam says the requester's own list PR "naming the slug" is resumed; the older #129 exam (`test_c2_an_open_list_pr_for_the_repository_counts_as_already_requested`) pins that an open PR naming the slug closes the request as "Already requested" and opens nothing. Read loosely, the two contradict.
**Decision.** Keep the older exam as strict as it is (D-rule for contradicting exams):
1. The factory's own list PR is one whose title is exactly `chore(factory): connect <slug>` and whose author is the account running the command (`gh api user --jq .login`, a login only, read once per run; if it cannot be read, no existing PR counts as own and the request stays open with the "branch exists" comment). The same author rule applies to the disconnect and profile PRs. A PR by another account, even with that title, is taken: nothing is opened and the request is not closed. An own PR is resumed (profile PR, labels, closing comment with both PR links). Any other open PR that names the slug still closes the request as "Already requested".
2. A list, disconnect or profile branch pushed by an earlier run is reused only when it is exactly what the factory would push now: one commit with exactly one parent, titled with the factory's own commit title, on an ancestor of `origin/<default>`, changing exactly the files the factory would write now (compared as `origin/<default>...<tip>` with renames off, so a deletion cannot hide), with the same bytes (a file that is not UTF-8 is simply not equal) (a request body or list that changed since makes it foreign). A PR is opened from it, the branch is never forced or rewritten. Any other branch of that name is refused, as before (not opened, request left open with the comment). An open PR from `f/factory-profile` counts as the profile PR only with the title `chore(factory): starter profile`, otherwise the branch is taken. Disconnect resumes the same way as connect, so a disconnect whose `pr create` failed after the push is not stuck.
3. A comment equal (after strip) to the newest comment on the request is not posted again; the outcome is still printed and the issue still closed when asked.
4. The title prefixes `Connect repository ` / `Disconnect repository ` (case-insensitive) count like the labels, with the same requester rules. The factory skill's orient line names both ways (label or title prefix), and the OpenCode copy is regenerated. Gap, left to a follow-up: the runner's work check (`runner.py`, REQUESTS) still looks at the labels only, so an unlabelled titled request is handled at the next pass that runs for another reason.
**Alternatives.** Resume any PR naming the slug (turns the #129 case red); match the PR's head branch name instead of its title (the branch name is not unique to the factory).
**Revert.** Treat every open PR naming the slug as "Already requested" again (drop the own-title rule) and drop the branch reuse in `repos.py`.

## D91 · #180: a stale rerun's Deploy does not count for main's head (narrows D63)
in force · factory · 2026-12-02 · revertible

**Context.** A `workflow_run` Deploy's `head_sha` in the REST API is the default branch's head when it fires, not the commit it deploys. Real Learning Factory run 46320801834, titled "Deploy 6d9994c...", has head f7e55cf and shipped nothing. When commit Y's own Deploy failed and an older commit X's CI is rerun, the rerun's Deploy skips as stale, ends `success`, carries head Y, and D63 let it answer green for Y.
**Decision.** A Deploy counts only if D63's test holds AND either (a) the CI run that completed last (by `updated_at`, at or before the Deploy's `created_at`) is also the newest CI run created for the Deploy's `head_sha`, or (b) the Deploy's run title is `Deploy <full 40-char sha>` naming the asked commit or a descendant of it on the default branch. When no CI run was created for the Deploy's head (a Deploy of a later head that has no CI of its own, the #138 case), (a) compares with the newest CI run created before the Deploy instead. A Deploy that does not count is skipped like a cancelled run: the next older Deploy decides, Y's own failed Deploy still makes it red, none yet or running is pending.
**Why.** A rerun of an older CI run completes last but is not the newest created, which is what separates the stale Deploy it fires from a fresh one; the title names what the Deploy really deploys when the first test cannot tell.
**Alternatives.** The literal OR of (a) or (b) alone, without D63's test: rejected, it makes the skipped stale Deploy 46320801834 (title names 6d9994c) green. Reading the Deploy job's steps: one more API call per run and a project-specific step name.
**Revert.** Drop `_last_ci_is_newest` and `_names_commit` and their call in `decide` (`shipping.py`); D63 applies again.
Decides: #180

**Amendment 1 (review round 1).** Rule (b) holds only when the named commit is at or after the head of the newest CI run created before the Deploy (the run D63's test picked), not merely at or after the asked commit: a Deploy that skipped as stale for an older commit X it names does not count for X, because X is behind what CI had already passed. In (a) the fallback and the newest-created comparison consider only CI runs created before the Deploy.

## D92 · #162: setup follow-ups (pyproject without a project table, Node test files, reruns)
in force · factory · 2026-12-02 · revertible

**Context.** Review of #159 left four gaps in `factory-tools setup`.
**Decision.**
1. A `pyproject.toml` without a `[project]` table makes `uv run` fail, so setup writes `uv run --no-project --with pytest pytest` (and `uvx ruff check .`) in the profile and `uv run --no-project --with pytest pytest ...` as the exam command. With `[project]` nothing changes.
2. The Node exam command globs the test extensions found under `tests/acceptance/` (`.test.mjs` when none; `.test.js` and/or `.test.mjs` when present), as separate arguments, not a brace, so it works in any shell.
3. Labels are created after the push. The branch `factory/setup` is pushed with `--force`: setup only gets that far when no open pull request has it as head, so a leftover branch (closed PR) is ours and is rebuilt on the new default tip rather than failing on non-fast-forward.
4. A kept `.github/workflows/factory.yml` whose `name:` is not `Factory` is left unchanged and setup prints a `warning:` line on stderr naming the path, the name found and `Factory`.
**Alternatives.** Delete the remote branch first (two pushes, a window with no branch); `--force-with-lease` (first judged impossible because the fresh worktree does not know the old value; it does, from `git ls-remote`, see amendment 1).
**Revert.** Plain push, bare `uv run`, `.test.mjs` only, no warning.

**D92 amendment 1 (review round 1).** A leftover remote `factory/setup` is replaced only when every commit on it that is not on the default branch carries one of setup's own commit messages (the starter commit and `chore(factory): make the repository factory-ready`); setup reads its tip with `git ls-remote`, fetches it, and pushes with `--force-with-lease=refs/heads/factory/setup:<tip>`, never a bare `--force`. Any other commit on it makes setup stop (exit 2, one line naming `factory/setup` and `git push origin --delete factory/setup`), with no pull request, no labels and the remote unchanged. Reason: "no open PR has it as head" does not mean the branch holds only our work. The kept-workflow warning names the real consequence (`factory-incident.yml` listens on `workflows: ["Factory"]`), with separate wording for an unreadable file and one without `name:`; an invalid or non-UTF-8 `pyproject.toml` stops with one line. Revert: the plain `--force` of D92 (loses foreign commits).

**D92 amendment 2 (#256).** Item 2 changes: the Node exam command passes one single-quoted glob per extension found anywhere under `tests/acceptance/` (`mjs`, `cjs`, `js`; for example `'tests/acceptance/**/*.test.cjs'`), and Node's test runner expands it, so nested exams and `.cjs` exams run; with no JS test file the command stays `tests/acceptance/*.test.mjs`. The shell no longer expands the glob, so the gate's Node must be 21 or newer (glob patterns in `node --test` arrived in Node 21); the reusable `junit-gate.yml` runs `bash -c` on `ubuntu-latest`, whose Node is newer. Known limits: Node's glob skips dot-folders, so a test under `tests/acceptance/.hidden/` is detected but not run (alone it gives an empty report, which the gate refuses); under `cmd.exe` the single quotes stay in the arguments, so the command is for bash and PowerShell. Setup also requests `isCrossRepository` from `gh pr list` and ignores pull requests from forks named `factory/setup`. The later #259 review items (a rerun with a leftover merged branch; own commits by subject only) moved to #409. Revert: the #256 squash commit (unquoted shell globs, top level only, forks counted).

## D93 · #209: profile exam globs as wide as the judge
in force · factory · 2026-12-02 · revertible

**Context.** This repository's own profile (`.factory/factory.yaml`, #186) listed only `pytest.ini` and `conftest.py` among the pytest configuration files, while the exam-integrity judge also treats `tox.ini`, `setup.cfg`, `.pytest.ini`, `pytest.toml`, `.pytest.toml` and `tests/conftest.py` as exam. A reader of the profile alone would think an implementer may edit them.
**Decision.** The profile `exam` list gains `tests/conftest.py`, `tox.ini`, `setup.cfg`, `.pytest.ini`, `pytest.toml` and `.pytest.toml`. It does not gain `tests/**` or `**/conftest.py`: `tests/unit/` and `tests/unit/conftest.py` stay non-exam, and new top-level `tests/` folders stay exam through the judge only (a glob cannot express "tests/** except tests/unit/"). The case-insensitive match of a pinned plugin or tool name (criterion 2 of #209) is checked by the exam only; no code changed for it.
**Alternatives.** `tests/**` (makes `tests/unit/` exam, the implementer could not write unit tests); `**/conftest.py` (same for `tests/unit/conftest.py`).
**Revert.** Remove the six added globs from the profile.
Decides: #209

## D90 · #198: a claim always posts a new comment, the lowest comment id wins, a random host label
in force · factory · 2026-12-02 · revertible

**Context.** #198 (from review round 1 of #197, D72 amendment 1 item 4). A claim may PATCH another session's released or stale claim comment; an overwrite that lands after the other side's read-back is invisible, so two runners can both go ahead until a heartbeat. The tie-break uses the client clock (truncated to the second) and then the session name. The default host label is a hash of the machine name, which a guess can confirm. Pass lf-h2w8 claimed #198 out of pick order: pick #1 is #140 (p1), whose step 5 waits for #198 and the owner trials.
**Decision.**
1. `claim` never edits a comment of another session, and never reuses a released comment, even its own: a fresh claim always posts a new comment. A session edits only its own live comment (a repeated `claim` by the same session, `heartbeat`, `release`).
2. Among live claims (not released, heartbeat younger than the stale age, not named in a newer claim's `stolen_from`), the winner is the one with the lowest server-assigned comment id. Every claimant, after its write, reads the comments back and computes the same verdict from ids alone; the client clock and the session name no longer decide. A loser retracts its own comment (marks it released, by id) and exits 1 naming the winner. A `heartbeat` that finds a live claim of another session with a lower id (or a newer claim naming it in `stolen_from`) says the claim is the other's and exits non-zero, as today.
3. `--steal` of a stale claim posts a new comment with `stolen_from` and `steal_reason`; the stale comment is left as it is (its own session releases it if it comes back). A stale claim named in a live claim's `stolen_from` is never a rival.
4. The default host label is `host-` plus 8 random hex characters (`os.urandom(4).hex()`; the #12 exam refuses any `token` or `secrets` name in `claims.py`), generated on first use and kept in a file `host-label` in the user's local factory-tools folder: `%LOCALAPPDATA%\factory-tools` on Windows, `$XDG_CONFIG_HOME/factory-tools` (default `~/.config/factory-tools`) elsewhere. It is read on every later claim, so it is stable across runs and does not change when the machine is renamed. Nothing derived from the machine name is written anywhere. `--host` and `FACTORY_RUNNER_HOST` still win. An unreadable or unwritable folder falls back to a fresh random label for this run (and says so on stderr), never to the machine name.
5. Older exam cases of #140 (`tests/acceptance/test_issue_140_claims.py`) that pin the old rules are replaced where #198 requires it, and only there: `test_default_agent_is_claude_and_default_host_is_a_hash_of_the_machine_name` (now: a random `host-[0-9a-f]{8}` that matches no hash of the machine name), `test_a_racer_whose_write_was_overwritten_stands_down_and_writes_nothing_more` (the reused-comment overwrite cannot happen: no claim PATCHes a released comment) and any same-second tie-break case decided by session name (now decided by comment id). The module docstring sentence about the hash is updated with them. Every other #12 and #140 claims case stays as strict as it is.
**Alternatives.** Keep PATCH-reuse and add a second read-back after a delay (narrows the window, does not close it); a salted hash of the machine name (still derived from it; the salt would need storing anyway); keep the label in the repository (shared across machines, defeats its purpose).
**Revert.** Restore reuse of released comments and the `(claimed, session)` comparison in `claim`; `default_host()` back to the SHA-256 of `socket.gethostname()`; restore the three #140 cases.
**Amendment 1 (2026-12-02, exam of #198).** Writing the exam found older cases that pin the replaced rules beyond the three item 5 names. Each is rewritten exam-first in an exam-only commit, kept as strict as before (same outcome asserted, decided by comment id instead of clock, session name or an overwrite), and no other case changes:
1. `tests/acceptance/test_issue_140_claims.py`: `test_a_new_comment_race_lost_to_an_earlier_rival_leaves_one_claim` (the rival now wins by the lower comment id, not an earlier `claimed`) and `test_after_losing_pick_does_not_offer_the_claimed_issue` (the losing claimant loses to a lower-id rival comment, not to a PATCH overwrite). `test_a_racer_whose_write_was_overwritten_stands_down_and_writes_nothing_more` is deleted: its scenario (two racers PATCH one reused comment) cannot occur once no claim reuses a comment; the #198 exam covers its place with the no-reuse, lower-id race and late-write cases.
2. `tests/acceptance/ported/test_issue_lock.py` (ported LF cases; their header says no case is altered, and this amendment is the recorded exception): `TestTheRaceTheLabelIndexCannotSee::test_the_earlier_claimant_proceeds` becomes "the claimant whose comment has the lower id proceeds" (its comment gets the lower id while its `claimed` stays the later one, so the case also pins that the clock no longer decides); `TestClaim::test_a_steal_records_who_it_was_taken_from` reads `stolen_from` and `steal_reason` from the new comment the steal posts, not from a PATCH. The header gets one line naming these two changes and D90.
3. Item 3 covers a `--steal --reason` of a live claim too (the existing exams allow it): it posts a new comment with `stolen_from`; the stolen claim is never a rival, and its session's next heartbeat says the claim is the other's.
4. A loser's message keeps the words "Stood down" and names the winner (the kept #140 race cases read "Stood down").
5. `status` and `stale` show the newest live claim of an issue, and hide a claim named in a live claim's `stolen_from` (a stolen comment is left as it is now, so without this both would show).
**Amendment 2 (2026-12-02, code of #198).** Where two unrelated live claims coexist (no `stolen_from` links them), `status` shows the race winner, the one with the lowest comment id.
A claim that no live claim names in `stolen_from` is never hidden, so `stale` still lists a quiet claim when no live claim of the issue exists.

**Amendment 3 (review round 1 on PR #241).**
1. A claim is hidden as stolen only by a live claim with a higher comment id that names its session in `stolen_from`; a steal-back therefore leaves exactly one holder.
2. A re-claim edits its own comment only when that comment is live; a quiet own comment is not edited, a new comment is posted and the lowest-live-id rule decides (the loser says `Stood down`, naming the winner).
3. A loser that cannot see its own comment in the read-back re-reads once and retracts by the id found.
4. `default_host` creates the label file exclusively and re-reads it when it already exists.
5. A claim with no comment id sorts last, not first.

**Amendment 4 (review round 2 on PR #247).**
1. A released claim keeps the `stolen_from` of the claim it withdrew and hides the lower-id claims of that session like a live one does, so a release leaves no claim behind (`status`, `stale`, `find_claim`, `pick`, `worktrees prune --issue`).
2. A plain claim over another session's quiet claim records `stolen_from` (the newest such session; none when that session's claim is live, a live claim is never named). A repeated claim that edits its own live comment keeps its `stolen_from` and `steal_reason`.
3. `release`, and a claim that wins, retract every older unreleased comment of the session (a retraction keeps `runner` and `stolen_from`). A heartbeat after the release therefore finds no claim and does not revive an old comment. `release` also puts `status:ready` back and removes `status:in-progress`, the inverse of `claim`, so `pick` lists the released issue.
4. `stolen_from` is compared only when set: two claims without it never match.
5. The comment a claim wrote is the own id that was not present before the write (the edited one when it edited), also when the session has a quiet older comment of its own; a late retraction by that id stands a loser down.
6. Still open, not changed here: a stolen session's heartbeat revives its claim when the stealer went quiet (still one holder at a time, D90 item 2 read with amendment 3 item 1); a plain claim over several quiet sessions names only the newest.

**Amendment 5 (review round 3 on PR #257).** Decision: `release` (amendment 4 item 3) changes labels only when no live claim of another session remains. It then reads `gh issue view --json state,labels` once; it adds `status:ready` only when the issue is OPEN and carries no `status:` label other than `status:in-progress`, and removes `status:in-progress`. Unreadable or missing data adds nothing (the removal still happens). A repeated claim that edits its own live comment keeps that comment's `stolen_from` and `steal_reason` (amendment 4 item 2, which the replaced-session branch had overridden). Why: a blind add/remove left a shipped issue with both `status:done` and `status:ready`, dropped `status:in-progress` while a stealer still held the issue, and made a parked or in-review issue ready again. Alternatives: always add `status:ready` (the old behaviour; wrong in those three cases); skip the label read and trust the claim comments (cannot see `status:done`, `status:parked` or a closed issue). Revert: restore the unconditional `--add-label status:ready --remove-label status:in-progress` call in `cmd_release` and drop `_release_labels`; restore the `replaced` branch ahead of the own-comment branch in `cmd_claim`.

## D94 · #250: a dispatched Deploy counts only for the commit its title names or a descendant (narrows D63)
in force · factory · 2026-12-02 · revertible

**Context.** A `workflow_dispatch` Deploy skipped the freshness block of D91. A manual rollback dispatch of an older commit X runs with `head_sha` equal to main's head Y, so `deploy-status Y` answered green although the server runs X.
**Decision.** A `workflow_dispatch` Deploy whose run title is `Deploy <sha>` (7 to 40 hex characters, so a short sha typed into the dispatch input is read too, compared through the same compare call) counts for the asked commit only when the named commit is the asked commit or a descendant of it (the ancestry rule of D91's title test). Otherwise (an older commit, a diverged one, or a commit whose compare fails, for example an unknown commit) the scan stops with pending, like the stop at the first run of an older commit: the server may run that commit, so no older green Deploy of the head may decide, and a failed compare is not exit 4. A dispatch Deploy whose title names no commit keeps today's answer (counts by `head_sha`), because there is no way to tell. Dispatch inputs are not read: the profile has no key naming the commit input and the run listing carries no inputs. `workflow_run` Deploys are unchanged.
**Alternatives.** Skipping such a dispatch like a cancelled run (the first version: a green Deploy of the head below a rollback then still read green, so the rollback went unseen); exit 4 on a failed compare (it would repeat on every query until a newer Deploy runs). A profile key such as `ship.dispatch_input` plus reading the inputs from the run, if a project needs it.
**Revert.** Drop `_dispatch_counts` and its call in `decide` (`shipping.py`); D63 applies again.
**Amendment 1 (review round 2 of PR #272).** The dispatch check runs before the time and ancestry rules of `decide`: a rollback dispatch created before the head's CI ended (so before `not_before` for an older asked commit) was skipped by the time rule, and the older green Deploy decided. Limits kept, not fixed here: a title the pattern does not read (upper-case hex, extra words, a tag or branch name) counts by `head_sha`; a rollback still running is skipped like any run that has not completed, so the older green Deploy decides until it ends; a failed rollback answers pending, not red. Why: the ordering is the round 2 finding; the limits need inputs the run listing does not carry or change older answers, and stay for a follow-up. Revert: move the check back after the `head != sha` block.
Decides: #250

**Amendment 2 (#275).** The limits of amendment 1 are closed by four rules, pinned by `tests/acceptance/test_issue_275_deploy_status_rollbacks.py`. (1) Runs are judged by when they last ran (`run_started_at`, else `updated_at`), not `created_at`: a rollback dispatch re-run after the asked commit's Deploy began stops the scan (pending), and so does a re-run of an older `workflow_run` Deploy, whatever its `created_at` and the freshness floor; a re-run of the asked commit's own Deploy stays green, and an older rollback that finished before that Deploy began stays below it. (2) An unfinished dispatch (queued or in progress) naming an older, diverged or unreadable commit stops the scan with pending, wherever it sits in the listing. (3) A cancelled dispatch newer than the asked commit's Deploy and naming an older or diverged commit stops the scan (pending): a cancelled rollback may already have deployed. A cancelled dispatch naming the asked commit or no commit, and a cancelled run that is not a dispatch, are still skipped. (4) Dispatch runs are listed from every branch: a Deploy dispatched from another ref naming an older or diverged commit stops the scan (pending); other events on other branches stay ignored. Not pinned: an unfinished dispatch naming the asked commit, and unfinished runs that are not dispatches. Why: each case answered green while the server ran an older commit; pending is the safe answer and the next poll settles it. Alternatives: document that the deploy environment is limited to the default branch (left the gap open for projects that do not); skip cancelled runs and record the limit (a deployed-then-cancelled rollback goes unseen). Revert: the #275 squash commit.

**Amendment 3 (#275 review round 1).** Amendment 2 fixed instances; round 1 found the same rule open for untitled dispatches, overlapping runs and unfinished re-runs. The general rule, pinned by `tests/acceptance/test_issue_275_deploy_status_rollbacks_round1.py`: a green Deploy D of the asked commit S decides only when no **rival** exists. A rival is a Deploy run R, other than D, that (a) may have deployed a commit that is neither S nor a descendant of S, and (b) is unfinished (queued, waiting, in progress), or last started after D started, or ended after D ended. For (a), the commit R may have deployed is the commit its title names for a dispatch titled `Deploy <sha>`, and otherwise its `head_sha`, judged with the same compare call (a failed compare counts as not a descendant). Runs read: every run of the Deploy workflow on the default branch, and dispatches from every branch; other events on other branches stay ignored. A rival gives pending whatever its conclusion (success, failure, cancelled): a failed or cancelled run may have deployed part of the older commit. Changes against amendment 2: an untitled dispatch is judged by its `head_sha` on any branch (it no longer always counts); "ended after D ended" is added to the start-time test, so a rollback that began before D but finished after it is a rival; an unfinished or cancelled re-run of an older `workflow_run` Deploy started after D is a rival. Unchanged: runs that started and ended before D are below it; a re-run of D itself or of a Deploy of a descendant is not a rival. Limits kept: the scan reads at most 10 pages of each listing (GitHub lists at most 1000 runs for a filtered listing), so a re-run of a run older than that reach goes unseen; an old dispatch waiting for an environment approval holds every answer pending until it ends; a dispatch from another branch naming a descendant of S (unmerged code) is not a rival, because it is not older. Compares are cached per commit within one answer. Why: every round 1 repro answered green while the server ran an older commit; one rule instead of per-case exceptions. Alternatives: fix only the three repros (the next reviewer finds the next instance); treat cancelled non-dispatch runs as skipped (a deployed-then-cancelled re-run goes unseen). Revert: the #275 squash commit.

**Amendment 4 (#275 review round 3).**
Decides: #275 round 3
Round 2 (the issue's last allowed round, on #414) asked to judge a `workflow_run` Deploy by the commit its `Deploy <sha>` title names instead of its `head_sha`. Rejected: for a `workflow_run` Deploy, `head_sha` is the commit the Deploy workflow's freshness step compares against (`GITHUB_SHA`, kept by a re-run), and the step deploys only when the titled commit's code equals that head's code; otherwise it skips and ships nothing (D91's context: run 46320801834). So a titled Deploy of an older commit whose head is S or a descendant of S ships nothing, and green is right; one that did deploy has an older `head_sha` and is a rival under amendment 3. The #180, #253 and #275 exams pin this (a stale titled `workflow_run` Deploy leaves the answer green); the requested change turned 4 of their cases pending, so it would loosen no exam but contradict three. Rule kept: the title is read for `workflow_dispatch` runs (which deploy the named commit without a freshness check), `head_sha` for every other event. Assumption: a connected repository's Deploy workflow skips a stale `workflow_run` deploy the same way; a project without that step should not use `ship.deploy` rivals until it has one (D91). The round 2 note on cache wording is applied above ("per commit"). Why a third round: a fresh reviewer verifies the rejection against the Deploy workflow and the exams. Alternatives: the title for every event (contradicts D91, D123 and 4 exam cases); a narrower rule for re-runs created before D (no evidence it ships anything). Revert: the #275 squash commit.

## D83 · #190: the heavy-check rule reads the profile of `--repo` at the PR's base branch
in force · factory · 2026-12-01 · revertible

**Context.** #190 ports Learning Factory's retired docker rule (LF #608, #611, #645) into `factory-tools merge-gate`: a PR that changes `.github/workflows/` holds unless its heavy check really ran. Review round 1 of #219 found that the gate read `.factory/factory.yaml` from the working directory whatever `--repo` named, and the skill's ship step passes no `--profile`. A pass gating one repository from another's checkout applied the wrong rule (LF's `heavy_check: docker` on a repository with no docker job holds for ever); a session elsewhere silently dropped the rule; and run from the PR's own worktree, a PR that removed `heavy_check` and skipped the docker job merged.
**Decision.**
1. Without `--profile`, the gate reads `.factory/factory.yaml` of the repository named by `--repo` at the PR's base branch: `gh api repos/<owner/name>/contents/.factory/factory.yaml?ref=<baseRefName>` (GitHub's contents JSON, base64 content). Not found (HTTP 404) means no profile and no rule. Any other failure (gh error, not a file, undecodable content, broken YAML, invalid profile) holds with a line that names the profile (fail closed). The working directory's profile is never read without `--profile`; the PR's head cannot drop its own rule.
2. `--profile PATH` still wins (that file, no remote call); a missing or broken named file holds.
3. Keys: two optional top-level profile keys, `heavy_check` (the check a workflow change needs) and `changes_check` (the path-filter check). On a workflow change (either side of a rename, in any listed commit) every leg of the heavy check (`name`, or `name (` plus a matrix leg) must conclude SUCCESS. This is stricter than LF #611, where `docker` SUCCESS with `docker (heavy)` SKIPPED merged: that case now holds, and the #190 exam pins it the other way round on purpose. Without a workflow change a SKIPPED heavy check is believed only when `changes_check` concluded SUCCESS (LF #608).
4. Port cases left out, follow-up #222: LF #611 criterion 2 (a workflow change in commit 103 of 105, beyond the 100 commits `gh pr view --json commits` lists) and LF #608's second page of a commit's files. Until the follow-up lands, a PR with 100 or more commits is checked by hand.
5. Follow-up #223: the heavy check is matched by name only, so a new workflow with a trivial job of the same name satisfies it; bind it to the `ship.ci` workflow.
6. The spec (section 5.2) and `docs/profile.md` list both keys; the skill's ship step says where the gate reads the profile.
**Alternatives.** Keep the working-directory default and make the skill pass `--profile <clone>/.factory/factory.yaml` (the PR's head or a stale clone decides the rule); read the profile at the PR's head (a PR could drop its own rule); per-repository keys in `repos.yaml` like LF's `docker_check` (a second place for project facts, which the profile is for).
**Revert.** Read `.factory/factory.yaml` from the working directory again in `_profile_keys()` and drop the contents call; correct the #190 exam cases that pin the base-branch read.

## D95 · #154: a verdict that re-approves a rebase names the head it re-approves
in force · factory · 2026-12-02 · revertible

**Context.** Past the review-round limit the gate wants every verdict before the latest to be CHANGES (D36). A PR approved past the limit that then conflicts with main needs a verdict for its new head after the rebase, and the gate had no form for it: #150 held on `review round 3 was not a CHANGES verdict, more followed` and was re-sequenced to a new PR (D54, D56).
**Decision.**
1. A verdict line may end with a rebase marker: `Review round <k>: APPROVE at <new sha> (rebase of <old sha>)` (7-40 hex each, one space before the parenthesis). The line is a verdict within the limit as well; the marker on a CHANGES verdict, or a malformed marker, makes the line no verdict at all (as any other trailing text does today).
2. Past the limit, an APPROVE verdict is exempt from "was not a CHANGES verdict, more followed" when the verdict right after it is an APPROVE whose marker names it: the marker's old sha and the earlier verdict's sha are the same commit (one a prefix of the other). Chains work the same (round 4 re-approves round 3, round 5 re-approves round 4). Every other rule is unchanged: each round past the limit still needs a D-entry naming it, rounds stay strictly increasing, the latest verdict must be an APPROVE at the head.
3. The gate does not check the rebase itself (it reads only the GitHub API). The reviewer who writes the marker verifies it with `git range-diff` (only conflict hunks differ), and says so in the verdict comment; past the limit, the round's D-entry records it.
4. The skill's ship step says what to do when a reviewed PR conflicts after another merge: rebase (never merge main in), wait for green CI, a fresh reviewer verifies the rebase and the manager posts its verdict with the marker; or re-sequence to a new PR (D56) when the conflict changes the PR's own code.
**Alternatives.** Compare patch-ids or a range-diff in the gate (needs a local clone of both heads; the gate is API-only); only document re-sequencing to a new PR (D56; costs a full fresh review and a new PR each time).
**Revert.** Drop the marker from `VERDICT` and the exemption in `_review_reasons`; correct the #154 exam cases; the skill's ship step points to D56 again.

## D86 · #170: the retro role is a fifth plugin agent; its tool contract and the older exams it extends
in force · factory · 2026-12-02 · revertible

**Context.** #170 adds `/factory:retro` and a role agent `retro` (`plugin/agents/retro.md`, exported to OpenCode through #140's single source). Older exams pinned exactly four role agents (#27 `test_plugin_has_exactly_the_four_role_agents`, #28 `test_the_four_agents_still_validate`, the `ROLES` lists of the #140 and #193 export exams). The issue text says leftover actions become "watched ledger entries"; spec section 20 and D68 item 5 say a "Watched" list inside the report, not the ledger.
**Decision.**
1. The deterministic part of the retro is `factory-tools retro report init|check` and `factory-tools retro actions` as pinned in the docstring of `tests/acceptance/test_issue_170_retro_role.py` (report with the nine agenda headings of section 20 in order; "went wrong" items carry a link; at most 7 `from:retro` issues each with a `Verify by:` line; the rest under a final `Watched` heading of the report; `--dry-run` writes and posts nothing). The prose is written by the `retro` agent.
2. Leftover actions go to the report's `Watched` list, not the ledger (spec section 20 and D68 item 5 win over the issue wording); the exam asserts no ledger write.
3. Older exams are extended exam-first (in #230 and #277, exam before any code), not loosened: every exact four-role set becomes the exact five-role set (`exam-writer`, `implementer`, `researcher`, `retro`, `reviewer`); per-role checks that enumerate roles (frontmatter, CLAUDE.md read, profile file, progress call, verbatim export, the OpenCode permission cases including "push to main denied") now cover `retro` too. Cases about properties only the build roles have (reviewer/researcher tool lists, implementer/exam-writer edit permission) stay limited to them. No case was loosened.
4. The `retro` agent never pushes to the default branch: it writes the report and ledger files; the manager running `/factory:retro` commits them with the pass's state update. So the strict "push to main denied" case holds for it.
5. The manager skill drops D82's guard "If the retro skill is not installed, note it and claim as usual" now that the skill ships.
**Alternatives.** "At least these four" agent checks (weakens #27); ledger entries for leftovers (contradicts D68 item 5); letting `retro` push its report to main (needs a permission exemption in the export exams).
**Revert.** Remove `plugin/agents/retro.md`, `plugin/skills/retro/`, the `retro report`/`retro actions` subcommands and their OpenCode export; restore the four-role sets in the #27, #28, #140 and #193 exams in an exam-only commit; restore D82's guard line.

**Amendment 1 (review round 1 of #230).** Two additions to D86 were decided and are recorded here. (a) The report lists each opened action as a line under its own `## Actions` heading after item 9 (`- #n (p) Verify by: ...`, or `- owner/name#n ...` for another repository), so the next retro can read it back; `retro collect` takes only a bare `#n` as an action, so a line of another repository is skipped (the simpler of skipping or resolving it there), and item 1 of the report no longer writes `Verify by:` (it says `target:`), so old actions are not re-read for ever. (b) `retro actions` creates the `from:retro` label without `--force`, with a fixed colour and description; a failed label create is a warning only, and a candidate whose issue create fails is listed under `Watched` while the later candidates are still opened (exit 1). The duplicate check lists up to 1000 issues, and two candidates with the same title open one issue.

**D86 amendment 2 (#233).** Supersedes the "skip" of Amendment 1 (a): `retro collect` now reads an action line of another repository (`owner/name#n`) and resolves its state in that repository, a failed read (unknown repository, missing issue) makes it `unknown` without failing the collect, each collected action carries its `repo`, and item 1 of the next report writes it as `owner/name#n` with its metric and `target:`, never as a bare `#n`; only lines under the `## Actions` heading are read for it, and an action twice (same repository, same issue) is merged into one.

**Amendment 1 (#277 round 1).** The `retro` role is a progress role (`ROLES`, `WORKER_ROLES`, the hook mapping and the dashboard plan crew), so its `progress add` calls and subagent events are kept. `retro actions` counts the action items already under `## Actions` and opens at most 7 minus that count, so a resumed run keeps the cap of one retro; a candidate already under `## Watched` is not reopened. A candidate whose `repo` is neither the reviewed repository nor `Shashkist/factory` is refused (a stderr line, not opened).

## D96 · #277 (#170) rebased onto #278 after its last-round APPROVE: round 3 re-approves the rebase (D95)
in force · factory · 2026-12-02 · revertible

Decides: #277 round 3

**Context.** #277 was approved in review round 2 (the last) at 3bd1a74. #278 (#154, D95) merged first and appended D95 at the end of this file, so #277 conflicted there.
**Decision.** Rebase #277 onto main (cherry-pick, never merge main in); the only conflict is the end of this file (D86 now follows D95). `git range-diff fdcc9d6..3bd1a74 origin/main..HEAD`: 12 of 13 commits identical, the D86 commit differs only in its context lines. This entry's commit is the only addition. A fresh reviewer verifies the rebase; the manager posts its verdict as `Review round 3: APPROVE|CHANGES at <new head> (rebase of 3bd1a74...)`, the first use of D95.
**Alternatives.** Re-sequence to a new PR for a full fresh review (D56); costs a third full review of the same code.
**Revert.** Close #277 and re-sequence to a new PR.

## D97 · #285 (#171) rebased onto #284 after its last-round APPROVE: round 3 re-approves the rebase (D95)
in force · factory · 2026-12-02 · revertible

Decides: #285 round 3

**Context.** #285 (#171, rebuilt exam first from #283, whose round 1 was CHANGES) was approved in review round 2 (the last) at 07cd9bb. #284 (#132) merged first as 54adffa; both edit `docs/tools.md` (different sections).
**Decision.** Rebase #285 onto main (no merge of main in). `git range-diff 252e328..07cd9bb 54adffa..3d41023`: all four commits identical; this entry's commit is the only addition. A fresh reviewer verifies the rebase; the verdict is posted as `Review round 3: APPROVE|CHANGES at <new head> (rebase of 07cd9bb...)` (D95, as D96).
**Alternatives.** Re-sequence to a new PR for a full fresh review (D56); costs a third full review of the same code.
**Revert.** Close #285 and re-sequence to a new PR.

## D98 · #291: a verdict covers decisions-only commits after it; a same-base rebase re-approval of a round counts once
in force · factory · 2026-12-02 · revertible

**Context.** #285 (#171) was held for good: after the round 3 rebase verdict (D95) its `Decides:` D-entry (D97) had to be committed to the branch, the head moved, a second round 3 verdict followed, and the gate refuses two verdicts for one round ("was not a CHANGES verdict, more followed", "follows round 3, not strictly after it").
**Decision.** Both of #291's options. (1) A verdict at commit X counts for the head when every commit after X in the PR's commit list touches only the decisions file (the D89 rule for CI rounds, applied to verdicts). A commit that touches anything else, even together with the decisions file, still needs a new verdict. (2) Two APPROVEs of the same round that both carry `(rebase of <old>)` with the same base, the second at a later commit, count as one re-approval. Any other repeated round still holds (another base, a missing marker, CHANGES then APPROVE, a third verdict of the round). The manager skill says to commit a past-limit round's D-entry before the rebase is reviewed.
**Why.** Every verdict on #285 was an APPROVE from a fresh reviewer at a green head; the gate refused only the order of a decisions-only commit. (1) avoids the second verdict in future; (2) lets PRs already caught in the sequence (#285) through without rewriting a posted verdict (O36).
**Alternatives.** Only (1): #285 would still hold, because its second verdict is already posted. Only (2): every future D-entry after a rebase verdict would need another reviewer run.
**Revert.** Revert #291's commit in `merge_gate.py`; #285-style sequences hold again.

## D99 · #285 (#171) rebased onto #293 after its round 3 re-approval: round 4 re-approves the rebase (D95)
in force · factory · 2026-12-03 · revertible

Decides: #285 round 4

**Context.** #285 (#171) carries two round 3 APPROVEs (rebase of 07cd9bb), the second at 275188b, which D98 counts as one re-approval. #293 (#291, D98) then merged as 104390d and appended D98 at the end of this file, so #285 conflicted there and could not merge.
**Decision.** Rebase #285 onto 104390d (no merge of main in); the only conflict is the end of this file (D97 now precedes D98). `git range-diff 54adffa..275188b 104390d..<head>`: the four exam and code commits are identical; the D97 commit differs only in its context lines; this entry's commit is the only addition, written before the rebase is reviewed. A fresh reviewer verifies the rebase; the manager posts its verdict as `Review round 4: APPROVE|CHANGES at <new head> (rebase of 275188b...)` (D95). A third round 3 verdict would hold under D98, so the re-approval takes the next round number.
**Alternatives.** Re-sequence to a new PR for a full fresh review (D56); costs a fourth review of the same code. A third round 3 verdict: refused by the gate (D98 (2)).
**Revert.** Close #285 and re-sequence to a new PR.

**Amendment 1 (2026-12-03).** The round 4 verdict was posted (APPROVE at d461646, rebase of 275188b), but the gate still held: after the rebase neither round 3 sha is in the commit list, so D98 (2) cannot pair the two round 3 verdicts ("review round 3 was not a CHANGES verdict, more followed"). The gap is #295. #285 is closed and its branch re-sequenced as a new PR (D56) with a full fresh review round 1; that PR's history starts clean, so no past-limit round needs this entry any more. Revert: when #295 ships, the D95/D98 path works again for such sequences.

## D100 · #173: the security review reads pip-audit JSON and an optional guard log; npm audit is a follow-up
in force · factory · 2026-12-03 · revertible

**Context.** Review round 1 of #298 (#173), item 9: the issue lists `npm audit` next to `pip-audit`/OSV, and "denied commands" from a guard log, but `--audit` reads only pip-audit's JSON and nothing in the factory writes the `--guard-log` format, so the narrowed scope had no D-entry.
**Decision.** (1) `--audit` reads the JSON of `pip-audit -f json` (the `dependencies` list with `vulns`). `npm audit --json` support is split into a follow-up issue (p3); until then a Node stack's audit is reported by the retro agent from its own `npm audit` run, through the same disclosure routing. (2) `--guard-log` reads a JSON-lines file with `at`, `decision` and `rule` fields (the shape the LF guard and a future factory guard can append to). No factory component writes it today: the option is optional, the retro skill passes it only when the project names such a file, and its absence is a supported state (the report says no guard log was read). `docs/tools.md` documents both formats.
**Why.** The factory's own repository and Learning Factory's manager are Python; one audit format with exams beats two half-tested parsers in the last review round. A guard-log reader with a documented format lets a guard start logging later without another change here.
**Alternatives.** Parse both audit formats now (more surface in the last review round, no exam for npm). Drop `--guard-log` (loses the issue's guard signal once a guard logs).
**Revert.** Add the npm format to `read_audit` (the follow-up), or remove `--guard-log` and its docs line.

## D101 · #302 (#173): the manager fixes the last-round CHANGES; a fresh reviewer verifies it as round 3
in force · factory · 2026-12-03 · revertible

Decides: #302 round 3

**Context.** #302 re-sequences #298 (#173) after its round 1 CHANGES. Review round 2, the last round (`review_rounds: 2`), was CHANGES at 0609d8e: every round 1 finding was fixed, but two blocking items broke the same rules in new ways. B1: the skill dispatched the fresh-context reviewer after the retro agent, so its findings could open up to 7 more issues past the cap in a second `retro actions` run. B2: a use of the whole `secrets` context (`toJSON(secrets)`) and a job-level `permissions` block removed without a top-level one gave no finding.
**Decision.** The manager has both items fixed on the branch in one code commit: the reviewer runs before the agent's actions step and its findings join the single capped `retro actions` run (nothing opened under `--dry-run`); `new-secret-ref <path> all-secrets` and job-level `permissions-removed` are findings, with unit tests. Cheap wording items (round 2 N2, N5) ride along. A fresh reviewer verifies the fix and re-runs the round 1 and round 2 repros; the manager posts its verdict as `Review round 3: APPROVE|CHANGES at <head>`. The other round 2 non-blocking items (N1, N3, N4, N6) are split into #304.
**Why.** The rules the review named are now met by code and prose at a small, local diff; a third full exam round trip for two shapes would re-sequence the PR a second time (L11).
**Alternatives.** Re-sequence again with exam cases for B1 and B2 first (another full review round). Merge as is and split B1 and B2 (leaves a cap bypass and two silent widenings on main).
**Revert.** Revert the fix commit; B1 and B2 return as open findings for a new issue.

### D101 amendment 1 · 2026-12-03 · #302 round 4

Decides: #302 round 4

**Context.** Review round 3 at 970ab59 found B2 fixed and B1 not: (1) every reviewer finding became a capped candidate, so on a public repository a vulnerability it reports would become a public `from:retro` issue (spec section 20 Privacy); (2) the skill placed the reviewer as step 5, after the agent had run, with a `<start>` base no tool prints.
**Decision.** One prose commit (b40897d), no code change: the skill runs `retro collect` itself, takes the period start from `retro-facts.json`, and dispatches the reviewer first, with the base named as a command (`git rev-list -1 --first-parent --before=<date>T00:00:00Z HEAD`, the base `retro security` resolves for a date; empty tree when none) and told to try to refute. Each finding carries a kind (`vulnerability`, `data-exposure`, `hygiene`); the single retro dispatch then routes them as the command routes its lines: on a public repository vulnerability, data exposure or an unknown kind goes only to the advisory route, only hygiene becomes a capped candidate; on a private one all become candidates. Round 3 N5 (refute) is in the fix; N2-N4 go to #304. A fresh reviewer verifies, re-running the round 3 blocking items and the round 1 and 2 samples, and the manager posts `Review round 4: ...`. No third re-sequence (L11).
**Why.** The fix is prose only and the exam's R5 phrases still hold; another exam round trip for prose would re-sequence a third time.
**Alternatives.** Drop the reviewer step from this issue and split it into a new issue (leaves the issue's reviewer criterion unmet). A `retro security --print-base` flag (code and exam change for a value git already gives).
**Revert.** Revert b40897d; round 3 B1 returns as an open finding for a new issue.

### D101 amendment 2 · 2026-12-03 · #302 round 5

Decides: #302 round 5

**Context.** Review round 4 at 8c4d728 found round 3 fixed for public repositories and two prose gaps: (1) in a private repository every finding became a candidate, and a methodology cause sent it to the public `Shashkist/factory`, so a vulnerability detail could still reach a public issue; (2) `--before=<date>T00:00:00Z` includes a commit at exactly midnight, which `_window` (strictly before) leaves in the window.
**Decision.** One prose commit (f154ced): security items (`secret`, `dependency`, reviewer `vulnerability`, `data-exposure` or unknown kind) are routed by the visibility of the repository they would be filed in; they become candidates only in the retro's own private repository and never get another `repo`; a methodology cause goes to a private advisory draft on `Shashkist/factory` or the owner item. The base is `--before=<the day before>T23:59:59Z`. Round 4 non-blocking N1-N4 ride along (the manager writes the reviewer's lines to the file; the three kinds defined, "when in doubt not hygiene"; a missing or empty file is said in item 6; `<dir>` outside the repository in the agent's input). A fresh reviewer verifies, re-running the round 3 and 4 repros; the manager posts `Review round 5: ...`. On CHANGES the leftovers go to #304 and the manager decides the merge under this entry (L11).
**Why.** Both items are prose with a named rule and repro; the code and the exam are unchanged since round 3.
**Alternatives.** Drop the reviewer step to a new issue (leaves the criterion unmet).
**Revert.** Revert f154ced; round 4 findings return as open.


## D102 · #172: error triage choices the exam left open
in force · factory · 2026-12-03 · revertible

**Context.** PR #303 review round 1 (CHANGES at c8dd96f) found four blocking items; the round 2 branch `f/172-error-triage-2` adds exam cases for them (0b71b71) and the fixes (a2ec913). These choices are not pinned by the exam.
**Decision.**
- The tool's own login (`gh api user --jq .login`) is read once per poll, after the dry-run decision; a failed read is exit 4 with no write. Only the issue body and comments by that login are state.
- The count to beat is the largest of the body's `Count:` and the tool's own comment counts (at most 18 digits; longer is ignored). After every count or reopen comment the body's `Count:` (and `Release:` on reopen) line is edited too, so the body is the durable state past 100 comments; when the comment list is exactly 100 long the release is read from the body only.
- Reopen still fires on any different release, not only a newer one: the exam's contract says "release differs" (review non-blocking 6 kept for later).
- The title class is `metadata.type`, else the text before the first colon, only when it is identifier-shaped, at most 60 characters, unchanged by the scrubber and not token-shaped (`xx_live`, `xx_test`, `sntry`, `eyJ` prefixes, more than 3 digits); otherwise the fixed word `Error`.
- The link is accepted only as a plain https URL with a strict character set; it is not restricted to the `FACTORY_SENTRY_URL` host, because the exam's own permalinks use another host. `FACTORY_SENTRY_URL` must be https (http only for loopback): otherwise exit 2 before any request. The token is never sent on a redirect: a 3xx is exit 4.
- `type:error` and `source:sentry` are created with `gh label create --force` right before the first issue a poll opens; a poll that opens nothing makes no label call. Priority stays fixed by count (`priority:p0-p2`), not the profile's label map.
- `retro collect` reads the largest count over all comments (display only, no viewer lookup), so a stranger's comment can inflate the retro's list but never a decision.
- The hourly cap race between two concurrent passes, wiring `signals poll` into the skill's orient step, the profile label map and the Sentry id in the title stay open: follow-up issue.
**Why.** Each choice is the smallest that meets the round 1 rules (state only from the tool's own text, the token only to the configured origin, outside values inert) and keeps every older exam case as strict as it is.
**Alternatives.** Hidden marker comments instead of the body line (more parsing); restricting the link host (breaks the older exam); a newer-release comparison (contradicts the exam's contract).
**Revert.** Revert a2ec913 and this entry; round 1 findings return as open.

**Amendment 1 (2026-12-03, #306 round 3).**
Decides: #306 round 3

Review round 2 (the last) was CHANGES at 115c134 with three blocking items, each a narrow code fix; the manager fixes them on the branch and a fresh reviewer verifies the fix and re-runs the round 1 and round 2 repros (no third re-sequence, L11). (1) Every count comment also rewrites the body's `Release:` line, so the body is always the tool's current state and filler comments past 100 cannot steer a reopen. (2) The class is kept only when it is ASCII and its last dotted part ends in `Error`, `Exception`, `Warning`, `Exit`, `Interrupt` or `Iteration`, from `metadata.type` or the title head; otherwise `Error` (names, hosts, keys never reach a title). (3) A release stays plain only when it is digits and dots (`1.4.0`, which the exam pins plain); anything else is written in backticks, so GitHub links nothing in it. Round 2 non-blocking 4-10 go to #305. Revert: revert the fix commit.

## D103 · #194: export denies, the quoted-refspec gap line and safe write
in force · factory · 2026-12-03 · revertible

**Context.** #194 (review round 2 of #192) asks for more credential and push denies, a true quoted-refspec gap line and a write step that never deletes or overwrites a client's own files. The exam (bcb5d8b, cad9dd6) settles the contract; this entry records what the issue left open.
**Decision.**
- Denies are pinned by behaviour through the #140/#193 matcher model (last match wins, `*` crosses `/`, a trailing ` *` matches without its tail), never by glob text, for all six roles and the manager: `gh auth status` with combined `-t` flags, `gh auth git-credential`, `git credential fill|approve`, `gh api` writes (method flag or a field flag) to `actions/secrets` and `actions/variables`, `/usr/bin/` and `/usr/local/bin/` forms, `plink`, `pscp`, reads of `.env*` files other than `.env.example`, and `printenv`. Ordinary reads stay allowed (`gh auth status`, `-a`, `gh api user`, `cat .env.example`). Whitespace variants pass when denied or named in FACTORY-GUARD.md's gap list.
- The gap line names quoted pushes to main (`'HEAD:main'`, `"main"`); `"+main"` is denied today and is no longer called a gap.
- Safe write: a client's unmarked `AGENTS.md` or `opencode.json` makes `export` exit 2 with an `export: ...` line naming each blocking file, and nothing is written or deleted. Under `.opencode/agents|skills|commands` only files with the generated marker are deleted. A file from an earlier export is still overwritten.
- **One older exam changed (cad9dd6):** `test_issue_140_export.py::test_check_fails_and_names_a_stray_agent_file` wrote an unmarked `rogue.md` and expected `write` to delete it, which #194 criterion 3 forbids. Its `rogue.md` now carries the real generated marker line (read from export output); every assertion is unchanged. No other older exam changed.
- Not pinned, left to the implementer: `gh api` writes to `environments/<name>/secrets`, `gh.exe` forms, `--check` on a client's unmarked files, a client file at a path the export itself writes.
**Why.** The issue's own criteria; the older-exam change is the only way to meet criterion 3 and keeps that case as strict about `--check` and stray marked files.
**Alternatives.** Keep deleting unmarked files under the three trees (the data-loss the issue reports); a `--force` flag for overwriting client files (more surface, nobody asked).
**Revert.** Revert this PR and cad9dd6; the export deletes and overwrites as before.

**Amendment 1 (2026-12-03, #313 round 3).**
Decides: #313 round 3

Review round 1 (on #310) was CHANGES at 5219466; the round 1 exam 3930224 (#313) pins its fixes, implemented in a7b9db5: a `<reader> *.env*` deny, the `*.env.example` allow, then a `<reader> *.env* *.env.example` deny after it; every path the export writes that already exists must be ours (markdown by the `<!-- generated from plugin` comment, `opencode.json` only with exactly the keys `$schema`, `instructions`, `permission`), else exit 2 naming every such file, nothing written; 66d0dfe moved one `checkout()` out of a loop in the first exam (a helper bug). Review round 2 (the last) was CHANGES at a7b9db5 with one prose item: the gap list did not name an environment file or the environment reached without spelling `.env` (`grep -r KEY .`, `cat .e*`, `cat /proc/self/environ`). The manager adds that gap line and regenerates `plugin/opencode/` (no glob can express it without denying every recursive grep); a fresh reviewer verifies it and re-runs the round 1 and 2 repros (L11, no third re-sequence). Round 2 non-blocking items (marker position, `grep *.env*` over-blocking source searches, empty client folders removed, a three-key client config with its own `permission`) go to a follow-up issue. Revert: revert the gap-line commit.

## D104 · #188: what a line-anchored `Part of #n` is, after review round 1 of #307
in force · factory · 2026-12-03 · revertible

**Context.** Review round 1 of #307 (CHANGES at 6bb73fc) found that `Part of` numbers also fed the D-entry round references, that stripping code spans could create matches and fences closed wrongly, and that the skill would close, release and prune after a `Part of` merge. The round 1 exam (cd50dd2, on the re-sequenced branch `f/188-part-of-gate-3`) pins the fixes; some choices were left open by the issue.
**Decision.** (1) Round references for `Decides:` stay `Closes`-only (D38 amendment 1 unchanged); a `Part of` number never decides a round. (2) `Part of` counts only on its own line, up to three leading spaces, words separated by spaces on that one line, outside fenced code (CommonMark fences: backtick or tilde, closer of the same character and at least the opener's length, an info-string line never closes, an unclosed fence runs to the end), outside indented code (four spaces or a tab) and outside HTML comments; nothing is stripped from inside a line, so code spans never create a match. (3) The same-repository qualified form `Shashkist/factory#n` counts; another repository does not. (4) Blockquote and list-item lines do not count. (5) Left unpinned: a multi-line code span, a tab between `part` and `of`, an unclosed HTML comment. (6) Steps 6 and 7 of the manager skill say a `Part of` merge leaves the issue open with its claim and in-review label and gets only an evidence comment.
**Why.** The narrowest reading of "line-anchored" that keeps every older exam as strict as it is and cannot widen the gate.
**Alternatives.** A full Markdown parser (a new dependency for one line rule); keep stripping code spans (creates matches).
**Revert.** Revert this entry and the #188 code commits; `Part of` then counts nowhere.

**Amendment 1 (2026-12-03, #317 round 3).**
Decides: #317 round 3

Review round 2 (the last) was CHANGES at 84d5aa5 with one prose item: the skill's deferred path (step 6 wait budget, step 0 pending closes, which step 8 feeds) still closed, labelled done and released an issue after a `Part of` merge; step 7 fixed only the direct path. The manager adds one sentence to step 6 (mark the pending entry `Part of`; the next pass gives it only the evidence comment, no close, done label, release or prune) and one to the step 0 `green` item, regenerates `plugin/opencode/`, and narrows `docs/tools.md` to "spaces" (round 2 item 7). A fresh reviewer verifies the fix and re-runs the round 1 and 2 repros (L11, no third re-sequence). Round 2 non-blocking items 2-6 (list-marker fences, multi-line code spans, HTML type 1 blocks, non-ASCII digits, lazy continuation) go to #320. Revert: revert the prose commit.

## D105 · #308: the export translates a negated-prefix chain of exam globs
in force · factory · 2026-12-03 · revertible

**Context.** The export refused every exam glob with a character class (#193). Learning_factory's profile says "everything under `labs/*/tests/` except `tests/unit/`" with five negated classes (`[!u]*`, `u[!n]*`, `un[!i]*`, `uni[!t]*`, `unit[!/]*`), so its OpenCode export failed. OpenCode permissions have no classes (D103: last match wins, `*` crosses `/`). Review round 1 of #318 was CHANGES at c4fe3fd: the first version put the unit allow after every exam deny and reopened exam paths, and it accepted two chains in one folder.
**Decision.** `export._chains` recognises a complete chain `P/[!c1]*`, `P/c1[!c2]*`, ..., `P/c1..ck[!/]*` (k >= 1, plain characters) and writes it without brackets: an exam glob `P/*` and a unit glob `P/<word>/*`. The implementer's rules come in this order (last match wins): deny `P/*`; allow `P/<word>/*`; re-deny nested `tests/` below the chain folder (`P/*/<last>/*` and `P/<last>/*`, `<last>` being the last literal segment of `P`, for example `labs/*/tests/*/tests/*` and `labs/*/tests/tests/*`); deny every other exam glob and the pytest-config globs; deny the hook globs. The exam-writer keeps its `*` deny, allows the exam globs and denies `P/<word>/*` again. More than one chain in the same folder is refused (the profile denies both subfolders, the unit allow would open one): exit 2, stderr names a glob, nothing written, `--check` too. Any glob with a class that is not part of a complete chain (a gap, a wrong link, a range, a lone `[!/]`) is refused the same way.
**Why.** The implementer's rules are equivalent to the profile's or stricter, never wider; a sweep of paths against the exam judge finds none that the implementer may edit and the judge counts as exam. Known differences, all on the strict side: files named exactly `u`, `un`, `uni` or `unit` directly in `tests/` are code under the profile but denied here; nested exam paths below `tests/unit/` (for example `tests/unit/tests/x`) are denied to the implementer, and the exam-writer is denied them too (its `P/<word>/*` deny comes last). The no-profile defaults are unchanged (follow-up: `*/tests/unit/*` after `*/conftest.py` makes `pkg/tests/unit/conftest.py` editable).
**Alternatives.** Translate to `P/**` (denies `tests/unit/`); drop the chain (allows `tests/e2e/`); a general class-to-pattern expander (OpenCode's matching of the result is unproven).
**Revert.** Revert the #308 code commits; classes are refused again.

**Amendment 1 (review round 2 of #321, the last, CHANGES at 0fc831f).**
Decides: #321 round 3

Round 2 confirmed the round 1 fixes and found three accepted inputs that break the rule "every path the exam judge counts as exam is denied to the implementer and reachable by the exam-writer": a wildcard in the chain folder's last segment (`labs/*/test*/...`); a glob that also appears elsewhere in the list keeping its first position in the implementer's ordered rules (the five globs plus `labs/*/tests/*`, a second chain inside `labs/*/tests/unit/`, a chain in `labs/*/tests/tests/`); and the exam-writer's `P/<word>/*` deny coming after every exam allow, so exam paths reached through other globs (`labs/manager/tests/unit/conftest.py` via `labs/**/conftest.py`) were closed to it. The manager decides a fix on the branch (one code commit, unit tests only, no third re-sequence, L11): refuse a chain whose folder's last segment has `*` or `?`; refuse a chain folder inside another chain's folder and any other exam glob equal to one a chain expands to; pop and re-insert every later deny so it always follows the unit allow; exam-writer order `*` deny, allow `P/*`, deny `P/<word>/*`, then allow the other exam and config globs, then the hooks. The "Why" above is narrowed: the sweep (now a unit test, up to 5 segments below `labs/`, both roles) holds for Learning_factory's list; Learning_factory's implementer rules are unchanged. The "exam-writer is denied them too" sentence no longer holds for paths other exam globs reach. A fresh reviewer verifies the fix and re-runs the round 1 and round 2 repros as round 3. Left for a follow-up: a literal chain folder covered by another chain's wildcard folder (the inside check is a string prefix), exam cases for the round 2 repros.

## D108 · #184: section 20 follow-ups, the committed facts file and the resume bound
in force · factory · 2026-12-03 · revertible

**Context.** #184 (review round 2 of #182) asks section 20 and `docs/retro.md` to state six rules and the exam to anchor the safety clauses to their wording. Two of the rules need a concrete shape the issue does not give: where the collector's facts are committed, and how "two passes" is counted.
**Decision.**
- The collector's facts are committed beside the report with the report's own name and the suffix `.facts.json`: `<folder of the decisions file>/retros/<date>.facts.json` (`<date>-2.facts.json` for a second report that day). It is the `retro-facts.json` that `factory-tools retro collect` wrote, unchanged, already scrubbed by the collector. The manager commits it with the report and the ledger. The dashboard (#177) reads only these files.
- Resume bound: a pass that resumes an `unfinished` report counts as the second pass of that retro; if the report is still unfinished at the end of that pass, it is marked `status: complete` with what it has, and a line under its heading 9 says which agenda items are missing (the gap is noted).
- "Enforced" means any of #167's list: a skill step, a guard rule, a tool check, an exam or a profile key.
- `docs/retro.md` says at the top that it summarizes section 20 and that the spec wins where they differ.
- The bodies of #168, #170, #178 and #179 are edited by the manager to match D68 (the four points of #184 criterion 2); the edit is recorded in the PR body, not in the exam.
**Why.** One file per report keeps the pairing obvious and needs no index; reading committed files lets the dashboard show trends without running `gh` history queries per retro.
**Alternatives.** One `facts.jsonl` appended per retro (merge conflicts across same-day reports); facts kept outside the repository (no trend data).
**Revert.** Revert the #184 commit; drop the facts files.

**Amendment 1 (review round 1 of #327, CHANGES at f3a77da).** The advisory route is conditional: in a public repository a vulnerability detail goes only to a private security advisory and the owner file and any issue say only that an advisory is waiting; a private repository keeps the details in its private issue. This narrows D68 point 4 (which stated the advisory route for every repository). D68 point 10 ("`docs/retro.md` carries every rule of section 20") is replaced: `docs/retro.md` summarizes section 20 and the spec wins where they differ. "One pass at most" now reads per run: each run of a retro is one pass at most, and a retro spans at most two passes. The retro agent and skill still use the old enforced list, have no two-pass bound and do not commit `<date>.facts.json`: follow-up issue, which must land before #177 can read facts.

**Amendment 2 (#328, review round 3, decided past the round limit).**
Decides: #328 round 3
#328 brings the retro role and skill to this entry (the follow-up named in amendment 1). Review round 1 (on #389) and round 2 (on #392) found exam escapes: a negated resume bound, contradicting sentences placed under another heading, bare negations (`no`, `no one`, `nobody`, `none`, `nothing`, `neither`), and anchors narrowed by the first correction. The exam is corrected in exam-only commits before the code, on PR #392's own branch (rebuilt so the exam commits come first). Shapes the role and skill now fix: a first pass that runs out of time leaves `status: unfinished`; the resumed pass is the second pass and marks `status: complete` before it stops, naming the missing items and any problem `retro report check` prints in a line under agenda item 9 (the header change wins over a failing check in that pass); when a resumed report comes back unfinished the manager does the same; there is no third pass. Under `--dry-run` the facts-file copy and its commit are skipped and the header change is only printed; a resumed pass keeps the first pass's facts file. Why: a bound that a later step contradicts, or an exam that a negation slips past, does not hold. Revert: revert the squash commit that lands #328.

**Amendment 3 (#328, review round 4, decided past the round limit).**
Decides: #328 round 4
Review round 3 (CHANGES at 28980ad) found (1) an exam gap left by the first correction: the criterion 1 bound test checks one sentence, so a second sentence "... after the second pass is never marked complete." passes; and (2) skill step 6 had the manager change and commit a resumed report's header with no `--dry-run` exception. Decided: (2) is fixed in the skill (under `--dry-run` the manager only prints that header change and commits nothing, and a dry-run pass is never the second pass), the OpenCode export regenerated. (1) and the round 3 non-blocking notes (qualifiers after the matched wording, the `past the cap` anchor, the facts file in `docs/retro.md:52`, `-3` facts-file names) move to #395 instead of a fourth branch rebuild (L11): a new exam case would again need the exam commits re-sequenced before the code. The real texts already satisfy #395 criterion 1. A fresh reviewer verifies the step 6 fix as round 4. Why: the dry-run gap can close a real retro, so it is fixed now; the exam gap does not change shipped behaviour. Revert: revert the squash commit that lands #328; #395 stays open on its own.

## D106 · #174: command shape for the architecture drift check
in force · factory · 2026-12-03 · revertible

**Context.** The issue fixes what the check must find but not how it is invoked. The exam for #174 (`eb9e140`, 12 cases) had to pin a contract before the code existed, and the retros already own the `factory-tools retro ...` namespace (`report`, `check`, `actions`, `security`).
**Decision.** A read-only subcommand `factory-tools retro drift [--profile PATH] [--spec PATH] [--decisions PATH] [--report PATH]`, offline and network-free. It reads the profile's `areas` globs, the tree's import graph, the spec's module map, and the in-force D-entries, and prints one line per item: `drift area-import <file>:<line> <from> -> <to> <module>`, `drift missing-module <path>`, `drift decision <D<n>> <path>`. Exit 0 when clean (`no drift`), 1 when drift is found, 2 for usage or report errors, 4 for an unreadable or invalid profile/spec. With `--report` it replaces only agenda section 3 of the retrospective report with those lines, or `No architecture drift.` when clean; without it, stdout only. Missing modules come from the spec's module map compared with the tree in both directions; area imports come from static import statements, not runtime imports.
**Why.** The smallest shape that satisfies the three acceptance criteria, keeps every existing `retro` subcommand untouched, and is deterministic in a fixture repository.
**Alternatives.** A separate `factory-tools drift` command (a second namespace for one check); folding it into `retro collect` (makes collection depend on reading the spec); a live import at runtime (order- and environment-dependent).
**Revert.** Revert this entry and the #174 code commits; the namespace returns to its pre-#174 subcommands, and no drift command exists.

**Amendment 1 (implementation, choices the exam leaves open).** Numbered D106 (first written as D105, which #308's PR #321 also took). Area globs use a small matcher of their own: `**/` matches zero or more folders, `**` crosses `/`, `*` and `?` stay in one segment, a leading `./` is dropped; a file matching several areas belongs to the first in profile order. The import scan reads every `*.py` under the root except `.git`, `.hg`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.tox`, `.mypy_cache`; a file that cannot be read or parsed is skipped. `import a.b, c` is two imports; `from a.b import c` targets `a.b` only; one item per file, line and module. Without `planning.spec` and `--spec` the module-map check is skipped; a spec without a `Module map` block reports nothing. A missing default decisions file skips the decision check; an unreadable `--decisions` or a missing profile exits 4. `--report` errors (unreadable file, no section 3 heading) exit 2 before any scan or write. The retro role (`plugin/agents/retro.md`) runs `factory-tools retro drift --report <report>` for agenda item 3 (exit 4 leaves the item "Not yet automated").

**Amendment 2 (review round 1 of #323, CHANGES at 4258762).** Re-sequenced as `f/174-architecture-drift-2` with a second exam (`test_issue_174_review_round_1.py`) before the code. (1) Imports resolve by path suffix at a segment boundary, so a nested source root (`labs/manager/app`) and a namespace package resolve; for `from pkg import name` the target is `pkg.name` when that is a file, else `pkg` (amendment 1's "`from a.b import c` targets `a.b` only" is replaced). (2) The module map is checked both ways: `drift unmapped-module <path>` for a `*.py` file (not `__init__.py`) directly in a folder that holds a mapped file but not listed itself. (3) `--report` keeps the file's line ending and every byte outside section 3's body; a heading inside a fenced block is text. (4) "In force" is read only at the start of the status line. (5) The input formats (`Subject: <path>` lines in D-entries, a `Module map` fenced block in the spec) are documented in `docs/tools.md`; the role text routes each drift item to a spec update or a refactor issue with a D-entry. **Narrowed, not built here (follow-up #324):** "new" dependencies against a baseline (every current cross-area import is reported), PRs whose files span areas, the agent part (spec contradictions with a file and a spec line), and adding `Subject:` lines and a module map to the real repositories. Relative imports stay ignored.

**Amendment 3 (review round 2 of #326, the last, CHANGES at a6dbd3d).**
Decides: #326 round 3

Round 2 confirmed every round 1 fix and found one rule broken: import resolution could pick a file Python would never load (a repo file shadowing a standard-library name; the shortest same-named path winning across areas). Decided by the manager (no third re-sequence, L11), fixed in 925b731 and pinned by unit tests in `tests/unit/test_retro_drift.py` that fail on a6dbd3d: (1) a top-level name in `sys.stdlib_module_names` is skipped unless the repository root or `src/` holds `<name>.py` or `<name>/` (the profile has no source-root key; these two are the roots Python would search first for this repository layout); (2) among several candidate files the importer's own folder wins, then a candidate in the importer's own area; candidates spread over more than one other area report nothing; (3) `--report` with an unclosed fence in section 3's body exits 2 and writes nothing; (4) area globs `.` and a bare folder name match the files under them (a folder name matches at a segment boundary only). Real runs: factory main `no drift`; Learning_factory the same two true items. Still open, in #324: a folder entry in the module map, `no drift` with nothing checked, `Subject:` with spaces or a list, relative imports.

**Amendment 4 (review round 3 of #326, CHANGES at c687e5e).**
Decides: #326 round 4

Round 3 confirmed the round 1 and 2 repros and found two more inputs where the target was not the file Python would load. Decided by the manager, fixed in c8e17ad and pinned by unit tests that fail on c687e5e: (1) `from mod import name` resolves `mod` first with every rule above, and targets `mod.name` only when `name` sits inside the package folder `mod` resolved to (or its namespace folder when `mod` has no file); otherwise the target is `mod`; (2) a top-level name never resolves to a file inside a regular package (a folder holding `__init__.py`), except a file in the importer's own folder, so installed packages such as `docker` or `yaml` are not shadowed by `labs/manager/app/docker.py`; (3) files in no area do not count in the cross-area tie, and `build` and `dist` are not scanned. Learning_factory still reports exactly its two true items (`scripts/`, `scripts/ci/` and `labs/deploy/smoke/` hold no `__init__.py`). Area globs the profile validator accepts but the drift matcher does not (`labs/*` for nested files, classes, backslashes, case on Windows) go to #324.

**Amendment 5 (rebase of the round 4 APPROVE).**
Decides: #326 round 5

Round 4 approved 1545587. The branch was then rebased onto main 562500d as 205bdfe: the code and exam commits are identical (range-diff `=`), only the decisions-file commits moved because D108 now precedes D106. A fresh reviewer verified the rebase and re-ran the round 1-4 repros on 205bdfe; its verdict is posted as `Review round 5: APPROVE at 205bdfe (rebase of 1545587)`, the rebase marker form of D95. Round 5 is a re-approval of an unchanged change, not a new review round of findings; it is past the limit of 2 only by numbering.

## D107 · #175: command shape for the docs drift check
in force · factory · 2026-12-03 · revertible

**Context.** #175 asks for a check that the docs say what the code does: commands quoted in docs that no longer exist, dead relative links, files the docs name that are gone; it must run in CI and never fail a PR on its own until the profile opts in. The issue names no command, output or profile key.
**Decision.** `factory-tools docs check [--root DIR] [--profile PATH]`.
- Scope: every Markdown file git tracks under the root (`git ls-files '*.md'`), except files under a `retros/` folder (dated records, not docs).
- Three kinds, one line each on stdout, sorted by file then line: `<file>:<line>: <kind>: <target>`.
  - `missing-command`: in inline code or a fenced code block, `factory-tools <word>` whose `<word>` is not a top-level `factory-tools` subcommand; `python <path>.py`, `python3 <path>.py` or `uv run [python] <path>.py` whose `<path>.py` does not exist (relative to the root); `python -m <module>` whose module is under a package of the root (its top-level folder exists in the root or `src/`) and has no `.py` file or package.
  - `dead-link`: a Markdown link `[text](target)` whose target is relative (not `http:`, `https:`, `mailto:`, not starting with `#`) and does not exist, resolved from the linking file's folder; a `#anchor` or `?query` suffix is ignored.
  - `missing-file`: an inline-code token that is a repository path (contains `/`, no space, none of `<>*?{}[]$`, no `://`, its first segment is an entry that exists at the root, and it does not start with `-`) and does not exist.
- Output ends with a summary line: `docs check: <n> finding(s)` or `docs check: no drift`.
- Exit codes: 0 when there is nothing to report or the profile does not opt in; 1 when findings exist and the profile says `docs_check: enforce`; 2 on a usage error (no git repository, an invalid profile).
- Profile key `docs_check`: `report` (default, also when the key is absent) or `enforce`; any other value is a profile error. `report` never fails.
- CI: the factory's own `CI` workflow runs `factory-tools docs check` as a step of an existing job; with the default `report` it prints and stays green.
- Not in this issue (narrowed, follow-up issue): marking each closed issue's spec section as built, and writing the findings into retro report section 8.
**Why.** One command, line-per-finding output like the drift check (D106), report-only by default so a new check cannot block merges in client repositories; enforcement is a one-line opt-in.
**Alternatives.** Exit 1 on any finding and let CI use `continue-on-error` (fails locally and hides the opt-in in workflow YAML); scanning all text files (too many false positives); checking subcommands at every depth (the CLI tree is not stable enough yet).
**Revert.** Revert the #175 commits; remove the `docs_check` key from profiles.

**Amendment 1 (implementation, false positives on real repositories).** A first run reported 111 findings on this repository and 291 on Learning_factory, mostly prose and student files. Narrowed: `factory-tools <word>` counts only at a command position (line start, after `$ `, `&&`, `||`, `;`, `|` or `(`, optionally after `uv run`); a `python`/`uv run` script path is checked only when it contains `/` and is relative (bare names like `python wordcount.py` are lab student files; absolute, `~`, drive, `\` and `..` paths are skipped); `missing-file` skips tokens whose first segment is `.git` or only dots. Now 110 and 90 findings; Learning_factory's include the real drift the issue names (`scripts/merge_gate.py`, `scripts/issue_lock.py`). Most remaining `missing-file` hits are historical mentions in dated records (decisions, state, owner, history files); excluding them is left to a follow-up so the rule is decided once, with evidence.

**Amendment 2 (review round 1 of #329, CHANGES at 6b507db).** Two changes. (1) Shipping: the exam needs the `ci.yml` step (CI surface), so exam and code cannot ship in one PR. #175 ships as D27 and D39 amendment 1 did: (A) `f/175-docs-check-2`, `Part of #175`: D107 with its amendments, the code, the `ci.yml` step and the docs; its reviewer runs the #175 exam file from 6a3ae98 against A's head. (B) after A merges, a second PR, `Closes #175`, with the exam commit 6a3ae98 unchanged, rebased onto main. #329 is closed in favour of A. (2) Report mode never fails: an existence check that raises `OSError` or `ValueError` (a path segment over the file system's name limit, an embedded NUL) counts as missing; output is written so that no character can raise on any console encoding (unencodable characters are replaced); with `docs_check: report` any unexpected error prints one line to stderr and exits 0. A Markdown file or link target reached through a symlink, or a path that resolves outside the root (`../`, a drive or absolute path), is skipped, never stat'ed. Precision and the extra command shapes the review named (`GH_TOKEN=x factory-tools ...`, `bash scripts/x.sh`, `./scripts/...`), and the deferred scope, go to factory#330.

**Amendment 3 (review round 2 of #331, CHANGES at 14261c8, the last round).**
Decides: #331 round 3

Decided by the manager, fixed in one code commit with unit tests that fail on 14261c8: (1) git's file list is decoded as UTF-8 with `surrogateescape`, so a tracked Markdown file with a non-UTF-8 or non-ASCII name is checked like any other; only "not a git repository" and an invalid profile are usage errors (exit 2), through a dedicated exception, not every `ValueError`. (2) In report mode the whole run, output included, is inside the never-fail guard; a write error (a closed pipe) ends the output quietly with exit 0. (3) Script paths (`python`/`uv run`) and `python -m` module paths go through the same lookup as links and `missing-file` tokens: outside the root or through a symlink they are skipped, never stat'ed. (4) Control characters in a target are escaped, so a finding stays on one line. (5) In enforce mode an unexpected error prints one stderr line and exits 2, distinct from findings (1). `docs/tools.md` describes amendment 1's narrowing and these rules. A fresh reviewer verifies the fix and re-runs the round 1 and round 2 inputs.

**Amendment 4 (review round 3 of #331, CHANGES at 19e08b9).**
Decides: #331 round 4

Decided by the manager, fixed in one code commit with unit tests that fail on 19e08b9: (1) report mode flushes stdout inside the never-fail guard, so buffered output that meets a closed pipe or a full disk ends quietly with exit 0 instead of failing at interpreter exit; (2) a `missing-file` token's first segment goes through the same root and symlink lookup as every other path, so a UNC (`\\host\share`), drive, `..\` or symlinked first segment is skipped without touching the disk (on Windows a UNC stat opens an SMB connection to the named host); (3) the escaped characters also cover C1 controls and U+2028/U+2029, so a finding is one line for any line splitter. Windows junctions (not trackable by git) and `git ls-files` failures other than "not a repository" (such as `safe.directory`) go to factory#330. A fresh reviewer verifies the fix and re-runs the round 1-3 inputs.

**Amendment 5 (rebase of the round 4 APPROVE).**
Decides: #331 round 5

Round 4 approved 552a7d4. #326 then merged to main (ab86303) and both changed the end of this file, so the branch was rebased onto main: the conflicts were only D106 and D107 entries appended at the same place (both kept, D106 first); the code, unit tests, `ci.yml` and `docs/profile.md` are byte-identical to 552a7d4, and `docs/tools.md` differs only by main's #174 section. This amendment also corrects a typo in amendment 4 (the UNC example). A fresh reviewer verifies the rebase; its verdict is posted as `Review round 5: APPROVE at <head> (rebase of 552a7d4)`, the rebase marker form of D95. The non-blocking notes of round 4 go to factory#330.

## D111 · #204: the default export denies nested unit-test pytest configuration
in force · factory · 2026-12-04 · revertible

**Context.** #204 collects four follow-ups from the reviews of #201 and #202. Item 1: with no profile `exam` key, the OpenCode export allows the implementer `*/tests/unit/*`, so it may edit a nested `labs/a/tests/unit/conftest.py`, while the judge (`exam_integrity`, no profile) counts the pytest configuration names under a nested `tests/unit/` as exam and exempts only the top-level `tests/unit/`. A code commit touching such a file is refused in CI. Numbered D111 because D109 (#191) and D110 (#178) are in review.
**Decision.**
1. The export follows the judge, not the other way round. With no `exam` key in the `--out` profile, the implementer is denied `conftest.py`, `pytest.ini`, `.pytest.ini`, `pytest.toml`, `.pytest.toml`, `tox.ini` and `setup.cfg` at any depth below a nested `*/tests/unit/`; the exam-writer may edit them. Ordinary nested unit files (`test_x.py`, `helpers.py`, `my_conftest.py`) and everything in the top-level `tests/unit/` are unchanged. Pinned by `tests/acceptance/test_issue_204_export_nested_unit_config.py`.
2. The older #193 exam listed `labs/a/tests/unit/conftest.py` as "implementer may edit" (`UNIT_PATHS`, the behaviour item 1 calls wrong); that one entry is removed. This tightens the older exam (the new exam asserts the opposite), it does not loosen it.
3. Item 2 (Learning_factory's character-class globs) is settled by #308 (D105): exporting LF's real profile writes without refusal and `test_issue_308_export_negated_globs.py` pins it. Nothing added.
4. Item 3: the dead `exam` parameter of `project()` in `test_issue_140_export.py` is dropped (exam-only). Item 4: a real cron re-install with another `--every` leaves exactly one factory line (D76 item 5), added to `test_issue_140_runner.py`; it passes today.
**Why.** The judge is what CI enforces; an export that grants an edit the judge refuses only produces red PRs.
**Alternatives.** Exempt nested `tests/unit/` configuration in the judge (weakens the exam boundary for every repository without a profile); leave it and document it (keeps the red-PR trap).
**Revert.** Revert the #204 code commit and this entry; the exam commits can stay (items 3 and 4 hold either way) except `test_issue_204_export_nested_unit_config.py`.

## D112 · #218: `retro due` stays read-only for a README without a date
in force · factory · 2026-12-04 · revertible

**Context.** #218 item 2 offers two fixes for a retros `README.md` that holds no date: write the date into it, or carry the exit 4 reason into the orient progress detail. Numbered D112 because D109 (#191) and D110 (#178) are in review.
**Decision.** `retro due` stays read-only (docs/tools.md): on a dateless README it exits 4 with a reason naming `README.md` and the missing date and writes nothing; the orient retro rule of the skill (and its OpenCode copy) puts that exit 4 reason into the orient progress detail, so a stopped retro clock is visible on the live page. Item 1: the retros `README.md` is committed and pushed with the pass's state update. Items 3 and 4 as the issue says (resolve the profile path first; a non-list `gh` reply is no verdict). Pinned by `tests/acceptance/test_issue_218_retro_due_followups.py`.
**Why.** A check that writes files surprises a caller and breaks dry runs; the reason on the live page is enough for the manager to repair the README in the same pass.
**Alternatives.** `retro due` writes today's date into a dateless README (silently restarts the clock, a write in a read command).
**Revert.** Revert the #218 code commit and this entry; the exam's item 2 skill cases go with it.

**Amendment 1 (review round 1 of #337, CHANGES at 86b0454).** Item 4's general rule: a `gh issue list` reply that is a list but holds an entry that is not an issue object with a string `closedAt` (`[1,2,3]`, an entry without `closedAt`, `closedAt: null`, a mix of good and bad entries) is no verdict, exit 4 with a reason, instead of dropping the bad entries and deciding from the rest. Pinned by the round 1 exam cases (exam-only, moved before the code), fixed in one code commit with unit tests. Not taken (non-blocking): symlinked `.factory` roots (same as main), an empty stdout on exit 0, deeply nested JSON, and the multi-repository wording of the README commit rule.

## D110 · #178: retro feedback into the factory, command shape
in force · factory · 2026-12-04 · revertible

**Context.** #178 asks that a retro action whose fix is in the methodology is filed in Shashkist/factory with `from:retro`, that a private client's detail never reaches the public factory issue, and that a root cause seen twice (two ledgers, or twice in one) is proposed for promotion. Spec section 20 and D68 items 4 and 5 fix the cap of 7, the Watched list and the privacy rule. The issue names no command shape; the exam (`test_issue_178_retro_feedback.py`, 7f2cb1d) pins the smallest one that extends `retro actions` (#170). Numbered D110 because D109 is #191's (in review).
**Decision.**
1. `factory-tools retro actions` accepts a candidate field `"kind": "methodology" | "code"`. `methodology` is filed in `Shashkist/factory`, `code` in `--repo`, with label `from:retro`, `priority:<p>` and a `Verify by:` line. `kind` overrides the candidate's `repo` both ways; with no `kind` the old `repo` behaviour holds. Any other `kind`: exit 2, nothing posted or written, stderr names the candidate.
2. New flag `--visibility public|private`, the visibility of the client (`--repo`) repository. Default `private` (when in doubt, treat the client as private; the opposite default of `retro security --visibility`, which is `public`). Any other value: exit 2.
3. Public client: a methodology issue keeps the candidate's `title` and `body`, and the body also holds `Retro: https://github.com/<client>/blob/<ref>/<report path>` (the `--report` path as given, with `/`).
4. Private client: a methodology issue is built only from the candidate's `public_title` and `public_body` plus the `Verify by:` line; the candidate's `title` and `body`, a `Retro:` line or any link are never sent to the factory repository. A methodology candidate without a non-empty `public_title` and `public_body` stops everything (exit 2, stderr names the candidate, nothing posted or written). Public text that names the client (`owner/name`, the name or the owner, any case) stops everything (exit 2, stderr `names the client`). A `code` issue in the private client repository keeps its own title and body; the client report lists the factory issue as `Shashkist/factory#<n>`. Output lines (`opened <repo>#<n> <title>`, `would open <repo> <title>`) and the duplicate check use the title that is sent.
5. The cap of 7 and the Watched list work over both repositories together, in rank order; the ledger is not touched (D68 item 5).
6. New read-only `factory-tools retro promote --ledger FILE [--ledger FILE ...]` over lessons ledgers (#167): entries keyed by `cause`, `status: retired` left out; a cause is a candidate when the sum of its `count` over all ledgers is at least 2. One line per candidate, `promote <cause> seen <n>x in <k> ledger(s)` (`in 1 ledger`, `in 2 ledgers`), ordered by n descending then cause; none: `no promotion candidates`. Exit 0; exit 2 with no `--ledger` or an unreadable file (stderr names it, stdout empty). It prints no title, text, link or ledger path, makes no `gh` call and writes nothing.
7. `plugin/agents/retro.md` runs `retro promote` over the client's and the factory's ledgers, tags candidates with `kind`, writes `public_title`/`public_body` for methodology candidates, passes `--visibility` (from `gh repo view <repo> --json visibility`), and says the factory's own retro (`Shashkist/factory`) reviews promoted lessons first. `docs/tools.md` documents `retro promote`, `--visibility`, `kind`, `public_title` and `public_body`.
**Why.** One subcommand and two optional fields; every existing `retro` command stays as it was. The `private` default fails closed: a forgotten flag can only over-protect. A hand-written public text is the only way to be sure no client detail is copied, and the leak check refuses the obvious slip. Summing `count` covers both "two ledgers" and "twice in one" with the ledger's own recurrence counter. Known cost: a private client owned by the same owner as the factory (`Shashkist`) cannot name `Shashkist/factory` in its public text; that over-protects and is accepted.
**Alternatives.** Auto-redacting the client's title and body (a missed token is a leak); a separate `retro file` command (duplicates the cap and Watched logic); reading visibility with `gh repo view` inside the tool (a network call and a new fake); printing ledger paths and entry ids in `promote` (leaks private names).
**Revert.** Revert the #178 code commits and this entry; `kind`, `public_*`, `--visibility` and `retro promote` disappear and `retro actions` behaves as in #170.

**Amendment 1 (review round 1 of #334, CHANGES at b4dc6ca).** Re-sequenced as `f/178-retro-feedback-2` (L1): the round 1 exam cases (46eb82e) come before this entry and the code; #334 is closed in favour of the new PR. (1) Privacy is decided by the target repository, not by `kind`: a candidate whose target is `Shashkist/factory` (compared case-insensitively, from `kind: methodology` or from `repo`) while `--repo` is another repository follows item 4 (public text only, the leak check, exit 2 without public text under `private`). Under `--visibility public` a candidate with no `kind` keeps the old `repo` routing; a candidate with no `kind` and no `repo` stays in `--repo`. (2) Item 3's link uses the report path relative to the client repository root (the git top level of the working directory, else the profile root, else the working directory), with `/`; an absolute `--report` inside the root links its relative path; a report path outside the root exits 2 with `report` on stderr, nothing posted or written. (3) Item 6: the same ledger given more than once (by resolved path, any spelling) counts once. Non-blocking notes of round 1 taken in the same fix where cheap: the leak check also compares the text with non-alphanumerics removed (`clientapp` matches `client-app`); the role lowercases `gh repo view --json visibility` and treats `INTERNAL` as private; the dangling sentence in the role's step 4 is fixed; `docs/tools.md` says `promote` also lists entries marked `enforced` in one repository.

**Amendment 2 (an older exam the privacy rule contradicts).** `tests/acceptance/test_issue_170_retro_role.py::test_a_methodology_fix_goes_to_the_factory_repository` sent a candidate with `repo: Shashkist/factory`, no `kind` and no public text under the default visibility and expected it filed in the factory repository; amendment 1 item 1 and the #178 exam require exit 2 for exactly that input. The spec requires the change (section 20 Privacy: an action filed in the public factory repository for a private client holds no name, link or detail; D68 item 4), so this one older case is loosened as the spec requires: it now passes `--visibility public` (b5660da, exam-only, before this entry and the code); every other assertion of it is unchanged. Its intent (a methodology fix goes to the factory repository) still holds for a public client.

**Amendment 3 (review round 1 of #336, CHANGES at 12293bd).** (1) Under a private client the leak check covers every field the factory issue copies: `public_title`, `public_body`, `verify_by` and `priority` (a `verify_by` such as `acme_client_app.crashes <= 0` carried the client's name into the public issue). (2) The check folds both the client names and the text with Unicode NFKC, then lowercases and keeps `[a-z0-9]`, so fullwidth, circled and mathematical look-alike letters match; a zero-width space stays caught. Pinned by `tests/acceptance/test_issue_178_retro_feedback_round2.py` (exam-only, moved before D110 and the code), fixed in one code commit with unit tests. (3) `docs/tools.md` now states amendment 1. (4) Commit ids after the rebases onto main: the exams 7f2cb1d, d13ae10, 46eb82e and b5660da cited above are now 7b0ff7f, d5a8a24, fa3e43f and 27f6ff8. Not taken: a `Retro:` link on no-`kind` candidates aimed at the factory under `--visibility public`, case-insensitive `promote` causes, and the private-default coverage of the older `run_actions` unit tests; they go to a follow-up issue.

**Amendment 4 (review round 2 of #336, CHANGES at 60073f8).**
Decides: #336 round 3

Decided by the manager after the last review round, fixed in one code commit with unit tests that fail on 60073f8: (1) the leak check folds with NFKD and drops combining marks before it lowercases and keeps `[a-z0-9]`, so an accented or mark-combined spelling of the client name (`Acmé`, `Acme` plus U+0301, `Àcme`, `client-āpp`, in any copied field) folds to the plain name; with NFKC the composed letter was deleted and the name slipped through. Fullwidth, circled and mathematical letters still fold (NFKD keeps the compatibility mapping). (2) `docs/tools.md` says the `Retro:` link and the outside-root exit 2 apply to `kind: methodology` only (a candidate aimed at the factory by `repo` alone keeps its text, no link, factory#338) and that the fold keeps ASCII letters and digits. Confusables from other scripts (Cyrillic or Greek look-alikes), HTML entities and URL encoding are deliberate obfuscation, not a slip; they go to factory#338. A fresh reviewer verifies the fix and re-runs the round 1 and round 2 inputs; its verdict is posted as `Review round 3`.

**Amendment 5 (review round 3 of #336, CHANGES at 0c64097).**
Decides: #336 round 4

Decided by the manager past the last review round, fixed in one code commit with unit tests that fail on 0c64097: before the NFKD fold, Latin letters that have no Unicode decomposition are transliterated (`ß`/`ẞ` ss, `æ` ae, `œ` oe, `ø` o, `ł` l, `đ`/`ð` d, `ħ` h, dotless `ı` i, `þ` th, with their capitals), so a brand written naturally (`Bjørn`, `Straße`, `Łódź`, `Cæsar`) folds to its ASCII repository name; the redundant combining-mark filter is dropped (the ASCII filter removes marks). Small capitals, `ü` written for `ue`, Cyrillic and Greek look-alikes, HTML entities and URL encoding are recorded in factory#338. A fresh reviewer verifies this fix and re-runs the round 1-3 inputs; its verdict is posted as `Review round 4`.

**Amendment 6 (review round 4 of #336, CHANGES at 096886e).**
Decides: #336 round 5

Decided by the manager past the last review round, as a general rule instead of a longer list (the hand-written table missed 268 named Latin letters, and running it before NFKD lost `ǿ`, `ǽ` and `𝚤`). The fold is: NFKD first; then every remaining non-ASCII character named `LATIN SMALL|CAPITAL LETTER|LIGATURE <X> [WITH ...]` or `LATIN LETTER SMALL CAPITAL <X>` (`<X>` one or two ASCII letters) is spelled `<X>`; a short table covers letters whose name is not their spelling (`ß`/`ẞ` ss, `þ` th, `ð` d, `ı` i, `ŋ` n). **Fail closed:** a copied field (public title, public body, `verify_by`, priority) that still holds a non-ASCII letter or digit (category L* or Nd) folding to nothing is refused like a leak, with the reason `<title>: the public text has letters that cannot be checked against the client name`, nothing written. It applies exactly where the name check applies (a methodology candidate filed in the factory repository under private visibility). This closes #338 item 4's Cyrillic and Greek look-alikes and small capitals; HTML entities and URL encoding stay in #338. Canonically equivalent spellings fold the same. Fixed in one code commit with unit tests (`tests/unit/test_retro_leak_fold.py`, 21 of 24 fail on 096886e; the 3 passing are the controls `Café guard`, `Naïve résumé check` and plain ASCII), including a sweep of U+0080..U+2FFFF where no Latin letter folds to nothing silently. A fresh reviewer verifies this fix and re-runs the round 1-4 inputs; its verdict is posted as `Review round 5`.

## D113 · #220: the Windows export exams run in a `windows-latest` CI job
in force · factory · 2026-12-04 · revertible

**Context.** #220 item 2: CI is ubuntu-only, so the drive and UNC half of the #210 export exam (`tests/acceptance/test_issue_210_export_home_guards.py`) ran only on a Windows laptop. Item 1: its `Public` UNC cases could write a real export into the Windows public profile folder when the guard regresses. Numbered D113 because D109 (#191) and D110 (#178) are in review.
**Decision.** `.github/workflows/ci.yml` gets one more job on `windows-latest` that runs the #210 export exam (`tests/acceptance/test_issue_210_export_home_guards.py`, the file with the Windows half) with the acceptance job's pytest style (`uv run pytest -c pytest.ini <files> -q -o addopts="" --confcutdir=tests`), with a timeout, no `continue-on-error` and no `if`, so it runs on every pull request and push to main. It is not added to the required checks or the junit gate in this issue: a red job is still a red CI that the merge gate and the manager see. Item 1: the `Public` UNC cases run with `--check`, which reaches the same refusal (exit 2, `users`, `siblings`, nothing written) and writes nothing whatever the code does. Pinned by `tests/acceptance/test_issue_220_export_windows_ci.py` (it reads `ci.yml`, so it runs in the ordinary acceptance job) and the edited #210 exam. Exam integrity refuses a PR that changes the exam together with the CI surface (D27), so #220 ships as two PRs: first this entry and the `ci.yml` job (`Part of #220`), then the exam unchanged except that it no longer asks the Windows job to run the #220 exam too (`Closes #220`).
**Why.** Evidence before assertions: a guard for Windows paths is only proven where Windows paths exist; one job of a few minutes per PR is cheaper than a regression found by a client's runner. An exam must be harmless when the code is wrong (D4(g)).
**Alternatives.** Record that the Windows half is checked on the laptop runner only (no evidence in CI, depends on someone running it); run the whole acceptance exam on Windows too (doubles the 15-minute exam for little extra coverage).
**Revert.** Remove the job from `ci.yml` and this entry; the #220 exam's ci.yml cases go with it.

## D109 · #191: claims and gate parity with Learning_factory's retired scripts
in force · factory · 2026-12-03 · revertible

**Context.** #191 lists four behaviours Learning_factory's retired `issue_lock.py` and `merge_gate.py` had and `factory-tools` lacks (stale claims on parked or reviewed issues, the newest run of a check, PRs over 100 commits, unpark). The issue names no command shape and no profile keys. The exam (f4c6be4, corrected in 8f91723) pins them.
**Decision.**
- Profile `labels` keys are the Factory's own hyphenated names (`in-progress`, `in-review`, `needs-owner`, `blocked`, `ready`), as `docs/profile.md` and both profiles already use; defaults are the `status:*` names. `stale` and `status` read claims on issues labelled in-progress, in-review, needs-owner or blocked (by those names) and take `--profile PATH`, default `.factory/factory.yaml` in the working directory, as `pick`.
- Gate, newest run: checks are grouped by (`workflowName`, `name`), commit statuses by `context`; only the run with the greatest `startedAt` (else `completedAt`) is judged. Equal, missing or half-missing timestamps hold (fail closed).
- Gate, commit count: the count comes from `gh api repos/<o>/<r>/pulls/<n>` field `commits`; when it exceeds the listed commits, or cannot be read, the gate prints one `HOLD:` line naming the count.
- `factory-tools unpark <n> --session <s> [--repo <r>] [--profile PATH] [--force]`: releases every live claim first (the release comment and stdout name the branch: `un-parked; continue branch <branch>`, or `(no branch recorded)`), then relabels needs-owner/blocked to ready, removing both parked labels and leaving other labels alone. Not parked: exit 1, `not parked`, nothing written. Another session's fresh claim: exit 1 naming the holder, nothing written, unless `--force`. No live claim: relabel only, a line with `no claim`. After an unpark the named branch is reserved: `claim` on another branch is refused (non-zero, branch named) unless `--steal --reason`; an ordinary `release` reserves nothing.
**Why.** Keeps every refusal fail-closed like the rest of the gate (D36, LF D216), uses the label names the profile already documents, and ports LF's tested behaviour rather than inventing new semantics.
**Alternatives.** Underscore label keys (would silently miss every existing profile); judging every run of a check (costs a re-run per flake, the status quo); trusting the 100-commit listing (merges unread commits).
**Revert.** Revert the #191 commits; `stale` goes back to in-progress claims only.

**Amendment 1 (CI round 1 of #333).** The gate point "Equal, missing or half-missing timestamps hold" also held identical green duplicates, which two older exams require to merge: `test_issue_139_gate_matrix_names.py::test_four_legs_with_two_names_and_four_green_checks_merge` (matrix legs sharing a display name) and `test_issue_86_gate_bound_job.py::test_a_check_listed_twice_reads_its_job_once`. Settled so every exam stays as strict as it is: runs of a group that cannot be put in order are all kept and each is judged as before #191; the `cannot be put in order` hold is added only when they differ in result (conclusion or state, and status). When they all agree, the order cannot change the verdict, so there is no extra hold. Every #191 hold case (a cancelled or failed run next to a success without, with equal or with one missing timestamp) still holds. Fixed in 84d9de4 with unit tests.

**Amendment 2 (review round 1 of #333, CHANGES at 68ca0e4).** The round 1 cases are pinned by `tests/acceptance/test_issue_191_round2.py` (exam-only, before the code; one fixture correction gives each gate call its own folder). The gate's newest-run rule, as a general rule: gh's null time (`0001-01-01T00:00:00Z`, any year 1) is a missing time, and missing holds; a run that is not COMPLETED is never dropped as older; a name the head's workflow expands into k matrix legs keeps its k newest completed runs (one leg re-run is judged by its newest run); when the kept runs of a check include a SKIPPED or NEUTRAL run, all its runs are kept and judged, so a newer skip cannot hide an older failure (round 1's non-blocking note, taken). `unpark` names and releases only claims not hidden by a later claim, and its branch reservation survives an older ordinary release. `docs/tools.md` says unordered runs hold only when their results differ (amendment 1). The pre-rebase ids cited above (f4c6be4, 8f91723, 84d9de4) are now the exam commits f1c6a8c and 444abee and the fix ecea742. Not taken (non-blocking, follow-up issue): `stale`/`status --repos-file` applying one profile's label names to every repository, `unpark --repo X` reading the working directory's profile, and the unpark retraction naming the unparker rather than the original holder.

**Amendment 3 (review round 2 of #333, CHANGES at 65c3186).**
Decides: #333 round 3

Decided by the manager past the last review round, fixed in one code commit (`fix(gate): keep every run while a matrix leg is still running`) with a unit test that fails on 65c3186 (`IndexError`): when a name has fewer dated completed runs than its leg count k (a leg still running, or fewer runs than legs), every run is kept and judged, so a running leg holds as pending and a failed leg holds as failed, instead of the gate crashing. Commit ids cited in amendment 2 are pre-rebase: the branch was rebased onto 4aacfbd and then dbb3505, so read the exam and fix commits by their subjects (the exam commits keep their patch ids). Not taken (non-blocking, added to #340): the k-newest rule cannot tell two legs of one display name apart (grouping by the workflow run id would); k comes only from the head's `ci.yml`, not other workflows or called reusable workflows; unpark after a release written by the older tool names no branch (fails safe); the unpark rules sit inside the merge-gate paragraph of `docs/tools.md`. A fresh reviewer verifies this fix and re-runs the round 1 and round 2 inputs; its verdict is posted as `Review round 3`.

**Amendment 4 (rebase of the round 3 APPROVE).**
Decides: #333 round 4

Round 3 approved aad8c78. The branch was then rebased onto main 2cb637b: the code and exam commits are unchanged, only the decisions-file commits moved because D113 (#220) now precedes D109. A fresh reviewer verifies the rebase and re-runs the round 1-3 inputs on the new head; its verdict is posted as `Review round 4: APPROVE at <new head> (rebase of aad8c78)`, the rebase marker form of D95. Round 4 is a re-approval of an unchanged change, not a new review round of findings.

## D114 · #225: `retro collect` lists the whole window and flags a capped list
in force · factory · 2026-12-04 · revertible

**Context.** #225 (widened by the review of #224): `retro collect` read CI runs, issues and merged PRs with one listing each, `--limit 1000`, newest first. Learning Factory's history holds more than 1000 runs in a week, so the oldest part of the window was silently lost.
**Decision.** (1) CI runs are listed one UTC day of the window at a time, `gh run list -R <repo> --created <YYYY-MM-DD> --limit 1000`, eight days side by side, merged by run id and filtered to the window; `ci.runs_capped` is `true` when any day returned 1000 runs. (2) Issues are three listings merged by number: closed since the window began (`--search "closed:>=<since>"`, no upper bound, because needs-owner days need issues closed later), created in the window (`--search "created:<since>..<until>"`) and every open issue; `issues.capped` is `true` when any of them returned 1000. (3) Merged PRs use `--search "merged:<since>..<until>"`; `prs.capped` likewise. (4) The three flags are always present as explicit `true`/`false`, and the Markdown table renders booleans as `true`/`false`. (5) The per-branch run listings behind `red_ci_rounds` stay as they are (one branch rarely holds 1000 runs). The run-view sample stays the newest 50.
**Why.** The exam requires full counts in a busy week and an explicit flag otherwise; a per-day listing stays within one listing's cap for any realistic day and within the 2-minute bound.
**Alternatives.** `gh api --paginate .../actions/runs?created=>=<since>` (one call, but the REST search is also capped at 1000 results per query, so it needs the same split); flag only, no split (loses the counts the retro needs).
**Revert.** Revert the #225 commits; collect goes back to one listing per kind.

**Amendment 1 (review round 1 of #345, CHANGES at 9941811).** Actions of the previous complete retro take their state from the three issue listings when the issue is in them; an action whose issue is in none of them (for example closed before `since`) is read with `gh issue view <n> -R <repo> --json state`, and a failed or unreadable view leaves it `unknown` without failing the collect. This keeps the #169 meaning of `state` (from the repository's issue list) and the main behaviour for older closed actions. The three issue listings run side by side, in a fixed merge order. Search listings come from GitHub's search index, which can lag live data by a few minutes; a retro runs on days-old windows, so the lag only touches the last minutes of `until` and is accepted. Fixed in e13cc08 with unit tests that fail on 9941811; docs ab0ae65. Review round 2 is the last.

## D117 · #350: the acceptance exam gets 45 minutes; parallel workers later
in force · factory · 2026-12-04 · revertible

**Context.** Main CI on 01fec54 was cancelled at the acceptance job's 25-minute limit (86% of 5,483 cases). The serial exam took 17.0 and 20.6 minutes on the two PR runs before it; the time is spread evenly across files (the largest takes 72 s), so the suite outgrew the limit set in #243 and hosted-runner speed varies by several minutes.
**Decision.** Raise the acceptance job's `timeout-minutes` from 25 to 45 in `ci.yml`. The test command is unchanged. Running the exam in parallel workers (pytest-xdist) is a follow-up issue, measured on the Linux runner, not part of this incident.
**Why.** It is the smallest change that makes main green again and stops PR runs being cancelled near the limit. A local trial of `-n 8` on Windows lost a worker ("node down: Not properly terminated") at 27%: some exams start and kill process trees, so parallel runs need their own check first.
**Alternatives.** pytest-xdist now (faster, but unproven isolation; an incident fix should not add that risk); split the exam into several jobs by file (more required checks to rename in every profile).
**Revert.** Set `timeout-minutes` back to 25.

## D115 · #235: runner follow-ups 2 (launchd log mode, one stop, the pythonw task, missing folder, state folder)
in force · factory · 2026-12-04 · revertible

**Context.** #235 collects the runner items #232 (#160) left open. Item 4 asks for `pythonw.exe` and an `/XML` task definition, but the older #133 exam (`test_install_dry_run_windows_prints_a_schtasks_create` and the default-OS `/mo 30` case) pins the `schtasks /Create /TN FactoryRunner /SC MINUTE /MO <n> /TR ...` form, and the spec does not require XML. Numbered D115 because D114 (#225) is in review.
**Decision.**
1. The macOS plist has no `Umask` (it applied to the whole launchd job and everything the pass starts). `runner install` creates `launchd.log` in the state folder with mode 0600 before loading the job, and tightens an existing file to 0600; `--dry-run` creates nothing. D87 item 3 is amended accordingly.
2. The signal handler acts fully on its first call only (it sets a flag); a later call, with the same or another signal, only kills the process tree and returns, so the "interrupted" line is written once and nothing raises again.
3. The runner comment and `docs/tools.md` say only launchd's stderr goes to `launchd.log`; stdout goes to `/dev/null`.
4. The Windows task keeps the `/SC MINUTE /MO <n> /TR <command> /F` form, so the #133 exam stays as strict as it is. The `/TR` command runs the quoted `pythonw.exe` beside the interpreter (no console window each tick), `python.exe` only when no `pythonw.exe` exists there. The `/XML` definition (run on battery, `IgnoreNew`) is not done: it would loosen the #133 exam without a spec reason; it goes to a follow-up issue together with a spec change, after a Windows install trial.
5. `runner once` and `runner install` (also `--dry-run`) refuse a repository folder that does not exist: non-zero exit, a line naming the folder, nothing installed or started.
6. The launchd plist (`EnvironmentVariables`) and the systemd service (`Environment=`) carry `XDG_STATE_HOME` set to the installer's state base, so the scheduled pass and `runner status` use the same state folder.
**Why.** Each item fixes a real defect found in review; item 4 follows the factory rule that a new issue's criteria yield to an older exam unless the spec requires otherwise.
**Alternatives.** Item 4 with `/XML` (loosens #133); a second `powershell Set-ScheduledTask` command for the battery settings (calls a real system tool that the exams do not fake, from tests on a developer's machine); keeping `Umask` with a narrower value (still the whole job).
**Revert.** Revert the #235 commits; the plist gets `Umask` 63 back and the Windows `/TR` runs `python.exe`.

**Amendment 1 (review round 2 of #347, CHANGES at a1e581e).**
Decides: #347 round 3

Decided by the manager past the last review round. Rule: every result line of `runner once` (the scheduled path) lands in `runner.log`, whether or not the state folder exists yet. The two refusals before `take_lock` (missing repository folder, no repository) were lost when the state folder did not exist; `say()` now creates the log's folder before it opens the log (`say()` is only called from `once()`). Two unit tests run with no state folder and fail on a1e581e. `install`, `uninstall` and `status` are run by hand, so printing their refusals is enough. Round 1 and round 2 non-blocking notes go to a follow-up issue. A fresh reviewer verifies this fix as round 3.

**Amendment 2 (rebase of the round 3 APPROVE).**
Decides: #347 round 4

Round 3 approved 34bdc20. The branch was then rebased onto main 757c939 (#351, D117): the code and exam commits are unchanged (range-diff `=`), only the D115 append moved after D117. Round 4 re-approves the rebased head.

## D116 · #222: the gate reads every commit and every page of its files, or holds naming the commit
in force · factory · 2026-12-04 · revertible

**Context.** D83 item 4 left two port cases to #222 and said a PR with 100 or more commits is checked by hand until then. Review round 1 of #346 (CHANGES at fd289f5) found that GitHub's "Get a commit" lists at most 3000 files and `gh api --paginate` then stops without an error, and that malformed or empty answers still crashed or read as "no files". Numbered D116 because D114 (#225) and D115 (#235) are in review.
**Decision.**
1. Commits past the 100 that `gh pr view` lists are not paged: the D109 count hold (`the PR has <n> commits and only <k> could be read`) holds such a PR. D83 item 4's manual check is no longer needed.
2. Each commit's files are read with `gh api --paginate`. The gate prints `HOLD: commit <sha> files cannot be read: <cause>` when a page fails, when the answer is empty, when a page, a file entry (a string `filename`, a string `previous_filename` when present) or the parents are malformed, and when 3000 or more files are listed (a full list cannot be told apart from a cut one). Such a commit also ends decisions-only coverage.
3. One tuple of read errors is used by every read in the gate.
**Why.** Criterion 2 of #222: every page read, or the PR holds naming that commit; a gate fails closed (D36).
**Alternatives.** Page the commit listing with the GraphQL API (more code for PRs that are rare and better split); list a large commit's files through the compare API (also capped, at 300 files per page and a total limit).
**Revert.** Revert the #222 commits; D83 item 4's manual check applies again.

**Amendment 1 (rebase of the round 2 APPROVE).**
Decides: #346 round 3

Round 2 approved b45a848. The branch was then rebased onto main e90bc9e (#351 D117, #347 D115): the code and exam commits are unchanged (range-diff `=`), only the D116 append moved after D115. Round 3 re-approves the rebased head. Round 2 notes are in #354.

## D119 · #236: repos connect follow-ups 2
in force · factory · 2026-12-04 · revertible

**Context.** #236 collects the items the review of #152 left open (rounds 1 to 3 of #150, PR #153, and #152's own nits). Items 1-3 are unit-test gaps; the rest change `repos.py`, the runner's work check, the dashboard page and the wording of the closing comment, `docs/tools.md` and the skill.
**Decision.**
1. Item 5: before cloning, `repos connect` checks `f/connect-<name>` with `git check-ref-format --branch`. An invalid one is refused with a comment on the request issue saying the name is not valid for the branch: no clone, no PR, no label, the issue stays open.
2. Item 8: `members` in `docs/factory/members.yaml` must be a list. Any other value (a string, a mapping, a top-level list) is ignored with one stderr line naming the file, so only the owner is allowed (fail closed).
3. Runner: the work check wakes on an open request issue labelled `connect-repo` or `disconnect-repo`, or whose title starts (case-insensitive) with `Connect repository ` or `Disconnect repository ` (D88). It asks GitHub for the title words and checks the prefix itself.
4. Item 10: `default: yes` is already accepted (disconnect), and `gh repo view <origin slug>` is already used; nothing to do. A clone without `origin` is already refused with a comment (kept; the #236 exam pins it). A repositories list that cannot be parsed (for example an entry without a `repo` key) is refused with a comment on the request issue and exit 1 instead of a traceback. The parser (`claims.parse_repos_text`) already takes text, not a file; not changed.
5. Items 4, 6, 9: the closing comment says the new tab appears once the list PR is merged and that the owner reviews and merges it (D51, no `Closes` line), and that the labels are created directly on the target repository, not through a PR; `docs/tools.md` says the same; `SKILL.md` (both copies) says "requests" arrive unlabelled, not only connect.
6. Item 7: the page's slug pattern in `app.js` now equals the CLI's `SLUG` (each part starts with a letter or digit) and an invalid value shows a message in the form (`#connect-msg`) instead of doing nothing. The page has no unit test for the connect form (the #129 exam covers it); a unit test pins that the page's pattern is the CLI's.
7. Items 1-3 have unit tests in `tests/unit/test_repos.py`: the stubbed `gh` asserts its `--json` fields, a fork case returns `isCrossRepository`, and a mixed-case clone path is refused as used and a new one keeps its case (`connect()` driven with `os.path.normcase` patched, so it runs on Linux).
**Why.** Each item closes a gap found in review; the checks fail closed and the comments tell the requester what to do.
**Alternatives.** Validating the name only in the `SLUG` regex (cannot express git's rules without becoming unreadable); iterating a string `members` value as one login (a one-letter requester would then pass); waking the runner on every open issue and filtering later (a model pass per tick).
**Revert.** Revert the #236 commits; the runner wakes on labels only again and the page and CLI patterns differ.

**Amendment 1 (review round 1).** The repositories list PR is reviewed and merged by the owner (or a member with write access), not by a manager pass, and the closing comment says so. A repositories list that cannot be parsed is refused with a fixed comment ("the repositories list could not be read; the owner has to fix it") with no parser text, list line or local path; the detail goes to stderr only. `members` items must be strings; a non-string item, a `members.yaml` that is not a mapping, or one that cannot be parsed is ignored with one stderr line naming the file, so only the owner (and the valid items) are allowed. The mixed-case clone path unit test now drives `connect()` with `os.path.normcase` patched, so it runs on Linux CI.

## D118 · #176: the tech-debt budget
in force · factory · 2026-12-04 · revertible

**Context.** Review follow-ups (`(review of #n)`, `(from #n)`) pile up behind new work because `pick` is strictly by priority, and nothing measures how old they are.
**Decision.**
1. A debt issue is an open issue with the debt label (profile `labels.debt`, default `type:debt`) or a title containing `(review of #<n>)` or `(from #<n>)`, case-insensitive.
2. Profile key `debt` (optional mapping): `every_nth_claim` (positive integer, default 5) and `max_age_days` (positive integer, default 21). Without the key the pick budget is off and `pick` is unchanged (no extra `gh` calls), so Learning Factory's passes keep today's order (rule 8, G8).
3. Budget in `pick`: K is, across all picked repositories, the number of non-debt events after one anchor, the newest debt event (the newest completed debt closure by `closedAt`, stateReason COMPLETED, `gh issue list --state closed --limit 50`, or the newest live debt claim by `claimed`): completed non-debt closures by `closedAt` plus live claims on non-debt issues by `claimed` (all of them without a debt event; see Amendment 2). When K is at least `every_nth_claim` - 1 the oldest ready, unclaimed, dependency-free debt issue goes first, never ahead of an incident p0 or a p0; a `debt budget:` line on stderr names it and K; stdout format is unchanged. An invalid `debt` block, an unreadable closed list or a malformed `gh` answer turns the budget off with one `warning:` line. Stateless on purpose: counted from GitHub, so every machine and session gets the same answer; the 50-closure window bounds the cost.
4. `retro collect` facts gain `debt: {max_age_days, open, over_age: [{issue, title, age_days}]}` (age strictly greater than the limit, oldest first, scrubbed titles), with or without the profile key.
**Why.** A fixed share of claims keeps debt moving without a priority fight each time, and the inventory gives the retro (agenda item 7) numbers to decide from.
**Alternatives.** A local claim counter file (per machine, so machines diverge); a counter in the state file (needs writes from `pick`, which is read-only); label-only detection (misses the dozens of existing `(review of #n)` follow-ups).
**Revert.** Remove the `debt` key from the profile (the budget is off), or revert the #176 commits.

**Amendment 1 (review round 1).**

- A live claim counts toward K only when its `claimed` time is later than the `closedAt` of the newest completed debt closure and later than the newest live debt claim's `claimed` time; a claim whose time is missing or unparseable is not counted. With no debt closure and no live debt claim every live claim counts.
- Malformed `gh` output (the closed list is not a list of issues, a label list is malformed, a claim answer is malformed) turns the budget off with the same one `warning:` line as a read failure.
- K is an approximation: completed closures that were never claimed raise K (claims taken and closed while a debt claim is live are counted again since Amendment 2). Acceptable because the budget only reorders the pick.
- The budget stays off in this repository's own profile until a separate profile change adds the `debt` key (Learning Factory's owner directive D225 keeps the pick order as it is for now).

**Amendment 2 (review round 2, fixed by the manager).**
Decides: #356 round 3

Round 2 (CHANGES at 6862418) found that a live debt claim zeroed the closure count for as long as it lived, so a parked debt issue switched the budget off. K now uses one anchor for both sources: the newest debt event (the newest completed debt closure by `closedAt` or the newest live debt claim by `claimed`). Every completed non-debt closure and every live non-debt claim after it counts, nothing before it; with no debt event, all of them. A live claim on an issue the closed list holds counts once. A claim without a readable time is not counted; a debt event without a readable time is not an anchor, and when no debt event has a readable time K is 0. `claimed` is the claiming machine's clock and `closedAt` GitHub's: a claim seconds after a debt close on a machine whose clock is behind may not count (accepted, the budget only reorders). Same rule in `docs/tools.md`. A fresh reviewer verifies this fix as round 3.

**Amendment 3 (review round 3, fixed by the manager).**
Decides: #356 round 4

Round 3 (CHANGES at fdccef0) found two ways real data brought round 1's failure back. (1) `gh issue list --state closed --limit 50` returns the 50 closed issues created last, not closed last, so an old debt issue closed today fell out of the window and K jumped right after the debt close it caused. The closed list is now read with `--search sort:updated-desc`: closing bumps `updatedAt`, so every recent close stays ahead of older updates; when more than 50 issues were updated since the anchor, the anchor may still drop, and then K is already at least 50 (accepted, the budget only reorders). (2) A takeover (a steal, or a claim over a quiet one) resets `claimed` to its own time (`claims.py`), so every pass handover made old claims count as new, and a taken-over debt claim moved the anchor forward. A live claim's time is now when the issue was first claimed: the earliest `claimed` along its `stolen_from` chain in the issue's claim comments (read in the same `gh issue view`, now `--json title,labels,comments`; a loop in the chain ends). `claims.py` is unchanged, so `claimed` keeps its meaning for `status` and `stale`. Six unit tests fail on fdccef0 and pass now. Why the manager and not a follow-up: the merge gate needs an APPROVE at the head, and both faults make the budget fire on every pass in a busy repository. Alternatives: carry the first `claimed` forward in `claims.py` (touches #248's file in flight); merge with a follow-up (the gate refuses a CHANGES head). Revert: drop `--search` and `_first_claimed`. A fresh reviewer verifies this fix as round 4; the budget stays off in every profile (no `debt` key) until it has run on real data.

## D121 · #248: claims follow-ups, a stolen session's heartbeat revives its claim, an invalid host label is replaced
in force · factory · 2026-12-04 · revertible

**Context.** #248 collects non-blocking items from the reviews of #257, #261 and #264 (D90 amendment 3 and later). Items 2 and 3 only change older exams; this entry decides items 1 and 4.
**Decision.**
1. Item 1: `default_host` treats a `host-label` file that exists but is empty, whitespace, not UTF-8 or not a valid `host-<8 hex>` label as invalid. It writes a fresh label to a temporary file in the same folder and renames it over the old one (`os.replace`), prints exactly one stderr line saying the file was invalid and was replaced, and returns that label. The next run reads it and is silent. A valid file is never rewritten. If the replacement cannot be written, the temporary file is removed and the existing note ("could not be kept") is printed, with a fresh label for that run.
2. Item 4: D90 amendment 3 item 1 holds. A heartbeat of a session whose claim was stolen revives that claim once the stealer went quiet; nothing is changed in `claims.py` and the exam pins the current behaviour.
3. Unit tests that call `default_host` (`test_progress_source.py`, `test_progress_repos.py`) redirect `LOCALAPPDATA` and `XDG_CONFIG_HOME` to a temporary folder, so they never write to the real user folder.
**Why.** An empty file (a crash between the exclusive create and the write) or a corrupt one used to give a different label on every run, with no note, and a non-UTF-8 file crashed the tool with a traceback. A rename is atomic, so two sessions never see a half-written label. Reviving a quiet stealer's victim keeps work from being dropped by a stalled session.
**Alternatives.** Deleting the invalid file and creating it again (a window with no file, and two sessions can both create); failing with an error (blocks a claim over a damaged local file); a lock file (more moving parts than one rename); changing item 4 so a stolen claim stays dead (loses the work of a session that is still alive).
**Revert.** Revert the #248 code commit: an invalid file gives a fresh label per run and a non-UTF-8 file crashes again; the exam cases for item 1 then fail and are removed with it.

**D121 amendment 1 (review round 1).** Item 3 now covers every unit test: an autouse fixture in the new `tests/unit/conftest.py` redirects `LOCALAPPDATA` and `XDG_CONFIG_HOME` to a temporary folder (the per-file copies are gone). Round 1 found unit tests that reach `progress.render` and so `default_host` without those two files (`test_progress_review1.py`, `test_progress_review2.py`) writing `host-label` into the real folder. The path is code, not exam: only the root `conftest.py` and `tests/conftest.py` are exam globs. Item 1 changes: after the rename the run returns the label read back from the file (its own when unreadable), so two runs repairing the same file agree; the file is read as `utf-8-sig`, so a valid label saved with a BOM is kept and not replaced. Known limits: on POSIX a second run may find a file whose exclusive create is not yet written and replace it (the first run's label is then not the one kept; not a regression, the old code gave each a different label); the acceptance conftest's list of progress exam modules is hard-coded, so a new progress exam must be added to it (follow-up).

## D120 · #223: the heavy check counts only from the `ship.ci` workflow
in force · factory · 2026-12-04 · revertible

**Context.** D83 item 5: the heavy-check rule of #190 matched the check by name only, so a PR that added a workflow with a trivial job of the same name (`run: true`) satisfied it without the real job running. Numbered D120 because D118 (#176) and D119 (#236) are in review.
**Decision.**
1. A heavy-check leg (the profile's `heavy_check`, or that name plus ` (` and a leg) counts only when its check run's `workflowName` equals the profile's `ship.ci` (default `CI`, read from the base profile) exactly, and that workflow exists on the base branch: a file under `.github/workflows/` read at the base ref whose top-level `name:` equals `ship.ci` (a file without `name:` is named by its path, as GitHub does).
2. A same-named leg of another workflow is ignored for the rule. When no leg from `ship.ci` is green the HOLD line names the heavy check and the workflow(s) the foreign leg(s) came from. No such workflow file on the base branch holds, with a line saying so. A read failure of the workflow files holds (fail closed, the gate's shared read-error tuple).
3. A check run entry with no `workflowName` key at all (an older `gh`, and the #190 exam's fixtures) is counted as before; an entry that has the key with a different or empty value does not count. Every other gate rule is unchanged.
**Why.** The #190 exam's fixtures carry no `workflowName`, so older exams stay exactly as strict as they were. Real `gh pr view --json statusCheckRollup` always gives `workflowName` for an Actions check run, so the hole of the issue is closed.
**Alternatives.** Match by the job's run URL and the run's workflow path; treat a missing key as foreign, which needs the #190 exam's fixtures changed first (follow-up).
**Revert.** Revert the #223 commits.

**D120 amendment 1 (review round 1 of PR #357, 2026-12-04).**

**Context.** Review round 1 of PR #357 found three blocking gaps: (1) a new workflow file with `name: CI` passed: `workflowName` is the YAML `name:` the PR author writes, two files may share it, and the newest-run grouping let a fake `CI/docker` SUCCESS replace the real FAILURE; (2) the same-named check of another workflow, or one with an empty `workflowName`, was dropped before the every-check-passes rule, so a foreign FAILURE or pending check no longer held the PR; (3) a missing `workflowName` counted as `ship.ci`, and a commit status (`StatusContext`, never has the key) satisfied the rule.
**Decision.**
1. A heavy leg with a `detailsUrl` counts only when it binds as D29's `_binding_reason` does: the URL names a run of the PR's repository, the run's `path` is a file of the base branch whose `name:` equals `ship.ci` (found by name, not a hard-coded `ci.yml`), and its `head_sha` equals the PR head. A run that cannot be read holds (never MERGE). Such a leg is also grouped by its run's file in the newest-run selection, so a newer run of another file cannot hide an older one.
2. Every check goes to the every-check-passes rule: a foreign, empty-`workflowName` or pending same-named check holds like any other. The heavy-check filter applies only to the heavy rule.
3. A `StatusContext` never counts as a heavy leg. The no-`workflowName` fallback applies only to a `CheckRun` without a `detailsUrl` (the #190 exam's fixtures; follow-up #358). Workflow and path names in HOLD lines are cleaned of control characters and cut to 60 characters.
**Why.** An identity the PR author cannot write (the run behind the details URL, the base branch's file) replaces one they can (a `name:`); a filter for one rule must not remove evidence from another (round 1 findings 1-3).
**Alternatives.** Trust `workflowName` and forbid a duplicate workflow `name:` on the head (the PR can still add the file). Treat a missing key as foreign (breaks the #190 exam's fixtures, #358).
**Out of scope.** A PR can edit the real `ship.ci` job itself (for example make `docker` a no-op in `ci.yml`); the gate reads the head's run of the base file, not the head's job content. Follow-up #360.
**Revert.** Revert the amendment 1 code commit: the filter returns to `workflowName` alone, with the three gaps above open.

**D120 amendment 2 (rebase of the round 2 APPROVE).**
Decides: #364 round 3

Round 2 approved b6f4c6a. The branch was then rebased onto main 1da2c48 (#362, D121 and its amendment 1): the exam and code commits are unchanged (range-diff `=`), only the D120 append moved after D121. Round 3 is a rebase check (range-diff, conflict resolution, the #223 exam once more), not a new review of the code.

## D122 · #226: retro collect counts the real decision forms, scrubs like #169, and treats git failures as no verdict
in force · factory · 2026-12-04 · revertible

**Context.** Review of #224 (the #169 `retro collect`) found faults that would make #170's real retro read wrong numbers: amendment lines of the forms the decisions files use were not counted, the token scrubber missed what the #169 exam's `TOKEN_RX` flags, a failing `git` call gave an empty baseline (every entry looked new), `past_limit` and red runs on the default branch were hard-coded (2 rounds, `main`), and the last-retro lookup existed twice.
**Decision.**
1. Decisions: a line that starts with `**D<n> amendment`, `**Amendment <k> (`, `> **D<n> amendment` or `**Amended after` (the quote marker is optional) is an amendment; a mid-line mention is not. An amendment line is neither a new entry nor a revert. A `Decides: #<n>` followed by a space or the end of the line counts once for that PR when it starts a line or sits inside an amendment line; a mention in the middle of a plain line does not. Reverts count only in the form `Reverts: D<n>` for now.
2. Scrubber: the `sk-` lookbehind is dropped, so `risk-assessment` is redacted (`sk-assessment` is flagged by the #169 `TOKEN_RX`); `risk-free` and `task-list` stay. The unit test that kept `risk-assessment` follows.
3. Git: a failing git call (not a checkout, a shallow clone without the commit before `since`, a root below the top level, git missing) gives no verdict: exit 4, `no verdict` on stderr, no files written. Only "no commit before `since` in a full checkout" and "the file is not in the baseline commit" mean an empty baseline (exit 0).
4. `past_limit` uses the profile's `limits.review_rounds` (default 2). Red runs "on main" are counted on the repository's default branch (`gh api repos/<repo>`, field `default_branch`); when it cannot be read the branch is `main`. The fact keeps its key `red_runs_on_main`.
5. One helper, `retro.last_retro_date`, gives the last-retro date to `retro due` and `retro collect` (newest complete report, else the README start date).
**Why.** A wrong baseline or a wrong limit is worse than no number: the retro would act on it. `gh api` rather than `gh repo view` because the #169 exam allows only `issue`, `pr`, `run` and `api` calls.
**Alternatives.** Narrow the #169 `TOKEN_RX` (weakens the privacy check); keep an empty baseline on git failure (silent wrong facts).
**Revert.** Revert the #226 commits.

**D122 amendment 1 (review round 1).**
Decides: #226 round 2

1. Amendment lines are counted in every form the real decisions files use: a line that starts with an optional `>` plus spaces or `- `, then `**D<n> amendment`, `**Amendment` or `**Amended` (word boundary). This replaces the narrower list in decision 1; the count over Learning Factory's own file is 98 lines. The lower-case status line `**amended <date> by the owner` is not counted. `Decides:` inside such a line still counts once.
2. When the default branch cannot be read, `retro collect` prints one stderr line (`default branch unread, counting main`) and counts `main`; no exam asserts an empty stderr.
3. The scrubber runs token shapes first and emails second, so `x@y.ghs_<body>` no longer leaks the token body.

**D122 amendment 2 (review round 2).**
Decides: #363 round 3

Review round 2 (CHANGES) found three faults; the manager decided the round past the review limit and fixed them as the reviewer stated them, plus one non-blocking note.
1. A baseline matters only for a file that exists now. `retro collect` calls git for the decisions or the owner file only when that file exists; with no current file every count of it is 0. `acceptance / gate` was red because the #176 and #225 exams run `retro collect` in a folder that is not a checkout and holds neither file, and got `no verdict: git rev-parse failed`. Decision 3 still holds for every case where the file exists (the #226 exam's no-verdict cases all have the decisions file).
2. Amendment headings are counted: `## D<n> amendment ...` and `### D<n> amendment ...` (any level from `##` to `######`) join the forms of amendment 1 (`## D38 amendment (2026-11-21, #94)`, `### D101 amendment 1 · 2026-12-03 · #302 round 4`). The count over Learning Factory's own file is 102 (amendment 1 said 98); over this repository's file at the reviewer's time it was 84.
3. An address is replaced whole. Amendment 1 item 3 (tokens first, then emails) cut addresses: `desk-support@acme.com` became `de[redacted]@acme.com`, and `me@sk-<body>.example` and `x@y.ghs_<body>` leaked parts. Token spans and email spans are now found on the original text, overlapping or touching spans merge, and each merged span is replaced once by `[redacted]`. This supersedes item 3 of amendment 1.
4. Non-blocking: reverts are counted only in the form `Reverts: D<n>` for now (noted in decision 1).
**Why.** The first two are exam-visible or count-visible regressions of real files; the third leaked part of an address into a report. **Alternatives.** Give no verdict when the file is missing (red exams of other issues); a second pass for emails after tokens (the leak this fixes). **Revert.** Revert the fix commit; the unit cases for headings, whole addresses and the missing-file baseline go with it.

## D123 · #253: deploy-status: a titled Deploy is decided by its title alone (narrows D91)
in force · factory · 2026-12-04 · revertible

**Context.** #253 collects follow-ups of the #180 review. D91 lets a `workflow_run` Deploy count through rule (a) (the CI that completed last is the newest created for the Deploy's head) or rule (b) (its run title `Deploy <full sha>` names the commit the CI had passed). A stale Deploy whose title names an older commit, which proves it is stale, still got a second chance through (a); and (a) reads the whole CI history (up to 10 pages) every time (b) fails.
**Decision.**
1. A Deploy whose run title matches `Deploy <40 hex>` is decided by (b) alone; (a) is used only for untitled Deploys, whose verdicts are unchanged. A titled Deploy never reads the whole CI history: it reads down to the newest CI run created before the Deploy, and a titled Deploy that fails (b) reads no further.
2. Item 4: the unit test of the compare count uses a CI run at an older commit, so it fails if the whole history is read.
3. Item 3 (a `[skip ci]` push has no CI run, so its Deploy is judged by an older CI) is left as is, out of scope. No code commit reaches main without a CI run in these repositories: the merge path is squash pull requests with CI. Docs-only pushes (CI `paths-ignore`, the factory's state commits) skip CI but do not change the deployed code, so the Deploy's freshness step is not affected.
**Why.** The title is written by the Deploy workflow from the commit it deploys, so when present it is the stronger evidence; (a) is a heuristic for runs that carry no such evidence. Deciding by the title alone closes the race (rerun of an older CI finishing last, then a stale titled Deploy at the head) and saves up to 10 API pages.
**Alternatives.** Keep OR (the race stays open); require both (a) and (b) for titled Deploys (still drains the history, and rejects Y's own correct titled Deploy created after a rerun of an older CI finished last); fix item 3 by treating a head with no CI run as unproven (more pending verdicts for a case that does not occur here).
**Revert.** Revert the #253 code commit: a titled Deploy counts again through (a) or (b), and the exam cases for the race and the page reads fail and are removed with it. Revisit item 3 when a connected repository allows direct pushes or `[skip ci]` commits to its default branch.

## D124 · Owner items O1-O3 and #117 resolved by the owner's delegate
in force · 2026-12-04 · revertible

**Context.** The owner delegated every waiting owner decision. Three boxes in `OWNER.md` were open, and #117 waited on owner-side changes that are now in place.
**Decision.** O1 applied as written: `main` requires `Lint, types, unit tests`, `exam-integrity / exam-integrity` and `acceptance / gate` (the names checked against the latest merged pull request), `enforce_admins` false so direct `docs/factory/*` state pushes keep working. O2 not needed while no private repository is connected. O3 deferred while no second runner is kept: the OpenCode trials of #140 run on throwaway machines or the owner's laptop. #117: both owner parts are done (LF O30 made the progress hooks async; the laptop runner pins v0.4.0, which contains 494826e), so it goes back to `status:ready` for the manager to check the live page and close it.
**Alternatives.** Leaving O1 open (the checks stay advisory). Adding a server key for each trial runner (rejected: a key on the production server for a machine that is destroyed after the trial).
**Revert.** `gh api -X DELETE repos/Shashkist/factory/branches/main/protection` for O1; untick O2 or O3 when a private repository or a kept second runner arrives.

**D83 amendment 1 (follow-ups of the review of #229, #231).**
Decides: #231

**Decision.**
1. A 404 means "no profile" (and "no workflow named `ship.ci`") only from gh's answer, the text after ` failed: ` (`(HTTP 404)` or `HTTP 404:`; the status alone, never free text: `Branch not found (HTTP 422)` and `Not Found (HTTP 403)` are not a 404). "404" in the command line (repository `acme/web404`, base `hotfix/404-page`, base `a@4` sent as `a%404`) no longer counts: such a failed read holds the PR. One helper serves the profile read and the base workflow listing.
2. On a workflow change, `changes_check` SUCCESS never excuses a skipped heavy check: every leg of `heavy_check` must succeed. This is stricter than #190 AC2's wording, on purpose. A repository whose path filter does not count workflow files (so `changes` can be SUCCESS while the heavy jobs are skipped) therefore holds its workflow PRs until the heavy check really runs; it must add the workflow files to the path filter, or its workflow PRs are held.
3. With no `changes_check` in the profile, a skipped heavy check holds with `<check> was skipped and the profile names no path-filter check`; a named `changes_check` that did not succeed keeps `<changes> did not succeed`.
4. One gate run uses one profile source: the CI-round count reads `ship.ci` from the base branch's profile (or `--profile`), the same as the heavy-check binding, not from the working directory.
5. A per-file read error after the workflow listing holds with "cannot be read", not "no workflow named <ci>".
6. With no `changes_check`, a rollup entry with an empty name and no context never excuses a skip.
7. A newer factory-tools is installed before a new profile key is added to the base branch: a profile the gate cannot read holds every PR (`docs/profile.md`).
**Revert.** Revert the #231 code commits (the substring match, the working-directory `ship.ci` read for the round count and the nameless-entry excuse return); the wording in 2 and 7 is text only.

**D89 amendment 1 (follow-ups of the review of #240, #245).**
Decides: #245

**Context.** The #245 review of the CI rounds counter found three holes: a head with no run of the CI workflow, or a runs answer with no decodable page, counted 0 rounds and gave MERGE; and a `./`-spelled `--decisions` path never matched the repository's file name, so decisions-only commits counted as rounds.
**Why.** Items 1 and 2 turn "cannot be told" into a HOLD instead of a silent zero; item 3 makes every spelling of the same file mean the same file for the counter.

**Decision.**
1. When no listed run of the `ship.ci` workflow has the PR's head SHA (`headRefOid`), the CI rounds cannot be told: the gate holds with `ci rounds cannot be read` instead of counting 0 rounds (a `ship.ci` no run carries, runs of another workflow only, or runs of the branch all on other SHAs).
2. A runs answer that decodes no page (empty or only white space) holds with the same reason.
3. The decisions path (`--decisions`) is read as a repository-relative POSIX path: `./docs/...`, backslashes and an absolute path inside the working directory all mean `docs/factory/DECISIONS.md`. A path outside the working directory is still read for its decision entries as before, but it matches no repository file, so a commit touching only the repository's decisions file is not decisions-only for the counter and counts as a round. The normalised path is used only by the CI round counter; the D98 verdict coverage keeps reading the path as given (unchanged). There is no separate HOLD for an outside path: the older gate exams (#102, #154, #174, #188) pass an absolute `--decisions` outside the working directory and expect MERGE, and they stay as strict as they are (stricter, never looser).
4. Runs on SHAs that are no longer in the PR's commit list (after a force-push) are not counted; this fits the no-force-push rule and item 4 of D89.
5. The #214 exam's docstring said a decisions-only commit with its own run is a round; corrected in the #245 exam commit to match item 3 of D89.
6. Item 1 contradicted two older exam cases whose runs listing had no run of the profile's workflow on the head: #223 `test_the_workflow_name_comes_from_ship_ci_of_the_profile` and `test_the_run_path_is_the_base_file_found_by_name_not_ci_yml` (`ship.ci: Build`, only `CI` runs listed). Their fixture now also lists a `Build` run on the head, as in reality (the Build workflow's docker leg is in their rollup). No assertion changed, and no case is weaker.
**Alternatives.** Hold on an outside decisions path (the first #245 exam): rejected, it contradicts the older exams. Take the path from the profile's `owner_files.decisions`: left for later; the option keeps working.
**Revert.** Revert the #245 code commit; items 1 and 2 then count 0 rounds again, item 3 compares the literal path. The #223 fixture runs of item 6 can stay (they pass either way).

## D125 · #375: setup writes the CI workflow as ci.yml named CI
in force · 2026-12-05 · revertible

**Context.** `factory-tools setup` wrote the repository's CI as `.github/workflows/factory.yml` (workflow `Factory`), while the merge gate reads `.github/workflows/ci.yml` (`CI_FILE`, D29 binding) and the profile default is `ship.ci: CI`. The gate therefore held every PR on a freshly set-up repository (#140 trial b, oc-trial-b#5).
**Decision.** Setup writes `.github/workflows/ci.yml` with `name: CI`, and the `factory-incident.yml` it writes listens on `CI`. The gate's `CI_FILE` and D29 binding stay untouched. A kept `ci.yml` whose name is not `CI` gives one warning line naming the file and `CI`. The older setup exams (#131, #161, #162, #187, #374) are corrected to the new file and workflow name in an exam-only commit; no assertion is loosened.
**Amendment (review round 1).** D125 replaces D92 item 4 (the kept-workflow warning for a name other than `Factory`). The changed older cases are #162 `test_a_kept_workflow_with_another_name_gives_a_warning_naming_the_mismatch` and the #161 `WORKFLOWS` fixture used by `test_no_note_when_the_workflows_are_already_on_the_default_branch`, and the input of #162 `test_a_kept_workflow_named_factory_gives_no_warning`: its kept `ci.yml` named `CI` now carries the `exam-integrity` and `acceptance` jobs (the shape setup writes), so its assertion of no warning lines at all stays as strict as before and agrees with behaviour (1) below. Two behaviours are added. (1) A kept `.github/workflows/ci.yml` that lacks the `exam-integrity` and `acceptance` jobs (calling the pinned reusable workflows) is left untouched, but setup prints a warning naming `.github/workflows/ci.yml` and both jobs, and puts the same instruction in the pull request body; the profile requires `exam-integrity / exam-integrity` and `acceptance / gate`, which would otherwise never run. A kept `ci.yml` with both jobs gets no such warning. (2) When the old kit's `.github/workflows/factory.yml` exists, setup writes no `ci.yml` (no second workflow with the same jobs) and warns with the migration (rename `factory.yml` to `ci.yml`, name it `CI`, point `factory-incident.yml` at `CI`), repeated in the pull request body.
**Alternatives.** The gate takes the workflow file from the profile (`ship.ci`) with `ci.yml` as the default: rejected for now, it widens the D29 binding and needs a file-from-name lookup; a follow-up can add it if repositories need another file name.
**Amendment 2 (review round 3, decided past the round limit).**
Decides: #375 round 3
Round 2 of #387 asked for two changes, both applied here on the fresh `f/375-setup-ci-workflow-name-4` branch (PR #387 is closed and replaced). (1) A kept `ci.yml` counts as carrying the exam jobs only when, for each required exam check `<caller> / <job>`, some job's shown name (its `name:`, else its id) is the caller and that job calls the matching pinned workflow: `exam-integrity` calls `exam-integrity.yml` and `acceptance` calls `junit-gate.yml`. This is the merge gate's own binding of a check to a job, so jobs called `integrity:`/`tests:`, the right ids with another `name:`, or the two ids swapped now give the warning and the pull request instruction; other ids that show the required names give none. The exam cases for this come first in their own commit. (2) The older cases changed by the exam correction also include #131 `test_ci_workflow_shape_matches_the_check_names_the_profile_requires` and `test_incident_workflow_watches_the_factory_workflow_with_least_permissions` (file and workflow name only, no assertion loosened). Why: a warning that checks only `uses:` stays silent on exactly the shapes where the required checks never appear.
**Revert.** Revert the squash commit that lands #375 on main (it holds the exam, the older-exam corrections, this decision and the code together); repositories already set up keep whichever file they have.

## D126 · #267: lessons by layer, a bundled factory ledger and a deterministic conflict check
in force · factory · 2026-12-05 · revertible

**Decision.**
1. A lessons entry may carry `layer: <value>`: `factory`, `project`, `manager`, `exam-writer`, `implementer`, `reviewer` or `retro`. No `layer:` line means `project`. `lessons check` reports an unknown value. `lessons add --layer` (default `project`) writes the line; an unknown value is refused (exit 2, nothing written), also on a recurrence, and a recurrence keeps the existing entry's layer.
2. Factory-layer lessons ship inside the package as a bundled ledger, `src/factory_tools/factory_lessons.md` (package data, included in the wheel by hatch's package rule), seeded with one generic open lesson (the last-round reviewer re-runs the earlier rounds' failing inputs). `lessons list --orient` lists the `layer: factory` entries of that file (or of `--factory-file PATH`, on `list` and on `add`) with the local lessons, marked `[factory]` next to the id.
3. `lessons list --orient --role <role>` adds the local lessons of that role's layer; other roles' lessons never appear, and without `--role` none do. All within the one `--cap`, with the `... N more` line.
4. `lessons add` runs a conflict check with no model call, over the open, enforced and verified entries of the local ledger and the factory entries of the factory ledger (retired never). Layers overlap when one is `factory`, both are equal, or one is `project` and the other a role; two different roles never overlap. A new cause is refused (exit 2, ledger unchanged, the refusal names the other id) when an overlapping entry of a different cause has the same `about:` key (new optional `--about <slug>`) or the exact opposite rule (lowercase, whitespace collapsed, trailing punctuation dropped; one rule is the other with a leading `never `, `do not ` or `don't `, or `always ` replaced by `never `). The same cause is a recurrence first, never a conflict.
5. `factory-tools retro report lessons --ledger PATH [--ledger ...] --since YYYY-MM-DD` lists the lessons dated on or after `--since`, one heading per layer in the order factory, project, manager, exam-writer, implementer, reviewer, retro, empty layers skipped, one `L<n> <title>` line each.
6. The manager skill puts `factory-tools lessons list --orient --role <role>` in the brief of every dispatched role; orient keeps `lessons list --orient`.
7. Exam assumptions: `lessons add` takes `--factory-file` too (so the conflict check can be pointed at a test ledger), and the bundled file holds at least one factory lesson. The issue's "the retro decides the layer" is served by `retro report lessons` and by the retro agent and skill text, which run it into the report and choose `--layer` on `lessons add` (see the amendment).
8. Beyond the exam: a local `layer: factory` entry is listed too, marked `[factory]`; `--about` must be a kebab-case slug; an entry whose layer is unknown stays visible in `--orient` (it is only hidden when it belongs to another role).
9. The bundled ledger is the default factory ledger only when `--file` is not given. With an explicit `--file` and no `--factory-file` there is no factory ledger, because the older #167 exam pins the exact `--orient` output of an explicit `--file` (its cap and `... N more` cases fail with one more line), and those cases stay as strict as they are. The default ledger of a project (no `--file`), which is what the roles run, always includes the bundled lessons.

**Why.** A lesson that applies to the method, to one project or to one role should reach the agents it applies to, and a new rule must not silently contradict a live one. The check is plain string comparison, so it is cheap, repeatable and testable.

**Alternatives considered.** A model-judged conflict check (not repeatable, costs a call on every add); a layer per file (more files, no single ledger to check and number); `about:` only (misses a plain reversal of a rule that has no key).

**Revert.** Drop the meaning of the `layer` and `about` lines (they stay as ignored keys in the ledger), remove the conflict check, the `--role` and `--factory-file` options, `retro report lessons`, and delete the bundled file.

**Amendment (review round 1).** `lessons list --orient` lists factory lessons first, then the role's lessons (with `--role`), then the project lessons, each group open first, then count, then number, all within the one `--cap`, so a lesson seen once is no longer cut by project lessons seen more often; a factory entry whose `cause:` equals a live local entry's cause is shown once, as the local entry. The retro agent and skill (and their OpenCode copies) run `retro report lessons --ledger <ledger> --since <date of the last complete retro>` into the report and choose `--layer` on `lessons add`, and name the bundled ledger `src/factory_tools/factory_lessons.md`. The opposite-rule check also catches `always X` against `do not X` and `don't X`, and reads U+2019 as `'`; `retro report lessons` lists an unknown layer under `## unknown`; the CLI writes UTF-8; `lessons list --role` without `--orient` is refused (exit 2); the bundled lesson links `Shashkist/factory#267`.

**Amendment 2 (#267, review round 3, decided past the round limit).**
Decides: #267 round 3
Review round 2 (the last regular round, CHANGES at 164c40a) found four blocking gaps; each is decided as follows. (1) In `lessons list --orient`, when a bundled factory entry is hidden because a local entry has the same cause, that local twin stands in the first (factory) group, printed without the `[factory]` mark and once, so the cap never cuts it before project lessons; a local `layer: factory` entry counts in the same-cause check too. (2) The retro agent and both retro skills (and their OpenCode copies) run `retro report lessons` at the end of step 3, after the `lessons add --layer ...` updates, so the report lists the lessons the retro adds. (3) The factory skill runs `factory-tools lessons list --orient --role manager` at orient, the retro dispatch passes `--role retro`, and the sentence about briefs names the four dispatched roles that take `--role` (exam-writer, implementer, reviewer, retro) and says the researcher gets plain `lessons list --orient`; `--role` already accepts `manager` and `retro`. (4) In the Shashkist/factory repository a `factory` lesson is added with `--file src/factory_tools/factory_lessons.md` (the bundled ledger clients read); in a client repository a lesson for the method becomes a `methodology` action candidate in the retro report rather than only a local `layer: factory` entry. The remaining round 2 notes move to the follow-up issue Shashkist/factory#406.

## D127 · #268: write-time sensors, a sense command and a profile key; the hook is wired by hand for now
in force · factory · 2026-12-05 · revertible

**Context.** Mistakes that a script can see (a private value in a file, an issue body without its parts, a decision without a way back, exam and code in one commit) are found late, at review or in CI. #268 asks for the checks at the moment a file is written.
**Decision.**
1. `factory-tools sense PATH [PATH...]` runs every sensor whose pattern matches each file and prints one line per finding: `<path>:<line>: <sensor id> <advisory|blocking>: <message>`, line 0 for a whole-file finding, the path as given. `--kind issue|pr` forces the body sensors on any file name. Exit 0 with no findings or only advisory ones, 2 with any blocking one, 4 with one line for a missing file or a bad profile (no traceback).
2. `sense --hook` reads one Claude Code PostToolUse event on stdin (`tool_input.file_path` or `filePath`) with `hook_io.read_stdin`: blocking findings to stderr with exit 2, advisory to stdout with exit 0. No file path, bad or non-JSON stdin, or a missing path exits 0 silently. `__main__` routes `sense` past the CLI tree like `progress hook` (D42), and `sense.py` imports only the standard library at the top.
3. `sense --staged`: staged exam files (the profile's `exam` globs, default `**/tests/acceptance/**`) together with any staged file that is not exam and not under `docs/` give one blocking `exam-and-code` finding.
4. Built-in sensors: `issue-body` (advisory), `pr-body` (advisory), `private-text` (blocking; never prints the matched value; a line with `sense: allow` is skipped; a file with a NUL byte in its first 8 KiB is skipped; the machine's own host name counts as a whole word, case-insensitive, only when it has at least 4 characters), `decision-revert` (advisory; the last `## D<n>` entry needs a `revert` line before the next heading), `exam-and-code` (only through `--staged`). Loopback, `0.x` and the documentation address ranges are not private addresses.
5. Profile key `sensors:` (list of `{id, pattern, mode: advisory|blocking, forbid | require}`) on the loaded profile (`ShippingProfile`; `Profile` keeps the fields the #2 exam pins). Bad entries are profile problems reported as `sensors[<i>]...`; `sense` with such a profile prints them and exits 4. Ids match `[a-z0-9][a-z0-9-]*` and must not clash with a built-in id.
6. `factory_tools.sense.sense_file(path, profile=None, kind=None) -> list[Finding]`; a 200-line file takes well under a second, no network.
7. Assumptions of the exam: the profile is read from the working directory's `.factory/factory.yaml`; paths are printed as given; `Closes #` needs a number. Beyond the exam: a bad profile in `--hook` mode prints the problem on stderr and exits 4, which does not block; a missing file or a bad profile exits 4 even when other paths have findings; `--staged` outside a git repository exits 4; the `exam-and-code` finding's path is `(staged)`.
8. Docs: `docs/methodology.md` (sensors and the key), `docs/tools.md` (the command and how a member wires the hook by hand: a synchronous PostToolUse `Write|Edit|MultiEdit` command hook running `factory-tools sense --hook`), `docs/profile.md`.
9. Out of scope: installing the hook in the plugin or the OpenCode export, and progress events for findings.
**Why.** Cheap deterministic checks at write time catch the mistake while the author still has the context. The hook is not installed automatically because a synchronous hook costs a process start on every write, seconds on Windows (D42), and that cost should be a choice of the member.
**Alternatives.** A hook shipped in the plugin (the Windows cost on everyone). An asynchronous hook (it cannot block). Model-judged checks (slow, costly, not repeatable).
**Revert.** Remove the `sense` command and `sense.py`, the `sensors` profile key, and the documentation sections; nothing else depends on them.

**Amendment (review round 1).** `--staged` follows the local exam-integrity rule that the exam pins: exam files together with any staged file outside `docs/`. It can differ from the CI judge, which treats exam plus `docs/` as one allowed mix, so a clean `--staged` is not a promise that CI passes. The home-path matcher also covers the Git Bash `/c/Users/<name>`, WSL `/mnt/c/Users/<name>` and escaped `C:\Users\<name>` spellings in any case, `decision-revert` needs the whole word `revert` (the status line `revertible` does not count), generic host names (`localhost`, `ubuntu`, ...) are not machine ids, `sk-ant-` and Slack `xox?-` token shapes are secrets, project sensor ids must be unique, and the hook reads stdin as UTF-8 bytes and writes with `errors="replace"`.

**Amendment 2 (#268, review round 3, decided past the round limit).**
Decides: #268 round 3
Review round 2 (the last, CHANGES at ebe9b66) found two gaps in the round 1 fixes: (1) the `errors="replace"` output setting sat in the `python -m` entry only, so the console script `factory-tools sense` still raised UnicodeEncodeError on a path the console code page cannot show; (2) the home-path matcher missed the WSL home as Windows sees it (`\\wsl.localhost\<distro>\home\<name>`, `\\wsl$\<distro>\home\<name>`, either separator). Decided: both are fixed by the manager in one code commit (the setting moves to `run_args`, which both entry points call; the Unix branch takes either separator and an optional `wsl.localhost` / `wsl$` prefix), with the round 2 BOM note (stdin decoded as `utf-8-sig`) and unit tests in `tests/unit/test_sense_round2.py`. No exam case changes. A fresh reviewer verifies the fix as round 3, re-running the round 1 and round 2 repros. The other round 2 notes (one shared secret-shape table, shared-account homes, `/cygdrive`, `/var/home`, IPv6, macOS `.local` host names, IP false positives, the usage-error exit code, `--staged` from a subfolder) move to #403; hook wiring and progress events stay in #401.

## D128 · #177: the Health row reads seven metrics from the committed facts and one `lessons` key added at commit time
in force · factory · 2026-12-05 · revertible

**Context.** #177 shows a Health tile row per repository from the retro facts committed beside each report (D108: `<date>.facts.json`, the collector's `retro-facts.json` unchanged). Six of the eight tiles have a number in the collector's output; the lesson counts (open, enforced) do not, and the #169 exam pins the collector's key set.
**Decision.**
1. The dashboard reads `<decisions folder>/retros/<date>.facts.json` per repository (with `--fixtures`, `<fixtures>/<owner>__<name>/retros/<date>.facts.json`), ordered by date. Each tile shows the newest retro's value and an arrow against the previous retro: ↑, ↓ or → for equal values; the arrow says which way the number moved, not whether that is better. With one retro the arrow's place shows an en dash. A repository with no facts has no Health row. A private repository's facts are read only with `FACTORY_PRIVATE_READ_TOKEN` (as #147) and its row shows numbers and arrows only: no link, title or issue/PR reference.
2. The values: rounds per PR = mean of `prs.items[].review_rounds`; red CI on main = `ci.red_runs_on_main / ci.runs` as a percentage; pass timeouts = `passes.timeouts`; flakes = `ci.flake_candidates`; lead time = `issues.lead_time_hours.median`; open retro actions = `previous_retro.actions_open`; lessons open and enforced = `lessons.open` and `lessons.enforced`.
3. D108 amendment: the committed facts file is the collector's output plus one key `lessons: {open, enforced}`, counted from the lessons ledger when the retro commits it. The collector stays unchanged. Writing that key is follow-up #400; until it lands, a facts file without `lessons` shows an en dash for its value and its arrow on the two lesson tiles.
**Why.** The trend must come from a number frozen at each retro; counting the ledger at page build time has no history. Adding the key at commit time keeps the #169 key set and the collector deterministic.
**Alternatives.** The dashboard counts the ledger now (no trend); the collector reads the ledger (changes the pinned #169 key set); colored "better/worse" arrows (needs a direction per metric, more to argue about, can be added later).
**Revert.** Revert the #177 squash commit; the facts files stay as committed and the extra `lessons` key is ignored by every other reader.
**Amendment (review round 1).** Three rules. Ordering: facts files are the names `<date>.facts.json` and `<date>-<n>.facts.json` only, ordered by date and then by the number as an integer (no suffix is 1, so `-10` follows `-2`); other names are ignored. Finite numbers: a value that is not finite (`NaN`, `Infinity`, `1e999`) counts as missing and never reaches `snapshot.json`. Folder: the live read takes the `retros/` folder beside the profile's `owner_files.decisions` (read from the repository's `.factory/factory.yaml`), and `docs/factory/retros` then `.factory/retros` when there is no profile or no such key. An unreadable facts file is skipped with one stderr line naming the file and the exception type.

**Amendment 2 (#177, review round 3, decided past the round limit).**
Decides: #177 round 3
Review round 2 (the last, CHANGES at 56bb11f) found that the finite-number rule held for raw values only: a computed value could still overflow (`1e308 / 0.5 * 100`, a `sum()` of two `1e308` review rounds) and write `Infinity`; an integer too big for a float (`1` and 400 zeros) raised `OverflowError` and stopped the whole build; a deeply nested facts file raised `RecursionError` and stopped it too. Decided: the general rule is "no facts file can stop the build or put a non-finite number into `snapshot.json`". The manager fixes it in one code commit: `_num` treats an `OverflowError` as missing, every computed tile value that is not finite counts as missing (value and arrow show an en dash), and `retro_facts` skips a file that raises `RecursionError` or parses to something other than an object, with one stderr line, as for an unreadable file. Unit tests in `tests/unit/test_dashboard_health_round2.py`; no exam case changes. A fresh reviewer verifies the fix as round 3, re-running the round 1 and round 2 repros. The other round 2 notes (retros folder default without `owner_files.decisions`, silent non-404 listing errors, impossible dates, the `-1` tie, the red CI denominator) move to #405.

## D129 · #269: `factory-tools plan check` checks source tags and requirement coverage offline; the design skill starts from a code map
in force · factory · 2026-12-05 · revertible

**Context.** #269 asks for designs whose claims can be checked and plans that provably cover the design, and leaves the formats open. The exam (`tests/acceptance/test_issue_269_design_plan_checks.py`) fixes them.
**Decision.**
1. Command: `factory-tools plan check [--design PATH] [--issues PATH]`. `--design` defaults to `docs/design.md`. `--issues` is a JSON file holding a list of `{number, title, body}` (the shape `gh issue list --json number,title,body` prints); the command is offline and never calls `gh`. Without `--issues` only the design's tags are checked. Exit 0 when clean, 1 with one line per gap, 2 with one line and no traceback when the design file is missing.
2. A claim is a list item (`-`, `*` or `1.`) outside fenced code; headings and prose are not claims. A tag is `[source: X]` anywhere on the line, where X is `user`, `assumption`, `README`, `code map`, `spec §<n>` or `file <path>`; anything else, an empty tag included, counts as untagged. Gap line: `<path>:<line>: untagged claim: <text>`.
3. A requirement is a list item whose text starts `R<n>:`. An issue cites requirements with one body line `Design: R1, R3`. Gap lines: `uncovered requirement R<n>`, `issue #<n> cites no design section`, `issue #<n> cites unknown requirement R<k>`. Coverage is the union of the cited ids.
4. The design skill writes a code map (`docs/code-map.md`: components, entry points, tests, build and deploy) as a numbered step before it asks questions and before it writes the design, only when the repository has code; the design cites it as `[source: code map]`. A confirm step before the finishing step lists every `assumption` and asks the user to confirm or correct them in one message; unconfirmed ones go to `.factory/DECISIONS.md` as revertible decisions. The plan skill writes the `Design:` line into every issue and runs `factory-tools plan check`.
**Why.** The issue says "cites the design section"; requirement ids are the smallest unit a check can match without parsing headings, and an id survives a renamed section. An offline JSON input keeps the check deterministic and testable; the plan skill feeds it from `gh`.
**Alternatives.** Citing section headings (fragile under renames); calling `gh` inside the check (network in a check, harder to test); a model-judged review of the design (not repeatable).
**Revert.** Revert the #269 squash commit: the `plan` command, the skill steps and the docs sections go; designs and issues written with tags and `Design:` lines stay readable as plain text.

**Amendment (review round 1).** The general rule: "the check never passes a design or plan that breaks a rule, and never ends in a traceback". So: (1) files are read as `utf-8-sig`; fenced code follows CommonMark (an opener is up to three spaces then three or more backticks or tildes, a backtick fence's info string has no backtick, a fence closes only on the same character with at least the opener's length; an unclosed fence runs to the end of the file and is reported as a gap `<path>:<line>: unclosed fence`); list items are `-`, `*`, `+`, `<n>.` and `<n>)`. (2) A design that cannot be decoded, and an issues file that cannot be read, decoded or parsed (deep nesting included), exit 2 with one line; an empty `--issues` value is a usage error (exit 2). (3) A requirement id defined twice is a gap `duplicate requirement R<n>`. (4) A citation is exactly one line `Design: R<n>(, R<n>)*` outside fenced code; any other text on a `Design:` line, or a second `Design:` line, is a gap `issue #<n> has a malformed Design line`; an issue without a number is a gap `issue without a number`. (5) The plan skill checks only the issues it created in this run (their numbers kept from the creating step, fetched with an explicit `--limit`), never every issue of the repository. (6) The design skill writes Intent as tagged list items too, and re-tags a confirmed assumption with `[source: user]`.

## D130 · #286: flaky scan readings: default branch, gate jobs, deployed SHA, one group per event, title search, quarantine age
in force · factory · 2026-12-05 · revertible

**Context.** #286 lists eight follow-ups of the #171 flaky scan. Several leave the interface open, and criterion 1 needs a read the #171 exam did not allow.
**Decision.** The scan's readings, pinned by `tests/acceptance/test_issue_286_flaky_followups.py`:
1. The default branch is read with `gh repo view <owner/name> --json defaultBranchRef` and replaces `main` in the blocking (p1) rule; a failing run of the Deploy workflow stays blocking.
2. A gate job is recognised without a profile key: a failure of job J is skipped when another job of the same run attempt failed with `completedAt` at or before J's `startedAt` (J only repeated it). Overlapping failures, a gate that fails alone and jobs without timestamps are still counted.
3. A `workflow_run` run is grouped by the commit it deployed: the first whole word of 7 to 40 hex characters in its `displayTitle`, compared as written; without one, its `headSha`.
4. A run group is (workflow, SHA, event): a `pull_request` run and a `push` run on one SHA are never read as fail-then-pass.
5. Duplicate detection lists open issues with `--search 'in:title "flaky:"'`, never a capped read of every open issue.
6. A quarantined test (profile key `flaky.quarantine` set, the open `flaky: <test>` issue body names the marker) is raised as a retro action once 2 or more complete retro reports are dated after the issue's `createdAt` day: the `--json` result has a top-level `retro_actions` list usable with `retro actions --candidates`.
7. The incident path and the JUnit (test-level) path: either outcome the exam allows; the implementer's choice is recorded in an amendment.
**Older exam changed.** `tests/acceptance/test_issue_171_flaky_scan.py::test_the_scan_reads_and_only_creates_issues`: its allowed-calls list gains the read-only `["repo", "view"]`, which criterion 1 requires; the case still refuses every write other than creating issues. No assertion is removed.
**Alternatives.** A profile ignore list for gate jobs (one more key per project, and it goes stale when jobs are renamed); reading the triggering run of a `workflow_run` Deploy (`gh run list` does not expose it, one extra call per run); counting quarantine age in days (retros are the spec's unit).
**Revert.** Revert the #286 squash commit; the #171 case's allowed list loses `repo view` with it.

**Amendment 1 (#286).** Point 7 is settled: (incident path) the scan keeps reading incident issues, skips one whose body holds `/actions/runs/<id>` of an already counted flake, and `docs/retro.md` documents the `flake` label and the `Test:` line; (JUnit) the test-level JUnit path is out of scope, declared in `docs/tools.md` and `docs/retro.md`. Revert: drop the skip and the two paragraphs, or build the JUnit path under its own issue.

**Amendment 2 (#286 review round 1).** Three rules of the first build only held for the exam's shapes, and are made general. (1) A failed job is skipped as a repeat only when it (transitively) `needs` another job that failed in the same attempt; the `needs` come from the run's workflow file at the run's head SHA, so a job that merely started after a failure (Learning Factory's `image-term` after an unrelated `manager`) is a flake again. Only when the file cannot be read or parsed is the timing rule of the first build used (the exam's fake `gh` does not serve file contents). The scan makes up to two more reads per run that needs it, and only for a run with a failed job that has another failed job beside it: `gh api repos/<repo>/actions/runs/<id>` (the `path`) and `gh api repos/<repo>/contents/<path>?ref=<sha>`, the second cached per (path, SHA) within one scan. (2) A `workflow_dispatch` run titled `Deploy <sha>` is grouped by that SHA, as a `workflow_run` Deploy is. (3) An incident's `Test:` line is skipped only when that same test already has a counted flake containing a run the incident links, not when any test does. Also: a default branch that cannot be read is no verdict (exit 4, as the docs said), instead of a silent `main`; quarantine age ignores reports dated after `--today` and counts one retro per date. Alternatives: a gate list in the profile (rejected, D130 chose no new key); the timing rule alone (hides real flakes). Revert: the #286 squash commit.

**Amendment 3 (#286 review round 3).**
Decides: #286 round 3
Round 2 (the last allowed round) found the `needs` rule mapping job names wrongly when the workflow file is read: a templated matrix `name:` matched no job, and a gate's display name matched another job's id. A job with a `name:` is matched only through it, each `${{ ... }}` in it matching any text; a job's id is its display name only when it has no `name:`; a failed job that maps to no job or to several uses the timing rule; a failed workflow read is cached too. Why a third round: the fix is the mapping inside the same rule and a fresh reviewer checks it; alternatives: merge with the gap (the issue's own gate example is counted when the file is read) or timing only (hides real flakes, round 1). Revert: the #286 squash commit.

**Amendment 4 (#286 review round 3).**
Decides: #286 round 4
Round 3 found that one unmapped or ambiguous job anywhere in the run pushed every pair back to the timing rule, so a single expression-only `name: ${{ matrix.name }}` hid the flakes amendment 2 was written to keep. The rule is per pair of failed jobs, over candidates: for a failed job A and another failed job B in the same attempt, take A's candidate jobs (the jobs A's shown name can be) and B's candidates. A is skipped as a repeat because of B only when every candidate of A (transitively) `needs` some candidate of B; A is not skipped because of B when no candidate of A needs any candidate of B; only when the candidates disagree (some need B, some do not) or B maps to no job at all is the timing rule used for that pair. A maps to no job: timing for A. A shown name may carry both a matrix suffix and a reusable-workflow suffix (`mcall (x) / inner` maps to `mcall`). Why a fourth round: the fix is the same rule applied per candidate instead of per run, and a fresh reviewer re-runs the round 1 to 3 repros (L9); alternatives: merge with the gap (an expression-only job name, common in matrix workflows, hides every flake of that run) or timing only (round 1). Revert: the #286 squash commit.

**Amendment 5 (#286 review round 4).**
Decides: #286 round 5
Round 4 found amendment 4 one-sided: it checked only A's candidates for disagreement, and "some candidate of B" was enough to skip A, so an ambiguous B settled the doubt as a skip and hid a real flake (a `test` failing alone, beside a `build (arm)` that may be the plain `build` or a `build-x` that needs `test`). The rule is symmetric over both sides: A is a repeat of B when every candidate of A needs every candidate of B; not a repeat when no candidate of A needs any candidate of B; any other mix, or either side mapping to no job, uses the timing rule for that pair. `docs/tools.md` states this rule and the combined suffix. Why a fifth round: the fix is one line inside the same rule, the fix commit and this entry are pushed together (one CI round, the fifth and last allowed), and a fresh reviewer re-runs the round 1 to 4 repros; alternatives: merge with the gap (a regression against round 3 for that shape) or timing only (round 1). Revert: the #286 squash commit.

**Amendment 6 (#286 review round 5).**
Decides: #286 round 6
Round 5 approved the amendment 5 fix on every earlier input and found one more gap, present since round 2 (541804b and 585de36 answer the same): the `needs` come only from the caller's file, so two inner jobs of one called workflow (the `exam`/`gate` pair of `junit-gate.yml`, called as `acceptance` or `manager-exam`) are both counted, two `flaky:` issues for one flake. Decision: this PR merges with that gap, which goes to **#417** (p1, `Depends on #286`). Why: the CI round limit is reached (round 5 of 5 at 3472a60, the gate holds a sixth), and a rebuilt replacement PR would hold on its first past-limit verdict (#393); the gap errs on the visible side (an extra issue a human closes as a repeat, never a lost flake), while everything else #286 brings (default branch, deployed SHA, event groups, title search, quarantine age, the needs rule for single-file workflows) is approved. A fresh reviewer round 6 checks that this entry and #417 describe the gap exactly and that nothing else blocks. Alternatives: a sixth code round (over the limit), timing only for every ` / ` job here (a code change, same limit). Revert: the #286 squash commit; #417 removes the gap.

## D131 · #294: the decisions path comes from the base profile; `--decisions` only names the file the D-entries are read from; each commit is fetched and classified once
in force · factory · 2026-12-06 · revertible

**Context.** #294 (follow-ups of #291 and D98) and its two 2026-12-03 comments: the gate's decisions path was hard-coded to `docs/factory/DECISIONS.md` and the `--decisions` value was used both as the file read for D-entries and as the repository path a decisions-only commit must touch, so `--decisions ../other-worktree/...` (the way lesson L11 suggests) made every decisions-only commit count as code (the #326 case). Review round 1 of #418 found that split missing, two spellings of the path in two classifiers, and an exam decoy that did not test "base, not head". The rebuilt branch is `f/294-gate-d98-followups-3`, cut from main (exam commits first, L1), replacing #418.
**Decision.**
1. Two separate things. The **repository path** of the decisions file is the base branch's profile `owner_files.decisions` (read at `baseRefName`, never at the head, so a PR cannot point the gate at a file it controls), normalised once to a repository-relative POSIX path (`./` and backslashes removed); without a profile, or with one that cannot be read, it is `docs/factory/DECISIONS.md`. The **file read for D-entries** is `--decisions` when given (any path, inside or outside the repository), else the repository path in the current checkout. This amends D38 (its "default `docs/factory/DECISIONS.md`" now means "the base profile's path, `docs/factory/DECISIONS.md` without one") and D89 amendment 1 (coverage compares against the repository path, not the `--decisions` value as given).
2. Each commit of the PR is fetched once per gate run and classified once (its names with `previous_filename`, exam-only, decisions-only); both the coverage walk (D98) and the CI-round count (D89) use that one result. A read error is cached as an error and raised again, never as "no files".
3. Readings of D98 that the exam pins: a rename into the decisions file is not decisions-only (the old name counts); an empty commit is not decisions-only and is not covered; a same-base re-approval counts only when its verdicts sit at commits in the PR's list in posting order; a merge commit, a commit whose parent is not the commit before it in the list, and a commit answer with no `parents` key are never decisions-only and stop the walk.
4. Which verdict counts for the head (2026-12-03 comment, item 4): the most recently posted verdict at any covered commit, as today. A later APPROVE at an ancestor after an earlier CHANGES at a decisions-only head therefore wins; a reviewer posting later saw the head too, and a CHANGES that should stand is posted again. Kept, not changed.
5. Loosened older exam cases (required by the 2026-12-03 owner comment on #294, the #326 case): in `tests/acceptance/test_issue_245_gate_ci_rounds_followups.py`, `test_item3_a_path_outside_the_repository_matches_no_file_so_the_commit_is_a_round`, `test_item3_a_sibling_directory_sharing_the_root_prefix_matches_no_file` and `test_item3_a_relative_path_that_leaves_the_repository_matches_no_file` expected an outside `--decisions` to make a decisions-only push a CI round; now an outside `--decisions` is only the file read and the push touching the profile's (or default) path is not a round. Each keeps its control half: a push that touches any other file is still a round. `test_item3_counter_another_file_is_not_the_decisions_file` (an inside `--decisions ./docs/other.md`) is unchanged: an inside value is not the repository path either, the profile's is.
**Why.** The repository path is a fact of the project (its profile), the `--decisions` file is a fact of where the manager runs; mixing them broke the rule exactly where L11 sends the manager. One classifier cannot disagree with itself.
**Alternatives.** Keep one string and require `--decisions` inside the repository (breaks L11's way of running the gate from factory main); read the profile at the head (a PR could redirect the gate); prefer the verdict at the newest covered commit (stricter, but a behaviour change no case asked for).
**Revert.** Revert the #294 squash commit: the gate goes back to the hard-coded path and the shared string.

## D132 · #301: live steps fail closed on the visibility answer; older progress exams get a fake `gh` that answers PUBLIC
in force · factory · 2026-12-06 · revertible

**Context.** #301 makes live step events (`progress.redact_private`, the crew redaction) take privacy from the same build-time visibility answer as `snapshot.json` (`gh repo view --json visibility`), asked once per name, failing closed. The first code (777c778) passes the #301 exam, but 36 older progress exam cases turn red (`test_issue_13_progress.py`, `ported/test_factory_progress.py`, `ported/test_issue_51_live_view.py`, one case each in the #147, #213 and #248 exams): they render with no fake `gh`, so with no answer every repository is private and the public text they assert on is redacted. Even with a real token one still fails: `acme/widgets` does not exist.
**Decision.**
1. Criterion 2 (a failed answer redacts) stands. Nothing falls back to the repositories list when the answer is missing; a missing answer is a failed answer.
2. The older exams keep every assertion as strict as it is. The exam-writer adds, in an exam-only commit, a fake `gh` (the #164 `sitecustomize` / PATH mechanism the #164 exam already uses) that answers `PUBLIC` for the repositories each of those exams lists, and names every touched case in the commit message. This is additive: no assertion is removed or weakened.
3. The unit tests fake `gh` too; no unit test calls the real `gh`.
**Why.** Fail closed is the point of the issue (a private repository must never leak through an unanswered question); the older exams were written before the answer existed and assumed "listed public" meant public, so they need the answer they implicitly assumed, not a looser rule.
**Alternatives.** Fall back to the repositories list when `gh` is missing (fails open, the leak #301 closes); skip the check when no token is set (the same leak on every runner without a token); loosen the 36 cases (weaker exams for no gain).
**Revert.** Revert the #301 squash commit: live steps go back to the repositories list alone and the fake `gh` in the older exams becomes unused.

## D133 · #417: inner jobs of a called workflow are a repeat only within one call instance, through the called file's `needs` at the `uses:` pin, recursively, else timing
in force · factory · 2026-12-06 · revertible

**Context.** #417 (from D130 amendment 6). PR #419 round 1 (CHANGES at 830d906) found that the first fix collapses inner jobs of different matrix instances of one calling job (`acceptance (3.11) / exam` vs `acceptance (3.12) / gate`), losing a real flake, and stops one level down for nested reusable workflows, where a readable file then answers worse than timing.
**Decision.** The general rule: two failed jobs are a repeat exactly when one needs the other, judged at the deepest level where both still share one call instance.
1. Two failed jobs are compared through a called workflow only when their shown names share the same call-instance prefix (the calling job's shown name, matrix values included, up to its ` / `). Different instances, or different calling jobs, are never a repeat. Strip the prefix the calling job's shown name matched, not the first ` / ` (a `name:` containing ` / ` stays intact).
2. Within one call instance, the called file's `needs` decide. When both inner names map to the same single inner job that itself has `uses:`, recurse into that file the same way. A local `./` path is read in the repository and at the ref of the file that names it (the scanned repository at the run's head SHA at the top level; inside a remote file, that repository at that file's ref). A remote `owner/repo/path@ref` is read in that repository at that ref (the pin GitHub ran), as of the scan; a mutable ref may have moved since, which docs/tools.md says.
3. Anything that cannot be decided (file unreadable, an inner name mapping to nothing or to several jobs, a malformed `uses:` without owner/repo/path, a non-string `uses:`) falls back to timing, never to "not a repeat" and never a crash. The ref is URL-encoded in the contents call.
4. Each file is read at most once per (repository, path, ref) per scan.
**Why.** An unreadable file already yields timing; a readable one must never give a worse answer. A lost flake is the side D130 amendment 6 rules out, so anything unsure errs to timing or to counting both.
**Alternatives.** Timing only for every ` / ` pair (simpler, but ignores a readable `needs`, and the #417 exam's needs-beats-timing case asks for it); read local called files at the caller's ref only (wrong inside a remote file).
**Revert.** Revert the #417 squash commit; the scan goes back to D130 amendment 6 (both inner jobs count).
