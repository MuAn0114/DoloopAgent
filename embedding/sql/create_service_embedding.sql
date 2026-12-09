-- =====================================================================
-- 벡터 테이블 만들기 (WSL pgvector 서버 5433 / welfare DB)
-- =====================================================================
CREATE TABLE service_embedding (
-- 사업별 임베딩 벡터를 저장하는 테이블
    service_id  text PRIMARY KEY,
-- agent_dataset 과 연결하는 키 (FK는 걸지 않음: preprocess.sql 이 agent_dataset 을 DROP 하기 때문)
    embedding   vector(384) NOT NULL,
-- 임베딩 벡터 (multilingual-e5-small = 384차원)
    doc_hash    text,
-- 임베딩한 문장의 지문(md5). 나중에 동기화할 때 설명글이 바뀌었는지 비교하는 용도
    model_name  text NOT NULL DEFAULT 'intfloat/multilingual-e5-small',
-- 어떤 모델로 만든 벡터인지 기록
    embedded_at timestamp NOT NULL DEFAULT now()
-- 벡터를 저장한 시각
);
