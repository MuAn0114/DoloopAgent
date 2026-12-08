"""네트워크 없는 단위 테스트에서만 생성하는 가상의 API 응답."""
from copy import deepcopy

DATA = {
 'serviceList': {'data': [
   {'서비스ID':'TEST-001','서비스명':'테스트 주거','소관기관명':'테스트 기관','지원내용':'테스트 내용','상세조회URL':None},
   {'서비스ID':'TEST-002','서비스명':'테스트 교육','소관기관명':'테스트 기관','지원내용':'테스트 내용','상세조회URL':None}]},
 'serviceDetail': {'data': [
   {'서비스ID':'TEST-001','서비스명':'테스트 주거','지원대상':'테스트 대상'},
   {'서비스ID':'TEST-002','서비스명':'테스트 교육','지원대상':'테스트 대상'}]},
 'supportConditions': {'data': [
   {'서비스ID':'TEST-001','JA0110':19,'JA0111':39}, {'서비스ID':'TEST-002','JA0110':18,'JA0111':39}]},
}

class FakePageClient:
    def __init__(self): self.payload = deepcopy(DATA)
    def fetch(self, endpoint, page, per_page):
        data = self.payload[endpoint]['data']
        return {'page':page,'perPage':per_page,'matchCount':len(data),
                'data':data[(page-1)*per_page:page*per_page]}


def DbQueue(lease_seconds=300):
    """Redis 없는 DB 테스트용 큐: 가장 오래된 대기 작업을 claim_id로 임대한다."""
    from app.common.jobs import CLAIMABLE, JobQueue
    from app.common.db_connection import connect_db
    from app.common.embedding.embedding import MODEL_ID
    class Queue(JobQueue):
        def claim(self, worker_id):
            with connect_db('PROGRAM') as conn:
                row = conn.execute(f'SELECT j.id FROM document_jobs j WHERE j.model_id=%s AND {CLAIMABLE} ORDER BY j.id LIMIT 1',
                                   (MODEL_ID,)).fetchone()
            return self.claim_id(row['id'], worker_id) if row else None
    return Queue(lease_seconds)
