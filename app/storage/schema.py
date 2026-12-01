"""버전 1 스키마. 향후 변경 시 명시적인 마이그레이션을 추가한다."""
from app.storage.connection import connect_db

PROGRAM_SCHEMA = '''
CREATE TABLE IF NOT EXISTS schema_version (version integer PRIMARY KEY);
CREATE TABLE IF NOT EXISTS programs (
  source_id text PRIMARY KEY, title text NOT NULL, organization text,
  target_description text, benefit_description text, application_period text,
  source_url text, source_updated_at text, collected_at timestamptz,
  imported_at timestamptz NOT NULL DEFAULT now(), origin text NOT NULL,
  conditions_raw jsonb NOT NULL DEFAULT '[]'::jsonb,
  content_hash text NOT NULL, record_hash text NOT NULL
);
INSERT INTO schema_version VALUES (1) ON CONFLICT DO NOTHING;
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
