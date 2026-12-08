"""PostgreSQL 큐: 사업 저장과 작업 등록을 같은 DB 트랜잭션에서 수행한다."""
from app.common.db_connection import connect_db
from app.common.embedding.embedding import MODEL_ID

# 지금 임대할 수 있는 작업. 테이블 별칭 j가 필요하다.
CLAIMABLE = '''j.attempts < j.max_attempts AND
  ((j.status='pending' AND j.available_at <= now()) OR
   (j.status='processing' AND j.lease_until < now()))'''
EXPIRE_EXHAUSTED = '''UPDATE document_jobs SET status='failed', last_error='작업 시간 초과; 재시도 한도 도달',
    lease_owner=NULL, lease_until=NULL, updated_at=now()
    WHERE status='processing' AND lease_until < now() AND attempts >= max_attempts'''


def add_outbox(conn, job_id):
    conn.execute('''INSERT INTO document_outbox(job_id) VALUES (%s)
      ON CONFLICT(job_id) DO UPDATE SET next_publish_at=now()''', (job_id,))


def enqueue_job(conn, source_id, source_hash, model_id, changed=False):
    """같은 사업·내용·모델은 중복 등록하지 않는다. 내용이 되돌아온 경우 재등록한다."""
    row = conn.execute('''INSERT INTO document_jobs (source_id, source_hash, model_id)
        VALUES (%s,%s,%s)
        ON CONFLICT (source_id, source_hash, model_id) DO UPDATE SET
          status='pending', attempts=0, available_at=now(), lease_owner=NULL,
          lease_until=NULL, outcome=NULL, last_error=NULL, updated_at=now()
        WHERE %s AND document_jobs.status IN ('completed','failed','superseded')
        RETURNING id''', (source_id, source_hash, model_id, changed)).fetchone()
    if row:
        add_outbox(conn, row['id'])
    return bool(row)


