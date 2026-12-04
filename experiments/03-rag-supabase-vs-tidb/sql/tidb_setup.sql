-- Experiment 3, TiDB Cloud Starter side (MySQL mode). Everything lives in database exp3.
CREATE DATABASE IF NOT EXISTS exp3;
USE exp3;

CREATE TABLE IF NOT EXISTS docs (
  id        INT PRIMARY KEY,
  body      TEXT NOT NULL,
  embedding VECTOR(1024) NOT NULL
);

CREATE TABLE IF NOT EXISTS memory (
  id         BIGINT AUTO_INCREMENT PRIMARY KEY,
  session_id VARCHAR(64) NOT NULL,
  content    TEXT NOT NULL,
  embedding  VECTOR(1024) NOT NULL,
  created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
);
-- Indexes are created by 03_ingest.py after the bulk load so build time can
-- be measured on its own:
--   ALTER TABLE docs SET TIFLASH REPLICA 1;
--   ALTER TABLE docs ADD VECTOR INDEX idx_docs_emb ((VEC_COSINE_DISTANCE(embedding))) USING HNSW;
--   ALTER TABLE docs ADD FULLTEXT INDEX ft_docs_body (body) WITH PARSER MULTILINGUAL;
