"""지원사업 DB 전용 조회·저장. 벡터 DB와 트랜잭션을 공유하지 않는다."""
import hashlib
import json
from psycopg.types.json import Jsonb
from app.storage.connection import connect_db

FIELDS = ('source_id','title','organization','target_description','benefit_description','application_period','source_url','source_updated_at','collected_at','origin','conditions_raw')
TEXT_FIELDS = ('title','organization','target_description','benefit_description')

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def prepare(record):
    row = {key: record.get(key) for key in FIELDS}
    if not row['source_id'] or not row['title']:
        raise ValueError('사업 ID와 사업명은 필수입니다.')
    row['conditions_raw'] = row['conditions_raw'] or []
    row['origin'] = row['origin'] or 'unknown'
    row['content_hash'] = digest({key: row[key] for key in TEXT_FIELDS})
    row['record_hash'] = digest({key: row[key] for key in FIELDS if key not in ('collected_at', 'origin')})
    return row

class ProgramStore:
    def upsert_many(self, records):
        """한 배치가 DB 트랜잭션 하나이며 결과는 신규·변경·동일 건수다."""
        stats = {'new': 0, 'updated': 0, 'unchanged': 0}
        with connect_db('PROGRAM') as conn:
            for record in records:
                row = prepare(record)
                old = conn.execute('SELECT record_hash FROM programs WHERE source_id=%s', (row['source_id'],)).fetchone()
                if old and old['record_hash'] == row['record_hash']:
                    # 내용은 그대로여도 마지막으로 확인한 데이터 경로와 시각은 갱신한다.
                    conn.execute('UPDATE programs SET origin=%s, imported_at=now(), collected_at=COALESCE(%s,collected_at) WHERE source_id=%s',
                                 (row['origin'], row['collected_at'], row['source_id']))
                    stats['unchanged'] += 1
                    continue
                values = {**row, 'conditions_raw': Jsonb(row['conditions_raw'])}
                conn.execute('''INSERT INTO programs
                  (source_id,title,organization,target_description,benefit_description,application_period,source_url,source_updated_at,collected_at,origin,conditions_raw,content_hash,record_hash)
                  VALUES (%(source_id)s,%(title)s,%(organization)s,%(target_description)s,%(benefit_description)s,%(application_period)s,%(source_url)s,%(source_updated_at)s,%(collected_at)s,%(origin)s,%(conditions_raw)s,%(content_hash)s,%(record_hash)s)
                  ON CONFLICT (source_id) DO UPDATE SET title=EXCLUDED.title, organization=EXCLUDED.organization,
                  target_description=EXCLUDED.target_description, benefit_description=EXCLUDED.benefit_description,
                  application_period=EXCLUDED.application_period, source_url=EXCLUDED.source_url,
                  source_updated_at=EXCLUDED.source_updated_at, collected_at=EXCLUDED.collected_at,
                  imported_at=now(), origin=EXCLUDED.origin, conditions_raw=EXCLUDED.conditions_raw,
                  content_hash=EXCLUDED.content_hash, record_hash=EXCLUDED.record_hash''', values)
                stats['updated' if old else 'new'] += 1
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
