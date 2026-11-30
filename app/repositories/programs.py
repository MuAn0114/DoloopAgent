import json
from pathlib import Path
from typing import Protocol
from app.domain.program import Program


class ProgramRepository(Protocol):
    def find(self, interests: list[str]) -> list[Program]: ...


class JsonProgramRepository:
    """가상 데이터 저장소. 이후 같은 인터페이스의 DB 구현으로 교체한다."""
    def __init__(self, path: Path):
        self.path = path

    def find(self, interests: list[str]) -> list[Program]:
        raw = json.loads(self.path.read_text(encoding='utf-8'))
        programs = [Program.model_validate(item) for item in raw]
        if interests:
            return [p for p in programs if p.category in interests]
        return programs
