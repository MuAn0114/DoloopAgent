"""최근 수집 상태를 한 프로세스의 메모리에 보관한다. DB가 아니다."""
from datetime import datetime, timezone
from threading import Lock
import os

from app.collector.client import CollectionError, MissingKeyError, RateLimitError
from app.collector.service import CollectionService


class CollectionRuntime:
    """수집 동시 실행을 막고 화면과 n8n에 같은 최근 결과를 제공한다."""
    def __init__(self, client_factory, store, mode):
        self._client_factory = client_factory
        self._store = store
        self._mode = mode
        self._lock = Lock()
        self._latest = {'status': 'not_started', 'mode': mode, 'results': [],
                        'message': '아직 수집한 결과가 없습니다.'}

    def latest(self):
        return self._latest

    def collect(self, origin):
        if not self._lock.acquire(blocking=False):
            return 409, {'status': 'busy', 'message': '이미 수집 중입니다. 잠시 후 다시 확인하세요.'}
        try:
            try:
                service = CollectionService(self._client_factory(), self._store, self._mode)
                result = service.preview()
                code = 200
                # 실제 수집만 저장한다. 사업과 큐 등록은 같은 DB 트랜잭션이다.
                if self._mode == 'live' and os.getenv('INGESTION_SAVE_DB', '').lower() == 'true':
                    try:
                        from app.common.program_db.programs import ProgramStore
                        store = ProgramStore()
                        records = []
                        items = result['results']
                        for item in items:
                            record = dict(item['program'])
                            record['origin'] = 'api_' + origin
                            records.append(record)
                        stats = store.upsert_many(records, enqueue=True, preserve_missing=True)
                        queue_stats = stats.pop('queue')
                        result['database'] = {'status': 'saved', 'counts': stats}
                        result['queue'] = {'status': 'queued', 'counts': queue_stats,
                                           'message': 'DB 작업과 Outbox 등록 또는 기존 작업을 확인했습니다. Redis 전달과 처리는 별도 확인하세요.'}
                        result['indexing'] = {'status': 'unverified',
                                              'message': '이 응답은 벡터 저장 완료를 확인하지 않습니다. Worker 상태를 확인하세요.'}
                    except Exception:
                        result['database'] = {'status': 'failed', 'message': '사업 저장 또는 큐 등록을 확인하지 못했습니다. DB와 큐 설정을 확인하세요.'}
                        result['queue'] = {'status': 'failed', 'message': '작업 등록 여부를 확인하지 못했습니다.'}
                        result['indexing'] = {'status': 'not_started'}
                        result['status'] = 'partial'
                else:
                    result['database'] = {'status': 'not_saved', 'message': 'DB 저장이 활성화되지 않았거나 테스트 데이터입니다.'}
                    result['queue'] = {'status': 'not_queued'}
                    result['indexing'] = {'status': 'not_started'}
            except MissingKeyError:
                code, result = 503, {'status': 'failed', 'message': 'GOV24_SERVICE_KEY가 설정되지 않았습니다. 수집 서비스 실행 환경을 확인하세요.', 'results': []}
            except RateLimitError:
                code, result = 429, {'status': 'failed', 'message': '공공데이터 API의 호출 제한을 확인하세요.', 'results': []}
            except CollectionError:
                # 외부 오류·응답에는 키가 포함될 수 있어 원문을 저장하거나 출력하지 않는다.
                code, result = 502, {'status': 'failed', 'message': '공공데이터 API 연결 또는 응답 확인에 실패했습니다. 인증 설정과 서비스 상태를 확인하세요.', 'results': []}
            except Exception:
                # 예상하지 못한 외부 응답도 상세 원문을 노출하지 않는다.
                code, result = 500, {'status': 'failed', 'message': '수집 처리 중 오류가 발생했습니다. 입력 데이터와 서비스 설정을 확인하세요.', 'results': []}
            # 전체(약 1만 건)는 DB에 저장됐다. 응답·메모리에는 건수와 앞쪽 일부만 둔다.
            items = result.get('results', [])
            result.update({'origin': origin, 'mode': self._mode, 'result_count': len(items), 'results': items[:20],
                           'completed_at': datetime.now(timezone.utc).isoformat()})
            self._latest = result
            return code, result
        finally:
            self._lock.release()
