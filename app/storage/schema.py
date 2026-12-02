"""두 DB 스키마와 기존 사업 DB에 대한 비파괴적 확장."""
from app.storage.connection import connect_db

PROGRAM_SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_version (version integer PRIMARY KEY);
CREATE TABLE IF NOT EXISTS programs (
  source_id text PRIMARY KEY, title text NOT NULL, organization text,
  target_description text, benefit_description text, application_period text,
  source_url text, source_updated_at text, collected_at timestamptz,
  imported_at timestamptz NOT NULL DEFAULT now(), origin text NOT NULL,
  conditions_raw jsonb NOT NULL DEFAULT '[]'::jsonb,
  source_fields jsonb NOT NULL DEFAULT '{}'::jsonb,
  content_hash text NOT NULL, record_hash text NOT NULL
);
ALTER TABLE programs ADD COLUMN IF NOT EXISTS source_fields jsonb NOT NULL DEFAULT '{}'::jsonb;
INSERT INTO schema_version VALUES (1) ON CONFLICT DO NOTHING;
INSERT INTO schema_version VALUES (2) ON CONFLICT DO NOTHING;
-- 큐와 사업 기록을 같은 트랜잭션에 저장해 등록 중 누락을 막는다.
CREATE TABLE IF NOT EXISTS document_jobs (
  id bigserial PRIMARY KEY,
  source_id text NOT NULL, source_hash text NOT NULL, model_id text NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','completed','failed','superseded')),
  attempts integer NOT NULL DEFAULT 0,
  max_attempts integer NOT NULL DEFAULT 3,
  available_at timestamptz NOT NULL DEFAULT now(),
  lease_owner text, lease_until timestamptz, outcome text, last_error text,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source_id, source_hash, model_id)
);
CREATE INDEX IF NOT EXISTS document_jobs_claim_idx ON document_jobs(status, available_at, id);
CREATE TABLE IF NOT EXISTS document_worker_heartbeats (
  worker_id text PRIMARY KEY, last_seen timestamptz NOT NULL DEFAULT now()
);
INSERT INTO schema_version VALUES (3) ON CONFLICT DO NOTHING;
'''
VECTOR_SCHEMA = '''
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS schema_version (version integer PRIMARY KEY);
CREATE TABLE IF NOT EXISTS document_vectors (
  source_id text NOT NULL, chunk_index integer NOT NULL, model_id text NOT NULL,
  source_hash text NOT NULL, content text NOT NULL, embedding vector(384) NOT NULL,
  embedded_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (source_id, model_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS document_vectors_model_idx ON document_vectors(model_id);
INSERT INTO schema_version VALUES (1) ON CONFLICT DO NOTHING;
'''

def initialize():
    for kind, schema in [('PROGRAM', PROGRAM_SCHEMA), ('VECTOR', VECTOR_SCHEMA)]:
        with connect_db(kind) as conn:
            conn.execute(schema)
