"""실제 DB·임베딩 통합 테스트. 가상 API 응답을 주입하고 테스트 행은 삭제한다."""
import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
from app.gov24_ingestion.api import create_ingestion_app
from app.storage.connection import connect_db
from app.storage.schema import initialize
from tests.support import FakePageClient

@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1' and os.getenv('RUN_REAL_EMBEDDING') == '1', '실제 테스트 DB 및 모델 필요')
class AutoIntegrationTest(unittest.TestCase):
    def test_real_databases_and_embedding_with_simulated_api(self):
        initialize()
        client=FakePageClient()
        ids=['integration-'+uuid4().hex for _ in range(2)]
        for endpoint in client.payload:
            for n,row in enumerate(client.payload[endpoint]['data']): row['서비스ID']=ids[n]
        try:
            with patch.dict(os.environ, {'INGESTION_SAVE_DB':'true'}):
                api=TestClient(create_ingestion_app(client,'live'))
                first=api.post('/ingestion/n8n').json()
                self.assertEqual(first['database']['status'],'saved')
                self.assertEqual(first['indexing']['status'],'complete')
                self.assertEqual(first['indexing']['counts']['indexed'],2)
                second=api.post('/ingestion/n8n').json()
                self.assertEqual(second['indexing']['counts']['unchanged'],2)
                self.assertEqual(second['indexing']['counts']['indexed'],0)
                with connect_db('VECTOR') as conn:
                    self.assertEqual(conn.execute('SELECT count(DISTINCT source_id) AS n FROM document_vectors WHERE source_id = ANY(%s)',(ids,)).fetchone()['n'],2)
        finally:
            with connect_db('VECTOR') as conn: conn.execute('DELETE FROM document_vectors WHERE source_id = ANY(%s)',(ids,))
            with connect_db('PROGRAM') as conn: conn.execute('DELETE FROM programs WHERE source_id = ANY(%s)',(ids,))
