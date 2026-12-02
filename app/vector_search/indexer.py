"""지원사업 DB를 읽어 변경된 문서만 별도 벡터 DB에 인덱싱한다."""
from app.storage.programs import ProgramStore
from app.vector_search.embedding import MODEL_ID, get_embedder
from app.vector_search.store import VectorStore


def document_text(row):
    basic = [(label, row.get(key)) for key,label in
      [('title','사업명'), ('organization','기관'), ('target_description','지원 대상'), ('benefit_description','지원 내용')]
    ]
    fields = row.get('source_fields') or {}
    extra = [(label, fields.get(key)) for key, label in [('purpose_summary','사업 목적'), ('selection_criteria','선정 기준'), ('service_field','분야')]]
    return '\n'.join(f'{label}: {value}' for label, value in basic + extra if value)

def index_selected(source_ids, embedder=None, programs=None, vectors=None):
    """이번 수집 사업만 색인한다. 재실행 시 기존 해시가 같으면 건너뛴다."""
    ids = list(dict.fromkeys(source_ids))
    if len(ids) > 20: raise ValueError('한 번에 최대 20개 사업만 자동 색인할 수 있습니다.')
    stats = {'indexed': 0, 'unchanged': 0, 'failed': 0, 'missing': 0, 'unprocessed': 0, 'model': MODEL_ID}
    if not ids: return stats
    programs, vectors = programs or ProgramStore(), vectors or VectorStore()
    rows = programs.get_many(ids)
    stats['missing'] = sum(1 for sid in ids if sid not in rows)
    # 데이터가 하나도 없으면 임베딩 모델을 다운로드하거나 실행하지 않는다.
    if not rows: return stats
    embedder = embedder or get_embedder()
    for position, sid in enumerate(ids):
        if sid not in rows: continue
        row = rows[sid]
        try:
            if vectors.current_hash(sid, MODEL_ID) == row['content_hash']:
                stats['unchanged'] += 1
                continue
            chunks = embedder.chunks(document_text(row))
            vectors.replace(sid, MODEL_ID, row['content_hash'], chunks, embedder.embed(chunks))
            stats['indexed'] += 1
        except Exception:
            # 외부 오류와 문서 내용을 로그나 API 응답에 노출하지 않는다.
            stats['failed'] += 1
            if stats['failed'] >= 3:
                stats['unprocessed'] = sum(1 for left in ids[position + 1:] if left in rows)
                break
    return stats

def index_programs(limit=20, embedder=None, programs=None, vectors=None):
    if not 1 <= limit <= 10000: raise ValueError('limit은 1~10000이어야 합니다.')
    programs, vectors = programs or ProgramStore(), vectors or VectorStore()
    embedder = embedder or get_embedder()
    stats = {'indexed': 0, 'unchanged': 0, 'failed': 0, 'model': MODEL_ID}
    for row in programs.iter_all():
        if stats['indexed'] + stats['failed'] >= limit: break
        try:
            if vectors.current_hash(row['source_id'], MODEL_ID) == row['content_hash']:
                stats['unchanged'] += 1
                continue
            chunks = embedder.chunks(document_text(row))
            vectors.replace(row['source_id'], MODEL_ID, row['content_hash'], chunks, embedder.embed(chunks))
            stats['indexed'] += 1
        except Exception:
            # 원문·DB 접속 정보가 오류 로그에 남지 않게 건수만 보고한다.
            stats['failed'] += 1
            if stats['failed'] >= 3:
                break  # DB 장애가 지속되면 전체 사업에 대해 계속 재시도하지 않는다.
    return stats
