from typing import Literal
from pydantic import BaseModel, Field


class Profile(BaseModel):
    age: int | None = Field(default=None, ge=0, le=120)
    region: str | None = None
    employment: str | None = None
    income_band: str | None = None
    interests: list[str] = Field(default_factory=list)


class Request(BaseModel):
    profile: Profile


class Finding(BaseModel):
    field: str
    status: Literal['match', 'unknown', 'mismatch']
    reason: str


class Recommendation(BaseModel):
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
    notice: str
    model: str
    recommendations: list[Recommendation]
