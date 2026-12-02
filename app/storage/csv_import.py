"""UTF-8 CSV 두 개를 서비스 ID로 연결하며 지원조건은 원본 문자열을 보관한다."""
import csv
from collections import Counter
from app.storage.programs import ProgramStore

SOURCE_COLUMNS = {
    'purpose_summary': '서비스목적요약', 'selection_criteria': '선정기준',
    'application_method': '신청방법', 'service_field': '서비스분야',
    'reception_agency': '접수기관', 'source_registered_at': '등록일시',
}

def read_csv(path):
    csv.field_size_limit(10_000_000)
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not {'서비스ID', '서비스명'}.issubset(reader.fieldnames or []):
            raise ValueError('필수 CSV 열 서비스ID와 서비스명이 필요합니다.')
        return list(reader)

def make_records(public_rows, condition_rows):
    """중복 ID는 첫 행으로 확정하지 않고 모든 해당 행을 제외한다."""
    condition_counts = Counter((r.get('서비스ID') or '').strip() for r in condition_rows)
    conditions = {r['서비스ID'].strip(): r for r in condition_rows if r.get('서비스ID') and condition_counts[r['서비스ID'].strip()] == 1}
    counts = Counter((r.get('서비스ID') or '').strip() for r in public_rows)
    records, rejected = [], 0
    for row in public_rows:
        sid, title = (row.get('서비스ID') or '').strip(), (row.get('서비스명') or '').strip()
        if not sid or not title or counts[sid] != 1:
            rejected += 1
            continue
        cond = conditions.get(sid)
        records.append({'source_id': sid, 'title': title,
          'organization': row.get('소관기관명') or None, 'target_description': row.get('지원대상') or None,
          'benefit_description': row.get('지원내용') or None, 'application_period': row.get('신청기한') or None,
          'source_url': row.get('상세조회URL') or None, 'source_updated_at': row.get('수정일시') or None,
          'collected_at': None, 'origin': 'csv',
          'source_fields': {key: row.get(column) or None for key, column in SOURCE_COLUMNS.items()},
          'conditions_raw': [{k:v for k,v in cond.items() if k.startswith('JA')}] if cond else []})
    return records, rejected, sum(1 for r in records if not r['conditions_raw'])

def import_csv(public_path, conditions_path):
    records, rejected, missing = make_records(read_csv(public_path), read_csv(conditions_path))
    stats = ProgramStore().upsert_many(records)
    return {**stats, 'rejected': rejected, 'missing_conditions': missing, 'total': len(records)}
