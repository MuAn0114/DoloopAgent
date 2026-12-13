"""벡터 DB 스키마. pgvector 확장을 만들므로 관리자 계정으로(Azure는 azure.extensions에 VECTOR 허용 필요) 초기화한다."""
from app.common.db_connection import connect_db

SCHEMA = '''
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
    with connect_db('VECTOR') as conn:
        conn.execute(SCHEMA)
