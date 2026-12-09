-- =====================================================================
-- serviceList 원본(public_service.csv)을 받을 임시 테이블 (전부 TEXT)
-- 만든 뒤 pgAdmin Import: Encoding UTF8, Header 켜기, Escape "
-- =====================================================================
CREATE TABLE staging_public_service (
    service_id         text,   -- 서비스ID
    support_type       text,   -- 지원유형
    service_nm         text,   -- 서비스명
    purpose_summary    text,   -- 서비스목적요약
    support_target     text,   -- 지원대상
    selection_criteria text,   -- 선정기준
    support_content    text,   -- 지원내용
    apply_method       text,   -- 신청방법
    apply_deadline     text,   -- 신청기한
    detail_url         text,   -- 상세조회URL
    org_code           text,   -- 소관기관코드
    org_nm             text,   -- 소관기관명
    dept_nm            text,   -- 부서명
    view_cnt           text,   -- 조회수
    org_type           text,   -- 소관기관유형
    user_type          text,   -- 사용자구분
    service_field      text,   -- 서비스분야
    reception_org      text,   -- 접수기관
    phone              text,   -- 전화문의
    registered_at      text,   -- 등록일시
    modified_at        text,   -- 수정일시
    deadline_type      text    -- 신청기한유형
);
