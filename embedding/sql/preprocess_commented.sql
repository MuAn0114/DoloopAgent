-- =====================================================================
-- 1. 기존 결과 테이블 삭제
-- =====================================================================
DROP TABLE IF EXISTS agent_dataset;
DROP TABLE IF EXISTS agent_conditions;
DROP TABLE IF EXISTS public_service_clean;
-- 이전에 만든 결과 테이블이 있으면 지우고, 없으면 그냥 넘어감 (IF EXISTS)
-- 전처리 SQL을 다시 실행해도 오류 없이 새로 만들기 위한 준비
-- agent_dataset이 나머지 두 테이블로 만들어지므로 agent_dataset부터 지움
-- 원본(staging_public_service, support_conditions)은 지우지 않음


-- =====================================================================
-- 2. 서비스 정보 정제: public_service_clean
-- =====================================================================
CREATE TABLE public_service_clean AS
-- 아래 SELECT 결과를 public_service_clean 이라는 새 테이블로 저장
SELECT
-- 가져올 컬럼 목록 시작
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
-- TRIM: 앞뒤 공백 제거 / AS: 결과 컬럼 이름
    REPLACE(TRIM(phone), '||', E'\n')                     AS phone,
-- 전화번호 여러 개를 묶던 '||' 를 줄바꿈으로 변경
    TRIM(org_nm)                                          AS org_nm,
    TRIM(org_code)                                        AS org_code,
    TRIM(org_type)                                        AS org_type,
    TRIM(dept_nm)                                         AS dept_nm,
-- 기관 정보 공백 제거
    REPLACE(TRIM(user_type), '||', ', ')                  AS user_type,
-- 사용자구분 '개인||가구' -> '개인, 가구'
    NULLIF(TRIM(view_cnt), '')::int                       AS view_cnt,
-- 빈 문자열은 NULL로 바꾸고(NULLIF), 조회수를 정수로 변환(::int)
    TO_TIMESTAMP(NULLIF(TRIM(registered_at), ''), 'YYYYMMDDHH24MISS')::timestamp AS registered_at,
    TO_TIMESTAMP(NULLIF(TRIM(modified_at),   ''), 'YYYYMMDDHH24MISS')::timestamp AS modified_at
-- '20261110202941' -> 2026-11-10 20:29:41 날짜시간으로 변환
-- 결측 90% 이상인 selection_criteria(선정기준), reception_org(접수기관)는 넣지 않아 제외
FROM staging_public_service;
-- 원본 테이블 (CSV Import한 공공서비스 목록, 전부 TEXT)

ALTER TABLE public_service_clean ADD PRIMARY KEY (service_id);
-- service_id 를 기본키로 지정 (중복 방지, 조회·조인 속도 향상, pgAdmin 편집 잠금 해제)


