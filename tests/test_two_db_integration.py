"""RUN_DB_INTEGRATION=1 일 때만 두 PostgreSQL에 가상 데이터를 쓰는 통합 테스트."""
import os
import unittest
from uuid import uuid4
from app.common.db_connection import connect_db
from app.common.program_db.programs import ProgramStore
from app.common.db_cli import initialize
from app.common.vector_db.store import VectorStore
from app.common.embedding.embedding import MODEL_ID
from app.rag.search_graph import make_database_graph

@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 DB가 필요합니다')
class TwoDbIntegration(unittest.TestCase):
    def test_upsert_search_and_stale_filter(self):
        initialize()
        sid = 'test-' + uuid4().hex
        store, vectors = ProgramStore(), VectorStore()
        row = {'source_id':sid, 'title':'가상 사업', 'origin':'test', 'conditions_raw':[{'JA0110':'0','JA0111':'200'}],
               'source_fields': {'selection_criteria': '가상 선정 기준'}}
        vector = [1.0] + [0.0] * 383  # 이 벡터는 DB 연결 검증 전용이며 실제 임베딩이 아니다.
        class FakeModel:
            def embed_query(self, text): return vector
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


def _cleanup(*sids):
    with connect_db('VECTOR') as conn: conn.execute('DELETE FROM document_vectors WHERE source_id = ANY(%s)', (list(sids),))
    with connect_db('PROGRAM') as conn:
        conn.execute('DELETE FROM document_jobs WHERE source_id = ANY(%s)', (list(sids),))
        conn.execute('DELETE FROM programs WHERE source_id = ANY(%s)', (list(sids),))


@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 DB가 필요합니다')
class EligibilityColumnsIntegration(unittest.TestCase):
    def setUp(self):
        initialize()
        self.sid = 'test-' + uuid4().hex
        self.row = {'source_id': self.sid, 'title': '가상 사업', 'origin': 'test',
                    'conditions_raw': [{'JA0110': '20', 'JA0327': 'Y'}], 'source_fields': {'user_type': '개인'}}
        self.addCleanup(_cleanup, self.sid)

    def test_upsert_refreshes_derived_columns_when_record_unchanged(self):
        store = ProgramStore()
        store.upsert_many([self.row])
        good = store.get_many([self.sid])[self.sid]
        self.assertEqual(good['job_targets'], ['구직자'])
        with connect_db('PROGRAM') as conn:
            conn.execute("UPDATE programs SET content_hash='old', job_targets=NULL WHERE source_id=%s", (self.sid,))
        self.assertEqual(store.upsert_many([self.row])['unchanged'], 1)
        fixed = store.get_many([self.sid])[self.sid]
        self.assertEqual(fixed['content_hash'], good['content_hash'])
        self.assertEqual(fixed['job_targets'], ['구직자'])

    def test_condition_only_change_does_not_requeue(self):
        store = ProgramStore()
        stats = store.upsert_many([self.row], enqueue=True)
        self.assertEqual(stats['queue']['registered'], 1)
        with connect_db('PROGRAM') as conn:
            conn.execute("UPDATE document_jobs SET status='completed' WHERE source_id=%s", (self.sid,))
        stats = store.upsert_many([{**self.row, 'conditions_raw': [{'JA0110': '30'}]}], enqueue=True)
        self.assertEqual(stats['queue']['registered'], 0)
        self.assertEqual(stats['updated'], 1)
        self.assertEqual(store.get_many([self.sid])[self.sid]['age_start'], 30)

    def test_backfill_idempotent(self):
        store = ProgramStore()
        store.upsert_many([self.row])
        with connect_db('PROGRAM') as conn:
            conn.execute("UPDATE programs SET age_start=NULL WHERE source_id=%s", (self.sid,))
        first = store.backfill(None)
        self.assertGreaterEqual(first['changed'], 1)
        self.assertEqual(store.get_many([self.sid])[self.sid]['age_start'], 20)
        self.assertEqual(store.backfill(None)['changed'], 0)
