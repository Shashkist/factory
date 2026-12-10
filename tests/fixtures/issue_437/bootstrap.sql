-- Exam-owned stand-in for the part of a Supabase project the Hub migrations rely on (#437).
-- Run before the migrations, as the database owner, on a disposable database only.
-- It gives the three API roles (NOLOGIN, as Supabase has them) and schema `auth` with the
-- helper functions defined as Supabase defines them: they read `request.jwt.claims`, and a minimal
-- `auth.identities` shaped like Supabase's (Auth writes a row at GitHub sign-in).
-- It grants nothing on schema `factory`: the migrations must do that themselves.

drop schema if exists factory cascade;

do $$
begin
  if not exists (select from pg_roles where rolname = 'anon') then
    create role anon nologin noinherit;
  end if;
  if not exists (select from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin noinherit;
  end if;
  if not exists (select from pg_roles where rolname = 'service_role') then
    create role service_role nologin noinherit bypassrls;
  end if;
end
$$;

create schema if not exists auth;

create or replace function auth.uid() returns uuid
language sql stable as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')
  )::uuid
$$;

create or replace function auth.role() returns text
language sql stable as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.role', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role')
  )::text
$$;

create or replace function auth.jwt() returns jsonb
language sql stable as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim', true), ''),
    nullif(current_setting('request.jwt.claims', true), '')
  )::jsonb
$$;

create table if not exists auth.identities (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  provider text not null,
  provider_id text not null,
  identity_data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique (provider_id, provider)
);
truncate auth.identities;

-- As in Supabase, the API roles have no grant on auth.identities (the seed loads it as owner).
revoke all on table auth.identities from anon, authenticated, service_role;

grant usage on schema auth to anon, authenticated, service_role;
grant execute on all functions in schema auth to anon, authenticated, service_role;