-- =====================================================================
-- 3. 지원조건 요약: agent_conditions (50개 컬럼 -> 10개 컬럼)
-- =====================================================================
CREATE TABLE agent_conditions AS
-- 아래 결과를 agent_conditions 라는 새 테이블로 저장
WITH b AS (
-- WITH: 중간 계산 결과에 이름(b)을 붙여 아래에서 다시 씀 / 1단계: 값 통일
    SELECT
        service_id,
-- 서비스ID 그대로
        NULLIF(age_start::text, '')::int AS age_start,
        NULLIF(age_end::text,   '')::int AS age_end,
-- 나이를 정수로 변환, 빈칸은 NULL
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
-- 조건 컬럼 48개를 전부 참/거짓으로 통일
-- 컬럼::text IN ('true','Y') : 값이 true 든 'Y' 든 참으로 판단
-- COALESCE(..., false)       : 빈칸(NULL)은 거짓으로 처리
-- AS j1, h4 ...              : 다음 단계에서 쓰기 편하게 짧은 이름으로 변경
    FROM support_conditions
-- AS로 컬럼명을 바꿔 둔 지원조건 테이블
),
t AS (
-- 2단계: 그룹별 허용 대상 목록(배열) 만들기
    SELECT
        service_id, age_start, age_end,
-- 서비스ID, 나이 그대로
        g_f AND NOT g_m AS women_only,
-- 여성은 가능하고 남성은 불가능 = 여성 전용
        ARRAY_REMOVE(ARRAY[
            CASE WHEN i1 THEN '0~50%' END,    CASE WHEN i2 THEN '51~75%' END,
            CASE WHEN i3 THEN '76~100%' END,  CASE WHEN i4 THEN '101~200%' END,
            CASE WHEN i5 THEN '200%초과' END
        ], NULL) AS income_arr,
-- 소득: 참인 구간 이름만 배열로 (예: {0~50%})
-- ARRAY[...]        : 배열 만들기
-- CASE WHEN i1 THEN : 참이면 이름, 아니면 NULL
-- ARRAY_REMOVE(.., NULL) : 배열에서 NULL 빼기
        ARRAY_REMOVE(ARRAY[
            CASE WHEN j1 THEN '농업인' END,   CASE WHEN j2 THEN '어업인' END,
            CASE WHEN j3 THEN '축산업인' END, CASE WHEN j4 THEN '임업인' END,
            CASE WHEN j5 THEN '초등학생' END, CASE WHEN j6 THEN '중학생' END,
            CASE WHEN j7 THEN '고등학생' END, CASE WHEN j8 THEN '대학생' END,
            CASE WHEN j9 THEN '해당없음' END, CASE WHEN j10 THEN '직장인' END,
            CASE WHEN j11 THEN '구직자' END
        ], NULL) AS job_arr,
-- 직업: 참인 직업만 배열로 (예: {대학생,구직자})
        ARRAY_REMOVE(ARRAY[
            CASE WHEN h1 THEN '다문화가족' END,   CASE WHEN h2 THEN '북한이탈주민' END,
            CASE WHEN h3 THEN '한부모가정' END,   CASE WHEN h4 THEN '1인가구' END,
            CASE WHEN h5 THEN '해당없음' END,     CASE WHEN h6 THEN '다자녀가구' END,
            CASE WHEN h7 THEN '무주택세대' END,   CASE WHEN h8 THEN '신규전입' END,
            CASE WHEN h9 THEN '확대가족' END
        ], NULL) AS hh_arr,
-- 가구: 참인 가구 형태만 배열로 (예: {1인가구})
        ARRAY_REMOVE(ARRAY[
            CASE WHEN s1 THEN '장애인' END, CASE WHEN s2 THEN '국가보훈대상자' END,
            CASE WHEN s3 THEN '질병/질환자' END
        ], NULL) AS special_arr,
-- 특수 대상: 장애인, 보훈대상자, 질병/질환자
        ARRAY_REMOVE(ARRAY[
            CASE WHEN l1 THEN '예비부모/난임' END, CASE WHEN l2 THEN '임산부' END,
            CASE WHEN l3 THEN '출산/입양' END
        ], NULL) AS life_arr,
-- 생애: 예비부모/난임, 임산부, 출산/입양
        (b1 OR b2 OR b3 OR b4 OR b5 OR b6) AND NOT (b1 AND b2 AND b3 AND b4 AND b5 AND b6) AS biz_limited,
-- 소상공인 그룹: 하나라도 참이고(OR) 전부 참은 아님(NOT AND) = 소상공인 대상 사업
        (c1 OR c2 OR c3 OR c4 OR c5 OR c6 OR c7) AND NOT (c1 AND c2 AND c3 AND c4 AND c5 AND c6 AND c7) AS corp_limited
-- 법인 그룹: 같은 방식 = 법인·단체 대상 사업
    FROM b
-- 1단계 결과(b)에서 가져옴
)
SELECT
-- 3단계: 최종 컬럼 10개
    service_id,
    age_start,
    age_end,
    women_only,
