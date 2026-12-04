-- Scenario 01 Supabase teardown. Run manually in the SQL editor of project
-- <useast1-project-ref> (a Kiro Crew safety rule blocks the agent from running DROP).
-- Leaves the vector extension in place (other experiments use it).
drop schema if exists intel cascade;
revoke authenticated from intel_memory;
revoke usage on schema extensions from intel_reader;
drop role if exists intel_reader;
drop role if exists intel_memory;
-- Afterwards also delete /home/ubuntu/.config/supabase-lab/supabase_intel_roles.env
-- and /home/ubuntu/.config/supabase-lab/tidb_intel_ro.env.
