"""Redis 알림은 유실·중복될 수 있다. 작업 상태와 복구 기준은 PostgreSQL이다."""
import os
import redis


def connect_redis():
    url = os.getenv('REDIS_URL', '').strip()
    if not url:
        raise ValueError('REDIS_URL 설정이 필요합니다.')
    return redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=3,
                                socket_timeout=5, health_check_interval=30)


def queue_key():
    return os.getenv('REDIS_QUEUE_KEY', 'welfare:document-jobs')


class RedisJobQueue:
    """Redis에서 작업 번호를 소비하고 PostgreSQL에서 해당 번호를 임대한다."""
    def __init__(self, jobs, client):
        self.jobs, self.client = jobs, client

    def __getattr__(self, name):
        return getattr(self.jobs, name)

    def claim(self, worker_id):
        notification = self.client.bzpopmin(queue_key(), timeout=1)
        if not notification:
            return None
        _, member, _ = notification
        try:
            job_id = int(member)
            if job_id < 1:
                return None
        except (TypeError, ValueError):
            return None
        return self.jobs.claim_id(job_id, worker_id)
