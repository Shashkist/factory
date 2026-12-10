# Hub database

The Hub's data lives in a Supabase project, in its own schema `factory` (D136 and its amendment 1, D150). This folder holds that database as code:

- `hub/supabase/migrations/`: the migrations, plain SQL named `<14-digit timestamp>_<name>.sql`, applied in file-name order. They create the tables `projects`, `members`, `runners`, `events` and `repo_state`, turn on row-level security for each, grant the API roles `anon` and `authenticated` reads only (under the policies), and add `factory.runner_write_event(...)`, the one write path for runners (it checks the runner token's SHA-256 hash, the runner's allowed projects and that the runner's owner is a member of the project; event text fields are capped at 200 characters, `detail` at 4000). Every object is in schema `factory`; nothing outside it is created or changed.
- `hub/deploy.sh`: applies the migrations that are not applied yet to the database at `SUPABASE_DB_URL`.

Who reads what: a signed-in user reads the rows of the projects they are a member of and of public projects, the members of their own projects and the runners they own; an unauthenticated caller reads public projects, their events and their `repo_state` only. Nobody writes a table directly. Members are found by their GitHub user id, taken from the GitHub identity Supabase Auth wrote at sign-in (`auth.identities`, `provider = 'github'`), never from the JWT's `user_metadata`, which the user can change (D150 amendment 1); no email is stored, and `repo_state.issues` (issue titles) is refused for a private project and cleared when a project turns private.

## Adding a migration

Add a new file with a later timestamp to `hub/supabase/migrations/`, for example `20261215000000_add_x.sql`. Never edit a migration that has been deployed: the deploy applies each file once. Keep every statement in schema `factory`, and give every new table row-level security; the exam checks both.

## Running the exam locally

The exam is `tests/acceptance/test_issue_437_hub_rls.py`. It needs Docker: it starts a disposable `postgres:15`, loads the Supabase stand-in `tests/fixtures/issue_437/bootstrap.sql` (the roles and `auth.uid()`, `auth.jwt()`, `auth.role()`), applies the migrations, loads its seed data and checks who can read and write what. From the repository root:

```
uv run pytest -c pytest.ini tests/acceptance/test_issue_437_hub_rls.py -q -o addopts="" --confcutdir=tests -p xdist -n 2 --dist loadgroup
```

Without Docker, point `FACTORY_HUB_TEST_DB_URL` at a Postgres 15 you can throw away (with `psql` on PATH). The exam drops schema `factory` there, so never point it at a real database.

## How the deploy works

The job `Hub migrations` in `.github/workflows/hub.yml` runs `hub/deploy.sh` on a push to `main` that changes `hub/supabase/`, `hub/deploy.sh` or the workflow, and by hand (`workflow_dispatch`, on `main` only). It is the only job that names the Supabase secrets. It runs in the environment `hub`, which only `main` may deploy from, so no job on a branch can read them.

The deploy uses `psql` (the job installs the client if the runner lacks it) and keeps its own history table, `factory.schema_migrations` (row-level security on, no grant to `anon` or `authenticated`). Each migration not in that table is applied in one transaction together with its history row, so a failing migration leaves nothing behind. The Supabase CLI (`supabase db push`) was not used: it keeps one history table for the whole project (`supabase_migrations.schema_migrations`), and this project is shared with another app (D136 amendment 1), whose own migrations would collide with the Hub's there.

The deploy needs owner item O5 in `docs/factory/OWNER.md`: the environment `hub` and the secret `SUPABASE_DB_URL` in it. Until the secret exists, the job prints `Hub deploy skipped: the secret SUPABASE_DB_URL is missing (owner item O5).` and succeeds. GitHub's hosted runners have no IPv6, and Supabase's direct database address is IPv6 only, so `SUPABASE_DB_URL` should be the project's Session pooler connection string (port 5432). After O5, start the first deploy from the Actions tab (Hub, Run workflow) or with `gh workflow run hub.yml -R Shashkist/factory --ref main`.

The exam's Supabase stand-in also creates a minimal `auth.identities`, so the member check runs as it does on Supabase.
