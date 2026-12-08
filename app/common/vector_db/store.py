"""문서 검색 DB 전용. 사업 ID는 외래 키가 아닌 애플리케이션 연결 키다."""
import math
from app.common.db_connection import connect_db
from app.common.embedding.embedding import DIMENSIONS


def vector_literal(vector):
    if len(vector) != DIMENSIONS or not all(math.isfinite(float(x)) for x in vector):
        raise ValueError('임베딩 차원 또는 숫자 형식이 올바르지 않습니다.')
    if not any(float(x) != 0 for x in vector):
        raise ValueError('영벡터는 코사인 검색에 사용할 수 없습니다.')
    return '[' + ','.join(str(float(x)) for x in vector) + ']'

class VectorStore:
    def current_hash(self, source_id, model_id):
        with connect_db('VECTOR') as conn:
            row = conn.execute('SELECT source_hash FROM document_vectors WHERE source_id=%s AND model_id=%s LIMIT 1', (source_id, model_id)).fetchone()
        return row['source_hash'] if row else None

    def replace(self, source_id, model_id, source_hash, chunks, vectors):
        if not chunks or len(chunks) != len(vectors):
            raise ValueError('문서 조각과 벡터의 개수가 일치해야 합니다.')
        # 하나의 사업에서 예전 조각 제거와 새 조각 저장은 동일 트랜잭션이다.
        with connect_db('VECTOR') as conn:
            conn.execute('DELETE FROM document_vectors WHERE source_id=%s AND model_id=%s', (source_id, model_id))
            with conn.cursor() as cur:
                cur.executemany('''INSERT INTO document_vectors
                    (source_id, chunk_index, model_id, source_hash, content, embedding)
                    VALUES (%s,%s,%s,%s,%s,%s::vector)''',
                    [(source_id, i, model_id, source_hash, c, vector_literal(v)) for i, (c, v) in enumerate(zip(chunks, vectors))])

    def search(self, model_id, vector, limit, source_ids=None):
        restrict = source_ids is not None
        with connect_db('VECTOR') as conn:
            return conn.execute(f'''SELECT source_id, source_hash, content,
                1 - (embedding <=> %s::vector) AS similarity
                FROM document_vectors WHERE model_id=%s{' AND source_id = ANY(%s)' if restrict else ''}
                ORDER BY embedding <=> %s::vector LIMIT %s''',
                (vector_literal(vector), model_id, *([list(source_ids)] if restrict else []),
                 vector_literal(vector), limit)).fetchall()
