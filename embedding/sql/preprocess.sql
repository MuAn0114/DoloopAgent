-- =====================================================================
-- 공공서비스(혜택) 데이터 전처리 (SQL)
-- 필요한 테이블:
--   staging_public_service : 공공서비스 목록 (CSV Import한 원본)
--   support_conditions     : 지원조건 (AS로 이름 바꾼 테이블: gender_male, age_start, job_seeker ...)
-- 만들어지는 테이블:
--   1) public_service_clean : 서비스 정보 정제본 (10,894건)
--   2) agent_conditions     : 지원조건 요약본   (10,894건)
--   3) agent_dataset        : 1+2 병합, 개인 대상만 (9,175건)
-- 파일 전체를 F5로 실행. 다시 실행해도 됨 (DROP 포함)
-- =====================================================================

DROP TABLE IF EXISTS agent_dataset;
DROP TABLE IF EXISTS agent_conditions;
DROP TABLE IF EXISTS public_service_clean;


-- ---------------------------------------------------------------------
-- 1) 서비스 정보 정제
--    공백 제거, 숫자/날짜 변환, '||' 구분자 정리
--    선정기준(90% 결측), 접수기관(92% 결측) 제외
-- ---------------------------------------------------------------------
CREATE TABLE public_service_clean AS
SELECT
    TRIM(service_id)                                      AS service_id,
    TRIM(service_nm)                                      AS service_nm,
    TRIM(service_field)                                   AS service_field,
    TRIM(support_type)                                    AS support_type,
    TRIM(purpose_summary)                                 AS purpose_summary,
    TRIM(support_target)                                  AS support_target,
    TRIM(support_content)                                 AS support_content,
    TRIM(apply_method)                                    AS apply_method,
    TRIM(deadline_type)                                   AS deadline_type,
    TRIM(apply_deadline)                                  AS apply_deadline,
    TRIM(detail_url)                                      AS detail_url,
    REPLACE(TRIM(phone), '||', E'\n')                     AS phone,
    TRIM(org_nm)                                          AS org_nm,
    TRIM(org_code)                                        AS org_code,
    TRIM(org_type)                                        AS org_type,
    TRIM(dept_nm)                                         AS dept_nm,
    REPLACE(TRIM(user_type), '||', ', ')                  AS user_type,
    NULLIF(TRIM(view_cnt), '')::int                       AS view_cnt,
    TO_TIMESTAMP(NULLIF(TRIM(registered_at), ''), 'YYYYMMDDHH24MISS')::timestamp AS registered_at,
    TO_TIMESTAMP(NULLIF(TRIM(modified_at),   ''), 'YYYYMMDDHH24MISS')::timestamp AS modified_at
FROM staging_public_service;

ALTER TABLE public_service_clean ADD PRIMARY KEY (service_id);


