-- 지원조건 스테이징 테이블 (컬럼 순서 = support_conditions.csv 순서)
CREATE TABLE staging_support_conditions (
    service_id  TEXT,  -- 공공서비스 고유 식별자
    service_nm  TEXT,  -- 서비스명
    ja0101      TEXT,  -- 남성
    ja0102      TEXT,  -- 여성
    ja0110      TEXT,  -- 대상연령(시작)
    ja0111      TEXT,  -- 대상연령(종료)
    ja0201      TEXT,  -- 중위소득 0~50%
    ja0202      TEXT,  -- 중위소득 51~75%
    ja0203      TEXT,  -- 중위소득 76~100%
    ja0204      TEXT,  -- 중위소득 101~200%
    ja0205      TEXT,  -- 중위소득 200% 초과
    ja0301      TEXT,  -- 예비부모/난임
    ja0302      TEXT,  -- 임산부
    ja0303      TEXT,  -- 출산/입양
    ja0313      TEXT,  -- 농업인
    ja0314      TEXT,  -- 어업인
    ja0315      TEXT,  -- 축산업인
    ja0316      TEXT,  -- 임업인
    ja0317      TEXT,  -- 초등학생
    ja0318      TEXT,  -- 중학생
    ja0319      TEXT,  -- 고등학생
    ja0320      TEXT,  -- 대학생/대학원생
    ja0322      TEXT,  -- 해당사항없음(직업)
    ja0326      TEXT,  -- 근로자/직장인
    ja0327      TEXT,  -- 구직자/실업자
    ja0328      TEXT,  -- 장애인
    ja0329      TEXT,  -- 국가보훈대상자
    ja0330      TEXT,  -- 질병/질환자
    ja0401      TEXT,  -- 다문화가족
    ja0402      TEXT,  -- 북한이탈주민
    ja0403      TEXT,  -- 한부모가정/조손가정
    ja0404      TEXT,  -- 1인가구
    ja0410      TEXT,  -- 해당사항없음(가구)
    ja0411      TEXT,  -- 다자녀가구
    ja0412      TEXT,  -- 무주택세대
    ja0413      TEXT,  -- 신규전입
    ja0414      TEXT,  -- 확대가족
    ja1101      TEXT,  -- 예비창업자
    ja1102      TEXT,  -- 영업중
    ja1103      TEXT,  -- 생계곤란/폐업예정자
    ja1201      TEXT,  -- 음식점업
    ja1202      TEXT,  -- 제조업(소상공인)
    ja1299      TEXT,  -- 기타업종(소상공인)
    ja2101      TEXT,  -- 중소기업
    ja2102      TEXT,  -- 사회복지시설
    ja2103      TEXT,  -- 기관/단체
    ja2201      TEXT,  -- 제조업(법인)
    ja2202      TEXT,  -- 농업,임업 및 어업
    ja2203      TEXT,  -- 정보통신업
    ja2299      TEXT  -- 기타업종(법인)
);
