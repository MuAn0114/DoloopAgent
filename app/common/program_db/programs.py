"""지원사업 DB 전용 조회·저장. 벡터 DB와 트랜잭션을 공유하지 않는다."""
import hashlib
import re
from datetime import date
import json
from psycopg.types.json import Jsonb
from app.common.db_connection import connect_db
from app.common.conditions import CONDITION_COLUMNS, derive_conditions

FIELDS = ('source_id','title','organization','target_description','benefit_description','application_period','source_url','source_updated_at','collected_at','origin','conditions_raw','source_fields')
# 임베딩 문서에 들어가는 필드만 content_hash에 반영한다. 자격 조건은 컬럼으로 필터링한다.
EMBED_FIELDS = ('title', 'service_field', 'purpose_summary', 'target_description', 'benefit_description')
DERIVED_COLUMNS = ('content_hash',) + CONDITION_COLUMNS

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def prepare(record):
    row = {key: record.get(key) for key in FIELDS}
    if not row['source_id'] or not row['title']:
        raise ValueError('사업 ID와 사업명은 필수입니다.')
    row['conditions_raw'] = row['conditions_raw'] or []
    row['source_fields'] = {k: v for k, v in (row['source_fields'] or {}).items() if v is not None and v != ''}
    row['origin'] = row['origin'] or 'unknown'
    embed = {**row['source_fields'], **{k: row[k] for k in ('title', 'target_description', 'benefit_description')}}
    row['content_hash'] = digest({k: embed[k] for k in EMBED_FIELDS if embed.get(k)})
    row.update(derive_conditions(row['conditions_raw'], row['source_fields'].get('user_type')))
    record_data = {key: row[key] for key in FIELDS if key not in ('collected_at', 'origin')}
    if not row['source_fields']:
        record_data.pop('source_fields')
    row['record_hash'] = digest(record_data)
    return row

def _differs(old, row):
    return any(old.get(c) != row[c] for c in DERIVED_COLUMNS)

def _update_derived(conn, source_id, row):
    sets = ','.join(f'{c}=%({c})s' for c in DERIVED_COLUMNS)
    conn.execute(f'UPDATE programs SET {sets} WHERE source_id=%(source_id)s', {**row, 'source_id': source_id})

BASE_FILTER = 'age_start IS NOT NULL AND age_end IS NOT NULL AND NOT business_only AND personal_target IS NOT FALSE'
# 프로필 키 -> 컬럼. 컬럼 이름은 이 고정 표에서만 나오며 입력값은 항상 SQL 파라미터로 전달한다.
ARRAY_COLUMNS = {'income': 'income_targets', 'job': 'job_targets', 'household': 'hh_targets',
                 'special': 'special_targets', 'life': 'life_targets'}
NONE_IS_NULL = ('special', 'life')

def build_filter(profile):
    """기본 필터와 프로필 필터를 (WHERE 절, 파라미터)로 만든다. 미입력 항목은 조건을 만들지 않는다."""
    profile = profile or {}
    clauses, params = [BASE_FILTER], []
    def given(key): return profile.get(key) not in (None, '')
    if given('age'):
        clauses.append('%s BETWEEN age_start AND age_end'); params.append(profile['age'])
    if given('gender'):
        clauses.append('(gender_target IS NULL OR gender_target = %s)'); params.append(profile['gender'])
    for key, column in ARRAY_COLUMNS.items():
        if not given(key): continue
        if key in NONE_IS_NULL and profile[key] == '해당없음':
            clauses.append(f'{column} IS NULL')
        else:
            clauses.append(f'({column} IS NULL OR %s = ANY({column}))'); params.append(profile[key])
    return ' AND '.join(clauses), params

