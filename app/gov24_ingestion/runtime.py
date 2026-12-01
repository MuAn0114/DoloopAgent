"""최근 수집 상태를 한 프로세스의 메모리에 보관한다. DB가 아니다."""
from datetime import datetime, timezone
from threading import Lock
import os

from app.gov24_ingestion.client import CollectionError, MissingKeyError, RateLimitError
from app.gov24_ingestion.service import CollectionService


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
                # 명시적으로 활성화한 실제 수집만 DB에 저장하고, 수집한 사업을 자동 색인한다.
                if self._mode == 'live' and os.getenv('INGESTION_SAVE_DB', '').lower() == 'true':
                    try:
                        from app.storage.programs import ProgramStore
                        store = ProgramStore()
                        records = []
                        items = result['results']
                        previous = store.get_many([item['program']['source_id'] for item in items])
                        for item in items:
                            record = dict(item['program'])
                            old = previous.get(record['source_id'])
                            # 제한된 페이지의 누락을 기존 지원조건 삭제로 오인하지 않는다.
                            if old and not record.get('conditions_found'):
                                record['conditions_raw'] = old['conditions_raw']
                            for field in ('target_description', 'benefit_description', 'application_period', 'source_url', 'source_updated_at'):
                                if old and not record.get(field): record[field] = old[field]
                            record['origin'] = 'api_' + origin
                            records.append(record)
                        result['database'] = {'status': 'saved', 'counts': store.upsert_many(records)}
                        try:
                            from app.vector_search.indexer import index_selected
                            stats = index_selected([r['source_id'] for r in records], programs=store)
                            failed = stats['failed'] or stats['missing'] or stats['unprocessed']
                            result['indexing'] = {'status': 'failed' if failed else 'complete', 'counts': stats}
                            if failed: result['status'] = 'partial'
                        except Exception:
                            # 지원사업 DB 저장과 벡터 DB 저장은 별도 트랜잭션이다.
                            result['indexing'] = {'status': 'failed', 'message': '자동 임베딩에 실패했습니다. DB와 모델 설정을 확인하고 다시 수집하세요.'}
                            result['status'] = 'partial'
                    except Exception:
                        result['database'] = {'status': 'failed', 'message': '지원사업 DB 저장에 실패했습니다. DB 설정을 확인하세요.'}
                        result['indexing'] = {'status': 'not_started'}
                        result['status'] = 'partial'
                else:
                    result['database'] = {'status': 'not_saved', 'message': 'DB 저장이 활성화되지 않았거나 테스트 데이터입니다.'}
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
            result.update({'origin': origin, 'mode': self._mode,
                           'completed_at': datetime.now(timezone.utc).isoformat()})
            self._latest = result
            return code, result
        finally:
            self._lock.release()
