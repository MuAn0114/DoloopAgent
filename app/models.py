"""API에서 받는 프로필과 반환할 조건 비교 결과의 형식을 정의한다."""

from typing import Literal
from pydantic import BaseModel, Field


class Profile(BaseModel):
    """사용자가 입력하는 선택적 조건. 누락된 정보는 None으로 전달한다."""
    age: int | None = Field(default=None, ge=0, le=120)
    region: str | None = None
    employment: str | None = None
    income_band: str | None = None
    interests: list[str] = Field(default_factory=list)


class Request(BaseModel):
    """추천 요청 본문: profile 객체를 포함한다."""
    profile: Profile


class Finding(BaseModel):
    """조건 하나의 비교 상태와 이유."""
    field: str
    status: Literal['match', 'unknown', 'mismatch']
    reason: str


class Recommendation(BaseModel):
    """가상 사업 하나의 정보·조건 비교·모델 설명."""
    id: str
    title: str
    status: Literal['match', 'unknown', 'mismatch']
    reasons: list[Finding]
    benefit: str
    apply_period: str
    source_url: str | None
    collected_at: str | None
    updated_at: str | None
    freshness: str
    missing_information: list[str]
    explanation: str


class Response(BaseModel):
    """주의 문구와 추천 목록을 담는 API 응답."""
    notice: str
    model: str
    recommendations: list[Recommendation]
