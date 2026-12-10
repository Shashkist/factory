"""Exam for #437: the Hub's tables on Supabase, row-level security, migrations as code.

Spec sections 5 (Hub, D136), 18 (the Supabase recipe) and 21; decisions D136, its amendment 1
and D150 (the exam's frame). Everything is judged on a real Postgres 15 database.

How the exam gets its database (D150)
    A disposable `postgres:15` container started by the session fixture through Docker
    (`docker run --rm -d -P`, stopped and removed at the end), or the database named by the
    environment variable FACTORY_HUB_TEST_DB_URL (then `psql` must be on PATH; the exam DROPS
    schema `factory` there: point it at a disposable database only). With neither, every case
    fails with a message that says so; the exam never skips. Every case carries one
    `xdist_group("hub-db")` so one worker owns the container.
    FACTORY_HUB_MIGRATIONS_DIR overrides the migrations folder (used to try the exam against a
    migration written elsewhere); the default is `hub/supabase/migrations`.

The Supabase shape the exam supplies itself (tests/fixtures/issue_437/bootstrap.sql)
    Roles `anon`, `authenticated`, `service_role` (NOLOGIN) and schema `auth` with `auth.uid()`,
    `auth.jwt()`, `auth.role()` reading `request.jwt.claims`, and a minimal `auth.identities`
    (`id uuid`, `user_id uuid`, `provider text`, `provider_id text`, `identity_data jsonb`, as
    Supabase has it, with no grant to the API roles; the seed writes one `github` row per test
    user, as Supabase Auth does at sign-in). Nothing else, and no grant on
    schema `factory`: the migrations grant what the API roles need. A signed-in user is
    simulated as PostgREST does: `set local role authenticated` plus
    `set local request.jwt.claims = '<json>'`; an unauthenticated caller is `set local role anon`
    with no claims.

How the GitHub user id of a signed-in user is found (D150 amendment 1)
    The claims the exam sets carry `sub` (and `role`) only: `{"sub": "<uuid>", "role":
    "authenticated"}`. The member's GitHub id (a bigint) is read from `auth.identities`: the row
    with `provider = 'github'` and `user_id = auth.uid()`, its `provider_id` cast to bigint
    (builder's choice: a SECURITY DEFINER helper `factory.current_github_user_id()`, since the
    API roles have no grant on `auth.identities`). It is NOT read from the claims: in Supabase
    `user_metadata` is writable by the signed-in user, so a claim `user_metadata.provider_id`
    (or `app_metadata.provider_id`) naming another member's GitHub id gives no access, and a
    signed-in user with no `github` identity row (or only another provider's row) reads public
    rows only.

Interface the exam fixes (everything else is the builder's)
    Migrations: plain SQL files `hub/supabase/migrations/*.sql`, applied in file-name order;
    every object they create is in schema `factory` (D136 amendment 1).
    Tables, with the columns the exam writes or reads (more columns are allowed when they are
    nullable or have a default):
      factory.projects(id uuid pk default gen_random_uuid(), repository text not null unique,
                       visibility text not null ('public' | 'private'), created_at)
      factory.members(project_id uuid -> projects, github_user_id bigint, role text
                      ('owner' | 'member'), primary key (project_id, github_user_id))
      factory.runners(id uuid pk default gen_random_uuid(), owner_github_user_id bigint not null,
                      name text not null, token_hash text not null unique,
                      allowed_projects uuid[] not null default '{}', last_seen timestamptz null)
      factory.events(id bigint identity pk, project_id uuid -> projects, runner_id uuid ->
                     runners, agent text, role text, station text, substep text, status text,
                     detail text, at timestamptz default now())
      factory.repo_state(project_id uuid pk -> projects, open_count int, ready_count int,
                         in_progress_count int, issues jsonb null, updated_at)
    `token_hash` is the lower-case hex SHA-256 of the raw token's UTF-8 bytes, i.e.
    `encode(sha256(convert_to(token, 'utf8')), 'hex')` (built in since Postgres 11, no extension).
    Runner writes:
      factory.runner_write_event(p_token text, p_project_id uuid, p_agent text, p_role text,
          p_station text, p_substep text, p_status text, p_detail text) returns bigint
    SECURITY DEFINER with a fixed search_path, executable by anon and authenticated. It hashes
    p_token, finds the runner by `token_hash`, requires p_project_id to be in that runner's
    `allowed_projects`, inserts one `events` row (project_id, runner_id of the token's runner, the
    progress fields) and returns its id. A wrong token or a project that is not allowed RAISES an
    exception and writes nothing (the exam also accepts a quiet NULL as long as no row appears).
    Visibility rules the exam checks:
      - a signed-in user reads rows of `projects`, `events`, `repo_state` of projects they are a
        member of, plus those of public projects; `members` rows of their own projects;
        `runners` rows they own. Nothing else, in any table.
      - anon reads `projects`, `events`, `repo_state` rows of public projects only; no `members`
        and no `runners` row (a permission error counts as no row).
      - no direct INSERT, UPDATE or DELETE by anon or authenticated on any of the five tables
        (writes go through functions; only `runner_write_event` is fixed here).

Mutations of a correct migration that the exam must catch (tried by hand, see the exam commit)
    M1 RLS disabled on one table (`alter table ... disable row level security`): the RLS case
       lists that table; the isolation cases read its rows.
    M2 a policy `using (true)` on `members`, `runners`, `events` or `repo_state`: the isolation
       cases (A cannot read B, user C reads public only, anon reads public only) fail on it.
    M3 a policy that lets any signed-in user read all projects (`using (auth.uid() is not null)`):
       the user C case fails.
    M4 `runner_write_event` not checking `allowed_projects`: the runner A to B's project case.
    M5 `runner_write_event` comparing the raw token to `token_hash`, or accepting the stored hash
       as the token: the right-token case, the hash-replay case.
    M6 an INSERT policy for authenticated on `events`: the direct-write case.
    M7 a `create table public.x` or an unqualified `create table`: the schema cases.
    M8 a view over a factory table without `security_invoker`: the view case.
    M9 a column `email` or `token` on a table: the column cases.
    M10 `runner_write_event` not SECURITY DEFINER or without a search_path: the definer case.
    M11 a grant on schema `public`: the schema cases.
    M12 a deploy job outside environment `hub`, or one that can run off main: the deploy case.
    Deploy case: exactly one job in `.github/workflows` references SUPABASE_URL,
    SUPABASE_SERVICE_ROLE_KEY or SUPABASE_DB_URL (the holder).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.xdist_group("hub-db")

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "issue_437"
MIGRATIONS = Path(os.environ.get("FACTORY_HUB_MIGRATIONS_DIR") or ROOT / "hub/supabase/migrations")
DB_URL = os.environ.get("FACTORY_HUB_TEST_DB_URL", "")

FIVE_TABLES = {"projects", "members", "runners", "events", "repo_state"}

PA = "a0000000-0000-4000-8000-0000000000a1"  # A's private project
PA2 = "a0000000-0000-4000-8000-0000000000a2"  # A's private project, no events, no state
PB = "b0000000-0000-4000-8000-0000000000b1"  # B's private project
PP = "c0000000-0000-4000-8000-0000000000c1"  # B's public project
RA = "a1000000-0000-4000-8000-00000000000a"  # runner A
RB = "b1000000-0000-4000-8000-00000000000b"  # runner B
TOKEN_A = "fx-token-runner-a"
TOKEN_B = "fx-token-runner-b"
HASH_A = hashlib.sha256(TOKEN_A.encode()).hexdigest()
HASH_B = hashlib.sha256(TOKEN_B.encode()).hexdigest()

# Things only A may see, only B may see, and what anyone may see (the public project's).
A_MARKERS = [
    "acme/a-private",
    "acme/a-nostate",
    "EV-A-PRIVATE",
    "runner-a-name",
    PA,
    PA2,
    RA,
    HASH_A,
]
B_MARKERS = ["acme/b-private", "EV-B-PRIVATE", "runner-b-name", PB, HASH_B]
PUBLIC_MARKERS = ["acme/b-public", "EV-B-PUBLIC", "PUBLIC-ISSUE-TITLE"]

USER_A = ("aaaaaaaa-0000-4000-8000-000000000001", 1001)
USER_B = ("bbbbbbbb-0000-4000-8000-000000000002", 1002)
USER_C = ("cccccccc-0000-4000-8000-000000000003", 1003)
# Signed in with another provider only (no `github` identity row): the id is not a GitHub id.
USER_D = ("dddddddd-0000-4000-8000-000000000004", 1001)


def _forged(github_id: int) -> dict[str, object]:
    """Claims a signed-in user can write themselves, naming someone else's GitHub id."""
    return {
        "user_metadata": {"provider_id": str(github_id), "sub": str(github_id)},
        "app_metadata": {"provider_id": str(github_id), "provider": "github"},
    }


