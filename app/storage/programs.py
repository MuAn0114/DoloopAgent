"""지원사업 DB 전용 조회·저장. 벡터 DB와 트랜잭션을 공유하지 않는다."""
import hashlib
import json
from psycopg.types.json import Jsonb
from app.storage.connection import connect_db

FIELDS = ('source_id','title','organization','target_description','benefit_description','application_period','source_url','source_updated_at','collected_at','origin','conditions_raw','source_fields')
TEXT_FIELDS = ('title','organization','target_description','benefit_description')
SEARCH_EXTRA_FIELDS = ('purpose_summary', 'selection_criteria', 'service_field')

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def prepare(record):
    row = {key: record.get(key) for key in FIELDS}
    if not row['source_id'] or not row['title']:
        raise ValueError('사업 ID와 사업명은 필수입니다.')
    row['conditions_raw'] = row['conditions_raw'] or []
    row['source_fields'] = {k: v for k, v in (row['source_fields'] or {}).items() if v is not None and v != ''}
    row['origin'] = row['origin'] or 'unknown'
    search_text = {key: row[key] for key in TEXT_FIELDS}
    # 새 필드가 없으면 기존 인덱스 해시와 호환된다.
    search_text.update({key: row['source_fields'][key] for key in SEARCH_EXTRA_FIELDS if row['source_fields'].get(key)})
    row['content_hash'] = digest(search_text)
    record_data = {key: row[key] for key in FIELDS if key not in ('collected_at', 'origin')}
    if not row['source_fields']:
        record_data.pop('source_fields')
    row['record_hash'] = digest(record_data)
    return row

class ProgramStore:
    def upsert_many(self, records, enqueue=False, preserve_missing=False):
        """선택 시 사업 저장과 작업 등록을 같은 트랜잭션으로 완료한다."""
        stats = {'new': 0, 'updated': 0, 'unchanged': 0}
        if enqueue:
            stats['queue'] = {'registered': 0, 'already_registered': 0}
            from app.job_queue.store import enqueue_job
            from app.vector_search.embedding import MODEL_ID
        with connect_db('PROGRAM') as conn:
            for record in records:
                # 부분 수집의 누락 필드는 행 잠금을 획득한 뒤 최신 DB 값과 합친다.
                row = prepare(record)
                old = conn.execute('SELECT * FROM programs WHERE source_id=%s FOR UPDATE', (row['source_id'],)).fetchone()
                if preserve_missing and old:
                    merged = dict(record)
                    merged['source_fields'] = {**(old.get('source_fields') or {}), **(record.get('source_fields') or {})}
                    if not record.get('conditions_found'):
                        merged['conditions_raw'] = old['conditions_raw']
                    for field in ('target_description', 'benefit_description', 'application_period', 'source_url', 'source_updated_at'):
                        if not merged.get(field): merged[field] = old.get(field)
                    row = prepare(merged)
                if old and old['record_hash'] == row['record_hash']:
                    # 내용은 그대로여도 마지막으로 확인한 데이터 경로와 시각은 갱신한다.
                    conn.execute('UPDATE programs SET origin=%s, imported_at=now(), collected_at=COALESCE(%s,collected_at) WHERE source_id=%s',
                                 (row['origin'], row['collected_at'], row['source_id']))
                    stats['unchanged'] += 1
                else:
                    values = {**row, 'conditions_raw': Jsonb(row['conditions_raw']), 'source_fields': Jsonb(row['source_fields'])}
                    conn.execute('''INSERT INTO programs
                  (source_id,title,organization,target_description,benefit_description,application_period,source_url,source_updated_at,collected_at,origin,conditions_raw,source_fields,content_hash,record_hash)
                  VALUES (%(source_id)s,%(title)s,%(organization)s,%(target_description)s,%(benefit_description)s,%(application_period)s,%(source_url)s,%(source_updated_at)s,%(collected_at)s,%(origin)s,%(conditions_raw)s,%(source_fields)s,%(content_hash)s,%(record_hash)s)
                  ON CONFLICT (source_id) DO UPDATE SET title=EXCLUDED.title, organization=EXCLUDED.organization,
                  target_description=EXCLUDED.target_description, benefit_description=EXCLUDED.benefit_description,
                  application_period=EXCLUDED.application_period, source_url=EXCLUDED.source_url,
                  source_updated_at=EXCLUDED.source_updated_at, collected_at=EXCLUDED.collected_at,
                  imported_at=now(), origin=EXCLUDED.origin, conditions_raw=EXCLUDED.conditions_raw, source_fields=EXCLUDED.source_fields,
                  content_hash=EXCLUDED.content_hash, record_hash=EXCLUDED.record_hash''', values)
                    stats['updated' if old else 'new'] += 1
                if enqueue:
                    changed = old is None or old['content_hash'] != row['content_hash']
                    registered = enqueue_job(conn, row['source_id'], row['content_hash'], MODEL_ID, changed)
                    stats['queue']['registered' if registered else 'already_registered'] += 1
        return stats

    def list(self, limit=20):
        with connect_db('PROGRAM') as conn:
            return conn.execute('SELECT * FROM programs ORDER BY source_id LIMIT %s', (limit,)).fetchall()

    def get_many(self, ids):
        if not ids: return {}
        with connect_db('PROGRAM') as conn:
            rows = conn.execute('SELECT * FROM programs WHERE source_id = ANY(%s)', (ids,)).fetchall()
        return {row['source_id']: row for row in rows}

    def iter_all(self, limit=None):
        with connect_db('PROGRAM') as conn:
            with conn.cursor(name='program_scan') as cur:
                cur.execute('SELECT * FROM programs ORDER BY source_id' + (' LIMIT %s' if limit else ''), (limit,) if limit else ())
                yield from cur
