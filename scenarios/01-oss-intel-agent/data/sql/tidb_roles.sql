-- Scenario 01, TiDB: read-only account intel_ro (SPEC §3.1): SELECT ON intel.* only.
-- TiDB Cloud Starter requires every user name to carry the cluster prefix
-- ('<prefix>.intel_ro'). apply_schema.py substitutes:
--   ${PREFIX}    the prefix of the root user, including the trailing dot
--   ${PASSWORD}  a generated password, stored only in
--                /home/ubuntu/.config/supabase-lab/tidb_intel_ro.env (chmod 600)
CREATE USER IF NOT EXISTS '${PREFIX}intel_ro'@'%' IDENTIFIED BY '${PASSWORD}';
ALTER USER '${PREFIX}intel_ro'@'%' IDENTIFIED BY '${PASSWORD}';
GRANT SELECT ON intel.* TO '${PREFIX}intel_ro'@'%';
