#!/usr/bin/env python3
"""정부24 API 3종을 소량부터 조회해 Excel용 CSV로 저장한다 (표준 라이브러리만 사용)."""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = 'https://api.odcloud.kr/api/gov24/v3'
SWAGGER = 'https://infuser.odcloud.kr/api/stages/44436/api-docs?1684891964110'
ENDPOINTS = ('serviceList', 'serviceDetail', 'supportConditions')
# 공식 Swagger supportConditions_model의 코드별 설명. 값 자체의 의미는 해석하지 않는다.
JA_DESCRIPTIONS = {'JA0101': '남성',
 'JA0102': '여성',
 'JA0110': '대상연령(시작)',
 'JA0111': '대상연령(종료)',
 'JA0201': '중위소득 0~50%',
 'JA0202': '중위소득 51~75%',
 'JA0203': '중위소득 76~100%',
 'JA0204': '중위소득 101~200%',
 'JA0205': '중위소득 200% 초과',
 'JA0301': '예비부모/난임',
 'JA0302': '임산부',
 'JA0303': '출산/입양',
 'JA0313': '농업인',
 'JA0314': '어업인',
 'JA0315': '축산업인',
 'JA0316': '임업인',
 'JA0317': '초등학생',
 'JA0318': '중학생',
 'JA0319': '고등학생',
 'JA0320': '대학생/대학원생',
 'JA0322': '해당사항없음',
 'JA0326': '근로자/직장인',
 'JA0327': '구직자/실업자',
 'JA0328': '장애인',
 'JA0329': '국가보훈대상자',
 'JA0330': '질병/질환자',
 'JA0401': '다문화가족',
 'JA0402': '북한이탈주민',
 'JA0403': '한부모가정/조손가정',
 'JA0404': '1인가구',
 'JA0410': '해당사항없음',
 'JA0411': '다자녀가구',
 'JA0412': '무주택세대',
 'JA0413': '신규전입',
 'JA0414': '확대가족',
 'JA1101': '예비창업자',
 'JA1102': '영업중',
 'JA1103': '생계곤란/폐업예정자',
 'JA1201': '음식적업',
 'JA1202': '제조업',
 'JA1299': '기타업종',
 'JA2101': '중소기업',
 'JA2102': '사회복지시설',
 'JA2103': '기관/단체',
 'JA2201': '제조업',
 'JA2202': '농업,임업 및 어업',
 'JA2203': '정보통신업',
 'JA2299': '기타업종'}


