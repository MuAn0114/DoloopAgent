"""프로세스 메모리에서만 상태를 비교하는 데모 저장소. 영속 DB가 아니다."""
import hashlib
import json
from threading import Lock
from typing import Protocol
from app.gov24_ingestion.models import CollectedProgram


class PreviewStore(Protocol):
    def compare_and_update(self, programs: list[CollectedProgram]) -> list[dict]: ...


class MemoryPreviewStore:
    """수집 시각을 제외한 정규화된 내용이 달라졌는지 같은 프로세스에서만 확인한다."""
    def __init__(self):
        self._hashes: dict[tuple[str, str], str] = {}
        self._lock = Lock()

    def compare_and_update(self, programs: list[CollectedProgram]) -> list[dict]:
        results = []
        with self._lock:
            for item in programs:
                identity = (item.source, item.source_id)
                data = item.model_dump(exclude={'collected_at'})
                digest = hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
                previous = self._hashes.get(identity)
                status = 'new' if previous is None else 'unchanged' if previous == digest else 'changed'
                self._hashes[identity] = digest
                results.append({'change': status, 'program': item.model_dump()})
        return results