class ProgramStore:
    def upsert_many(self, records, enqueue=False, preserve_missing=False):
        """선택 시 사업 저장과 작업 등록을 같은 트랜잭션으로 완료한다."""
        stats = {'new': 0, 'updated': 0, 'unchanged': 0}
        if enqueue:
            stats['queue'] = {'registered': 0, 'already_registered': 0}
            from app.common.jobs import enqueue_job
            from app.common.embedding.embedding import MODEL_ID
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
                    if _differs(old, row): _update_derived(conn, row['source_id'], row)
                    stats['unchanged'] += 1
                else:
                    values = {**row, 'conditions_raw': Jsonb(row['conditions_raw']), 'source_fields': Jsonb(row['source_fields'])}
                    conn.execute('''INSERT INTO programs
                  (source_id,title,organization,target_description,benefit_description,application_period,source_url,source_updated_at,collected_at,origin,conditions_raw,source_fields,content_hash,record_hash,age_start,age_end,gender_target,income_targets,job_targets,hh_targets,special_targets,life_targets,business_only,personal_target,conditions_status)
                  VALUES (%(source_id)s,%(title)s,%(organization)s,%(target_description)s,%(benefit_description)s,%(application_period)s,%(source_url)s,%(source_updated_at)s,%(collected_at)s,%(origin)s,%(conditions_raw)s,%(source_fields)s,%(content_hash)s,%(record_hash)s,%(age_start)s,%(age_end)s,%(gender_target)s,%(income_targets)s,%(job_targets)s,%(hh_targets)s,%(special_targets)s,%(life_targets)s,%(business_only)s,%(personal_target)s,%(conditions_status)s)
                  ON CONFLICT (source_id) DO UPDATE SET title=EXCLUDED.title, organization=EXCLUDED.organization,
                  target_description=EXCLUDED.target_description, benefit_description=EXCLUDED.benefit_description,
                  application_period=EXCLUDED.application_period, source_url=EXCLUDED.source_url,
                  source_updated_at=EXCLUDED.source_updated_at, collected_at=EXCLUDED.collected_at,
                  imported_at=now(), origin=EXCLUDED.origin, conditions_raw=EXCLUDED.conditions_raw, source_fields=EXCLUDED.source_fields,
                  content_hash=EXCLUDED.content_hash, record_hash=EXCLUDED.record_hash,
                  age_start=EXCLUDED.age_start, age_end=EXCLUDED.age_end, gender_target=EXCLUDED.gender_target, income_targets=EXCLUDED.income_targets, job_targets=EXCLUDED.job_targets, hh_targets=EXCLUDED.hh_targets, special_targets=EXCLUDED.special_targets, life_targets=EXCLUDED.life_targets, business_only=EXCLUDED.business_only, personal_target=EXCLUDED.personal_target, conditions_status=EXCLUDED.conditions_status''', values)
                    stats['updated' if old else 'new'] += 1
                if enqueue:
                    changed = old is None or old['content_hash'] != row['content_hash']
                    registered = enqueue_job(conn, row['source_id'], row['content_hash'], MODEL_ID, changed)
                    stats['queue']['registered' if registered else 'already_registered'] += 1
        return stats

    def backfill(self, limit=500, after=None):
        """저장된 원문으로 content_hash와 조건 컬럼을 다시 계산한다. 작업 큐와 벡터는 건드리지 않는다."""
        scanned = changed = 0
        while True:
            with connect_db('PROGRAM') as conn:
                rows = conn.execute('SELECT * FROM programs WHERE (%s::text IS NULL OR source_id > %s) ORDER BY source_id LIMIT %s FOR UPDATE',
                                    (after, after, limit if limit is not None else 500)).fetchall()
                for old in rows:
                    new = prepare(old)
                    if _differs(old, new):
                        _update_derived(conn, old['source_id'], new)
                        changed += 1
            scanned += len(rows)
            if rows: after = rows[-1]['source_id']
            if limit is not None or len(rows) < 500: break
        return {'scanned': scanned, 'changed': changed, 'last_id': after}

    def eligible_ids(self, profile):
        """기본 필터와 프로필 조건을 만족하는 사업 ID 목록."""
        where, params = build_filter(profile)
        with connect_db('PROGRAM') as conn:
            rows = conn.execute(f'SELECT source_id FROM programs WHERE {where} ORDER BY source_id', params).fetchall()
        return [row['source_id'] for row in rows]

    def list(self, limit=20):
        with connect_db('PROGRAM') as conn:
            return conn.execute('SELECT * FROM programs ORDER BY source_id LIMIT %s', (limit,)).fetchall()

    def get_many(self, ids):
        if not ids: return {}
        with connect_db('PROGRAM') as conn:
            rows = conn.execute('SELECT * FROM programs WHERE source_id = ANY(%s)', (ids,)).fetchall()
        return {row['source_id']: row for row in rows}

    def by_field(self, field, limit=6):
        """정부24 서비스분야가 같은 사업. 자격 판정이 아니다."""
        with connect_db('PROGRAM') as conn:
            return conn.execute('''SELECT * FROM programs WHERE source_fields->>'service_field'=%s
                                   ORDER BY imported_at DESC, source_id LIMIT %s''', (field, limit)).fetchall()

    def closing_soon(self, today, limit=6):
        """신청기한 원문에서 날짜를 읽을 수 있는 사업만 마감일 순으로 돌려준다."""
        with connect_db('PROGRAM') as conn:
            rows = conn.execute(r"SELECT source_id, application_period FROM programs WHERE application_period ~ '20[0-9]{2}'").fetchall()
        dated = sorted((end, row['source_id']) for row in rows if (end := deadline(row['application_period'])) and end >= today)[:limit]
        full = self.get_many([source_id for _, source_id in dated])
        return [{**full[source_id], 'deadline': end.isoformat()} for end, source_id in dated if source_id in full]


FULL_DATE = re.compile(r'(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})')
SHORT_DATE = re.compile(r'(\d{1,2})\s*[.\-/월]\s*(\d{1,2})')
UNTIL = re.compile(FULL_DATE.pattern + r'[^~\d]{0,15}?(까지|마감)')

def _date(y, m, d):
    try: return date(int(y), int(m), int(d))
    except ValueError: return None

def deadline(text):
    """신청기한 원문에서 마감일을 읽는다. 끝이 열린 기간(예산 소진 시 등)이나 날짜가 없으면 None."""
    text = (text or '').replace('～', '~')
    if '~' in text:
        before, after = text.rsplit('~', 1)
        after = after.strip()
        if m := FULL_DATE.match(after): return _date(*m.groups())
        years = FULL_DATE.findall(before)
        # '2026. 3. 6. ~ 3. 20.'처럼 끝 날짜에 연도가 없으면 시작 날짜의 연도를 쓴다.
        if years and (m := SHORT_DATE.match(after)): return _date(years[-1][0], *m.groups())
        return None
    found = UNTIL.findall(text)
    return _date(*found[-1][:3]) if found else None
