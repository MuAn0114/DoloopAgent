from typing import Literal
from pydantic import BaseModel, Field


class Program(BaseModel):
    """가상의 정규화 데이터. unknown은 조건의 부재가 아니라 미확인을 뜻한다."""
    id: str
    title: str
    benefit: str
    category: str
    age_min: int | None = Field(default=None, ge=0)
    age_max: int | None = Field(default=None, ge=0)
    regions: list[str] | None = None
    employment_required: str | None = None
    employment_rule: Literal['required', 'none', 'unknown'] = 'unknown'
    income_rule: Literal['none', 'unknown'] = 'unknown'
    apply_period: str = '확인 필요'
    source_url: str | None = None
    collected_at: str | None = None
    updated_at: str | None = None
