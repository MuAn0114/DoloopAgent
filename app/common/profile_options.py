"""검색 기본값 선택지와 프로필 형식. 화면·회원 저장·추천 검증이 모두 이곳을 쓴다."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.conditions import HOUSEHOLD_VALUES, INCOME_VALUES, JOB_VALUES, LIFE_VALUES, SPECIAL_VALUES

NONE_VALUE = '해당없음'
GENDERS = ['남', '여']
JOBS = list(JOB_VALUES)
HOUSEHOLDS = list(HOUSEHOLD_VALUES)
INCOMES = list(INCOME_VALUES)
SPECIALS = list(SPECIAL_VALUES) + [NONE_VALUE]
LIVES = list(LIFE_VALUES) + [NONE_VALUE]

REGIONS = ['서울', '부산', '대구', '인천', '광주', '대전', '울산', '세종', '경기',
           '강원', '충북', '충남', '전북', '전남', '경북', '경남', '제주']
# 정부24 공공서비스의 '서비스분야' 값과 같다. 분야별 바로가기 조회에 그대로 쓴다.
INTERESTS = ['생활안정', '고용·창업', '주거·자립', '보육·교육', '보건·의료', '임신·출산',
             '보호·돌봄', '문화·환경', '농림축산어업', '행정·안전']

OPTIONS = {'gender': GENDERS, 'job': JOBS, 'household': HOUSEHOLDS, 'income': INCOMES,
           'special': SPECIALS, 'life': LIVES, 'region': REGIONS, 'interests': INTERESTS}


def invalid_fields(profile):
    """선택지 밖의 값을 가진 항목 이름 목록. 비어 있는 값은 허용한다."""
    bad = [name for name in ('gender', 'job', 'household', 'income', 'special', 'life', 'region')
           if profile.get(name) not in (None, '') and profile[name] not in OPTIONS[name]]
    if any(value not in INTERESTS for value in profile.get('interests') or []):
        bad.append('interests')
    return bad


class RecommendationProfile(BaseModel):
    model_config = ConfigDict(extra='forbid')

    age: int | None = Field(default=None, ge=0, le=120)
    gender: Literal['남', '여'] | None = None
    job: Literal[JOB_VALUES] | None = None
    household: Literal[HOUSEHOLD_VALUES] | None = None
    income: Literal[INCOME_VALUES] | None = None
    special: Literal[SPECIAL_VALUES + (NONE_VALUE,)] | None = None
    life: Literal[LIFE_VALUES + (NONE_VALUE,)] | None = None
    # 지역·관심 분야는 검색 힌트일 뿐 자격 필터가 아니다.
    region: str | None = Field(default=None, max_length=80)
    interests: list[str] = Field(default_factory=list, max_length=10)

    @field_validator('region')
    @classmethod
    def _region_in_options(cls, value):
        if value is not None and value not in REGIONS:
            raise ValueError('region')
        return value

    @field_validator('interests')
    @classmethod
    def _interests_in_options(cls, values):
        if any(value not in INTERESTS for value in values):
            raise ValueError('interests')
        return values
