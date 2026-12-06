"""검색 기본값 선택지와 프로필 형식. 화면·회원 저장·추천 검증이 모두 이곳을 쓴다."""
from pydantic import BaseModel, Field


class RecommendationProfile(BaseModel):
    age: int | None = Field(default=None, ge=0, le=120)
    region: str | None = Field(default=None, max_length=80)
    employment: str | None = Field(default=None, max_length=80)
    income_band: str | None = Field(default=None, max_length=80)
    interests: list[str] = Field(default_factory=list, max_length=10)


REGIONS = ['서울', '부산', '대구', '인천', '광주', '대전', '울산', '세종', '경기',
           '강원', '충북', '충남', '전북', '전남', '경북', '경남', '제주']
EMPLOYMENT = ['재직자', '구직자', '대학생·대학원생', '자영업자·소상공인', '프리랜서',
              '농어업인', '무직·휴직', '은퇴']
INCOME_BANDS = ['기준 중위소득 50% 이하', '기준 중위소득 50~100%', '기준 중위소득 100~150%',
                '기준 중위소득 150% 초과', '잘 모름']
# 정부24 공공서비스의 '서비스분야' 값과 같다. 분야별 바로가기 조회에 그대로 쓴다.
INTERESTS = ['생활안정', '고용·창업', '주거·자립', '보육·교육', '보건·의료', '임신·출산',
             '보호·돌봄', '문화·환경', '농림축산어업', '행정·안전']

OPTIONS = {'region': REGIONS, 'employment': EMPLOYMENT, 'income_band': INCOME_BANDS, 'interests': INTERESTS}


def invalid_fields(profile):
    """선택지 밖의 값을 가진 항목 이름 목록. 비어 있는 값은 허용한다."""
    bad = [name for name in ('region', 'employment', 'income_band')
           if profile.get(name) not in (None, '') and profile[name] not in OPTIONS[name]]
    if any(value not in INTERESTS for value in profile.get('interests') or []):
        bad.append('interests')
    return bad
