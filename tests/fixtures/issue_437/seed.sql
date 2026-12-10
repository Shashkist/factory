-- Exam data for #437, loaded after the migrations by the database owner (RLS does not apply).
-- Everything here is invented (project a2 has no events and no repo_state row): GitHub ids 1001 (A), 1002 (B), 1003 (C, member of nothing).
-- Raw runner tokens are the fake strings 'fx-token-runner-a' and 'fx-token-runner-b'; only
-- their SHA-256 hex digests are stored.

-- Supabase Auth writes one identity row per GitHub sign-in: user_id is the auth user (`sub`),
-- provider_id the GitHub user id as text. User D signed in with another provider whose
-- provider_id happens to read 1001: it must not count as a GitHub id.
insert into auth.identities (user_id, provider, provider_id, identity_data) values
  ('aaaaaaaa-0000-4000-8000-000000000001', 'github', '1001', '{"provider_id": "1001"}'),
  ('bbbbbbbb-0000-4000-8000-000000000002', 'github', '1002', '{"provider_id": "1002"}'),
  ('cccccccc-0000-4000-8000-000000000003', 'github', '1003', '{"provider_id": "1003"}'),
  ('dddddddd-0000-4000-8000-000000000004', 'google', '1001', '{"provider_id": "1001"}');

insert into factory.projects (id, repository, visibility) values
  ('a0000000-0000-4000-8000-0000000000a1', 'acme/a-private', 'private'),
  ('b0000000-0000-4000-8000-0000000000b1', 'acme/b-private', 'private'),
  ('c0000000-0000-4000-8000-0000000000c1', 'acme/b-public', 'public'),
  ('a0000000-0000-4000-8000-0000000000a2', 'acme/a-nostate', 'private');

insert into factory.members (project_id, github_user_id, role) values
  ('a0000000-0000-4000-8000-0000000000a1', 1001, 'owner'),
  ('b0000000-0000-4000-8000-0000000000b1', 1002, 'owner'),
  ('c0000000-0000-4000-8000-0000000000c1', 1002, 'owner'),
  ('a0000000-0000-4000-8000-0000000000a2', 1001, 'owner');

insert into factory.runners (id, owner_github_user_id, name, token_hash, allowed_projects) values
  ('a1000000-0000-4000-8000-00000000000a', 1001, 'runner-a-name',
   encode(sha256(convert_to('fx-token-runner-a', 'utf8')), 'hex'),
   array['a0000000-0000-4000-8000-0000000000a1']::uuid[]),
  ('b1000000-0000-4000-8000-00000000000b', 1002, 'runner-b-name',
   encode(sha256(convert_to('fx-token-runner-b', 'utf8')), 'hex'),
   array['b0000000-0000-4000-8000-0000000000b1',
         'c0000000-0000-4000-8000-0000000000c1']::uuid[]);

insert into factory.events (project_id, runner_id, agent, role, station, substep, status, detail) values
  ('a0000000-0000-4000-8000-0000000000a1', 'a1000000-0000-4000-8000-00000000000a',
   'agent-a', 'builder', 'build', 'unit tests', 'start', 'EV-A-PRIVATE'),
  ('b0000000-0000-4000-8000-0000000000b1', 'b1000000-0000-4000-8000-00000000000b',
   'agent-b', 'builder', 'build', 'unit tests', 'start', 'EV-B-PRIVATE'),
  ('c0000000-0000-4000-8000-0000000000c1', 'b1000000-0000-4000-8000-00000000000b',
   'agent-b', 'builder', 'build', 'unit tests', 'start', 'EV-B-PUBLIC');

insert into factory.repo_state (project_id, open_count, ready_count, in_progress_count, issues) values
  ('a0000000-0000-4000-8000-0000000000a1', 11, 12, 13, null),
  ('b0000000-0000-4000-8000-0000000000b1', 21, 22, 23, null),
  ('c0000000-0000-4000-8000-0000000000c1', 31, 32, 33,
   '[{"number": 7, "title": "PUBLIC-ISSUE-TITLE"}]'::jsonb);
