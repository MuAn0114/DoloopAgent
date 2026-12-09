"""
행정안전부_대한민국 공공서비스(혜택) 정보 API -> CSV 저장 스크립트

- API: https://api.odcloud.kr/api/gov24/v3/serviceList
- 결과: C:\\data\\public_service.csv (UTF-8, pgAdmin Import 시 Encoding = UTF8)
- 추가 설치 필요 없음 (Python 표준 라이브러리만 사용)

인증키는 코드에 직접 쓰지 않습니다. 아래 둘 중 하나로 넣으세요.
  1) 환경변수 PUBLIC_DATA_KEY 에 넣어두기
  2) 그냥 실행하면 키를 입력하라고 물어봅니다 (입력 내용은 화면에 안 보임)
"""

import csv
import getpass
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

URL = "https://api.odcloud.kr/api/gov24/v3/serviceList"
OUT_DIR = r"C:\data"
OUT_FILE = os.path.join(OUT_DIR, "public_service.csv")
PER_PAGE = 500          # 한 번에 받을 건수
SLEEP_SEC = 0.3         # 페이지 사이 대기 (서버 부담 줄이기)
MAX_RETRY = 3           # 실패 시 재시도 횟수

# API 응답 필드 (Swagger 문서 기준) - CSV 컬럼 순서도 이대로
FIELDS = [
    "서비스ID", "지원유형", "서비스명", "서비스목적요약", "지원대상", "선정기준",
    "지원내용", "신청방법", "신청기한", "상세조회URL", "소관기관코드", "소관기관명",
    "부서명", "조회수", "소관기관유형", "사용자구분", "서비스분야", "접수기관",
    "전화문의", "등록일시", "수정일시", "신청기한유형",
]


def get_key() -> str:
    key = os.environ.get("PUBLIC_DATA_KEY", "").strip()
    if not key:
        key = getpass.getpass("공공데이터포털 일반 인증키를 붙여넣고 Enter: ").strip()
    if not key:
        raise SystemExit("인증키가 없습니다.")
    return key


def fetch_page(key: str, page: int) -> dict:
    params = urllib.parse.urlencode({
        "page": page,
        "perPage": PER_PAGE,
        "returnType": "JSON",
        "serviceKey": key,
    })
    req = urllib.request.Request(f"{URL}?{params}", headers={"Accept": "application/json"})

    for attempt in range(1, MAX_RETRY + 1):
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:300]
            if e.code in (401, 403):
                raise SystemExit(f"인증 오류({e.code}): 인증키를 확인하세요.\n{body}")
            print(f"  HTTP {e.code} 오류 (시도 {attempt}/{MAX_RETRY}): {body}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            print(f"  요청 실패 (시도 {attempt}/{MAX_RETRY}): {e}")
        time.sleep(2 * attempt)
    raise SystemExit(f"{page}페이지를 받지 못했습니다. 잠시 후 다시 실행하세요.")


def clean(value) -> str:
    """앞뒤 공백 제거, None -> 빈 칸. 본문 안 줄바꿈은 csv 모듈이 따옴표로 감싸 처리."""
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def main():
    key = get_key()
    os.makedirs(OUT_DIR, exist_ok=True)

    rows, seen = [], set()
    page, total = 1, None
    while True:
        data = fetch_page(key, page)
        items = data.get("data") or []
        if total is None:
            total = data.get("totalCount", 0)
            print(f"전체 {total}건")
        if not items:
            break

        for item in items:
            sid = item.get("서비스ID")
            if sid in seen:          # 중복 제거
                continue
            seen.add(sid)
            rows.append([clean(item.get(f)) for f in FIELDS])

        print(f"  {page}페이지: {len(items)}건 (누적 {len(rows)})")
        if page * PER_PAGE >= total:
            break
        page += 1
        time.sleep(SLEEP_SEC)

    # utf-8-sig: Excel에서 열어도 한글이 안 깨짐, pgAdmin Import는 Encoding = UTF8
    with open(OUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(FIELDS)
        writer.writerows(rows)

    print(f"\n완료: {len(rows)}건 -> {OUT_FILE}")
    if total and len(rows) != total:
        print(f"참고: 전체 {total}건 중 {len(rows)}건 저장 (중복/누락 확인 필요)")


if __name__ == "__main__":
    main()
