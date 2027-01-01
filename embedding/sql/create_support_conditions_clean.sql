-- =====================================================================
-- 지원조건 정제 테이블: staging_support_conditions (ja 코드) -> support_conditions (읽기 쉬운 이름)
--
-- 값 규칙 (실제 데이터 10,894건 확인 결과)
--   * 조건 컬럼: 'Y' = 해당 대상이 받을 수 있음, 빈칸(NULL) = 해당 안 됨  -> boolean
--   * 나이: 숫자 또는 빈칸. 0 ~ 120 은 사실상 '나이 제한 없음'           -> int
--
-- 다시 만들 때는 맨 위 DROP 줄까지 같이 실행하면 됩니다.
-- =====================================================================

DROP TABLE IF EXISTS support_conditions;

CREATE TABLE support_conditions AS
SELECT
    service_id,
    service_nm,

    -- 성별
    COALESCE(ja0101 = 'Y', false) AS gender_male,              -- 남성
    COALESCE(ja0102 = 'Y', false) AS gender_female,            -- 여성

    -- 나이
    NULLIF(ja0110, '')::int       AS age_start,                -- 대상연령(시작)
    NULLIF(ja0111, '')::int       AS age_end,                  -- 대상연령(종료)

    -- 소득 (기준 중위소득)
    COALESCE(ja0201 = 'Y', false) AS income_0_50,              -- 중위소득 0~50%
    COALESCE(ja0202 = 'Y', false) AS income_51_75,             -- 중위소득 51~75%
    COALESCE(ja0203 = 'Y', false) AS income_76_100,            -- 중위소득 76~100%
    COALESCE(ja0204 = 'Y', false) AS income_101_200,           -- 중위소득 101~200%
    COALESCE(ja0205 = 'Y', false) AS income_over_200,          -- 중위소득 200% 초과

    -- 생애/임신·출산
    COALESCE(ja0301 = 'Y', false) AS life_pre_parent,          -- 예비부모/난임
    COALESCE(ja0302 = 'Y', false) AS life_pregnant,            -- 임산부
    COALESCE(ja0303 = 'Y', false) AS life_birth_adoption,      -- 출산/입양

    -- 직업
    COALESCE(ja0313 = 'Y', false) AS job_farmer,               -- 농업인
    COALESCE(ja0314 = 'Y', false) AS job_fisher,               -- 어업인
    COALESCE(ja0315 = 'Y', false) AS job_livestock,            -- 축산업인
    COALESCE(ja0316 = 'Y', false) AS job_forestry,             -- 임업인
    COALESCE(ja0317 = 'Y', false) AS job_elementary_student,   -- 초등학생
    COALESCE(ja0318 = 'Y', false) AS job_middle_student,       -- 중학생
    COALESCE(ja0319 = 'Y', false) AS job_high_student,         -- 고등학생
    COALESCE(ja0320 = 'Y', false) AS job_univ_student,         -- 대학생/대학원생
    COALESCE(ja0322 = 'Y', false) AS job_none,                 -- 해당사항없음(직업)
    COALESCE(ja0326 = 'Y', false) AS job_worker,               -- 근로자/직장인
    COALESCE(ja0327 = 'Y', false) AS job_seeker,               -- 구직자/실업자

    -- 특수 대상
    COALESCE(ja0328 = 'Y', false) AS special_disabled,         -- 장애인
    COALESCE(ja0329 = 'Y', false) AS special_veteran,          -- 국가보훈대상자
    COALESCE(ja0330 = 'Y', false) AS special_patient,          -- 질병/질환자

    -- 가구 형태
    COALESCE(ja0401 = 'Y', false) AS hh_multicultural,         -- 다문화가족
    COALESCE(ja0402 = 'Y', false) AS hh_north_defector,        -- 북한이탈주민
    COALESCE(ja0403 = 'Y', false) AS hh_single_parent,         -- 한부모가정/조손가정
    COALESCE(ja0404 = 'Y', false) AS hh_single_person,         -- 1인가구
    COALESCE(ja0410 = 'Y', false) AS hh_none,                  -- 해당사항없음(가구)
    COALESCE(ja0411 = 'Y', false) AS hh_multi_child,           -- 다자녀가구
    COALESCE(ja0412 = 'Y', false) AS hh_homeless,              -- 무주택세대
    COALESCE(ja0413 = 'Y', false) AS hh_new_resident,          -- 신규전입
    COALESCE(ja0414 = 'Y', false) AS hh_extended_family,       -- 확대가족

    -- 소상공인
    COALESCE(ja1101 = 'Y', false) AS biz_pre_startup,          -- 예비창업자
    COALESCE(ja1102 = 'Y', false) AS biz_operating,            -- 영업중
    COALESCE(ja1103 = 'Y', false) AS biz_closing,              -- 생계곤란/폐업예정자
    COALESCE(ja1201 = 'Y', false) AS biz_restaurant,           -- 음식점업
    COALESCE(ja1202 = 'Y', false) AS biz_manufacturing,        -- 제조업
    COALESCE(ja1299 = 'Y', false) AS biz_other,                -- 기타업종

    -- 법인/단체
    COALESCE(ja2101 = 'Y', false) AS corp_sme,                 -- 중소기업
    COALESCE(ja2102 = 'Y', false) AS corp_welfare_facility,    -- 사회복지시설
    COALESCE(ja2103 = 'Y', false) AS corp_organization,        -- 기관/단체
    COALESCE(ja2201 = 'Y', false) AS corp_manufacturing,       -- 제조업
    COALESCE(ja2202 = 'Y', false) AS corp_agri_forest_fish,    -- 농업,임업 및 어업
    COALESCE(ja2203 = 'Y', false) AS corp_ict,                 -- 정보통신업
    COALESCE(ja2299 = 'Y', false) AS corp_other                -- 기타업종
FROM staging_support_conditions;

ALTER TABLE support_conditions ADD PRIMARY KEY (service_id);

-- 확인
SELECT COUNT(*) AS total,
       COUNT(age_start) AS has_age,
       SUM(CASE WHEN age_start = 0 AND age_end = 120 THEN 1 ELSE 0 END) AS no_age_limit
FROM support_conditions;