class ExportError(Exception):
    """인증키와 요청 URL을 포함하지 않는 공개용 오류."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # URL 쿼리의 인증키가 다른 호스트로 전달되는 것을 막는다.
        return None


class Client:
    def __init__(self, key):
        if not key:
            raise ExportError('GOV24_SERVICE_KEY가 비어 있습니다.')
        self.key = key
        self.opener = build_opener(NoRedirect())

    def fetch(self, endpoint, page, page_size):
        if endpoint not in ENDPOINTS:
            raise ExportError('지원하지 않는 API입니다.')
        query = urlencode({'page': page, 'perPage': page_size, 'returnType': 'JSON', 'serviceKey': self.key})
        request = Request(f'{BASE}/{endpoint}?{query}', headers={'Accept': 'application/json'}, method='GET')
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read(8_000_001)
            if len(raw) > 8_000_000:
                raise ExportError('응답이 8MB를 초과했습니다. --page-size를 줄이세요.')
            decoded = raw.decode('utf-8')
            if self.key in decoded or quote(self.key, safe='') in decoded:
                raise ExportError('응답에서 인증키가 발견되어 저장을 중단했습니다.')
            body = json.loads(decoded)
        except HTTPError as e:
            if e.code == 429:
                raise ExportError('API 호출 제한(HTTP 429)입니다. 이용 한도와 재시도 시간을 확인하세요.') from None
            raise ExportError(f'공공데이터 API가 HTTP {e.code} 오류를 반환했습니다.') from None
        except (URLError, OSError, TimeoutError, UnicodeError, json.JSONDecodeError):
            raise ExportError('API 연결 또는 JSON 응답 처리에 실패했습니다. 인증 상태와 네트워크를 확인하세요.') from None
        if not isinstance(body, dict):
            raise ExportError('API 응답이 JSON 객체가 아닙니다.')
        return body


def collect(client, endpoint, page_size, max_pages, delay):
    """API별 독립 페이지를 조회한다. 중간 오류나 상한은 전체 성공이 아니다."""
    records, fingerprints, expected = [], set(), None
    for page in range(1, max_pages + 1):
        if delay:
            time.sleep(delay)
        body = client.fetch(endpoint, page, page_size)
        data = body.get('data')
        if not isinstance(data, list) or any(not isinstance(item, dict) for item in data) or len(data) > page_size:
            raise ExportError(f'{endpoint}: data 배열 또는 페이지 크기가 올바르지 않습니다.')
        count = body.get('matchCount')
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            count = None
        if expected is not None and count is not None and expected != count:
            raise ExportError(f'{endpoint}: 조회 중 전체 건수가 바뀌어 결과가 불안정합니다.')
        if count is not None:
            expected = count
        if data:
            fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if fingerprint in fingerprints:
                raise ExportError(f'{endpoint}: 같은 페이지가 반복되어 중단했습니다.')
            fingerprints.add(fingerprint)
        records.extend(data)
        if expected is not None and len(records) > expected:
            raise ExportError(f'{endpoint}: 조회 건수가 API가 알린 전체 건수보다 많습니다.')
        if expected is not None and len(records) == expected:
            return records, {'status':'complete', 'pages':page, 'records':len(records), 'match_count':expected}
        if len(data) < page_size:
            reason = '전체 건수 미제공' if expected is None else '전체 건수가 남았지만 마지막 페이지가 짧음'
            return records, {'status':'partial', 'pages':page, 'records':len(records), 'match_count':expected, 'reason':reason}
    return records, {'status':'partial', 'pages':max_pages, 'records':len(records), 'match_count':expected, 'reason':'페이지 상한 도달'}


def cell(value):
    """Excel 수식 주입 방지: 위험한 문자열 앞에는 작은따옴표를 붙인다."""
    if value is None:
        return ''
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    if not isinstance(value, str):
        return value
    if value.lstrip(' \t\r\n').startswith(('=', '+', '-', '@')) or value.startswith(('\t','\r','\n')):
        return "'" + value
    return value


def write_csv(path, rows, preferred=()):
    """UTF-8 BOM으로 기록하며 열 순서는 서비스ID 등부터 잡는다."""
    fields = list(preferred)
    seen = set(fields)
    for row in rows:
        for key in row:
            if key not in seen:
                fields.append(key)
                seen.add(key)
    temp = path.with_suffix(path.suffix + '.partial')
    try:
        with temp.open('w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
            writer.writeheader()
            for row in rows:
                writer.writerow({k: cell(v) for k,v in row.items()})
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def export_public(lists, details, conditions):
    """목록을 기준으로 유일하게 일치하는 상세만 병합하고 연결 상태를 남긴다."""
    by_id = defaultdict(list)
    for row in details:
        if row.get('서비스ID'):
            by_id[str(row['서비스ID']).strip()].append(row)
    count_conditions = Counter(str(row['서비스ID']).strip() for row in conditions if row.get('서비스ID'))
    result, detail_summary, condition_summary = [], Counter(), Counter()
    for row in lists:
        record = dict(row)
        sid = str(row.get('서비스ID') or '').strip()
        matches = by_id.get(sid, []) if sid else []
        if len(matches) == 1:
            for key, value in matches[0].items():
                if key not in ('서비스ID','서비스명') and value is not None and value != '':
                    record[key] = value
            record['상세연결상태'] = '연결'
        elif len(matches) > 1:
            record['상세연결상태'] = '중복으로 확인 필요'
        else:
            record['상세연결상태'] = '미수집 또는 확인 필요'
        n = count_conditions.get(sid, 0) if sid else 0
        record['지원조건연결상태'] = '연결' if n == 1 else '중복으로 확인 필요' if n > 1 else '미수집 또는 확인 필요'
        detail_summary[record['상세연결상태']] += 1
        condition_summary[record['지원조건연결상태']] += 1
        result.append(record)
    return result, {'detail': dict(detail_summary), 'conditions': dict(condition_summary)}


def translate_conditions(rows):
    """JA 원본 열을 코드+공식 설명으로 표시한다. 0/1/null의 의미는 해석하지 않는다."""
    discovered = sorted({k for row in rows for k in row if re.fullmatch(r'JA\d+', k)})
    codes = sorted(set(JA_DESCRIPTIONS) | set(discovered))
    result = []
    for row in rows:
        translated = {k:v for k,v in row.items() if not re.fullmatch(r'JA\d+', k)}
        for code in codes:
            if code in row:
                translated[f'{code} ({JA_DESCRIPTIONS.get(code, "공식 설명 확인 필요")})'] = row[code]
        result.append(translated)
    dictionary = [{'코드':code, '공식 필드 설명': JA_DESCRIPTIONS.get(code, '공식 설명 확인 필요'),
                   '값 해석': '원본값 유지: 값의 의미와 자격 충족 여부 확인 필요', '출처':SWAGGER} for code in codes]
    return result, dictionary


def export_all(client, outdir, page_size, max_pages, delay):
    """전체/부분 수집과 실패를 기록하고 새 폴더에서만 파일을 생성한다."""
    outdir.mkdir(parents=True, exist_ok=False)
    manifest = {'started_at_utc': datetime.now(timezone.utc).isoformat(), 'status':'running',
                'source':BASE, 'swagger':SWAGGER, 'page_size':page_size, 'max_pages_per_api':max_pages,
                'api':{}, 'notice':'JA 항목의 공식 설명만 표시하며 값의 의미·자격은 판단하지 않습니다.'}
    datasets = {}
    try:
        for endpoint in ENDPOINTS:
            print(f'{endpoint}: 조회 중...', flush=True)
            records, info = collect(client, endpoint, page_size, max_pages, delay)
            datasets[endpoint] = records
            manifest['api'][endpoint] = info
            filenames = {'serviceList':'service_list.csv', 'serviceDetail':'service_detail.csv', 'supportConditions':'support_conditions.csv'}
            write_csv(outdir / filenames[endpoint], records, ('서비스ID','서비스명'))
            print(f"{endpoint}: {info['records']}건, {info['status']}", flush=True)
        public, joins = export_public(datasets['serviceList'], datasets['serviceDetail'], datasets['supportConditions'])
        translated, dictionary = translate_conditions(datasets['supportConditions'])
        write_csv(outdir/'public_service.csv', public, ('서비스ID','서비스명'))
        write_csv(outdir/'support_conditions_ko.csv', translated, ('서비스ID','서비스명'))
        write_csv(outdir/'ja_codes.csv', dictionary, ('코드','공식 필드 설명','값 해석','출처'))
        manifest['join_counts'] = joins
        for endpoint, rows in datasets.items():
            ids = [str(r.get('서비스ID') or '').strip() for r in rows]
            counts = Counter(v for v in ids if v)
            manifest['api'][endpoint]['missing_id_rows'] = sum(not v for v in ids)
            manifest['api'][endpoint]['duplicate_id_count'] = sum(1 for n in counts.values() if n > 1)
        pages_complete = all(v['status'] == 'complete' for v in manifest['api'].values())
        ids_unique = all(v['missing_id_rows'] == 0 and v['duplicate_id_count'] == 0 for v in manifest['api'].values())
        joined = all(counts.get('연결', 0) == len(public) for counts in joins.values())
        manifest['status'] = 'complete' if pages_complete and ids_unique and joined else 'partial'
        return manifest
    except ExportError as exc:
        manifest['status'] = 'failed'
        manifest['error'] = str(exc)
        return manifest
    finally:
        manifest['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
        (outdir/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description='정부24 공공서비스 목록·상세·지원조건을 CSV로 내보냅니다.')
    parser.add_argument('--output-dir', help='아직 존재하지 않는 출력 폴더 경로')
    parser.add_argument('--page-size', type=int, default=10, help='API당 페이지 크기: 1~100, 기본 10 (도구 자체 제한)')
    parser.add_argument('--max-pages', type=int, default=2, help='API별 최대 페이지: 1~5000, 기본 2')
    parser.add_argument('--delay', type=float, default=0.2, help='요청 사이 대기 초: 0~30, 기본 0.2')
    args = parser.parse_args()
    if not 1 <= args.page_size <= 100 or not 1 <= args.max_pages <= 5000 or not 0 <= args.delay <= 30:
        parser.error('페이지 크기 1~100, 최대 페이지 1~5000, 대기 0~30초 범위를 사용하세요.')
    key = os.getenv('GOV24_SERVICE_KEY', '').strip()
    if not key:
        print('오류: 환경변수 GOV24_SERVICE_KEY가 설정되지 않았습니다.', file=sys.stderr)
        return 2
    out = Path(args.output_dir) if args.output_dir else Path('data/exports') / ('gov24_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    try:
        result = export_all(Client(key), out, args.page_size, args.max_pages, args.delay)
    except FileExistsError:
        print('오류: 출력 폴더가 이미 있어 덮어쓰지 않았습니다. 다른 폴더를 지정하세요.', file=sys.stderr)
        return 2
    except OSError:
        print('오류: 출력 폴더 또는 파일을 만들 수 없습니다.', file=sys.stderr)
        return 2
    print(f"결과: {result['status']} / 폴더: {out}")
    if result.get('error'):
        print('오류:', result['error'], file=sys.stderr)
    if result['status'] == 'partial':
        print('일부 수집입니다. 전체 사업을 받은 결과가 아닙니다. manifest.json을 확인하세요.')
    return 0 if result['status']=='complete' else 1

if __name__ == '__main__':
    sys.exit(main())
