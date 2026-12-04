-- Scenario 01 TiDB teardown. Run manually (a Kiro Crew safety rule blocks the
-- agent from running DROP). Replace ${PREFIX} with the cluster user prefix
-- (the part of the root user name before '.root', plus the dot).
DROP USER IF EXISTS '${PREFIX}intel_ro'@'%';
DROP DATABASE IF EXISTS intel;
