-- =====================================================================
-- 1. 임베딩한 문장의 지문(doc_hash) 채우기
-- =====================================================================
UPDATE service_embedding e
-- 벡터 테이블을 수정
SET doc_hash = md5(CONCAT_WS(' ', a.service_nm, a.service_field, a.purpose_summary,
                                  a.support_target, a.support_content))
-- build_vectors.py 가 임베딩한 문장과 똑같이 이어 붙인 뒤 md5 지문으로 저장
FROM agent_dataset a
-- 원본 테이블에서
WHERE a.service_id = e.service_id;
-- service_id 가 같은 사업끼리 매칭


-- =====================================================================
-- 2. 매핑 확인
-- =====================================================================
SELECT
    (SELECT COUNT(*) FROM agent_dataset)                          AS 원본,
-- 원본 사업 수 (9175)
    (SELECT COUNT(*) FROM service_embedding)                      AS 벡터,
-- 벡터 수 (9175)
    (SELECT COUNT(*) FROM agent_dataset a
      WHERE NOT EXISTS (SELECT 1 FROM service_embedding e
                        WHERE e.service_id = a.service_id))       AS 벡터없는사업,
-- 원본에는 있는데 벡터가 없는 사업 (0 이어야 함)
    (SELECT COUNT(*) FROM service_embedding WHERE doc_hash IS NULL) AS 지문없음;
-- 지문이 비어 있는 벡터 (0 이어야 함)


-- =====================================================================
-- 3. 벡터 검색 확인: '청년 월세 지원'과 뜻이 비슷한 사업 (조건 필터 + 유사도 정렬)
-- =====================================================================
SELECT a.service_nm,
-- 서비스명
       ROUND((1 - (e.embedding <=> q.embedding))::numeric, 3) AS 유사도
-- <=> : 코사인 거리 (0에 가까울수록 비슷) -> 1에서 빼서 유사도로 표시
FROM agent_dataset a
JOIN service_embedding e ON e.service_id = a.service_id
-- 원본과 벡터를 service_id 로 매핑
CROSS JOIN (SELECT e2.embedding
            FROM service_embedding e2
            JOIN agent_dataset a2 ON a2.service_id = e2.service_id
            WHERE a2.service_nm = '청년 월세 지원'
            LIMIT 1) q
-- 기준 벡터: '청년 월세 지원' 사업의 벡터 (질문 벡터 대신 사용)
WHERE 25 BETWEEN a.age_start AND a.age_end
  AND (a.job_targets    IS NULL OR '구직자'  = ANY(a.job_targets))
  AND (a.hh_targets     IS NULL OR '1인가구' = ANY(a.hh_targets))
  AND (a.income_targets IS NULL OR '0~50%'   = ANY(a.income_targets))
  AND a.special_targets IS NULL
  AND a.life_targets    IS NULL
  AND NOT a.women_only
-- 추천 쿼리와 같은 자격 조건
ORDER BY e.embedding <=> q.embedding
-- 뜻이 가까운 순
LIMIT 10;
-- 상위 10건
