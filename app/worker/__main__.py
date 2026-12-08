"""python -m app.worker: 영속 큐를 반복 확인한다."""
import os
import time
from uuid import uuid4

from app.worker.worker import work_once
from app.common.redis_queue import RedisJobQueue, connect_redis
from app.common.jobs import JobQueue
from app.common.program_db.programs import ProgramStore
from app.common.vector_db.store import VectorStore


def main():
    worker_id = f"{os.getenv('HOSTNAME', 'worker')}-{uuid4().hex}"
    queue = RedisJobQueue(JobQueue(int(os.getenv('WORKER_LEASE_SECONDS', '300'))), connect_redis())
    interval = max(1, min(int(os.getenv('WORKER_POLL_SECONDS', '3')), 60))
    print('문서 Worker 시작: 작업 큐를 확인합니다.', flush=True)
    while True:
        try:
            queue.heartbeat(worker_id)
            status = work_once(queue, ProgramStore(), VectorStore(), worker_id)
            if status != 'idle':
                print('문서 작업 상태:', status, flush=True)
            if status == 'idle':
                time.sleep(interval)
        except KeyboardInterrupt:
            print('문서 Worker 종료', flush=True)
            return
        except Exception:
            print('작업 큐 연결 또는 Worker 처리 실패. 잠시 후 다시 확인합니다.', flush=True)
            time.sleep(interval)


if __name__ == '__main__':
    main()
