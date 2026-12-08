"""프로세스 메모리에서만 상태를 비교하는 데모 저장소. 영속 DB가 아니다."""
from threading import Lock
from app.collector.models import CollectedProgram
from app.common.program_db.programs import digest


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
                current = digest(data)
                previous = self._hashes.get(identity)
                status = 'new' if previous is None else 'unchanged' if previous == current else 'changed'
                self._hashes[identity] = current
                results.append({'change': status, 'program': item.model_dump()})
        return results
