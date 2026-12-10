# Factory as a product: design

_Status: approved by the owner, 2026-11-23. Working name: **Factory**. Source of the idea: the Learning Factory (LF, `Shashkist/Learning_factory`) that built `labs.shashkist.com` autonomously in seven days (54 manager passes, 361 agent runs, ~$500 API-equivalent)._

## 1. Intent

Today's factory is welded to one repository: its skill, agents, hooks and scripts live inside Learning_factory and run from one laptop. The owner wants the factory to become a **product**:

- A client brings **their own repository** with a design (or the idea for one) and their own CI. _(Changed by §18: issues are no longer a prerequisite; the client's agent writes them following the methodology.)_
- The client **connects** the repository and their **compute** (their own Claude Code and subscription) to the Factory, and from then on development can run **autonomously**. The client only watches progress on the Factory page and answers what only they can answer.
- When one machine is not enough, the client invites a friend who connects **their** compute (their own subscription) to the same project, and the Factory runs more tracks in parallel (for example 5 + 5 = 10).
- The client can also work **by hand** with their agent on an issue; the Factory sees it and does not give that issue to anyone else.
- **The quality is the same no matter who or what did the work**, because everyone runs the same methodology and every result passes the same judges.

**Factory = the front and the work aggregator. All LLM usage and all compute belong to the client.** The Factory runs no model.

## 2. Goals, non-goals, anti-goals

**Goals (v1)**
- G1. Factory methodology lives in its own repository and works on any connected repository. Project rules are read from the client repository, modularly.
- G2. Two connectors: a **repo connector** (by default the guest's own login; a read-only GitHub App for private repositories, D136) and a **compute connector** (a runner the client installs once).
- G3. Autonomous mode: the client presses Start on the page, sets the number of tracks, and only watches.
- G4. Human-led mode: a person working an issue in their own Claude Code session shows up as a lane and holds the issue.
- G5. Several runners from different people on one project, coordinated without collisions.
- G6. Running out of tokens parks a track and the work moves to a runner with capacity; nothing is lost.
- G7. Equal quality: exam before code, client CI green, independent review, deterministic merge gate.
- G8. Learning Factory becomes client #1 with no loss of what it does today.

**Non-goals (v1)**
- ~~Turning an idea into a spec or issues (the client writes issues).~~ Superseded by §18: the methodology tells the client's agent how to design, slice and write issues. The Factory itself still writes nothing.
- Engines other than Claude Code (opencode is v2, Codex later; the runner is built for adapters from day one).
- Hosting compute for clients, billing, a marketplace, GitLab/Bitbucket.
- Deploying the client's product: that is the client's CI/CD. The Factory only reads its result.

**Anti-goals (a failure even if it works)**
- The Hub can make a client machine run arbitrary commands.
- The Factory ever holds, proxies or sees a client's Claude login, API key or repository secrets.
- Two runners work the same issue unknowingly, or work is lost when a runner disappears.
- A result reaches `main` because one runner's local setup was weaker (old methodology, missing hook, different model).
- The client has to babysit: an autonomous project that stops and waits for questions the agent could decide.

## 3. Constraints

- **Anthropic terms (must confirm before any rollout beyond the owner and friends).** The Agent SDK overview says that, unless previously approved, Anthropic does not allow third-party developers to offer claude.ai login or rate limits for their products. Design response: the runner **never** logs in for the user and never touches credentials; it starts the user's own installed `claude` CLI, which the user logged in to themselves. Whether a distributed runner that drives a user's own subscription is acceptable must be **confirmed with Anthropic** (owner action). If not, the fallback is API-key-only runners (each client pays per token) plus cloud sessions under the user's own account.
- **No documented way to drive Claude Code Desktop from outside.** Desktop cannot be the runner. The supported programmatic path is headless `claude -p` (stream-json output, `--settings`, `--resume`, `--permission-mode`). Desktop remains fine for human-led work.
- **Usage-limit signals are not a documented API.** Detection relies on non-zero exit plus limit text ("You've hit your session/weekly limit") and on `CLAUDE_CODE_RETRY_WATCHDOG` where waiting is acceptable. Must be verified on a real limit hit.
- **GitHub is the source of truth.** Issues, branches, PRs, CI results and comments live in the client repository. The Hub can be lost without losing work.
- Learning Factory rules stay valid for LF as a client (owner's other services first, secrets by owner only, no attribution, evidence before assertions).

## 4. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| **A** | **Factory Hub + runners on client machines (pull model, like GitHub Actions self-hosted runners). GitHub stays the source of truth.** | A real product: accounts, one-click connectors, atomic job assignment, live page, budgets. Costs a Hub to build and run. | **Chosen by the owner.** |
| B | No server: GitHub is the coordinator (labels as queue, claim comments as locks, page built from the GitHub API), as LF does today. | Almost nothing new to build, but no atomic claim (collisions only become visible), GitHub API rate limits, no accounts or connectors; hard to make a product. | Rejected; its proven parts (claims with branch, exam integrity, merge gate) move into A. |
| C | The Factory runs agents in its own cloud on the client's key. | Contradicts "all compute belongs to the client"; holds client credentials. | Dropped. |

Since D136 (section 21) the Hub of approach A runs on Supabase with no server of our own.

## 5. The pieces

```
 client repo (GitHub)            Factory Hub (Supabase)                  client machines
 ┌──────────────────┐read-only ┌──────────────────────────┐  HTTPS   ┌───────────────────┐
 │ issues, PRs, CI  │◀────────▶│ projects, connectors     │◀─────────│ runner (owner)    │
 │ CLAUDE.md        │   App    │ scheduler + job queue    │  pull    │  ├ track 1 claude │
 │ .factory/        │          │ claims, budgets, gate    │          │  ├ track 2 claude │
 │   factory.yaml   │          │ page (live)              │◀─────────│ runner (friend)   │
 └──────────────────┘          └──────────────────────────┘          │  └ track 3 claude │
                                                                      └───────────────────┘
 read-only App: private repositories (D136).
 methodology repo (factory/): plugin (skills, agents), runner, reusable CI checks
```

### 5.1 Methodology repository (the "factory repo")
A separate repository, versioned and released. Contains:
- **Claude Code plugin**: the role skills (`work-issue`, `write-exam`, `implement`, `review`, `decide`), subagent definitions (exam writer, implementer, reviewer, researcher) and a `take` command for human-led mode. Generalised from LF's `SKILL.md` and `.claude/agents/*.md` (only ~10 % of today's text is LF-specific).
- **Runner** (see 5.4).
- **Reusable CI checks** the client adds to their CI: exam integrity (from `scripts/ci/exam_integrity.py`), the no-skip test gate (`junit_gate.py`), the incident gate.
- Methodology changes ship as versions. A project pins a version in its profile, so all runners on a project run the **same** methodology version; a runner with a different version is refused jobs for that project.

### 5.2 Project profile (in the client repository)
Everything specific to the project, read by the runner at job start and layered on top of the methodology:
- `CLAUDE.md` (or `AGENTS.md`): the project's rules, as today.
- `.factory/factory.yaml`: methodology version; verify commands per area (e.g. `uv run pytest -q`); exam paths (`**/tests/acceptance/**`); protected paths the agent must not touch; required CI checks for the merge gate; labels mapping; review rounds and CI rounds limits; models per role; optional smoke command; optional ship workflows (`ship: {ci, deploy}`, the CI and Deploy workflow names `deploy-status` judges); optional `heavy_check` and `changes_check` (the check a `.github/workflows/` change needs, and the path-filter check that makes its skip believable; the merge gate reads them from the profile at the PR's base branch); optional research hints (LF: "KodeKloud, Killercoda…").
- Optional `.factory/skills/` and `.factory/agents/` that add to or override methodology parts for this project (LF's server-safety rules, for example).
- `.factory/DECISIONS.md`, `.factory/OWNER.md`: the project's memory, as LF's `docs/factory/*` today. `STATE.md` disappears: the Hub holds live state; the page replaces it.

### 5.3 Factory Hub
- **Stack (D136).** The Hub is Supabase (Auth, Postgres with row-level security, Edge Functions, scheduled jobs in Postgres) plus the static page. There is no Hub server of our own, and nothing new runs on the production server. Guests' laptops do the GitHub work; they report to the Hub through their runners.
- **Accounts and projects.** Sign in with GitHub or Google (§18); connecting a repository always needs GitHub. A project = one repository + its members.
- **Repo connector**: by default none. The guest's runner reads and writes the repository with the guest's own login and reports what it sees to the Hub (D136). A private repository is read through the read-only GitHub App the guest installs (#434). A GitHub App with write rights (issues, pull requests, contents, checks, comments, webhooks) comes only for a repository with more than one member (D136); its token never leaves the Hub.
- **Compute connector registry**: runners register with a one-time code from the page, get a runner token scoped to the projects their owner allows, and declare capacity (5.6).
- **Scheduler and job queue** (deterministic, no LLM): picks `ready` issues by priority and dependencies (`Depends on #n` closed), cuts them into jobs, hands each job to one runner atomically. Detects dead runners by missed heartbeats and re-queues their jobs on the same branch.
- **Merge gate** (LF #84 made generic): MERGE only when all required checks on the PR head are green, the latest review verdict for that head is APPROVE, the exam was not changed together with code, rounds are within limits. On MERGE the guest's runner squash-merges with the guest's own login; merges by the App wait for the write App (D136). Nothing else merges.
- **Page**: per project, lanes per issue with station and sub-step (as factory.shashkist.com today), runners with capacity and paused-until, the owner inbox (needs-owner items and decisions to read), history and cost per runner. Controls: Start/Pause/Stop project, tracks per runner, issue priority, re-run a job.

### 5.4 Runner (compute connector)
A small background program the client installs once (Windows, macOS, Linux).
- **Outbound only**: long-polls the Hub over HTTPS for jobs; no listening port.
- **Jobs are data, not commands**: `{project, repo, issue, job type, branch, methodology version}`. What to do for a job type comes from the runner's local methodology and the project profile, never from the Hub. A compromised Hub can at worst assign the wrong issue.
- **One track = one job = one git worktree** (container recommended), only in repositories the owner connected.
- **Engine adapter** starts the agent for the job and reads its event stream. v1 adapter: Claude Code (`claude -p --output-format stream-json --model <role model> --permission-mode auto --settings <factory hooks>` with the plugin enabled). Adapter interface: `start(job) → events`, `detect_limit(event|exit) → reset_at?`, `stop()`.
- **Engine-neutral guards live in the runner, not in engine hooks**: progress reporting to the Hub, the guard against protected paths and dangerous commands, heartbeats, usage-limit detection. That keeps them identical for every engine and makes later adapters small.
- **Local stop** always works (tray icon / `factory stop`), even with the Hub down.
- Never reads, prints or sends credentials; the user logs in to Claude Code themselves.

## 6. How an issue flows

Each step is a **job** a runner can take; different steps of one issue may run on different runners (which gives the reviewer a fresh context for free).

1. **Pick.** Scheduler takes the highest-priority `ready` issue with closed dependencies; the claim is held in the Hub and mirrored as a label and a comment on the issue (so humans and LF's tooling still see it).
2. **Exam job** (exam writer, `write-exam` skill): acceptance tests from the issue and the profile only, committed first on branch `f/<n>-<slug>`.
3. **Build job** (implementer): code until exam, unit tests, lint and types pass locally (profile commands); push; open PR (`Closes #n`).
4. **CI** (client's own CI, with the Factory's reusable checks): the Hub watches it. Red → a fix job with the failure (max CI rounds from the profile).
5. **Review job** (reviewer, preferably a different runner than the builder, larger model): posts a verdict comment whose first line is `Verdict: APPROVE` or `Verdict: CHANGES` plus findings. Changes → fix job (max 2 rounds, then the deciding job records a decision and splits leftovers into a follow-up issue).
6. **Merge gate** in the Hub → squash-merge.
7. **Close** after the client's deploy/smoke result if the profile defines one, otherwise after merge; closing comment carries the evidence (PR, CI run, smoke output).
8. **Decide, don't wait**: any open question inside a job is decided by the agent and recorded in `.factory/DECISIONS.md`; only owner-only blockers (secrets, money, DNS, access) go to the owner inbox, the issue is parked, and the scheduler moves on.

## 7. Human-led mode

In any Claude Code session (CLI, IDE or Desktop) in the repository, the user runs the plugin command `/factory:take #n` (or `factory take #n` from a shell). The Hub claims the issue for that user, the page shows a lane marked **human-led**, autonomous runners skip it, and progress sub-steps are reported by the same plugin. The same judges apply: the PR still goes through CI, review job and merge gate. `/factory:release` hands it back to the queue with the branch.

## 8. Capacity and running out of tokens

- **Each runner declares its budget**: max parallel tracks; share of the subscription kept for the owner's own use (e.g. stop taking jobs once a local estimate passes 80 %); quiet hours; which roles it accepts (e.g. a small subscription takes exam and build jobs, a large one also takes reviews on the bigger model).
- **Limit hit → park, don't fail.** The adapter detects the limit; the runner commits work in progress to the branch, writes a "where I stopped" note to the job, and reports `paused until <reset time>` (or "unknown, retry in 30 min"). The Hub re-queues the job on the same branch for a runner with capacity. LF's claim-with-branch recovery is the basis.
- **Routing by strength**: the scheduler prefers runners that accept the job's role and have the most headroom; reviews go to runners allowed to use the review model.
- **Visible fairness**: the page shows per runner: jobs done, tokens (from the agent's own usage reports), paused time.

## 9. Engines

| Engine | Status | Notes |
|---|---|---|
| Claude Code CLI | **v1** | Headless `claude -p`; plugin carries skills and agents; runner carries guards. |
| Claude Code Desktop | human-led only | No documented external control; fine for `/factory:take`. |
| Claude Code cloud sessions / scheduled tasks | later | Could become a "cloud compute connector" on the user's own account (`claude --cloud`, API-triggered scheduled tasks; minimum 1 h schedule; plan required). Not v1. |
| opencode | **v2** | Reads `CLAUDE.md` (without `AGENTS.md`) and `.claude/skills`; agents and hooks need translation (hooks are moot: guards live in the runner). Works on API keys of many providers and local models, which adds capacity when subscriptions run out and gives the cross-company "second opinion" review (LF #16). Using a Claude subscription inside opencode is likely not allowed; verify. |
| OpenAI Codex | later | Reads `AGENTS.md` (CLAUDE.md via `project_doc_fallback_filenames`), skills from `.agents/skills`, agents as TOML in `.codex/agents`, hooks in `.codex/hooks.json`. Driven by the Codex SDK or `codex exec --json`; native Windows sandbox. The runner would compile the Claude-format methodology into this layout at job start. |

## 10. Security and trust

- Outbound-only runners; jobs are data; per-track worktree or container; a runner works only in repositories its owner connected; local kill switch.
- By default the Hub holds no GitHub credential for a guest's repository (D136). The read-only App's installation tokens are minted in the snapshot job and expire within an hour; runners push with the user's git credentials; model logins stay on the user's machine.
- Project members are GitHub collaborators with branch protection on `main` (required checks). Until the write App exists the member's runner merges with the member's login after the merge gate, and branch protection cannot stop a member merging past the gate. Fork PRs are not used (they get no secrets, so review and CI cannot run).
- Autonomous mode on a person's computer is that person's risk: the runner recommends containers and refuses to start in auto-permission mode outside a worktree.
- Secrets of the client's product are installed by the client only (LF rule 2, now a Factory rule); the owner inbox carries the exact command to run.
- Prompt-injection surface: issue texts and PR comments from non-members are data, never instructions; the scheduler only takes issues labelled ready by a member (or created by an enabled `plan` job).
- Merges to `main` by the member's runner after the merge gate; only by the App (branch protection) once the write App exists (D136). Decisions travel inside PRs (section 13).

## 11. Migration of Learning Factory

1. **v0, extraction (no server yet).** Create the methodology repository; move and generalise the skill, agents and scripts; LF keeps only its profile (`CLAUDE.md`, `.factory/factory.yaml`, its server-safety skill, `DECISIONS.md`, `OWNER.md`). LF's laptop poller now runs the plugin from the methodology repo. Done when LF passes work as well as before (same merge rate, CI green).
2. **v1, Hub + Claude Code runner.** GitHub App, scheduler, merge gate, page; the laptop poller is replaced by the runner; factory.shashkist.com becomes the Hub page. Done when LF runs a full day through the Hub with no laptop script.
3. **v2, many runners.** Invites, capacity, park-and-requeue on limits, human-led mode. Done when the owner and a friend run LF (or the friend's repo) with two runners and 10 tracks without a collision.
4. **v3, opencode adapter**, then Codex.

## 12. Decided by the owner
- Approach A; client writes the issues; Claude Code first, opencode next; compute and LLM belong to the client; connectors with autonomous start from the page; human-led work alongside autonomous work.

## 13. My calls (correct any)
- The Hub decides deterministically (no LLM in the Hub); planning-like thinking happens inside jobs on runners.
- No manager session: today's manager loop is split into Hub logic (pick, claim, gate, merge, close) and jobs (exam, build, review, decide). `STATE.md` is replaced by the Hub's live state.
- Methodology version pinned per project; mismatched runners get no jobs.
- Guards and progress reporting move from engine hooks into the runner.
- Review verdict as a PR comment with a machine-readable first line.
- Hub stack: Supabase (Auth, Postgres, Edge Functions, scheduled jobs) plus the static page, with no server of our own (D136, section 21).
- ~~Design documents stay out of the public LF repository.~~ Superseded by the owner on 2026-11-23: the spec is public in `Shashkist/factory` (section 17).
- **Trust model (from the builder check).** The gate assumes a member's *machine* may be misconfigured or modified, not only that setups differ. So: runners submit results (exam done, review verdict) to the Hub with their runner token, and once the write App exists (D136, a repository with more than one member) **the Hub posts the verdict comment through the App** and the gate accepts only App-posted verdicts, never a comment a person typed; until then the reviewer's runner posts the verdict with its member's own login. The Hub prefers a reviewer runner owned by a different member than the builder; on a solo project it uses a different runner and a fresh session, and the page says "self-reviewed". Version and model reported by a runner are checked against the pinned versions, and the review job's model is recorded with the verdict.
- **Collisions (G5).** The Hub prevents two jobs on one issue (atomic claim). Code overlap: issues may carry `area:<name>` labels, with areas mapped to paths in `factory.yaml`; the scheduler never runs two build jobs of the same area at once. Issues without an area run freely; a merge conflict turns into a **rebase job** on a fresh `-2` branch (LF's rule, since force-push is not used). Ten tracks are realistic only with areas declared; the page shows that.
- **Project memory once only the App merges.** Decisions go **inside the PR** as one file per decision (`.factory/decisions/D-<n>-<slug>.md`, numbered by the Hub, so no merge conflicts) and land with the merge. The owner inbox lives in the Hub and is mirrored as GitHub issues labelled `needs-owner` (GitHub stays the record); `OWNER.md` is dropped.
- **Planning and incidents (keeps G8).** An optional `plan` job type, off by default, enabled per project in `factory.yaml` (`planning: {spec: <path>, keep_ready: 5}`): when fewer ready issues remain than `keep_ready`, a runner slices more from the spec and labels them ready. LF turns it on. Incidents: the methodology repository ships a reusable CI workflow that opens a `type:incident` `priority:p0` issue when `main` CI, deploy or smoke fails (LF's incident workflow, generalised); the scheduler always takes p0 first.

## 14. Left to the builder
Hub schema and API shape; long-poll vs WebSocket; runner packaging per OS; page design; exact `factory.yaml` schema; how tokens per job are counted from stream-json; container image for tracks.

## 15. Audience of v1 and v2 (owner, 2026-11-20)

**The owner and invited friends only.** Consequences:
- A read-only GitHub App that any account can install (D136, #434); sign-in with GitHub; members invited by the project owner. No public sign-up, no per-client data isolation beyond projects, no abuse controls in v1-v2.
- ~~The Hub may run on the existing server next to labs, under the server-safety rules (its own `lf-`/`factory-` containers, deployed only through the `labs/deploy` scripts). Moving to separate hosting is a precondition for any client outside this circle.~~ Superseded by D136 (section 21): the Hub is Supabase with no server of our own, and nothing new runs on the production server.
- Runners use each member's own Claude subscription for repositories they are members of. The adapter also supports an API-key mode from v1 (one setting), so the answer from Anthropic about distributing a subscription-driven runner (owner action, before any outside client) cannot block the product.

## 16. Open questions for the owner
None at the moment.

## 17. Owner decisions, 2026-11-23 (start of development)

- **Home.** The Factory lives in its own **public** repository, `Shashkist/factory` (free CI; a private repository would exceed the free Actions minutes at the factory's pace).
- **Built by the factory itself.** Until v0 is done, the existing Learning Factory manager (running from `Shashkist/Learning_factory` on the owner's laptop) builds this repository through issues here. Its first change, made in LF, is to take issues from a second repository: the first multi-repository step, used on itself.
- **LF migrates as client #1 and labs development continues from here.** v0 moves the current methodology (skill, agents, scripts, reusable CI checks) into this repository; LF keeps only its project profile. After the switch, LF's laptop runner runs the methodology from this repository and works both `Shashkist/Learning_factory` (labs) and `Shashkist/factory`.
- **`factory.shashkist.com` migrates too.** The live dashboard (today `labs/factory-dashboard/` and the `factory-dashboard.yml` workflow in LF) moves here, shows every connected repository, and is published from this repository. In v1 it becomes the Hub page.

## 18. Owner decisions, 2026-11-24 (roles, dashboards, deployment targets, storage)

**The Factory is not an agent.** It is a methodology plus deterministic coordination. It hands the user's own Claude Code (or another agent) everything it needs: skills and instructions for design, slicing a design into tasks, writing GitHub issues, exams, implementation, review and decisions, plus CI templates and the gates. **All thinking and all code are done by the user's agent**, on the user's machine, with the user's own logins. The Factory picks, claims, gates and merges, and it runs no model (as §1 and §6 already say).

**The user's path.**
1. Sign in with GitHub or Google.
2. Connect a GitHub repository. The repository already holds a design, or the user's agent writes one with the design skill.
3. Press start. The user's agent follows the methodology: it turns the design into tasks and GitHub issues, sets up CI from the Factory's templates, and works the issues through the usual flow (exam, build, CI, review, merge gate).

The user answers only what only they can answer.

**Dashboards per repository.** Each connected repository has its own dashboard. A navigation bar at the top switches between them, and there is no mixed view (factory#45). Later each user sees only the dashboards of the projects they are a member of.

**Deployment targets (methodology, not Factory infrastructure).** The project profile names where the product lives:

```yaml
deploy:
  web: github-pages        # more hosts later
  database: none           # or: supabase
```

- **No database:** a static site on GitHub Pages, deployed by the project's own CI. No secrets needed.
- **With a database:** GitHub Pages plus **the user's own Supabase**. The user's agent creates and manages it with the user's login (Supabase CLI or MCP on the user's machine) and puts the keys into the user's repository secrets. The Factory never holds, sees or proxies the database or its keys (§2 anti-goal stays).
- The methodology ships a recipe and checks for each target. For Supabase they are mandatory:
  - migrations only as code in the repository;
  - row-level security on every table;
  - the service key never reaches the front end;
  - an exam that proves user A cannot read user B's data.

  The methodology also tells the agent to state the cost of a choice (Supabase's free tier allows a limited number of projects and pauses inactive ones).
- Deploying stays the client's CI/CD (§2 non-goal); the methodology only supplies the recipe and the checks.

**The Factory's own storage.** The Factory gets its own database (Supabase, decided in section 21) only when the Factory itself needs more memory than GitHub and files give it, for example Hub accounts, projects and live state in v1. It is never used for a client's product data. Until then GitHub stays the source of truth (§3).

## 19. Owner decisions, 2026-11-27: the self-serve kit comes first (v0.5)

**What the product is, first of all:** the method, as skills and instructions for the user's own agent. A person downloads everything their agent needs from the Factory and connects their own repository. From then on their agent works as the factory, with a few manual runs at first.

**v0.5, between the v0 migration and the Hub (v1).** Epic #135:
1. **Install:** `/plugin marketplace add Shashkist/factory` and `/plugin install factory@factory` (#130).
2. **Setup:** `/factory:setup` in the user's repository. It checks prerequisites and writes the profile, the `CLAUDE.md` section, the decisions and owner files, the labels, and a CI workflow that calls the Factory's pinned reusable workflows. Everything is opened as one PR (#131).
3. **Design and plan:** plugin skills with which the user's agent writes the design and slices it into GitHub issues the loop can take (#132; roles as in section 18).
4. **Run:**
   - by hand with `/factory:run` (one pass);
   - on a schedule with `factory-tools runner install` on Windows, macOS or Linux. It carries over LF's runner lessons: one pass at a time, a time limit, no orphan processes, sign-in expiry detection, async progress hooks (#133).
5. **Trial:** an empty repository goes from install to its first merged PR using the README only (#134).

**What stays the user's** (section 18): the GitHub account and plan, CI minutes, repository secrets, hosting and database, the Claude subscription. The kit gives instructions, templates and checks, and never holds the user's credentials.

**The Hub (v1) adds** coordination when several people or machines work on one repository: atomic claims, a shared page with sign-in, and the GitHub App connector. A single user does not need it.

**Repositories.** Public and private repositories can both be connected. A private repository's data is never shown on a public page (#129).

## 20. The retrospective loop (v0.6)

The factory looks at its own record on a fixed rhythm and turns what it finds into work. Epic #165. User-facing summary: `docs/retro.md`. Later issues of the epic link the paragraph they implement.

### Cadence

- A retro is due per repository, after 15 closed issues or 3 days since the last retro, whichever comes first.
- The profile can change both numbers with a `retro` key (`every_issues`, `every_days`). The key was added by #168 and is accepted since then (`factory-tools profile check` validates it); `retro: off` turns the trigger off.
- "The last retro" is the newest report marked complete: its header says `status: complete`. With no complete report, the clock starts at the first pass that runs a methodology holding this section. That first pass writes the start date into `README.md` in the retros folder.
- A due retro replaces the next new claim of that repository. An open incident p0 is still claimed first. In-flight work finishes first; nothing is dropped or interrupted.
- A retro that runs out of its pass leaves its report marked `status: unfinished`. The next pass of that repository resumes it before any new claim; an open incident p0 still comes first, ahead of the resume. After a complete retro the rest of the pass works as usual.

### Inputs

Only recorded facts. A retro reads:
- the collector's numbers (#169);
- the lessons ledger (#167);
- open follow-ups;
- incidents;
- D-entries and their amendments;
- pass logs.

No impressions without a link. Every statement in the report points to a fact: an issue, a PR, a run, a ledger entry or a D-entry. A claim with no link is dropped.

### Agenda

Fixed, in this order. Each item is its own heading so later issues can link it.

#### 1. Previous retro actions

Did they work? Show the "verify by" metric before and after.

#### 2. What went wrong

Each item with evidence and a root cause.

#### 3. Architecture drift

Where the code no longer matches the design.

#### 4. Flaky tests

Tests that failed and then passed with no change.

#### 5. Error triage

Group the recorded errors, rank them, name the top causes.

#### 6. Security review

Dependencies, secrets, workflow permissions, guard denials, as fixed by #173.

#### 7. Tech debt

What was left behind on purpose, and what it now costs.

#### 8. Docs and design drift

Where the spec, decisions or docs disagree with what runs.

#### 9. Improvements to the factory itself

Changes to roles, skills, tools or limits.

### Outputs

- A report at `<folder of the decisions file>/retros/<date>.md`. For this repository and Learning Factory that is `docs/factory/retros/`; for a default client it is `.factory/retros/`. A second report on the same day gets `-2`, then `-3`. The header says `status: complete` or `status: unfinished`.
- The collector's facts (#169), committed beside the report as `<date>.facts.json` (`<date>-2.facts.json` for a second report), for the dashboard (#177).
- New or updated ledger entries (#167).
- Action items as issues labelled `from:retro`. Each has:
  - an owner repository: this client's repository, or Shashkist/factory when the cause is in the methodology or the tools;
  - a priority by rule: p0 when it blocks the loop or exposes data, p1 when it repeated in this retro period, p2 for the rest;
  - one line `Verify by: <metric> <op> <value>`, the metric named as in #169. The next retro checks it in agenda item 1.

### Limits

- At most 7 action items per retro.
- Items past the cap go to a Watched list inside the report, not to the ledger. The next retro may promote them. The ledger statuses stay as #167 defines them.
- Each run of a retro is one pass at most, and a retro spans at most two passes. If it does not finish, it writes what it has, marks the report `status: unfinished`, and the next pass resumes it. The pass that resumes it is the second pass. A retro that is still unfinished after two passes is closed as complete with what it has: it is marked `status: complete`, and a line under agenda item 9 says which agenda items are missing, so the gap is noted.

### Ledger

For #167 to link.
- A lesson counts once it is enforced: by a skill step, a guard rule, a tool check, an exam or a profile key.
- A lesson that stays prose for two retros becomes an action item.

### Privacy

- Reports, ledger entries and issues hold no secret, no personal data and no raw error text. Quote the error class, the count and a link, never the message.
- In a public repository a vulnerability detail goes only to a private security advisory (#173), and the owner file and any issue say only that an advisory is waiting. A data-exposure action follows the same path. A private repository keeps the details in its private issue.
- An action filed in a public repository (Shashkist/factory) for a private client holds no name, link or detail from that client.

## 21. Owner decisions, 2026-12-06

- The Hub is Supabase: Auth, Postgres with row-level security, Edge Functions and scheduled jobs in Postgres, plus the static page. There is no Hub server of our own, and nothing new runs on the production server (D136, #435).
- Guests' laptops do all GitHub work with their own logins, and report to the Hub with a runner token (D136).
- The Factory holds no GitHub credential for a guest's repository by default.
- The Factory reads a private repository only through the read-only App that the repository's owner installs (#434). A private repository still publishes counts only (#147).
- An App with write rights, where the App merges, waits until a repository has more than one member; webhooks wait too (D136).
- The Hub uses a Supabase project shared with another of the owner's apps, with every Hub object in its own schema `factory`; its service key lives only in the repository environment `hub`, which deploys only from `main` (D136 amendment 1, #437).
