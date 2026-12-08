"""RUN_DB_INTEGRATION=1: 별도 테스트 DB에서 트랜잭션과 Worker 경합을 검증한다."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

from app.worker.worker import work_once
from app.common.db_connection import connect_db
from app.common.program_db.programs import ProgramStore
from app.common.db_cli import initialize
from app.common.embedding.embedding import MODEL_ID
from app.common.vector_db.store import VectorStore
from tests.support import DbQueue


class TestEmbedder:
    def __init__(self): self.calls = 0
    def chunks(self, text): return [text]
    def embed_passages(self, chunks):
        self.calls += 1
        return [[1.0] + [0.0] * 383 for _ in chunks]


@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 테스트 DB가 필요합니다')
class JobQueueIntegration(unittest.TestCase):
    def setUp(self):
        initialize()
        self.sid = 'queue-test-' + uuid4().hex
        self.programs, self.vectors, self.queue = ProgramStore(), VectorStore(), DbQueue(lease_seconds=10)
        self.row = {'source_id': self.sid, 'title': '가상 공고 A', 'origin': 'test', 'conditions_raw': []}

    def tearDown(self):
        with connect_db('VECTOR') as conn: conn.execute('DELETE FROM document_vectors WHERE source_id=%s', (self.sid,))
        with connect_db('PROGRAM') as conn:
            conn.execute('DELETE FROM document_jobs WHERE source_id=%s', (self.sid,))
            conn.execute('DELETE FROM programs WHERE source_id=%s', (self.sid,))

    def test_atomic_rollback_on_queue_failure(self):
        with patch('app.common.jobs.enqueue_job', side_effect=RuntimeError('FAKE_SECRET')):
            with self.assertRaises(RuntimeError):
                self.programs.upsert_many([self.row], enqueue=True)
        self.assertEqual(self.programs.get_many([self.sid]), {})

    def test_partial_collection_preserves_old_fields_within_transaction(self):
        original={**self.row, 'target_description':'기존 대상', 'conditions_raw':[{'JA0110':'19'}],
                  'source_fields':{'selection_criteria':'기존 기준', 'service_field':'주거'}}
        self.programs.upsert_many([original], enqueue=True)
        partial={**self.row, 'target_description':None, 'conditions_raw':[], 'conditions_found':False,
                 'source_fields':{'service_field':'교육'}}
        self.programs.upsert_many([partial], enqueue=True, preserve_missing=True)
        stored=self.programs.get_many([self.sid])[self.sid]
        self.assertEqual(stored['target_description'],'기존 대상')
        self.assertEqual(stored['conditions_raw'],[{'JA0110':'19'}])
        self.assertEqual(stored['source_fields'],{'selection_criteria':'기존 기준','service_field':'교육'})
        # 파생 조건 컬럼도 보존된 조건에서 다시 계산된다.
        self.assertEqual((stored['age_start'], stored['conditions_status']), (19, 'ok'))

    def test_summary_counts_only_current_model(self):
        self.programs.upsert_many([self.row], enqueue=True)
        with connect_db('PROGRAM') as conn:
            old = conn.execute('''INSERT INTO document_jobs (source_id, source_hash, model_id, status)
                VALUES (%s,'old-hash','old-model','completed') RETURNING id''', (self.sid,)).fetchone()['id']
            add = conn.execute('INSERT INTO document_outbox(job_id) VALUES (%s)', (old,))
            before = conn.execute("SELECT count(*) AS n FROM document_jobs WHERE model_id=%s", (MODEL_ID,)).fetchone()['n']
        summary = self.queue.summary()
        self.assertNotIn(old, [j['id'] for j in summary['recent_jobs']])
        self.assertEqual(sum(summary['counts'].values()), before)
        with connect_db('PROGRAM') as conn:
            conn.execute('DELETE FROM document_outbox WHERE job_id=%s', (old,))
            conn.execute('DELETE FROM document_jobs WHERE id=%s', (old,))

    def test_deduplication_and_changed_content(self):
        model = TestEmbedder()
        first = self.programs.upsert_many([self.row], enqueue=True)
        self.assertEqual(first['queue']['registered'], 1)
        self.assertEqual(self.programs.upsert_many([self.row], enqueue=True)['queue']['already_registered'], 1)
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-a', lambda: model), 'completed')
        self.assertEqual(model.calls, 1)
        self.assertEqual(self.programs.upsert_many([self.row], enqueue=True)['queue']['registered'], 0)
        changed = {**self.row, 'title': '가상 공고 B'}
        self.assertEqual(self.programs.upsert_many([changed], enqueue=True)['queue']['registered'], 1)
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-a', lambda: model), 'completed')
        self.assertEqual(model.calls, 2)
        self.assertEqual(self.vectors.current_hash(self.sid, MODEL_ID), self.programs.get_many([self.sid])[self.sid]['content_hash'])
        # 예전 내용으로 돌아가도 이미 완료된 작업을 다시 대기시킨다.
        self.assertEqual(self.programs.upsert_many([self.row], enqueue=True)['queue']['registered'], 1)
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-a', lambda: model), 'completed')

    def test_old_job_cannot_overwrite_newer_program_during_embedding(self):
        self.programs.upsert_many([self.row], enqueue=True)
        newer = {**self.row, 'title': '가상 변경 버전'}
        outer = self
        class ChangesDuringEmbedding(TestEmbedder):
            def embed_passages(self, chunks):
                outer.programs.upsert_many([newer], enqueue=True)
                return super().embed_passages(chunks)
        embedder = ChangesDuringEmbedding()
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-a', lambda: embedder), 'superseded')
        self.assertIsNone(self.vectors.current_hash(self.sid, MODEL_ID))
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-b', lambda: TestEmbedder()), 'completed')
        self.assertEqual(self.vectors.current_hash(self.sid, MODEL_ID), self.programs.get_many([self.sid])[self.sid]['content_hash'])

    def test_expired_lease_recovery_and_fencing(self):
        self.programs.upsert_many([self.row], enqueue=True)
        old = self.queue.claim('dead-worker')
        with connect_db('PROGRAM') as conn:
            conn.execute("UPDATE document_jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (old['id'],))
        new = self.queue.claim('new-worker')
        self.assertEqual(new['id'], old['id'])
        self.assertEqual(new['attempts'], 2)
        self.assertEqual(self.queue.finish(old, lambda: self.fail('이전 Worker가 쓰면 안 됩니다')), 'lease_lost')
        self.assertEqual(self.queue.finish(new, outcome='test'), 'completed')

    def test_failure_retry_limit_and_manual_retry(self):
        self.programs.upsert_many([self.row], enqueue=True)
        class Broken(TestEmbedder):
            def embed_passages(self, chunks): raise RuntimeError('FAKE_SECRET')
        for attempt in range(1, 4):
            status = work_once(self.queue, self.programs, self.vectors, 'retry-test', lambda: Broken())
            self.assertEqual(status, 'failed' if attempt == 3 else 'pending')
            with connect_db('PROGRAM') as conn:
                conn.execute('UPDATE document_jobs SET available_at=now() WHERE source_id=%s', (self.sid,))
        with connect_db('PROGRAM') as conn:
            row = conn.execute('SELECT * FROM document_jobs WHERE source_id=%s', (self.sid,)).fetchone()
        self.assertEqual(row['attempts'], 3)
        self.assertNotIn('FAKE_SECRET', row['last_error'])
        self.assertTrue(self.queue.retry_failed(row['id']))
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'retry-test', lambda: TestEmbedder()), 'completed')

    def test_manual_recheck_recovers_missing_vector(self):
        self.programs.upsert_many([self.row], enqueue=True)
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-a', lambda: TestEmbedder()), 'completed')
        with connect_db('VECTOR') as conn:
            conn.execute('DELETE FROM document_vectors WHERE source_id=%s', (self.sid,))
        self.assertTrue(self.queue.requeue_current(self.sid))
        self.assertEqual(work_once(self.queue, self.programs, self.vectors, 'test-a', lambda: TestEmbedder()), 'completed')
        self.assertIsNotNone(self.vectors.current_hash(self.sid,MODEL_ID))

    def test_two_workers_cannot_claim_same_job(self):
        self.programs.upsert_many([self.row], enqueue=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=list(pool.map(self.queue.claim, ['first', 'second']))
        claimed=[job for job in jobs if job]
        self.assertEqual(len(claimed), 1)


if __name__ == '__main__':
    unittest.main()