-- 서비스ID, 나이, 여성 전용 여부 그대로
    CASE WHEN CARDINALITY(income_arr)  BETWEEN 1 AND 4  THEN income_arr  END AS income_targets,
    CASE WHEN CARDINALITY(job_arr)     BETWEEN 1 AND 10 THEN job_arr     END AS job_targets,
    CASE WHEN CARDINALITY(hh_arr)      BETWEEN 1 AND 8  THEN hh_arr      END AS hh_targets,
    CASE WHEN CARDINALITY(special_arr) BETWEEN 1 AND 2  THEN special_arr END AS special_targets,
    CASE WHEN CARDINALITY(life_arr)    BETWEEN 1 AND 2  THEN life_arr    END AS life_targets,
-- CARDINALITY(배열) : 배열 안 항목 수
-- 1개 이상, 전체 미만(소득 5 / 직업 11 / 가구 9 / 특수 3 / 생애 3) = 실제 제한 -> 목록 저장
-- 0개(조건 없음) 또는 전체(누구나 가능) = 제한 없음 -> NULL
    biz_limited OR corp_limited                                             AS business_only
-- 소상공인 또는 법인 대상이면 사업자 전용
FROM t;
-- 2단계 결과(t)에서 가져옴

ALTER TABLE agent_conditions ADD PRIMARY KEY (service_id);
-- service_id 를 기본키로 지정 (다음 단계 JOIN 기준)


-- =====================================================================
-- 4. 병합: agent_dataset (에이전트용 최종 데이터)
-- =====================================================================
CREATE TABLE agent_dataset AS
-- 아래 결과를 agent_dataset 이라는 새 테이블로 저장
SELECT
    s.service_id, s.service_nm, s.service_field, s.support_type,
-- s. : 서비스 정보 테이블(public_service_clean)의 컬럼
    c.age_start, c.age_end,
-- c. : 지원조건 테이블(agent_conditions)의 컬럼
    NOT (c.age_start = 0 AND c.age_end = 120) AS age_limited,
-- 0~120세가 아니면 true = 실제 나이 제한이 있는 사업
    c.women_only, c.income_targets, c.job_targets, c.hh_targets,
    c.special_targets, c.life_targets,
-- 지원조건 컬럼
    s.purpose_summary, s.support_target, s.support_content, s.apply_method,
    s.deadline_type, s.apply_deadline, s.detail_url, s.phone,
    s.org_nm, s.org_type, s.view_cnt, s.modified_at
-- 서비스 내용, 신청 방법, 기관, 조회수 등 안내용 컬럼
FROM public_service_clean s
-- 서비스 정보 테이블, 별칭 s
JOIN agent_conditions c ON c.service_id = s.service_id
-- 지원조건 테이블(별칭 c)을 같은 서비스ID끼리 병합
WHERE c.age_start IS NOT NULL
  AND c.age_end   IS NOT NULL
-- 나이 정보가 없는 사업 제외 (대부분 법인용)
  AND NOT c.business_only
-- 사업자·법인 전용 사업 제외
  AND s.user_type LIKE '%개인%';
-- 사용자구분에 '개인'이 들어간 사업만 (LIKE '%개인%' : '개인'을 포함)

ALTER TABLE agent_dataset ADD PRIMARY KEY (service_id);
-- 최종 테이블의 service_id 를 기본키로 지정


-- =====================================================================
-- 5. 결과 건수 확인
-- =====================================================================
SELECT
    (SELECT COUNT(*) FROM public_service_clean) AS public_service_clean,
    (SELECT COUNT(*) FROM agent_conditions)     AS agent_conditions,
    (SELECT COUNT(*) FROM agent_dataset)        AS agent_dataset;
-- 세 테이블의 행 수를 한 줄로 표시 (괄호 안 SELECT = 서브쿼리)
-- 정상 결과: 10894 / 10894 / 9175
