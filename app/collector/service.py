"""세 API를 끝 페이지(상한 200페이지)까지 읽어 ID 기준으로 조합하는 수집 서비스."""
from app.collector.client import ENDPOINTS, CollectionError, PageClient, collect_pages
from app.collector.normalize import normalize
from app.collector.store import PreviewStore


class CollectionService:
    """세 API 모두 성공한 뒤에만 메모리 비교 상태를 갱신한다."""
    def __init__(self, client: PageClient, store: PreviewStore, mode: str):
        self.client, self.store, self.mode = client, store, mode

    def preview(self):
        fetched = {name: collect_pages(self.client, name) for name in ENDPOINTS}
        programs, rejected = normalize(fetched['serviceList'].records, fetched['serviceDetail'].records, fetched['supportConditions'].records)
        # 어떤 API도 실패하지 않았을 때만 메모리를 수정한다. 페이지 상한 내의 미리보기일 수 있다.
        results = self.store.compare_and_update(programs)
        missing_linked_data = any(not p.detail_found or not p.conditions_found for p in programs)
        complete = all(result.complete for result in fetched.values()) and not rejected and not missing_linked_data
        return {
            'mode': self.mode, 'status': 'complete' if complete else 'partial',
            'notice': '각 API를 끝 페이지(최대 200페이지)까지 수집합니다. 화면의 new/changed 비교는 이 프로세스 메모리 기준이라 재시작 시 초기화되며, 서비스별 조건 누락·API 최신성은 별도 확인하세요.',
            'endpoints': {k: {'records': len(v.records), 'requests': v.requests, 'complete': v.complete} for k, v in fetched.items()},
            'rejected': rejected, 'results': results,
        }
