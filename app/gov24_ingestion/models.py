"""공공서비스 수집 결과의 내부 형식. 값이 없으면 추측하지 않는다."""
from typing import Any
from pydantic import BaseModel, Field


class CollectedProgram(BaseModel):
    """원본 ID와 수집 정보. 지원조건 원문과 자동 추출 결과를 구분한다."""
    source: str = 'gov24'
    source_id: str
    title: str
    organization: str | None = None
    target_description: str | None = None
    benefit_description: str | None = None
    application_period: str | None = None
    source_url: str | None = None
    collected_at: str
    source_updated_at: str | None = None
    conditions_raw: list[dict[str, Any]] = Field(default_factory=list)
    source_fields: dict[str, str] = Field(default_factory=dict)
    conditions_extracted: None = None  # 실제 자격조건 추출은 아직 구현하지 않았다.
    detail_found: bool = False
    conditions_found: bool = False