-- ---------------------------------------------------------------------
-- 2) 지원조건 요약 (support_conditions 50개 컬럼 -> 10개 컬럼)
--    그룹 안에서 일부만 true = 실제 제한 -> 허용 대상 목록(배열)
--    전부 true 또는 전부 false = 제한 없음 -> NULL
--    (컬럼이 true/false 든 'Y'/빈칸 이든 동작하도록 ::text 로 비교)
-- ---------------------------------------------------------------------
CREATE TABLE agent_conditions AS
WITH b AS (
    SELECT
        service_id,
        NULLIF(age_start::text, '')::int AS age_start,
        NULLIF(age_end::text,   '')::int AS age_end,
        COALESCE(gender_male::text            IN ('true','Y'), false) AS g_m,
        COALESCE(gender_female::text          IN ('true','Y'), false) AS g_f,
        COALESCE(income_0_50::text            IN ('true','Y'), false) AS i1,
        COALESCE(income_51_75::text           IN ('true','Y'), false) AS i2,
        COALESCE(income_76_100::text          IN ('true','Y'), false) AS i3,
        COALESCE(income_101_200::text         IN ('true','Y'), false) AS i4,
        COALESCE(income_over_200::text        IN ('true','Y'), false) AS i5,
        COALESCE(job_farmer::text             IN ('true','Y'), false) AS j1,
        COALESCE(job_fisher::text             IN ('true','Y'), false) AS j2,
        COALESCE(job_livestock::text          IN ('true','Y'), false) AS j3,
        COALESCE(job_forestry::text           IN ('true','Y'), false) AS j4,
        COALESCE(job_elementary_student::text IN ('true','Y'), false) AS j5,
        COALESCE(job_middle_student::text     IN ('true','Y'), false) AS j6,
        COALESCE(job_high_student::text       IN ('true','Y'), false) AS j7,
        COALESCE(job_univ_student::text       IN ('true','Y'), false) AS j8,
        COALESCE(job_none::text               IN ('true','Y'), false) AS j9,
        COALESCE(job_worker::text             IN ('true','Y'), false) AS j10,
        COALESCE(job_seeker::text             IN ('true','Y'), false) AS j11,
        COALESCE(hh_multicultural::text       IN ('true','Y'), false) AS h1,
        COALESCE(hh_north_defector::text      IN ('true','Y'), false) AS h2,
        COALESCE(hh_single_parent::text       IN ('true','Y'), false) AS h3,
        COALESCE(hh_single_person::text       IN ('true','Y'), false) AS h4,
        COALESCE(hh_none::text                IN ('true','Y'), false) AS h5,
        COALESCE(hh_multi_child::text         IN ('true','Y'), false) AS h6,
        COALESCE(hh_homeless::text            IN ('true','Y'), false) AS h7,
        COALESCE(hh_new_resident::text        IN ('true','Y'), false) AS h8,
        COALESCE(hh_extended_family::text     IN ('true','Y'), false) AS h9,
        COALESCE(special_disabled::text       IN ('true','Y'), false) AS s1,
        COALESCE(special_veteran::text        IN ('true','Y'), false) AS s2,
        COALESCE(special_patient::text        IN ('true','Y'), false) AS s3,
        COALESCE(life_pre_parent::text        IN ('true','Y'), false) AS l1,
        COALESCE(life_pregnant::text          IN ('true','Y'), false) AS l2,
        COALESCE(life_birth_adoption::text    IN ('true','Y'), false) AS l3,
        COALESCE(biz_pre_startup::text        IN ('true','Y'), false) AS b1,
        COALESCE(biz_operating::text          IN ('true','Y'), false) AS b2,
        COALESCE(biz_closing::text            IN ('true','Y'), false) AS b3,
        COALESCE(biz_restaurant::text         IN ('true','Y'), false) AS b4,
        COALESCE(biz_manufacturing::text      IN ('true','Y'), false) AS b5,
        COALESCE(biz_other::text              IN ('true','Y'), false) AS b6,
        COALESCE(corp_sme::text               IN ('true','Y'), false) AS c1,
        COALESCE(corp_welfare_facility::text  IN ('true','Y'), false) AS c2,
        COALESCE(corp_organization::text      IN ('true','Y'), false) AS c3,
        COALESCE(corp_manufacturing::text     IN ('true','Y'), false) AS c4,
        COALESCE(corp_agri_forest_fish::text  IN ('true','Y'), false) AS c5,
        COALESCE(corp_ict::text               IN ('true','Y'), false) AS c6,
        COALESCE(corp_other::text             IN ('true','Y'), false) AS c7
    FROM support_conditions
),
t AS (
    SELECT
        service_id, age_start, age_end,
        g_f AND NOT g_m AS women_only,
        ARRAY_REMOVE(ARRAY[
            CASE WHEN i1 THEN '0~50%' END,    CASE WHEN i2 THEN '51~75%' END,
            CASE WHEN i3 THEN '76~100%' END,  CASE WHEN i4 THEN '101~200%' END,
            CASE WHEN i5 THEN '200%초과' END
        ], NULL) AS income_arr,                                        -- 전체 5개
        ARRAY_REMOVE(ARRAY[
            CASE WHEN j1 THEN '농업인' END,   CASE WHEN j2 THEN '어업인' END,
            CASE WHEN j3 THEN '축산업인' END, CASE WHEN j4 THEN '임업인' END,
            CASE WHEN j5 THEN '초등학생' END, CASE WHEN j6 THEN '중학생' END,
            CASE WHEN j7 THEN '고등학생' END, CASE WHEN j8 THEN '대학생' END,
            CASE WHEN j9 THEN '해당없음' END, CASE WHEN j10 THEN '직장인' END,
            CASE WHEN j11 THEN '구직자' END
        ], NULL) AS job_arr,                                           -- 전체 11개
        ARRAY_REMOVE(ARRAY[
            CASE WHEN h1 THEN '다문화가족' END,   CASE WHEN h2 THEN '북한이탈주민' END,
            CASE WHEN h3 THEN '한부모가정' END,   CASE WHEN h4 THEN '1인가구' END,
            CASE WHEN h5 THEN '해당없음' END,     CASE WHEN h6 THEN '다자녀가구' END,
            CASE WHEN h7 THEN '무주택세대' END,   CASE WHEN h8 THEN '신규전입' END,
            CASE WHEN h9 THEN '확대가족' END
        ], NULL) AS hh_arr,                                            -- 전체 9개
        ARRAY_REMOVE(ARRAY[
            CASE WHEN s1 THEN '장애인' END, CASE WHEN s2 THEN '국가보훈대상자' END,
            CASE WHEN s3 THEN '질병/질환자' END
        ], NULL) AS special_arr,                                       -- 전체 3개
        ARRAY_REMOVE(ARRAY[
            CASE WHEN l1 THEN '예비부모/난임' END, CASE WHEN l2 THEN '임산부' END,
            CASE WHEN l3 THEN '출산/입양' END
        ], NULL) AS life_arr,                                          -- 전체 3개
        (b1 OR b2 OR b3 OR b4 OR b5 OR b6) AND NOT (b1 AND b2 AND b3 AND b4 AND b5 AND b6) AS biz_limited,
        (c1 OR c2 OR c3 OR c4 OR c5 OR c6 OR c7) AND NOT (c1 AND c2 AND c3 AND c4 AND c5 AND c6 AND c7) AS corp_limited
    FROM b
)
SELECT
    service_id,
    age_start,
    age_end,
    women_only,
    CASE WHEN CARDINALITY(income_arr)  BETWEEN 1 AND 4  THEN income_arr  END AS income_targets,
    CASE WHEN CARDINALITY(job_arr)     BETWEEN 1 AND 10 THEN job_arr     END AS job_targets,
    CASE WHEN CARDINALITY(hh_arr)      BETWEEN 1 AND 8  THEN hh_arr      END AS hh_targets,
    CASE WHEN CARDINALITY(special_arr) BETWEEN 1 AND 2  THEN special_arr END AS special_targets,
    CASE WHEN CARDINALITY(life_arr)    BETWEEN 1 AND 2  THEN life_arr    END AS life_targets,
    biz_limited OR corp_limited                                             AS business_only
