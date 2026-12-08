"""두 DB의 접속 정보를 환경변수에서 따로 읽는다.

지원사업 DB는 PROGRAM_DB_*, 벡터 DB는 VECTOR_DB_*를 쓴다. 둘을 서로 다른
RDS 인스턴스로 옮겨도 코드는 그대로 두고 환경변수만 바꾸면 된다.
"""
import os
import psycopg
from psycopg.rows import dict_row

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


def connect_db(kind: str):
    return psycopg.connect(**connection_options(kind), row_factory=dict_row)
