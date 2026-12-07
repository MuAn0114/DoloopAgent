"""두 DB 스키마와 기존 사업 DB에 대한 비파괴적 확장."""
from app.common.db.connection import connect_db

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
-- 작업 상태는 복구의 원본이고 Redis는 재전달 가능한 알림이다.
CREATE TABLE IF NOT EXISTS document_outbox (
  job_id bigint PRIMARY KEY REFERENCES document_jobs(id) ON DELETE CASCADE,
  next_publish_at timestamptz NOT NULL DEFAULT now(),
  last_published_at timestamptz, publish_attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS document_outbox_due_idx ON document_outbox(next_publish_at, job_id);
CREATE TABLE IF NOT EXISTS document_relay_heartbeats (
  relay_id text PRIMARY KEY, last_seen timestamptz NOT NULL DEFAULT now()
);
-- 기존 미완료 작업을 파괴 없이 등록한다. 실행 중인 예전 Worker는 전환 전에 중지해야 한다.
INSERT INTO document_outbox(job_id)
SELECT id FROM document_jobs WHERE status IN ('pending','processing')
ON CONFLICT(job_id) DO NOTHING;
INSERT INTO schema_version VALUES (4) ON CONFLICT DO NOTHING;
-- 회원과 검색 기본값. 비밀번호와 세션 토큰은 해시만 저장한다.
CREATE TABLE IF NOT EXISTS users (
  id bigserial PRIMARY KEY, email text NOT NULL UNIQUE, password_hash text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS user_profiles (
  user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  age integer, region text, employment text, income_band text,
  interests jsonb NOT NULL DEFAULT '[]'::jsonb,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS user_sessions (
  token_hash text PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS user_sessions_user_idx ON user_sessions(user_id);
INSERT INTO schema_version VALUES (5) ON CONFLICT DO NOTHING;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS age_start integer;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS age_end integer;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS gender_target text;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS income_targets text[];
ALTER TABLE programs ADD COLUMN IF NOT EXISTS job_targets text[];
ALTER TABLE programs ADD COLUMN IF NOT EXISTS hh_targets text[];
ALTER TABLE programs ADD COLUMN IF NOT EXISTS special_targets text[];
ALTER TABLE programs ADD COLUMN IF NOT EXISTS life_targets text[];
ALTER TABLE programs ADD COLUMN IF NOT EXISTS business_only boolean NOT NULL DEFAULT false;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS personal_target boolean;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS conditions_status text;
INSERT INTO schema_version VALUES (6) ON CONFLICT DO NOTHING;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS gender text;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS job text;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS household text;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS income text;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS special text;
ALTER TABLE user_profiles ADD COLUMN IF NOT EXISTS life text;
-- 예전 값(employment·income_band)을 새 필드로 한 번만 옮긴다. 옛 컬럼은 남긴다.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM schema_version WHERE version=7) THEN
    UPDATE user_profiles SET job = CASE employment WHEN '재직자' THEN '직장인' WHEN '구직자' THEN '구직자'
      WHEN '대학생·대학원생' THEN '대학생' END WHERE job IS NULL AND employment IS NOT NULL;
    UPDATE user_profiles SET income = '0~50%' WHERE income_band = '기준 중위소득 50% 이하' AND income IS NULL;
  END IF;
END $$;
INSERT INTO schema_version VALUES (7) ON CONFLICT DO NOTHING;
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
