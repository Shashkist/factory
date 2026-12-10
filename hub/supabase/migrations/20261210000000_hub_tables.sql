-- Hub tables (#437, D150): projects, members, runners, events, repo_state in schema factory.
--
-- Every object lives in schema factory (D136 amendment 1); nothing outside it is created or
-- changed. Row-level security is on for every table. anon and authenticated may only SELECT,
-- under the policies below; nobody writes a table directly. Runners write progress through
-- factory.runner_write_event(), which checks the runner token's hash. A member is identified by
-- the GitHub user id of the caller's GitHub identity in auth.identities (D150 amendment 1),
-- never by an email and never by the user-writable user_metadata.

create schema if not exists factory;

-- ---------------------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------------------

create table if not exists factory.projects (
  id uuid primary key default gen_random_uuid(),
  repository text not null unique,
  visibility text not null check (visibility in ('public', 'private')),
  created_at timestamptz not null default now()
);

create table if not exists factory.members (
  project_id uuid not null references factory.projects (id) on delete cascade,
  github_user_id bigint not null,
  role text not null default 'member' check (role in ('owner', 'member')),
  created_at timestamptz not null default now(),
  primary key (project_id, github_user_id)
);

create index if not exists members_github_user_id_idx on factory.members (github_user_id);

-- token_hash is the lower-case hex SHA-256 of the raw token's UTF-8 bytes; the raw token is
-- never stored.
create table if not exists factory.runners (
  id uuid primary key default gen_random_uuid(),
  owner_github_user_id bigint not null,
  name text not null,
  token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
  allowed_projects uuid[] not null default '{}',
  last_seen timestamptz,
  created_at timestamptz not null default now()
);

create index if not exists runners_owner_github_user_id_idx
  on factory.runners (owner_github_user_id);

-- The progress fields `factory-tools progress` publishes.
create table if not exists factory.events (
  id bigint generated always as identity primary key,
  project_id uuid not null references factory.projects (id) on delete cascade,
  runner_id uuid not null references factory.runners (id) on delete cascade,
  agent text check (char_length(agent) <= 200),
  role text check (char_length(role) <= 200),
  station text check (char_length(station) <= 200),
  substep text check (char_length(substep) <= 200),
  status text check (char_length(status) <= 200),
  detail text check (char_length(detail) <= 4000),
  at timestamptz not null default now()
);

create index if not exists events_project_id_at_idx on factory.events (project_id, at desc);

-- issues (the list the page shows) is kept for public projects only: no titles of private
-- repositories (#437). The trigger below enforces it.
create table if not exists factory.repo_state (
  project_id uuid primary key references factory.projects (id) on delete cascade,
  open_count integer not null default 0 check (open_count >= 0),
  ready_count integer not null default 0 check (ready_count >= 0),
  in_progress_count integer not null default 0 check (in_progress_count >= 0),
  issues jsonb,
  updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------------------
-- Helpers for the policies (SECURITY DEFINER, so a policy on members can read members
-- without recursing into its own policy)
-- ---------------------------------------------------------------------------------------

-- The caller's GitHub user id, or null (anon, or no GitHub identity). It comes from the
-- identity Supabase Auth wrote at GitHub sign-in, never from the JWT's user_metadata, which
-- the signed-in user can change (D150 amendment 1). Definer: the API roles cannot read
-- auth.identities.
create or replace function factory.current_github_user_id()
returns bigint
language sql
stable
security definer
set search_path = ''
as $$
  select i.provider_id::bigint
  from auth.identities i
  where i.user_id = auth.uid() and i.provider = 'github' and i.provider_id ~ '^[0-9]{1,18}$'
  limit 1
$$;

create or replace function factory.is_member(p_project_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
      from factory.members m
     where m.project_id = p_project_id
       and m.github_user_id = factory.current_github_user_id()
  )
$$;

-- A project's rows are readable when the project is public or the caller is its member.
create or replace function factory.can_read_project(p_project_id uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
      from factory.projects p
     where p.id = p_project_id
       and (p.visibility = 'public' or factory.is_member(p.id))
  )
$$;

-- ---------------------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------------------

alter table factory.projects enable row level security;
alter table factory.members enable row level security;
alter table factory.runners enable row level security;
alter table factory.events enable row level security;
alter table factory.repo_state enable row level security;

drop policy if exists projects_read on factory.projects;
create policy projects_read on factory.projects
  for select to anon, authenticated
  using (visibility = 'public' or factory.is_member(id));

drop policy if exists members_read on factory.members;
create policy members_read on factory.members
  for select to authenticated
  using (factory.is_member(project_id));

drop policy if exists runners_read on factory.runners;
create policy runners_read on factory.runners
  for select to authenticated
  using (owner_github_user_id = factory.current_github_user_id());

drop policy if exists events_read on factory.events;
create policy events_read on factory.events
  for select to anon, authenticated
  using (factory.can_read_project(project_id));

drop policy if exists repo_state_read on factory.repo_state;
create policy repo_state_read on factory.repo_state
  for select to anon, authenticated
  using (factory.can_read_project(project_id));

-- ---------------------------------------------------------------------------------------
-- Writes
-- ---------------------------------------------------------------------------------------

-- A runner writes one progress event for a project in its allowed_projects whose member its
-- owner is (spec 5.3: the projects their owner allows). A wrong token, a project that is not
-- allowed or one the owner is not a member of raises the same error and writes nothing.
create or replace function factory.runner_write_event(
  p_token text,
  p_project_id uuid,
  p_agent text,
  p_role text,
  p_station text,
  p_substep text,
  p_status text,
  p_detail text
)
returns bigint
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_runner uuid;
  v_id bigint;
begin
  -- Lock the project row, so a flip to private waits for this event and then redacts it.
  perform 1 from factory.projects where id = p_project_id for share;

  select r.id
    into v_runner
    from factory.runners r
   where r.token_hash = encode(sha256(convert_to(coalesce(p_token, ''), 'utf8')), 'hex')
     and p_project_id = any (r.allowed_projects)
     and exists (
       select 1
         from factory.members m
        where m.project_id = p_project_id
          and m.github_user_id = r.owner_github_user_id
     );

  if v_runner is null then
    raise exception 'runner token not accepted for this project' using errcode = '42501';
  end if;

  insert into factory.events (project_id, runner_id, agent, role, station, substep, status, detail)
  values (p_project_id, v_runner, p_agent, p_role, p_station, p_substep, p_status, p_detail)
  returning id into v_id;

  update factory.runners set last_seen = now() where id = v_runner;

  return v_id;
end
$$;

create or replace function factory.repo_state_issues_public_only()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.issues is not null and not exists (
    select 1
      from factory.projects p
     where p.id = new.project_id
       and p.visibility = 'public'
       for share
  ) then
    raise exception 'repo_state.issues is kept for public projects only' using errcode = '23514';
  end if;
  return new;
end
$$;

drop trigger if exists repo_state_issues_public_only on factory.repo_state;
create trigger repo_state_issues_public_only
  before insert or update on factory.repo_state
  for each row execute function factory.repo_state_issues_public_only();

-- A project that turns private loses its published issue list and the text of its events at
-- once: the titles of a private repository are never kept (#437), also when the repository was
-- public when they were written. Events lose what the local publisher blanks for a private
-- repository (redact_private): the detail and the agent name, and the substep unless it is
-- `finished`. Events written while the project is private are kept as the runner sends them; the
-- runner redacts before it sends (D150 amendment 2).
create or replace function factory.projects_private_clears_issues()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  -- Only a real change to private: re-saving a project that is already private (an idempotent
  -- upsert, a multi-row update) keeps the events written while it was private.
  if new.visibility = 'private' and old.visibility is distinct from 'private' then
    update factory.repo_state set issues = null where project_id = new.id and issues is not null;
    update factory.events
       set detail = null,
           agent = 'private',
           substep = case when substep = 'finished' then substep else 'private' end
     where project_id = new.id;
  end if;
  return new;
end
$$;

drop trigger if exists projects_private_clears_issues on factory.projects;
create trigger projects_private_clears_issues
  after update of visibility on factory.projects
  for each row execute function factory.projects_private_clears_issues();

-- ---------------------------------------------------------------------------------------
-- Grants: the API roles read under row-level security and write only through functions
-- ---------------------------------------------------------------------------------------

grant usage on schema factory to anon, authenticated, service_role;

revoke all on table factory.projects, factory.members, factory.runners, factory.events,
  factory.repo_state from anon, authenticated;
grant select on table factory.projects, factory.members, factory.runners, factory.events,
  factory.repo_state to anon, authenticated;

grant select, insert, update, delete on table factory.projects, factory.members,
  factory.runners, factory.events, factory.repo_state to service_role;
grant usage, select on all sequences in schema factory to service_role;

revoke all on all functions in schema factory from public;
grant execute on all functions in schema factory to anon, authenticated, service_role;
