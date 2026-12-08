"""단일 작업 처리. API 프로세스가 아니라 별도 Worker에서 실행한다."""
from app.common.embedding.embedding import MODEL_ID, get_embedder
from app.common.embedding.indexer import document_text


def work_once(queue, programs, vectors, worker_id, embedder_factory=get_embedder):
    """하나의 작업을 가져와 최신 버전인 경우에만 벡터를 저장한다."""
    job = queue.claim(worker_id)
    if not job:
        return 'idle'
    try:
        row = programs.get_many([job['source_id']]).get(job['source_id'])
        if not row or row['content_hash'] != job['source_hash']:
            return queue.finish(job)
        if vectors.current_hash(job['source_id'], MODEL_ID) == job['source_hash']:
            def verify_unchanged():
                # 최초 조회 후 다른 버전이 색인됐을 수 있으므로 잠금 안에서 다시 확인한다.
                if vectors.current_hash(job['source_id'], MODEL_ID) != job['source_hash']:
                    raise RuntimeError('벡터 버전이 변경되었습니다. 재시도가 필요합니다.')
                return 'unchanged'
            return queue.finish(job, writer=verify_unchanged)
        embedder = embedder_factory()
        chunks = embedder.chunks(document_text(row))
        if not chunks:
            raise ValueError('임베딩할 문서 내용이 없습니다.')
        embeddings = embedder.embed_passages(chunks)
        # 마지막 검증과 DB 행 잠금은 queue.finish가 수행한다.
        def save_if_needed():
            if vectors.current_hash(job['source_id'], MODEL_ID) == job['source_hash']:
                return 'unchanged'
            vectors.replace(job['source_id'], MODEL_ID, job['source_hash'], chunks, embeddings)
            return 'indexed'
        return queue.finish(job, writer=save_if_needed)
    except Exception:
        # 원문·API 키·연결 URL이 남지 않도록 예외 전문은 기록하지 않는다.
        result = queue.fail(job)
        return result['status'] if result else 'lease_lost'
