"""
행정안전부_대한민국 공공서비스(혜택) 정보 - 지원조건 API -> CSV 저장 스크립트

- API: https://api.odcloud.kr/api/gov24/v3/supportConditions
- 결과: C:\\data\\support_conditions.csv (UTF-8, pgAdmin Import 시 Encoding = UTF8, Escape = ")
- 서비스ID 로 public_service.csv(서비스 목록)와 조인할 수 있습니다.
- 추가 설치 필요 없음 (Python 표준 라이브러리만 사용)

인증키: 환경변수 PUBLIC_DATA_KEY, 없으면 실행할 때 물어봅니다.
"""

import collections
import csv
import getpass
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

URL = "https://api.odcloud.kr/api/gov24/v3/supportConditions"
OUT_DIR = r"C:\data"
OUT_FILE = os.path.join(OUT_DIR, "support_conditions.csv")
PER_PAGE = 500
SLEEP_SEC = 0.3
MAX_RETRY = 3

# Swagger 문서 기준 필드 (코드: 의미). CSV 헤더는 코드 그대로 씁니다.
FIELDS = {
    "서비스ID": "공공서비스 고유 식별자",
    "서비스명": "서비스명",
    "JA0101": "남성", "JA0102": "여성",
    "JA0110": "대상연령(시작)", "JA0111": "대상연령(종료)",
    "JA0201": "중위소득 0~50%", "JA0202": "중위소득 51~75%", "JA0203": "중위소득 76~100%",
    "JA0204": "중위소득 101~200%", "JA0205": "중위소득 200% 초과",
    "JA0301": "예비부모/난임", "JA0302": "임산부", "JA0303": "출산/입양",
    "JA0313": "농업인", "JA0314": "어업인", "JA0315": "축산업인", "JA0316": "임업인",
    "JA0317": "초등학생", "JA0318": "중학생", "JA0319": "고등학생", "JA0320": "대학생/대학원생",
    "JA0322": "해당사항없음(직업)", "JA0326": "근로자/직장인", "JA0327": "구직자/실업자",
    "JA0328": "장애인", "JA0329": "국가보훈대상자", "JA0330": "질병/질환자",
    "JA0401": "다문화가족", "JA0402": "북한이탈주민", "JA0403": "한부모가정/조손가정",
    "JA0404": "1인가구", "JA0410": "해당사항없음(가구)", "JA0411": "다자녀가구",
    "JA0412": "무주택세대", "JA0413": "신규전입", "JA0414": "확대가족",
    "JA1101": "예비창업자", "JA1102": "영업중", "JA1103": "생계곤란/폐업예정자",
    "JA1201": "음식점업", "JA1202": "제조업(소상공인)", "JA1299": "기타업종(소상공인)",
    "JA2101": "중소기업", "JA2102": "사회복지시설", "JA2103": "기관/단체",
    "JA2201": "제조업(법인)", "JA2202": "농업,임업 및 어업", "JA2203": "정보통신업",
    "JA2299": "기타업종(법인)",
}
COLS = list(FIELDS)


def get_key() -> str:
    key = os.environ.get("PUBLIC_DATA_KEY", "").strip()
    if not key:
        key = getpass.getpass("공공데이터포털 일반 인증키를 붙여넣고 Enter: ").strip()
    if not key:
        raise SystemExit("인증키가 없습니다.")
    return key


def fetch_page(key: str, page: int) -> dict:
    params = urllib.parse.urlencode({
        "page": page, "perPage": PER_PAGE, "returnType": "JSON", "serviceKey": key,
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
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def main():
    key = get_key()
    os.makedirs(OUT_DIR, exist_ok=True)

    rows, seen, extra = [], set(), set()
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
            extra.update(k for k in item if k not in FIELDS)   # 문서에 없는 새 필드 감지
            sid = item.get("서비스ID")
            if sid in seen:
                continue
            seen.add(sid)
            rows.append([clean(item.get(c)) for c in COLS])
        print(f"  {page}페이지: {len(items)}건 (누적 {len(rows)})")
        if page * PER_PAGE >= total:
            break
        page += 1
        time.sleep(SLEEP_SEC)

    with open(OUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(COLS)
        writer.writerows(rows)

    print(f"\n완료: {len(rows)}건 -> {OUT_FILE}")
    if extra:
        print(f"참고: 문서에 없는 필드가 응답에 있어 저장하지 않았습니다: {sorted(extra)}")

    # 값 형태 미리보기 (나이 컬럼과 조건 컬럼이 어떤 값으로 오는지 확인용)
    for code in ["JA0110", "JA0111", "JA0101", "JA0201"]:
        i = COLS.index(code)
        top = collections.Counter(r[i] for r in rows).most_common(5)
        print(f"  {code}({FIELDS[code]}) 값 예시: {top}")


if __name__ == "__main__":
    main()
