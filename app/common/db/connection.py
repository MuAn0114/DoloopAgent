"""두 DB의 접속 정보를 환경변수에서 따로 읽는다."""
import os
import psycopg
from psycopg.rows import dict_row


def connect_db(kind: str):
    if kind not in ('PROGRAM', 'VECTOR'):
        raise ValueError('알 수 없는 DB 종류입니다.')
    password = os.getenv(f'{kind}_DB_PASSWORD', '')
    if not password:
        raise ValueError(f'{kind}_DB_PASSWORD 설정이 필요합니다.')
    defaults = {'PROGRAM': ('15432', 'welfare', 'welfare'), 'VECTOR': ('15433', 'documents', 'documents')}
    port, name, user = defaults[kind]
    return psycopg.connect(host=os.getenv(f'{kind}_DB_HOST', '127.0.0.1'),
                           port=int(os.getenv(f'{kind}_DB_PORT', port)),
                           dbname=os.getenv(f'{kind}_DB_NAME', name),
                           user=os.getenv(f'{kind}_DB_USER', user), password=password,
                           connect_timeout=5, row_factory=dict_row)
