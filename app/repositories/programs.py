"""지원사업 조회 계약과 로컬 JSON 저장소 구현을 제공한다."""

import json
from pathlib import Path
from typing import Protocol
from app.domain.program import Program


class ProgramRepository(Protocol):
    """관심 분야를 받아 지원사업 목록을 반환하는 저장소 계약.

    추후 DB 저장소가 같은 find 인터페이스를 구현할 수 있다.
    """
    def find(self, interests: list[str]) -> list[Program]: ...


class JsonProgramRepository:
    """가상 데이터 저장소. 이후 같은 인터페이스의 DB 구현으로 교체한다."""
    def __init__(self, path: Path):
        self.path = path

    def find(self, interests: list[str]) -> list[Program]:
        """가상 JSON을 읽고 분야가 지정되면 정확히 일치하는 사업만 반환한다."""
        raw = json.loads(self.path.read_text(encoding='utf-8'))
        programs = [Program.model_validate(item) for item in raw]
        if interests:
            return [p for p in programs if p.category in interests]
        return programs
