"""실제 DB·임베딩 통합 테스트. 가상 API 응답을 주입하고 테스트 행은 삭제한다."""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from app.collector.api import create_app as create_ingestion_app
from app.rag.api import create_app as rag_app
from app.common.db_connection import connect_db
from app.common.db_cli import initialize
from app.worker.worker import work_once
from app.common.program_db.programs import ProgramStore
from app.common.vector_db.store import VectorStore
from tests.support import DbQueue, FakePageClient

@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1' and os.getenv('RUN_REAL_EMBEDDING') == '1', '실제 테스트 DB 및 모델 필요')
class AutoIntegrationTest(unittest.TestCase):
    def test_real_databases_and_embedding_with_simulated_api(self):
        initialize()
        client=FakePageClient()
        ids=['integration-'+uuid4().hex for _ in range(2)]
        for endpoint in client.payload:
            for n,row in enumerate(client.payload[endpoint]['data']): row['서비스ID']=ids[n]
        try:
            with patch.dict(os.environ, {'INGESTION_SAVE_DB':'true', 'MODEL_PROVIDER':'external'}):
                api=TestClient(create_ingestion_app(client,'live'))
                first=api.post('/ingestion/n8n').json()
                self.assertEqual(first['database']['status'],'saved')
                self.assertEqual(first['queue']['status'],'queued')
                self.assertEqual(first['queue']['counts']['registered'],2)
                self.assertEqual(first['indexing']['status'],'unverified')
                self.assertEqual(work_once(DbQueue(), ProgramStore(), VectorStore(), 'integration-worker'), 'completed')
                self.assertEqual(work_once(DbQueue(), ProgramStore(), VectorStore(), 'integration-worker'), 'completed')
                second=api.post('/ingestion/n8n').json()
                self.assertEqual(second['queue']['counts']['already_registered'],2)
                self.assertEqual(second['queue']['counts']['registered'],0)
                with connect_db('VECTOR') as conn:
                    self.assertEqual(conn.execute('SELECT count(DISTINCT source_id) AS n FROM document_vectors WHERE source_id = ANY(%s)',(ids,)).fetchone()['n'],2)
                with patch('app.rag.llm.build_model') as model:
                    model.return_value.explain.return_value = '공식 공고에서 확인이 필요합니다.'
                    recommendation = TestClient(rag_app()).post('/database/recommend', json={'query': '지원 사업', 'profile': {'age': 25}})
                self.assertEqual(recommendation.status_code, 200)
                found = [r for r in recommendation.json()['results'] if r['program']['source_id'] in ids]
                self.assertTrue(found)
                self.assertTrue(all(r['eligibility']['status'] == 'conditions_matched' and r['eligibility']['verified_fields'] == ['age'] for r in found))
        finally:
            with connect_db('VECTOR') as conn: conn.execute('DELETE FROM document_vectors WHERE source_id = ANY(%s)',(ids,))
            with connect_db('PROGRAM') as conn: conn.execute('DELETE FROM document_jobs WHERE source_id = ANY(%s)',(ids,))
            with connect_db('PROGRAM') as conn: conn.execute('DELETE FROM programs WHERE source_id = ANY(%s)',(ids,))
