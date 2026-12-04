"""API에서 받는 프로필과 반환할 조건 비교 결과의 형식을 정의한다."""

from typing import Literal
from pydantic import BaseModel


class Finding(BaseModel):
    """조건 하나의 비교 상태와 이유."""
    field: str
    status: Literal['match', 'unknown', 'mismatch']
    reason: str


class Recommendation(BaseModel):
    """지원사업 원문과 확인 보류 정보를 전달한다."""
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
