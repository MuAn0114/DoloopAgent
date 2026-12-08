"""벡터 DB 접속. 설정은 VECTOR_DB_* 환경변수에서 읽는다."""
from app.common.db_connection import connect_db


def connect():
    return connect_db('VECTOR')
