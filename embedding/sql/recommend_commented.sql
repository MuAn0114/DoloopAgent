-- =====================================================================
-- 6. 추천 쿼리 (예: 25세, 구직자, 1인가구, 중위소득 50% 이하, 남성)
-- =====================================================================
SELECT service_nm, age_start, age_end, job_targets, hh_targets, support_content, detail_url
-- 보여줄 컬럼: 서비스명, 나이, 직업·가구 조건, 지원내용, 상세URL
FROM agent_dataset
-- 에이전트용 최종 테이블
WHERE 25 BETWEEN age_start AND age_end
-- 25세가 대상 나이 범위 안에 있는 사업
  AND (job_targets    IS NULL OR '구직자'  = ANY(job_targets))
-- 직업 제한이 없거나(NULL), 허용 목록에 '구직자'가 있는 사업 (= ANY : 배열 안에 있는지)
  AND (hh_targets     IS NULL OR '1인가구' = ANY(hh_targets))
-- 가구 제한이 없거나, 허용 목록에 '1인가구'가 있는 사업
  AND (income_targets IS NULL OR '0~50%'   = ANY(income_targets))
-- 소득 제한이 없거나, 허용 목록에 '0~50%'가 있는 사업
  AND special_targets IS NULL
-- 장애·보훈·질병 조건이 있는 사업 제외
  AND life_targets    IS NULL
-- 임신·출산 조건이 있는 사업 제외
  AND NOT women_only
-- 여성 전용 사업 제외
ORDER BY age_end - age_start, view_cnt DESC NULLS LAST;
-- 나이 범위가 좁은 순(내 나이대 맞춤) -> 같으면 조회수 높은 순, 조회수 없으면 맨 뒤
-- 정상 결과: 1,323건 / 사용자가 바뀌면 25, '구직자', '1인가구', '0~50%' 자리만 변경


-- =====================================================================
-- 7. 조건을 보기 좋게 표시
-- =====================================================================
SELECT
-- 검색
    service_nm,
-- 서비스명
    COALESCE(ARRAY_TO_STRING(hh_targets, ', '),     '제한없음') AS 가구조건,
    COALESCE(ARRAY_TO_STRING(job_targets, ', '),    '제한없음') AS 직업조건,
    COALESCE(ARRAY_TO_STRING(income_targets, ', '), '제한없음') AS 소득조건
-- ARRAY_TO_STRING : {다자녀가구,무주택세대} -> '다자녀가구, 무주택세대'
-- COALESCE(..., '제한없음') : NULL(제한 없음)이면 '제한없음'으로 표시
-- AS : 결과 컬럼 이름 변경
-- '해당없음'은 다른 뜻의 실제 값이라 NULL은 '제한없음'으로 구분
FROM agent_dataset
-- 테이블
LIMIT 20;
-- 20행까지만