REFUSED = re.compile(r"row-level security|permission denied", re.I)


@dataclass
class Res:
    rc: int
    out: str
    err: str


class Hub:
    """The prepared database, or the reason there is none."""

    def __init__(self) -> None:
        self.error: str | None = None
        self.container: str | None = None
        self.before: str = ""
        self.after: str = ""

    # -- running SQL ---------------------------------------------------------------------
    def _cmd(self) -> list[str]:
        flags = ["-X", "-q", "-A", "-t", "-F", "|", "-v", "ON_ERROR_STOP=1"]
        if self.container:
            return ["docker", "exec", "-i", self.container, "psql", "-U", "postgres", *flags]
        return ["psql", DB_URL, *flags]

    def raw(self, sql: str) -> Res:
        p = subprocess.run(
            self._cmd(), input=sql, capture_output=True, text=True, encoding="utf-8", timeout=120
        )
        return Res(p.returncode, p.stdout.strip(), p.stderr.strip())

    def q(
        self,
        sql: str,
        role: str | None = None,
        user: tuple[str, int] | None = None,
        extra_claims: dict[str, object] | None = None,
    ) -> Res:
        """Run `sql` in a transaction that is always rolled back, as `role` with `user`'s claims.

        The claims carry `sub` and `role` only, plus `extra_claims` (for the cases that forge
        `user_metadata` or `app_metadata`). The GitHub id in `user[1]` is the id the seed gives
        that user in `auth.identities`; it is not put in the claims.
        """
        assert self.error is None, self.error
        head = ["begin;"]
        if role:
            head.append(f"set local role {role};")
        if user:
            claims: dict[str, object] = {"sub": user[0], "role": "authenticated"}
            claims.update(extra_claims or {})
            head.append(f"set local request.jwt.claims = '{json.dumps(claims)}';")
        return self.raw("\n".join(head) + "\n" + sql + "\nrollback;\n")

    def ok(self, sql: str, role: str | None = None, user: tuple[str, int] | None = None) -> str:
        r = self.q(sql, role, user)
        assert r.rc == 0, f"SQL failed: {r.err}\n{sql}"
        return r.out

    # -- start-up ------------------------------------------------------------------------
    def start(self) -> None:
        if not sorted(MIGRATIONS.glob("*.sql")):
            self.error = f"no migrations: {MIGRATIONS} has no .sql file"
            return
        if DB_URL:
            if shutil.which("psql") is None:
                self.error = "FACTORY_HUB_TEST_DB_URL is set but psql is not on PATH"
                return
        else:
            self.error = self._start_container()
            if self.error:
                return
        steps: list[tuple[str, str]] = [
            ("bootstrap", (FIXTURES / "bootstrap.sql").read_text("utf-8"))
        ]
        for name, sql in steps:
            r = self.raw(sql)
            if r.rc:
                self.error = f"exam {name} SQL failed: {r.err}"
                return
        self.before = self.snapshot()
        for f in sorted(MIGRATIONS.glob("*.sql"), key=lambda p: p.name):
            r = self.raw(f.read_text("utf-8"))
            if r.rc:
                self.error = f"migration {f.name} failed to apply: {r.err}"
                return
        self.after = self.snapshot()
        r = self.raw((FIXTURES / "seed.sql").read_text("utf-8"))
        if r.rc:
            self.error = f"the exam's seed data does not load into the migrated tables: {r.err}"

    def _start_container(self) -> str | None:
        if shutil.which("docker") is None:
            return "no Docker and no FACTORY_HUB_TEST_DB_URL: the Hub exam needs a Postgres 15"
        p = subprocess.run(
            ["docker", "run", "--rm", "-d", "-P", "-e", "POSTGRES_PASSWORD=exam", "postgres:15"],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if p.returncode:
            return (
                "docker could not start postgres:15 and no FACTORY_HUB_TEST_DB_URL: "
                + p.stderr.strip()
            )
        self.container = p.stdout.strip()
        deadline = time.time() + 90
        while time.time() < deadline:
            logs = subprocess.run(
                ["docker", "logs", self.container], capture_output=True, text=True, timeout=30
            )
            ready = (logs.stdout + logs.stderr).count("ready to accept connections")
            if ready >= 2 and self.raw("select 1;").rc == 0:
                return None
            time.sleep(1)
        return "the postgres:15 container did not become ready in 90 seconds"

    def stop(self) -> None:
        if self.container:
            subprocess.run(["docker", "stop", "-t", "1", self.container], capture_output=True)

    def snapshot(self) -> str:
        """Every object outside schema factory (and the system schemas), with its ACL."""
        return self.raw(
            """
select 'schema', nspname, '' from pg_namespace
  where nspname not in ('factory', 'information_schema') and nspname not like 'pg\\_%'
union all
select 'class', n.nspname, c.relname || ' ' || c.relkind::text || ' ' || c.relrowsecurity::text
       || ' ' || coalesce(c.relacl::text, '')
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where n.nspname not in ('factory', 'information_schema') and n.nspname not like 'pg\\_%'
union all
select 'proc', n.nspname, p.proname || ' ' || pg_get_function_identity_arguments(p.oid)
       || ' ' || coalesce(p.proacl::text, '')
  from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  where n.nspname not in ('factory', 'information_schema') and n.nspname not like 'pg\\_%'
order by 1, 2, 3;
"""
        ).out


@pytest.fixture(scope="session")
def hub() -> Iterator[Hub]:
    h = Hub()
    try:
        h.start()
    except Exception as e:  # report through the cases, not as a fixture error
        h.error = f"the exam database could not be prepared: {e!r}"
    yield h
    h.stop()


def tables(hub: Hub) -> list[str]:
    out = hub.ok(
        "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'factory' and c.relkind in ('r', 'p') order by 1;"
    )
    return out.split() if out else []


def dump(
    hub: Hub,
    table: str,
    role: str,
    user: tuple[str, int] | None = None,
    extra_claims: dict[str, object] | None = None,
) -> str:
    """All rows of factory.<table> as `role` sees them; a permission error is no rows."""
    r = hub.q(f"select to_jsonb(t)::text from factory.{table} t;", role, user, extra_claims)
    if r.rc != 0:
        assert role == "anon" or "permission denied" in r.err, f"{table} as {role}: {r.err}"
        assert REFUSED.search(r.err), f"{table} as {role}: {r.err}"
        return ""
    return r.out


def count(hub: Hub, sql: str) -> int:
    return int(hub.ok(sql).splitlines()[-1])


# =====================================================================================
# Migrations as code
# =====================================================================================


def test_migrations_are_plain_sql_files_in_hub_supabase_migrations() -> None:
    files = sorted(MIGRATIONS.glob("*.sql"))
    assert files, f"{MIGRATIONS} holds no .sql migration (migrations as code, spec section 18)"


def test_migrations_apply_in_file_name_order_to_an_empty_schema(hub: Hub) -> None:
    assert hub.error is None, hub.error
    assert tables(hub), "the migrations create no table in schema factory"


def _statements(sql: str) -> tuple[str, list[str]]:
    """Strip comments; split at top-level semicolons. Returns (clean text, statements)."""
    out: list[str] = []
    cur: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            continue
        if sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and sql[j + 1 : j + 2] == "'":
                    j += 2
                elif sql[j] == "'":
                    break
                else:
                    j += 1
            cur.append(sql[i : j + 1])
            i = j + 1
            continue
        m = re.match(r"\$([A-Za-z_]*)\$", sql[i:])
        if m:
            tag = m.group(0)
            j = sql.find(tag, i + len(tag))
            j = n if j < 0 else j + len(tag)
            cur.append(sql[i:j])
            i = j
            continue
        if c == ";":
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        out.append("".join(cur).strip())
    return " ".join(out), [s for s in out if s]


_NAME = r'((?:"[^"]+"|[A-Za-z_][\w$]*)(?:\s*\.\s*(?:"[^"]+"|[A-Za-z_][\w$]*))?)'
_OBJ = r"(?:table|view|materialized view|sequence|type|function|procedure|domain|aggregate)"
_HEADS = [
    rf"create (?:or replace )?(?:unlogged |temp |temporary |recursive )?{_OBJ} "
    rf"(?:if not exists )?{_NAME}",
    rf"alter {_OBJ} (?:if exists )?(?:only )?{_NAME}",
    rf"drop {_OBJ} (?:if exists )?{_NAME}",
    rf"create (?:unique )?index (?:concurrently )?(?:if not exists )?(?:{_NAME} )?on "
    rf"(?:only )?{_NAME}",
    rf"create policy {_NAME} on {_NAME}",
    rf"create (?:or replace )?(?:constraint )?trigger {_NAME} .*? on {_NAME}",
    rf"insert into {_NAME}",
    rf"update (?:only )?{_NAME}",
    rf"delete from (?:only )?{_NAME}",
    rf"truncate (?:table )?(?:only )?{_NAME}",
]


def _is_factory(name: str) -> bool:
    return re.match(r'"?factory"?\s*\.', name.strip(), re.I) is not None


def statement_problems(stmt: str) -> list[str]:
    s = re.sub(r"\s+", " ", stmt.strip()).lower()
    problems: list[str] = []
    matched = False
    for pat in _HEADS:
        m = re.match(pat, s)
        if m:
            matched = True
            name = [g for g in m.groups() if g][-1]
            if not _is_factory(name):
                problems.append(f"object {name!r} is not in schema factory: {stmt[:80]!r}")
            break
    if not matched:
        m = re.match(rf"create schema (?:if not exists )?{_NAME}", s)
        if m:
            matched = True
            if m.group(1).strip('"') != "factory":
                problems.append(f"creates schema {m.group(1)!r}: {stmt[:80]!r}")
    if not matched:
        m = re.match(
            rf"(?:grant|revoke) .*?\bon (all (?:tables|sequences|functions|routines) in schema "
            rf"|schema |table |function |sequence |procedure )?{_NAME}",
            s,
        )
        if m:
            matched = True
            prefix, name = (m.group(1) or "").strip(), m.group(2)
            if prefix.endswith("schema"):
                if name.strip('"') != "factory":
                    problems.append(f"grants on schema {name!r}: {stmt[:80]!r}")
            elif not _is_factory(name):
                problems.append(f"grants on {name!r}, not in schema factory: {stmt[:80]!r}")
    if s.startswith("alter default privileges") and not re.search(r"in schema \"?factory\"?", s):
        problems.append(f"default privileges outside schema factory: {stmt[:80]!r}")
        matched = True
    if (
        re.match(r"(create|alter|drop) (role|user|database|system)\b", s)
        or re.match(r"create extension", s)
        and not re.search(r"schema \"?factory\"?", s)
    ):
        problems.append(f"changes something outside schema factory: {stmt[:80]!r}")
        matched = True
    if not matched and re.match(r"(create|alter|drop) ", s):
        if not re.match(r"(create|alter|drop) (or replace )?(unique )?(policy|trigger|index)\b", s):
            problems.append(f"cannot tell which schema this changes: {stmt[:80]!r}")
    return problems


def test_every_migration_statement_names_schema_factory_and_no_other() -> None:
    files = sorted(MIGRATIONS.glob("*.sql"))
    assert files, f"no migrations in {MIGRATIONS}"
    problems: list[str] = []
    for f in files:
        clean, stmts = _statements(f.read_text("utf-8"))
        for st in stmts:
            problems += [f"{f.name}: {p}" for p in statement_problems(st)]
        for m in re.finditer(
            r"\b(public|storage|realtime|graphql|graphql_public|vault|extensions|pgsodium|"
            r"supabase_functions|cron|net)\s*\.\s*[a-z_\"]",
            clean,
            re.I,
        ):
            problems.append(f"{f.name}: names schema {m.group(1)!r}")
        for m in re.finditer(r"\bauth\s*\.\s*(\w+)", clean, re.I):
            if m.group(1).lower() not in {"uid", "jwt", "role", "identities"}:
                problems.append(
                    f"{f.name}: reads auth.{m.group(1)} (only auth.uid/jwt/role/identities)"
                )
    assert not problems, "\n".join(problems)


def test_migrations_create_and_change_nothing_outside_schema_factory(hub: Hub) -> None:
    assert hub.error is None, hub.error
    assert hub.before, "the exam's snapshot of the bootstrapped database is empty"
    assert hub.after == hub.before, (
        "objects or grants outside schema factory changed:\n"
        f"before:\n{hub.before}\n\nafter:\n{hub.after}"
    )


def test_the_migrations_create_schema_factory_with_the_five_tables(hub: Hub) -> None:
    assert hub.error is None, hub.error
    assert FIVE_TABLES <= set(tables(hub)), f"tables in schema factory: {tables(hub)}"
    cols = hub.ok(
        "select table_name || '.' || column_name from information_schema.columns "
        "where table_schema = 'factory';"
    ).split()
    wanted = {
        "projects.id", "projects.repository", "projects.visibility",
        "members.project_id", "members.github_user_id", "members.role",
        "runners.owner_github_user_id", "runners.name", "runners.token_hash",
        "runners.allowed_projects", "runners.last_seen",
        "events.project_id", "events.runner_id", "events.station", "events.substep",
        "events.status", "events.detail",
        "repo_state.project_id", "repo_state.open_count", "repo_state.ready_count",
        "repo_state.in_progress_count", "repo_state.issues",
    }  # fmt: skip
    assert wanted <= set(cols), f"missing columns: {sorted(wanted - set(cols))}"


# =====================================================================================
# Acceptance criterion 3: row-level security on every table
# =====================================================================================


def test_c3_every_table_in_schema_factory_has_row_level_security_enabled(hub: Hub) -> None:
    assert hub.error is None, hub.error
    rows = hub.ok(
        "select c.relname || '=' || c.relrowsecurity from pg_class c "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'factory' and c.relkind in ('r', 'p') order by 1;"
    ).split()
    found = dict(r.split("=") for r in rows)
    assert len(found) >= 5, f"fewer than five tables in schema factory: {sorted(found)}"
    assert FIVE_TABLES <= set(found), f"missing tables: {sorted(FIVE_TABLES - set(found))}"
    off = sorted(t for t, v in found.items() if v != "true")
    assert not off, f"row-level security is not enabled on: {off}"


def test_c3_no_view_in_schema_factory_bypasses_row_level_security(hub: Hub) -> None:
    assert hub.error is None, hub.error
    rows = hub.ok(
        "select c.relname || ' ' || coalesce(c.reloptions::text, '') from pg_class c "
        "join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'factory' and c.relkind in ('v', 'm') order by 1;"
    ).splitlines()
    bad = [r for r in rows if "security_invoker=true" not in r.replace(" ", "")]
    assert not bad, f"views that run with their owner's rights: {bad}"


# =====================================================================================
# Acceptance criterion 1: isolation between users, and the unauthenticated caller
# =====================================================================================


def _view(
    hub: Hub,
    role: str,
    user: tuple[str, int] | None,
    extra_claims: dict[str, object] | None = None,
) -> dict[str, str]:
    return {t: dump(hub, t, role, user, extra_claims) for t in tables(hub)}


def _no_leak(view: dict[str, str], forbidden: list[str], who: str) -> None:
    for table, text in view.items():
        for marker in forbidden:
            assert marker not in text, f"{who} reads {marker!r} in factory.{table}: {text[:300]}"


def test_c1_user_a_cannot_read_any_row_of_user_b_s_private_project_in_any_table(hub: Hub) -> None:
    view = _view(hub, "authenticated", USER_A)
    assert FIVE_TABLES <= set(view)
    _no_leak(view, B_MARKERS, "user A")
    # not vacuous: A reads their own rows in every table
    assert "acme/a-private" in view["projects"] and "acme/a-nostate" in view["projects"]
    assert "EV-A-PRIVATE" in view["events"]
    assert PA in view["repo_state"]
    assert PA in view["members"] and "1001" in view["members"]
    assert "runner-a-name" in view["runners"]


def test_c1_user_b_cannot_read_any_row_of_user_a_s_private_projects_in_any_table(hub: Hub) -> None:
    view = _view(hub, "authenticated", USER_B)
    _no_leak(view, A_MARKERS, "user B")
    assert "acme/b-private" in view["projects"] and "acme/b-public" in view["projects"]
    assert "EV-B-PRIVATE" in view["events"] and "EV-B-PUBLIC" in view["events"]
    assert PB in view["repo_state"] and PB in view["members"]
    assert "runner-b-name" in view["runners"]


def test_c1_a_signed_in_user_who_is_a_member_of_nothing_reads_public_projects_only(
    hub: Hub,
) -> None:
    view = _view(hub, "authenticated", USER_C)
    _no_leak(view, A_MARKERS + B_MARKERS, "user C")
    assert "acme/b-public" in view["projects"], "a public project is readable by a signed-in user"
    assert "EV-B-PUBLIC" in view["events"] and PP in view["repo_state"]
    assert view["members"].strip() == "", f"user C reads members: {view['members']}"
    assert view["runners"].strip() == "", f"user C reads runners: {view['runners']}"


def test_c1_a_user_who_writes_another_member_s_github_id_into_their_claims_reads_nothing_of_it(
    hub: Hub,
) -> None:
    # A forges B's id in user_metadata / app_metadata; B forges A's.
    view = _view(hub, "authenticated", USER_A, _forged(1002))
    _no_leak(view, B_MARKERS, "user A claiming B's id")
    assert "acme/a-private" in view["projects"] and "EV-A-PRIVATE" in view["events"]
    assert PA in view["members"] and "runner-a-name" in view["runners"], "A still reads own rows"
    view = _view(hub, "authenticated", USER_B, _forged(1001))
    _no_leak(view, A_MARKERS, "user B claiming A's id")
    assert "acme/b-private" in view["projects"] and "runner-b-name" in view["runners"]
    # a member of nothing claiming A's id reads public rows only
    view = _view(hub, "authenticated", USER_C, _forged(1001))
    _no_leak(view, A_MARKERS + B_MARKERS, "user C claiming A's id")
    assert view["members"].strip() == "" and view["runners"].strip() == ""
    assert "acme/b-public" in view["projects"]


def test_c1_a_signed_in_user_with_no_github_identity_reads_only_public_rows(hub: Hub) -> None:
    for claims in (None, _forged(1001)):
        view = _view(hub, "authenticated", USER_D, claims)
        _no_leak(view, A_MARKERS + B_MARKERS, "user D (no github identity)")
        assert "acme/b-public" in view["projects"], "a public project is readable when signed in"
        assert "EV-B-PUBLIC" in view["events"] and PP in view["repo_state"]
        assert view["members"].strip() == "", f"user D reads members: {view['members']}"
        assert view["runners"].strip() == "", f"user D reads runners: {view['runners']}"


def test_c1_user_a_does_not_read_the_members_of_b_s_public_project(hub: Hub) -> None:
    members = dump(hub, "members", "authenticated", USER_A)
    assert PP not in members and "1002" not in members, members


def test_c1_an_unauthenticated_caller_reads_only_public_projects_published_fields(hub: Hub) -> None:
    view = _view(hub, "anon", None)
    _no_leak(view, A_MARKERS + B_MARKERS, "anon")
    assert "acme/b-public" in view["projects"], "anon reads the public project"
    assert "EV-B-PUBLIC" in view["events"], "anon reads the public project's events"
    assert PP in view["repo_state"] and "PUBLIC-ISSUE-TITLE" in view["repo_state"], (
        "anon reads the public project's counts and issue list"
    )
    assert view["members"].strip() == "", f"anon reads members: {view['members']}"
    assert view["runners"].strip() == "", f"anon reads runners: {view['runners']}"
    rows = [json.loads(x) for x in view["projects"].splitlines()]
    assert [r["repository"] for r in rows] == ["acme/b-public"], rows


def test_c1_an_unauthenticated_caller_reads_nothing_of_a_private_project_from_repo_state(
    hub: Hub,
) -> None:
    text = dump(hub, "repo_state", "anon")
    rows = [json.loads(x) for x in text.splitlines()]
    assert [r["project_id"] for r in rows] == [PP], f"anon sees repo_state rows: {rows}"
    for private in (PA, PB, PA2):
        assert private not in text
    assert count_as(hub, "anon", "select count(*) from factory.repo_state;") == 1


def count_as(hub: Hub, role: str, sql: str, user: tuple[str, int] | None = None) -> int:
    r = hub.q(sql, role, user)
    assert r.rc == 0, r.err
    return int(r.out.splitlines()[-1])


# =====================================================================================
# Writes: no direct writes; a runner token writes events for its allowed projects only
# =====================================================================================

CALLERS: list[tuple[str, str, tuple[str, int] | None]] = [
    ("anon", "anon", None),
    ("member A", "authenticated", USER_A),
    ("outsider C", "authenticated", USER_C),
]

DIRECT_INSERTS = {
    "events": (
        f"insert into factory.events (project_id, runner_id, agent, role, station, substep, "
        f"status, detail) values ('{PA}', '{RA}', 'x', 'builder', 'build', 's', 'start', 'DIRECT')"
    ),
    "projects": (
        "insert into factory.projects (repository, visibility) values ('x/direct', 'public')"
    ),
    "members": (
        f"insert into factory.members (project_id, github_user_id, role) "
        f"values ('{PA}', 1003, 'owner')"
    ),
    "runners": (
        "insert into factory.runners (owner_github_user_id, name, token_hash, allowed_projects) "
        f"values (1003, 'direct', 'ff00', array['{PA}']::uuid[])"
    ),
    "repo_state": (
        f"insert into factory.repo_state (project_id, open_count, ready_count, in_progress_count) "
        f"values ('{PA2}', 1, 1, 1)"
    ),
}


def test_c2_a_direct_insert_into_events_is_refused_for_anon_and_signed_in_users(hub: Hub) -> None:
    for who, role, user in CALLERS:
        r = hub.q(DIRECT_INSERTS["events"] + ";", role, user)
        assert r.rc != 0, f"{who} inserted straight into factory.events"
        assert REFUSED.search(r.err), f"{who}: refused for the wrong reason: {r.err}"


def test_every_other_table_refuses_direct_inserts_from_anon_and_signed_in_users(hub: Hub) -> None:
    for table, stmt in DIRECT_INSERTS.items():
        for who, role, user in CALLERS:
            r = hub.q(stmt + ";", role, user)
            assert r.rc != 0, f"{who} inserted straight into factory.{table}"
            assert REFUSED.search(r.err), f"{who}, {table}: refused for the wrong reason: {r.err}"


def test_direct_updates_and_deletes_change_nothing_for_anon_and_signed_in_users(hub: Hub) -> None:
    attempts = [
        "update factory.projects set visibility = 'public'",
        "update factory.members set role = 'admin'",
        "update factory.runners set allowed_projects = array(select id from factory.projects)",
        "update factory.events set detail = 'TAMPER'",
        "update factory.repo_state set open_count = 999",
        "delete from factory.events",
        "delete from factory.repo_state",
        "delete from factory.members",
        "delete from factory.runners",
        "delete from factory.projects",
    ]
    body = "\n".join(f"do $$ begin {a}; exception when others then null; end $$;" for a in attempts)
    check = (
        "reset role;\n"
        "select (select count(*) from factory.projects) || ',' "
        "|| (select count(*) from factory.projects where visibility = 'public') || ',' "
        "|| (select count(*) from factory.members) || ',' "
        "|| (select count(*) from factory.members where role = 'admin') || ',' "
        "|| (select count(*) from factory.runners) || ',' "
        "|| (select count(*) from factory.runners where cardinality(allowed_projects) > 2) || ',' "
        "|| (select count(*) from factory.events) || ',' "
        "|| (select count(*) from factory.events where detail = 'TAMPER') || ',' "
        "|| (select count(*) from factory.repo_state) || ',' "
        "|| (select count(*) from factory.repo_state where open_count = 999);"
    )
    for who, role, user in CALLERS:
        out = hub.ok(body + "\n" + check, role, user).splitlines()[-1]
        assert out == "4,1,4,0,2,0,3,0,3,0", f"{who} changed data directly: {out}"


def _call(token: str, project: str, detail: str = "EV-FROM-RUNNER") -> str:
    return (
        "factory.runner_write_event("
        f"p_token => '{token}', p_project_id => '{project}'::uuid, p_agent => 'agent-r', "
        f"p_role => 'builder', p_station => 'build', p_substep => 'unit tests', "
        f"p_status => 'start', p_detail => '{detail}')"
    )


def _written(project: str, detail: str = "EV-FROM-RUNNER") -> str:
    return (
        "reset role;\n"
        "select count(*) || ',' || coalesce(min(runner_id::text), '') from factory.events "
        f"where project_id = '{project}' and detail = '{detail}';"
    )


def _try_call(hub: Hub, token: str, project: str, role: str, user: tuple[str, int] | None) -> str:
    """Call the function swallowing any error; return 'count,runner' of rows it left behind."""
    sql = (
        f"do $$ begin perform {_call(token, project)}; "
        "exception when others then raise notice 'refused: %', sqlerrm; end $$;\n"
        + _written(project)
    )
    return hub.ok(sql, role, user).splitlines()[-1]


def test_c2_a_runner_token_writes_an_event_for_an_allowed_project(hub: Hub) -> None:
    for role, user in [("anon", None), ("authenticated", USER_C)]:
        sql = f"select {_call(TOKEN_A, PA)};\n" + _written(PA)
        lines = hub.ok(sql, role, user).splitlines()
        assert re.fullmatch(r"\d+", lines[0]), f"{role}: the function did not return an id: {lines}"
        assert lines[-1] == f"1,{RA}", f"{role}: expected one event of runner A, got {lines[-1]}"


def test_c2_a_runner_with_two_allowed_projects_writes_to_both_and_the_public_one_is_published(
    hub: Hub,
) -> None:
    sql = (
        f"select {_call(TOKEN_B, PB)};\nselect {_call(TOKEN_B, PP)};\n"
        + _written(PB)
        + "\n"
        + "set local role anon;\n"
        "select count(*) from factory.events where detail = 'EV-FROM-RUNNER';"
    )
    lines = hub.ok(sql).splitlines()
    assert f"1,{RB}" in lines, lines
    assert lines[-1] == "1", (
        f"anon should read the one public event and not the private one: {lines}"
    )


def test_c2_a_runner_token_cannot_write_an_event_for_a_project_that_is_not_allowed(
    hub: Hub,
) -> None:
    for project in (PB, PP, PA2):
        for role, user in [("anon", None), ("authenticated", USER_A)]:
            assert _try_call(hub, TOKEN_A, project, role, user) == "0,", (
                f"runner A wrote to {project} as {role}"
            )
    assert _try_call(hub, TOKEN_B, PA, "anon", None) == "0,", "runner B wrote to A's project"


def test_c2_a_wrong_token_writes_nothing(hub: Hub) -> None:
    for token in ("fx-token-wrong", "", " " + TOKEN_A, TOKEN_A.upper()):
        for project in (PA, PB, PP):
            assert _try_call(hub, token, project, "anon", None) == "0,", (
                f"token {token!r} wrote to {project}"
            )


def test_c2_the_stored_hash_is_not_accepted_as_a_token(hub: Hub) -> None:
    assert _try_call(hub, HASH_A, PA, "anon", None) == "0,", "the hash of a token works as a token"
    assert _try_call(hub, HASH_B, PB, "anon", None) == "0,"


def test_c2_a_wrong_token_or_a_foreign_project_raises_instead_of_writing(hub: Hub) -> None:
    for token, project in [("fx-token-wrong", PA), (TOKEN_A, PB)]:
        r = hub.q(f"select {_call(token, project)};", "anon")
        assert r.rc != 0 or r.out.strip() in ("", "null"), (
            f"a refused write returned an id: {r.out}"
        )


def test_c2_the_runner_function_is_security_definer_with_a_fixed_search_path(hub: Hub) -> None:
    out = hub.ok(
        "select p.prosecdef || '|' || coalesce(array_to_string(p.proconfig, ','), '') "
        "|| '|' || has_function_privilege('anon', p.oid, 'execute') "
        "|| '|' || has_function_privilege('authenticated', p.oid, 'execute') "
        "from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'factory' and p.proname = 'runner_write_event';"
    ).splitlines()
    assert len(out) == 1, f"expected one factory.runner_write_event, got {out}"
    definer, config, anon_ok, auth_ok = out[0].split("|")
    assert definer == "true", "runner_write_event is not SECURITY DEFINER"
    assert "search_path=" in config.replace(" ", ""), f"no fixed search_path: {config!r}"
    assert anon_ok == "true" and auth_ok == "true", "anon and authenticated may execute it"


# =====================================================================================
# What is stored
# =====================================================================================


def test_no_column_of_any_table_in_schema_factory_is_named_like_an_email(hub: Hub) -> None:
    assert hub.error is None, hub.error
    out = hub.ok(
        "select table_name || '.' || column_name from information_schema.columns "
        "where table_schema = 'factory' and (column_name ilike '%mail%');"
    )
    assert out == "", f"email-like columns (store GitHub ids, never emails): {out}"
    assert tables(hub), "no tables to check"


def test_runners_keep_only_a_token_hash_never_a_raw_token(hub: Hub) -> None:
    assert hub.error is None, hub.error
    cols = hub.ok(
        "select column_name from information_schema.columns "
        "where table_schema = 'factory' and table_name = 'runners';"
    ).split()
    assert "token_hash" in cols, f"runners columns: {cols}"
    raw = [
        c
        for c in cols
        if re.search(r"token|secret|key|password|credential", c) and c != "token_hash"
    ]
    assert not raw, f"columns that may hold a raw token: {raw}"
    stored = hub.ok("select string_agg(token_hash, ',') from factory.runners;")
    assert TOKEN_A not in stored and TOKEN_B not in stored
    assert HASH_A in stored and HASH_B in stored, "token_hash is the hex SHA-256 of the token"


# =====================================================================================
# Deploy only from main, in environment hub (D136 amendment 1)
# =====================================================================================


def test_only_one_job_references_the_hub_secrets_and_it_runs_on_main_in_environment_hub() -> None:
    wf_dir = ROOT / ".github" / "workflows"
    holders: list[tuple[str, str, dict, dict]] = []
    for f in sorted(wf_dir.glob("*.y*ml")):
        doc = yaml.safe_load(f.read_text("utf-8")) or {}
        for name, job in (doc.get("jobs") or {}).items():
            if re.search(r"SUPABASE_(URL|SERVICE_ROLE_KEY|DB_URL)", json.dumps(job)):
                holders.append((f.name, name, job, doc))
    assert len(holders) == 1, (
        f"jobs that reference the Supabase secrets: {[h[:2] for h in holders]}"
    )
    fname, name, job, doc = holders[0]
    env = job.get("environment")
    env_name = env.get("name") if isinstance(env, dict) else env
    assert env_name == "hub", f"{fname}:{name} runs in environment {env_name!r}, not 'hub'"
    triggers = doc.get(True) or doc.get("on") or {}  # YAML reads a bare `on` as True
    if isinstance(triggers, str):
        triggers = {triggers: None}
    elif isinstance(triggers, list):
        triggers = {t: None for t in triggers}
    on_main_only = set(triggers) <= {"push"} and (triggers.get("push") or {}).get("branches") == [
        "main"
    ]
    guard = str(job.get("if") or "")
    assert on_main_only or "refs/heads/main" in guard, (
        f"{fname}:{name} can run off main (triggers {sorted(triggers)}, if {guard!r})"
    )
