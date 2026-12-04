-- Scenario 01, TiDB Cloud Starter: database `intel` (SPEC §3.1, frozen).
-- Applied by data/apply_schema.py as the existing root user.
CREATE DATABASE IF NOT EXISTS intel;

CREATE TABLE IF NOT EXISTS intel.gh_events (
  id          BIGINT PRIMARY KEY,          -- GH Archive event id
  type        VARCHAR(32)  NOT NULL,       -- WatchEvent | ForkEvent | PullRequestEvent | IssuesEvent
  action      VARCHAR(32)  NULL,           -- payload.action (PR/Issues, e.g. opened/closed)
  created_at  DATETIME     NOT NULL,       -- UTC
  repo_id     BIGINT       NOT NULL,
  repo_name   VARCHAR(255) NOT NULL,       -- owner/name, lowercase
  actor_login VARCHAR(255) NOT NULL,
  KEY idx_repo_type_time (repo_name, type, created_at),
  KEY idx_type_time (type, created_at)
);

CREATE TABLE IF NOT EXISTS intel.repo_catalog (
  repo_name   VARCHAR(255) PRIMARY KEY,    -- lowercase
  category    VARCHAR(32)  NOT NULL,       -- SPEC §3.3 controlled vocabulary
  description VARCHAR(500) NULL
);
