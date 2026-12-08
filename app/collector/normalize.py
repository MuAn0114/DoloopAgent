"""공식 명세의 공공서비스 목록·상세·지원조건을 ID 기준으로 묶는다."""
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from app.collector.models import CollectedProgram

# 내부 필드 ← 정부24 열 이름. API 수집과 CSV 가져오기가 같은 표를 써야 내용 해시가 일치한다.
SOURCE_COLUMNS = {'purpose_summary': '서비스목적요약', 'selection_criteria': '선정기준',
                  'application_method': '신청방법', 'service_field': '서비스분야',
                  'reception_agency': '접수기관', 'source_registered_at': '등록일시',
                  'user_type': '사용자구분'}


def _text(record: dict[str, Any], field: str) -> str | None:
    value = record.get(field)
    return value.strip() if isinstance(value, str) and value.strip() else None


def normalize(list_rows: list[dict], detail_rows: list[dict], condition_rows: list[dict]):
    """필수 ID·이름이 없는 목록은 격리하고, 일치한 지원조건 코드는 원문으로 보존한다."""
    details: dict[str, list[dict]] = defaultdict(list)
    conditions: dict[str, list[dict]] = defaultdict(list)
    for record in detail_rows:
        if key := _text(record, '서비스ID'):
            details[key].append(record)
    for record in condition_rows:
        if key := _text(record, '서비스ID'):
            # Swagger에 표시된 JA 지원조건 코드만 선택. 해석이나 자격 판정은 하지 않는다.
            conditions[key].append({k: v for k, v in record.items() if re.fullmatch(r'JA\d{4}', k)})

    now = datetime.now(timezone.utc).isoformat()
    programs, rejected, seen = [], [], set()
    for index, record in enumerate(list_rows):
        service_id, title = _text(record, '서비스ID'), _text(record, '서비스명')
        if not service_id or not title:
            rejected.append({'index': index, 'reason': '목록의 서비스ID 또는 서비스명 누락'})
            continue
        if service_id in seen:
            rejected.append({'index': index, 'reason': '동일 목록 내 중복 서비스ID'})
            continue
        seen.add(service_id)
        detail_matches = details.get(service_id, [])
        # 세부 공고가 여러 건이면 임의로 선택하지 않고 별도 확인하도록 한다.
        detail = detail_matches[0] if len(detail_matches) == 1 else {}
        cond = conditions.get(service_id, [])
        # Swagger에 명시된 목록·상세 필드를 보존한다. 누락은 알 수 없는 값으로 둔다.
        source_fields = {key: value for key, column in SOURCE_COLUMNS.items()
                         if (value := (_text(detail, column) or _text(record, column)))}
        programs.append(CollectedProgram(
            source_id=service_id, title=title, organization=_text(record, '소관기관명'),
            target_description=_text(detail, '지원대상') or _text(record, '지원대상'),
            benefit_description=_text(detail, '지원내용') or _text(record, '지원내용'),
            application_period=_text(detail, '신청기한') or _text(record, '신청기한'),
            source_url=_text(record, '상세조회URL'), collected_at=now,
            source_updated_at=_text(record, '수정일시'), conditions_raw=cond, source_fields=source_fields,
            detail_found=len(detail_matches) == 1, conditions_found=bool(cond),
        ))
    return programs, rejected
