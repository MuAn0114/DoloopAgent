"""트랜잭션 Outbox → Redis 전달. DB 상태 기준으로 미완료 작업을 주기적으로 재전달한다."""
import os
import time
from uuid import uuid4
from app.common.redis_queue import connect_redis, queue_key
from app.common.jobs import CLAIMABLE, EXPIRE_EXHAUSTED
from app.common.db_connection import connect_db
from app.common.embedding.embedding import MODEL_ID


def publish_once(client, redelivery_seconds=30):
    if not 1 <= redelivery_seconds <= 3600:
        raise ValueError('재전달 간격은 1~3600초여야 합니다.')
    with connect_db('PROGRAM') as conn:
        conn.execute(EXPIRE_EXHAUSTED)
        # 기존 작업이나 Redis 데이터가 유실돼도 DB를 기준으로 누락 Outbox를 복구한다.
        conn.execute('''INSERT INTO document_outbox(job_id)
            SELECT id FROM document_jobs WHERE status IN ('pending','processing')
            ON CONFLICT(job_id) DO NOTHING''')
        row = conn.execute(f'''SELECT o.job_id FROM document_outbox o
            JOIN document_jobs j ON j.id=o.job_id
            WHERE j.model_id=%s AND o.next_publish_at<=now() AND {CLAIMABLE}
            ORDER BY o.next_publish_at,o.job_id FOR UPDATE OF o SKIP LOCKED LIMIT 1''', (MODEL_ID,)).fetchone()
        if not row:
            return False
        # sorted set 멤버가 작업 ID이므로 대기 중 중복 알림은 하나로 합쳐진다.
        # Redis 성공 후 DB 커밋 실패도 재전달될 수 있으며 Worker의 DB 임대로 중복을 차단한다.
        client.zadd(queue_key(), {str(row['job_id']): row['job_id']})
        conn.execute('''UPDATE document_outbox SET next_publish_at=now()+(%s * interval '1 second'),
            last_published_at=now(),publish_attempts=publish_attempts+1 WHERE job_id=%s''',
            (redelivery_seconds, row['job_id']))
        return True


def main():
    interval = max(1, min(int(os.getenv('OUTBOX_POLL_SECONDS','3')),60))
    redelivery = int(os.getenv('OUTBOX_REDELIVERY_SECONDS','30'))
    client = connect_redis()
    relay_id = f"{os.getenv('HOSTNAME', 'relay')}-{uuid4().hex}"
    next_heartbeat = 0.0
    print('Outbox 전달기 시작', flush=True)
    while True:
        try:
            if time.monotonic() >= next_heartbeat:
                client.ping()
                with connect_db('PROGRAM') as conn:
                    conn.execute('''INSERT INTO document_relay_heartbeats(relay_id,last_seen) VALUES (%s,now())
                        ON CONFLICT(relay_id) DO UPDATE SET last_seen=now()''',(relay_id,))
                next_heartbeat = time.monotonic()+10
            if not publish_once(client, redelivery):
                time.sleep(interval)
        except KeyboardInterrupt:
            return
        except Exception:
            # URL·키·응답 원문을 남기지 않는다.
            print('Outbox 또는 Redis 연결 실패; 다시 시도합니다.', flush=True)
            time.sleep(interval)

if __name__ == '__main__':
    main()
