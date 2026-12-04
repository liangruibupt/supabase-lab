-- Experiment 3, Supabase side. Everything lives in schema exp3.
-- Extensions go to the platform's `extensions` schema (none of them was
-- installed before this experiment; teardown removes them again).
create extension if not exists vector with schema extensions;
create extension if not exists pg_trgm with schema extensions;
create extension if not exists pgroonga with schema extensions;

create schema if not exists exp3;
revoke all on schema exp3 from anon, authenticated;

create table if not exists exp3.docs (
  id        integer primary key,
  body      text not null,
  embedding extensions.vector(1024) not null
);

create table if not exists exp3.memory (
  id         bigint generated always as identity primary key,
  session_id text not null,
  content    text not null,
  embedding  extensions.vector(1024) not null,
  created_at timestamptz not null default now()
);

revoke all on all tables in schema exp3 from anon, authenticated;
