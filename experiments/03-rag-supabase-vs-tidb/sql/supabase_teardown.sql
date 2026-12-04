-- Experiment 3 teardown (Supabase). Removes schema exp3 and the three
-- extensions this experiment installed (none existed before it).
-- DROP EXTENSION without CASCADE fails if anything else now depends on it.
drop schema if exists exp3 cascade;
drop extension if exists pgroonga;
drop extension if exists pg_trgm;
drop extension if exists vector;
