"""RUN_DB_INTEGRATION=1 일 때만 두 PostgreSQL에 가상 데이터를 쓰는 통합 테스트."""
import os
import unittest
from uuid import uuid4
from app.storage.connection import connect_db
from app.storage.programs import ProgramStore
from app.storage.schema import initialize
from app.vector_search.store import VectorStore
from app.vector_search.embedding import MODEL_ID
from app.langgraph_workflow.database_graph import make_database_graph

@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 DB가 필요합니다')
class TwoDbIntegration(unittest.TestCase):
    def test_upsert_search_and_stale_filter(self):
        initialize()
        sid = 'test-' + uuid4().hex
        store, vectors = ProgramStore(), VectorStore()
        row = {'source_id':sid, 'title':'가상 사업', 'origin':'test', 'conditions_raw':[],
               'source_fields': {'selection_criteria': '가상 선정 기준'}}
        vector = [1.0] + [0.0] * 383  # 이 벡터는 DB 연결 검증 전용이며 실제 임베딩이 아니다.
        class FakeModel:
            def embed(self, texts): return [vector]
        try:
            self.assertEqual(store.upsert_many([row])['new'], 1)
            self.assertEqual(store.upsert_many([row])['unchanged'], 1)
            source_hash = store.get_many([sid])[sid]['content_hash']
            self.assertEqual(store.get_many([sid])[sid]['source_fields']['selection_criteria'], '가상 선정 기준')
            vectors.replace(sid, MODEL_ID, source_hash, ['가상 문서'], [vector])
            hits = vectors.search(MODEL_ID, vector, 60)
            self.assertIn(sid, [h['source_id'] for h in hits])
            output = make_database_graph(store, vectors, FakeModel()).invoke({'query':'가상'})
            self.assertIn(sid, [r['program']['source_id'] for r in output['results']])
            self.assertEqual(store.upsert_many([{**row, 'title':'가상 사업 수정'}])['updated'], 1)
            output = make_database_graph(store, vectors, FakeModel()).invoke({'query':'가상'})
            self.assertNotIn(sid, [r['program']['source_id'] for r in output['results']])
        finally:
            with connect_db('VECTOR') as conn: conn.execute('DELETE FROM document_vectors WHERE source_id=%s', (sid,))
            with connect_db('PROGRAM') as conn: conn.execute('DELETE FROM programs WHERE source_id=%s', (sid,))
