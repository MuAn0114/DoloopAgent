"""컨테이너 상태 검사. 키와 연결 URL을 표준 출력에 쓰지 않는다."""
import os
import sys
from app.common.redis_queue import connect_redis
from app.common.db_connection import connect_db


def main():
    role = sys.argv[1] if len(sys.argv) > 1 else ''
    if role not in ('worker','relay'):
        raise SystemExit(1)
    host = os.getenv('HOSTNAME', '')
    if not host:
        raise SystemExit(1)
    try:
        connect_redis().ping()
        table, col = ('document_worker_heartbeats','worker_id') if role == 'worker' else ('document_relay_heartbeats','relay_id')
        max_age = max(900, int(os.getenv('WORKER_LEASE_SECONDS','300')) * 2) if role == 'worker' else 60
        # 식별자는 이 프로그램에서 선택한 두 고정 테이블·열만 사용한다.
        with connect_db('PROGRAM') as conn:
            row = conn.execute(f'''SELECT 1 AS ok FROM {table} WHERE {col} LIKE %s
                AND last_seen > now()-(%s * interval '1 second') LIMIT 1''', (host+'-%',max_age)).fetchone()
        if not row: raise SystemExit(1)
    except Exception:
        raise SystemExit(1) from None

if __name__ == '__main__':main()
