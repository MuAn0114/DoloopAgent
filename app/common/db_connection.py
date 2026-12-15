"""두 DB의 접속 정보를 환경변수에서 따로 읽는다.

지원사업 DB는 PROGRAM_DB_*, 벡터 DB는 VECTOR_DB_*를 쓴다. 둘을 서로 다른
관리형 PostgreSQL 서버로 옮겨도 코드는 그대로 두고 환경변수만 바꾸면 된다.
연결은 프로세스마다 DB별 풀에서 빌려 쓴다(요청마다 새 SSL 연결을 열지 않고, 동시 연결 수를 제한한다).
"""
import os
from threading import Lock

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

KINDS = {'PROGRAM': ('15432', 'welfare', 'welfare'), 'VECTOR': ('15433', 'documents', 'documents')}
SSL_MODES = ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full')


def connection_options(kind: str) -> dict:
    """connect_db에 넘길 접속 옵션. 비밀번호 확인과 SSL 설정 검증을 여기서 한다."""
    if kind not in KINDS:
        raise ValueError('알 수 없는 DB 종류입니다.')
    password = os.getenv(f'{kind}_DB_PASSWORD', '')
    if not password:
        raise ValueError(f'{kind}_DB_PASSWORD 설정이 필요합니다.')
    port, name, user = KINDS[kind]
    options = dict(host=os.getenv(f'{kind}_DB_HOST', '127.0.0.1'),
                   port=int(os.getenv(f'{kind}_DB_PORT', port)),
                   dbname=os.getenv(f'{kind}_DB_NAME', name),
                   user=os.getenv(f'{kind}_DB_USER', user), password=password,
                   connect_timeout=5)
    sslmode = os.getenv(f'{kind}_DB_SSLMODE', '').strip()
    if sslmode:
        if sslmode not in SSL_MODES:
            raise ValueError(f'{kind}_DB_SSLMODE 값이 올바르지 않습니다: {sslmode} (가능: {", ".join(SSL_MODES)})')
        options['sslmode'] = sslmode
    rootcert = os.getenv(f'{kind}_DB_SSLROOTCERT', '').strip()
    if rootcert:
        options['sslrootcert'] = rootcert
    return options


_pools, _pools_lock = {}, Lock()


def connect_db(kind: str):
    """풀에서 연결을 빌린다. with 블록이 끝나면 커밋(예외면 롤백)하고 풀로 돌려준다.

    풀 하나는 프로세스당 DB_POOL_MAX(기본 10)개까지 연결한다. 모두 사용 중이면 5초 기다린 뒤 오류를 낸다.
    접속 정보가 바뀌면(테스트 등) 새 풀을 만든다.
    """
    options = connection_options(kind)
    key = (kind, tuple(sorted(options.items())))
    with _pools_lock:
        pool = _pools.get(key)
        if pool is None:
            pool = _pools[key] = ConnectionPool(
                kwargs={**options, 'row_factory': dict_row}, min_size=1,
                max_size=max(1, int(os.getenv('DB_POOL_MAX', '10'))), timeout=5,
                # DB 재시작·장애 조치 뒤 끊긴 연결을 빌려주지 않도록 빌릴 때 확인한다.
                check=ConnectionPool.check_connection, name=kind.lower(), open=True)
    return pool.connection()