class JobQueue:
    """영속 큐와 제한된 재시도를 관리한다. 정확히 한 번 실행을 보장하지 않는다."""
    def __init__(self, lease_seconds=300):
        if not 10 <= lease_seconds <= 3600:
            raise ValueError('작업 임대 시간은 10~3600초여야 합니다.')
        self.lease_seconds = lease_seconds

    def heartbeat(self, worker_id):
        with connect_db('PROGRAM') as conn:
            conn.execute('''INSERT INTO document_worker_heartbeats(worker_id,last_seen) VALUES (%s,now())
                ON CONFLICT(worker_id) DO UPDATE SET last_seen=now()''', (worker_id,))

    def claim_id(self, job_id, worker_id):
        """Redis가 전달한 ID만 DB에서 임대한다. DB가 최종 작업 상태의 기준이다."""
        with connect_db('PROGRAM') as conn:
            conn.execute(EXPIRE_EXHAUSTED + ' AND id=%s', (job_id,))
            return conn.execute(f'''UPDATE document_jobs j SET status='processing', attempts=j.attempts+1,
                lease_owner=%s,lease_until=now()+(%s * interval '1 second'),last_error=NULL,updated_at=now()
                WHERE j.id=%s AND j.model_id=%s AND {CLAIMABLE} RETURNING j.*''',
                (worker_id, self.lease_seconds, job_id, MODEL_ID)).fetchone()

    def finish(self, job, writer=None, outcome='indexed'):
        """최신 사업과 유효한 임대를 잠근 동안에만 별도 벡터 DB에 쓴다."""
        with connect_db('PROGRAM') as conn:
            program = conn.execute('SELECT content_hash FROM programs WHERE source_id=%s FOR UPDATE',
                                   (job['source_id'],)).fetchone()
            current = conn.execute('''SELECT status, lease_owner, lease_until > now() AS valid
                FROM document_jobs WHERE id=%s FOR UPDATE''', (job['id'],)).fetchone()
            if not current or current['status'] != 'processing' or current['lease_owner'] != job['lease_owner'] or not current['valid']:
                return 'lease_lost'
            if not program or program['content_hash'] != job['source_hash']:
                conn.execute('''UPDATE document_jobs SET status='superseded',outcome='stale',lease_owner=NULL,
                    lease_until=NULL,updated_at=now() WHERE id=%s''', (job['id'],))
                return 'superseded'
            # 벡터 DB 트랜잭션이 먼저 완료된다. 뒤이어 실패해도 재시도 시 해시로 중복 색인을 피한다.
            if writer:
                outcome = writer() or outcome
            conn.execute('''UPDATE document_jobs SET status='completed',outcome=%s,lease_owner=NULL,
                lease_until=NULL,last_error=NULL,updated_at=now() WHERE id=%s''', (outcome, job['id']))
            return 'completed'

    def fail(self, job):
        """비밀이나 원문을 기록하지 않는다. 실패는 최대 3회 시도한다."""
        with connect_db('PROGRAM') as conn:
            return conn.execute('''UPDATE document_jobs SET
                status=CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending' END,
                available_at=now()+(LEAST(attempts * 5, 30) * interval '1 second'),
                lease_owner=NULL,lease_until=NULL,last_error='임베딩 또는 DB 처리 실패; 설정을 확인하세요.',
                updated_at=now()
                WHERE id=%s AND status='processing' AND lease_owner=%s
                RETURNING status''', (job['id'], job['lease_owner'])).fetchone()

    def enqueue_existing(self, limit=20):
        """기존 사업 중 이 모델의 작업 기록이 없는 것만 제한된 양으로 등록한다."""
        if not 1 <= limit <= 1000:
            raise ValueError('한 번에 1~1000건만 등록할 수 있습니다.')
        with connect_db('PROGRAM') as conn:
            rows = conn.execute('''SELECT p.source_id,p.content_hash FROM programs p
                WHERE NOT EXISTS (SELECT 1 FROM document_jobs j WHERE j.source_id=p.source_id
                  AND j.source_hash=p.content_hash AND j.model_id=%s)
                ORDER BY p.source_id LIMIT %s FOR UPDATE OF p SKIP LOCKED''', (MODEL_ID, limit)).fetchall()
            return sum(enqueue_job(conn, r['source_id'], r['content_hash'], MODEL_ID) for r in rows)

    def retry_failed(self, job_id):
        """실패한 현재 버전 작업만 사용자가 직접 재등록한다."""
        with connect_db('PROGRAM') as conn:
            row = conn.execute('''UPDATE document_jobs j SET status='pending',attempts=0,available_at=now(),
                last_error=NULL,updated_at=now() FROM programs p WHERE j.id=%s AND j.status='failed'
                AND p.source_id=j.source_id AND p.content_hash=j.source_hash RETURNING j.id''', (job_id,)).fetchone()
            if row:
                add_outbox(conn, row['id'])
            return bool(row)

    def requeue_current(self, source_id):
        """벡터 DB 복구 후 특정 사업을 사용자가 직접 다시 점검하도록 등록한다."""
        with connect_db('PROGRAM') as conn:
            row = conn.execute('SELECT source_id,content_hash FROM programs WHERE source_id=%s FOR UPDATE',
                               (source_id,)).fetchone()
            if not row:
                return False
            return enqueue_job(conn, row['source_id'], row['content_hash'], MODEL_ID, changed=True)

    def summary(self):
        with connect_db('PROGRAM') as conn:
            counts = {r['status']: r['n'] for r in conn.execute('''SELECT
                CASE WHEN status='pending' AND attempts > 0 THEN 'retrying' ELSE status END AS status,
                count(*) AS n FROM document_jobs WHERE model_id=%s GROUP BY 1''',
                (MODEL_ID,)).fetchall()}
            recent = conn.execute('''SELECT id, source_id, status, attempts, max_attempts, outcome, last_error,
                updated_at, available_at FROM document_jobs WHERE model_id=%s
                ORDER BY updated_at DESC,id DESC LIMIT 20''', (MODEL_ID,)).fetchall()
            workers = conn.execute('''SELECT worker_id, last_seen, last_seen > now()-interval '60 seconds' AS recently_seen
                FROM document_worker_heartbeats ORDER BY last_seen DESC LIMIT 10''').fetchall()
            relays = conn.execute('''SELECT relay_id,last_seen,last_seen > now()-interval '60 seconds' AS recently_seen
                FROM document_relay_heartbeats ORDER BY last_seen DESC LIMIT 10''').fetchall()
            outbox = conn.execute(f'''SELECT count(*) AS due_count, min(o.next_publish_at) AS oldest_due_at
                FROM document_outbox o JOIN document_jobs j ON j.id=o.job_id
                WHERE o.next_publish_at<=now() AND j.model_id=%s AND {CLAIMABLE}''',
                (MODEL_ID,)).fetchone()
        return {'counts': counts, 'recent_jobs': recent, 'workers': workers, 'relays': relays,
                'outbox': outbox,
                'notice': '작업 상태는 지원사업 DB에 보관됩니다. Worker의 최근 갱신 시각은 생존을 보장하지 않습니다.'}
