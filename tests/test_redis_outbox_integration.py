"""격리된 PostgreSQL·Redis로 Outbox 복구 및 중복 방지를 검증한다."""
import os
import socket
import subprocess
import tempfile
import time
import unittest
import sys
from unittest.mock import patch
from uuid import uuid4
import redis
from app.worker.worker import work_once
from app.relay.dispatcher import publish_once
from app.common.redis_queue import RedisJobQueue, queue_key
from app.common.jobs import JobQueue
from app.common.db_connection import connect_db
from app.common.program_db.programs import ProgramStore
from app.common.db_cli import initialize
from app.common.vector_db.store import VectorStore
from tests.test_job_queue_integration import TestEmbedder


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]


@unittest.skipUnless(os.getenv('RUN_REDIS_INTEGRATION')=='1' and os.getenv('RUN_DB_INTEGRATION')=='1', '격리된 테스트 DB와 Redis가 필요합니다')
class RedisOutboxIntegration(unittest.TestCase):
    def setUp(self):
        initialize()
        self.oldkey=os.environ.get('REDIS_QUEUE_KEY')
        os.environ['REDIS_QUEUE_KEY']='test:'+uuid4().hex
        self.redis=redis.Redis.from_url(os.environ['REDIS_URL'],decode_responses=True,socket_timeout=2)
        self.sid='outbox-test-'+uuid4().hex
        self.programs=ProgramStore();self.vectors=VectorStore();self.jobs=JobQueue(lease_seconds=10)
        self.row={'source_id':self.sid,'title':'가상 지원','origin':'test'}

    def tearDown(self):
        try:self.redis.delete(queue_key())
        finally:
            with connect_db('VECTOR') as c:c.execute('DELETE FROM document_vectors WHERE source_id=%s',(self.sid,))
            with connect_db('PROGRAM') as c:
                c.execute('DELETE FROM document_jobs WHERE source_id=%s',(self.sid,));c.execute('DELETE FROM programs WHERE source_id=%s',(self.sid,))
            if self.oldkey is None:os.environ.pop('REDIS_QUEUE_KEY',None)
            else:os.environ['REDIS_QUEUE_KEY']=self.oldkey

    def row_in_db(self):
        with connect_db('PROGRAM') as c:
            return c.execute('''SELECT j.id,j.status,j.attempts,o.publish_attempts,o.last_published_at FROM document_jobs j
                JOIN document_outbox o ON o.job_id=j.id WHERE j.source_id=%s''',(self.sid,)).fetchone()

    def due(self):
        with connect_db('PROGRAM') as c:c.execute('''UPDATE document_outbox SET next_publish_at=now()-interval '1 second'
            WHERE job_id IN (SELECT id FROM document_jobs WHERE source_id=%s)''',(self.sid,))

    def test_redis_outage_recovery_and_duplicate_delivery(self):
        self.programs.upsert_many([self.row],enqueue=True)
        down=redis.Redis(host='127.0.0.1',port=free_port(),socket_connect_timeout=.2)
        with self.assertRaises(redis.ConnectionError):publish_once(down,1)
        self.assertIsNone(self.row_in_db()['last_published_at'])
        self.assertTrue(publish_once(self.redis,1))
        self.due();self.assertTrue(publish_once(self.redis,1))
        self.assertEqual(self.redis.zcard(queue_key()),1)
        result=work_once(RedisJobQueue(self.jobs,self.redis),self.programs,self.vectors,'test-worker',lambda:TestEmbedder())
        self.assertEqual(result,'completed');self.assertEqual(self.row_in_db()['status'],'completed')
        self.assertIsNotNone(self.vectors.current_hash(self.sid,self.row_in_db_model()))

    def test_program_job_and_outbox_roll_back_together(self):
        from app.common.jobs import enqueue_job
        def fail_after_outbox(*args, **kwargs):
            enqueue_job(*args, **kwargs)
            raise RuntimeError('가상 장애')
        with patch('app.common.jobs.enqueue_job', side_effect=fail_after_outbox):
            with self.assertRaises(RuntimeError):self.programs.upsert_many([self.row],enqueue=True)
        with connect_db('PROGRAM') as c:
            self.assertEqual(c.execute('SELECT count(*) AS n FROM programs WHERE source_id=%s',(self.sid,)).fetchone()['n'],0)
            self.assertEqual(c.execute('SELECT count(*) AS n FROM document_jobs WHERE source_id=%s',(self.sid,)).fetchone()['n'],0)

    def test_existing_pending_job_backfilled_without_resetting_failure(self):
        self.programs.upsert_many([self.row],enqueue=True)
        job=self.row_in_db()
        with connect_db('PROGRAM') as c:c.execute('DELETE FROM document_outbox WHERE job_id=%s',(job['id'],))
        initialize()
        self.assertEqual(self.row_in_db()['status'],'pending')
        with connect_db('PROGRAM') as c:
            c.execute("UPDATE document_jobs SET status='failed' WHERE id=%s",(job['id'],))
            c.execute('DELETE FROM document_outbox WHERE job_id=%s',(job['id'],))
        initialize()
        with connect_db('PROGRAM') as c:
            row=c.execute('SELECT status FROM document_jobs WHERE id=%s',(job['id'],)).fetchone()
            self.assertEqual(row['status'],'failed')
            self.assertIsNone(c.execute('SELECT job_id FROM document_outbox WHERE job_id=%s',(job['id'],)).fetchone())
        self.assertTrue(self.jobs.retry_failed(job['id']))
        self.assertEqual(self.row_in_db()['status'],'pending')
        self.assertTrue(publish_once(self.redis,1))

    def row_in_db_model(self):
        from app.common.embedding.embedding import MODEL_ID
        return MODEL_ID

    def test_redis_loss_after_publish_is_reconciled(self):
        self.programs.upsert_many([self.row],enqueue=True)
        self.assertTrue(publish_once(self.redis,1))
        self.assertEqual(self.redis.zcard(queue_key()),1)
        # Redis 데이터 유실을 격리된 테스트 키에 한해 재현한다.
        self.redis.delete(queue_key());self.due()
        self.assertTrue(publish_once(self.redis,1));self.assertEqual(self.redis.zcard(queue_key()),1)
        self.assertEqual(work_once(RedisJobQueue(self.jobs,self.redis),self.programs,self.vectors,'recovered',lambda:TestEmbedder()),'completed')

    def test_worker_death_and_stale_content_are_fenced(self):
        self.programs.upsert_many([self.row],enqueue=True);publish_once(self.redis,1)
        old=RedisJobQueue(self.jobs,self.redis).claim('old-worker');self.assertIsNotNone(old)
        with connect_db('PROGRAM') as c:c.execute("UPDATE document_jobs SET lease_until=now()-interval '1 second' WHERE id=%s",(old['id'],))
        self.due();self.assertTrue(publish_once(self.redis,1))
        new=RedisJobQueue(self.jobs,self.redis).claim('new-worker');self.assertEqual(new['id'],old['id'])
        self.assertEqual(self.jobs.finish(old,lambda:self.fail('만료된 Worker가 쓰기 실행')), 'lease_lost')
        self.programs.upsert_many([{**self.row,'title':'변경된 최신 내용'}],enqueue=True)
        self.assertEqual(self.jobs.finish(new,lambda:self.fail('예전 문서가 쓰임')), 'superseded')

    def test_terminated_worker_is_redelivered(self):
        self.programs.upsert_many([self.row],enqueue=True);self.assertTrue(publish_once(self.redis,1))
        code='''import time
from app.worker.worker import work_once
from app.common.jobs import JobQueue
from app.common.redis_queue import RedisJobQueue,connect_redis
from app.common.program_db.programs import ProgramStore
from app.common.vector_db.store import VectorStore
class Slow:
 def chunks(self, text): return [text]
 def embed_passages(self, chunks): time.sleep(60); return [[1.0]+[0.0]*383 for _ in chunks]
work_once(RedisJobQueue(JobQueue(10),connect_redis()),ProgramStore(),VectorStore(),'killed-worker',lambda:Slow())
'''
        process=subprocess.Popen([sys.executable,'-c',code],env=os.environ.copy(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            end=time.monotonic()+10
            while time.monotonic()<end and self.row_in_db()['status']!='processing':
                if process.poll() is not None:break
                time.sleep(.1)
            self.assertIsNone(process.poll());self.assertEqual(self.row_in_db()['status'],'processing')
        finally:
            process.terminate();process.wait(timeout=5)
        with connect_db('PROGRAM') as c:c.execute("UPDATE document_jobs SET lease_until=now()-interval '1 second' WHERE source_id=%s",(self.sid,))
        self.due();self.assertTrue(publish_once(self.redis,1))
        self.assertEqual(work_once(RedisJobQueue(self.jobs,self.redis),self.programs,self.vectors,'replacement',lambda:TestEmbedder()),'completed')
        self.assertEqual(self.row_in_db()['attempts'],2)

    def test_redis_restart_and_loss_redelivery(self):
        server_bin=os.getenv('REDIS_TEST_SERVER_BIN')
        if not server_bin:self.skipTest('별도 Redis 테스트 실행 파일 필요')
        port=free_port()
        with tempfile.TemporaryDirectory(prefix='isolated-redis-test-') as directory:
            def start():
                p=subprocess.Popen([server_bin,'--bind','127.0.0.1','--port',str(port),
                    '--dir',directory,'--appendonly','yes','--appendfsync','always','--save',''],
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                r=redis.Redis(host='127.0.0.1',port=port,decode_responses=True,socket_timeout=1)
                end=time.monotonic()+10
                while time.monotonic()<end:
                    try:
                        if r.ping():return p,r
                    except redis.ConnectionError:time.sleep(.05)
                p.terminate();p.wait(timeout=5);self.fail('테스트 Redis 시작 실패')
            p,client=start()
            try:
                self.programs.upsert_many([self.row],enqueue=True);self.assertTrue(publish_once(client,1))
                p.terminate();p.wait(timeout=5)
                p,client=start()
                self.assertEqual(client.zcard(queue_key()),1)
                client.delete(queue_key())  # Redis 볼륨 복구 실패를 별도 테스트 키에서 재현
                self.due();self.assertTrue(publish_once(client,1))
                self.assertEqual(work_once(RedisJobQueue(self.jobs,client),self.programs,self.vectors,'after-redis-restart',lambda:TestEmbedder()),'completed')
            finally:
                p.terminate();p.wait(timeout=5)

    def test_relay_and_worker_health_checks_use_real_heartbeats(self):
        from app.common.health import main as health
        host='test-health-'+uuid4().hex
        worker=host+'-worker';relay=host+'-relay'
        try:
            self.jobs.heartbeat(worker)
            with connect_db('PROGRAM') as c:c.execute('INSERT INTO document_relay_heartbeats(relay_id) VALUES (%s)',(relay,))
            with patch.dict(os.environ,{'HOSTNAME':host}):
                for role in ('worker','relay'):
                    with patch.object(sys,'argv',['health',role]):health()
                with connect_db('PROGRAM') as c:c.execute('DELETE FROM document_relay_heartbeats WHERE relay_id=%s',(relay,))
                with patch.object(sys,'argv',['health','relay']):
                    with self.assertRaises(SystemExit):health()
        finally:
            with connect_db('PROGRAM') as c:
                c.execute('DELETE FROM document_relay_heartbeats WHERE relay_id=%s',(relay,))
                c.execute('DELETE FROM document_worker_heartbeats WHERE worker_id=%s',(worker,))

if __name__=='__main__':unittest.main()