FROM t;

ALTER TABLE agent_conditions ADD PRIMARY KEY (service_id);


-- ---------------------------------------------------------------------
-- 3) 병합: 에이전트용 최종 데이터
--    나이 정보 있음 + 사업자·법인 전용 아님 + 개인 대상
-- ---------------------------------------------------------------------
CREATE TABLE agent_dataset AS
SELECT
    s.service_id, s.service_nm, s.service_field, s.support_type,
    c.age_start, c.age_end,
    NOT (c.age_start = 0 AND c.age_end = 120) AS age_limited,
    c.women_only, c.income_targets, c.job_targets, c.hh_targets,
    c.special_targets, c.life_targets,
    s.purpose_summary, s.support_target, s.support_content, s.apply_method,
    s.deadline_type, s.apply_deadline, s.detail_url, s.phone,
    s.org_nm, s.org_type, s.view_cnt, s.modified_at
FROM public_service_clean s
JOIN agent_conditions c ON c.service_id = s.service_id
WHERE c.age_start IS NOT NULL
  AND c.age_end   IS NOT NULL
  AND NOT c.business_only
  AND s.user_type LIKE '%개인%';

ALTER TABLE agent_dataset ADD PRIMARY KEY (service_id);


-- ---------------------------------------------------------------------
-- 확인: 10894 / 10894 / 9175
-- ---------------------------------------------------------------------
SELECT
    (SELECT COUNT(*) FROM public_service_clean) AS public_service_clean,
    (SELECT COUNT(*) FROM agent_conditions)     AS agent_conditions,
    (SELECT COUNT(*) FROM agent_dataset)        AS agent_dataset;
