# 정부 지원사업 추천 에이전트 — 데이터 전처리 · 임베딩

공공데이터포털 **행정안전부_대한민국 공공서비스(혜택) 정보** API 데이터를 수집·전처리하고,
사업 설명을 임베딩해 PostgreSQL(pgvector)에 저장한 저장소입니다.
RAG(검색 증강 생성)의 **검색(Retrieval) 부분**까지 완성되어 있습니다.

```
API 수집 → 전처리(SQL) → 임베딩(Python) → 벡터 저장(pgvector) → 조건 필터 + 벡터 검색
   ✅          ✅              ✅                 ✅                        ✅
                                                          다음: 동기화, LLM 답변(RAG)
```

## 폴더 구성

| 경로 | 내용 |
|---|---|
| `collect/` | API 수집 코드 (`serviceList`, `supportConditions`) → CSV |
| `sql/` | 테이블 생성, 전처리, 벡터 테이블, 확인용 SQL |
| `build_vectors.py` | `agent_dataset` 읽기 → 임베딩 → `data/vectors.npy` 저장 |
| `load_vectors.py` | `data/vectors.npy` → DB `service_embedding` 테이블에 저장 |
| `recommend.py` | 검색 테스트 (SQL 조건 필터 + numpy 유사도 정렬) |
| **`data/welfare_with_vectors.sql.gz`** | **전처리 + 벡터 테이블까지 모두 들어간 DB 덤프 (24MB, 이것만 복원하면 됨)** |
| `data/welfare.sql.gz` | 전처리까지만 끝난 DB 덤프 (벡터 테이블 없음) |
| `data/vectors.npy` | 임베딩 벡터 (9,175 × 384, float32, 정규화됨) |
| `data/service_ids.npy` | `vectors.npy` 각 줄의 `service_id` (같은 순서) |

## 데이터 요약

| 테이블 | 건수 | 설명 |
|---|---|---|
| `staging_public_service` | 10,894 | `serviceList` 원본 (전부 TEXT) |
| `support_conditions` | 10,894 | `supportConditions` 원본, JA 코드를 읽기 쉬운 컬럼명으로 변경 |
| `public_service_clean` | 10,894 | 서비스 정보 정제본 |
| `agent_conditions` | 10,894 | 지원조건 요약 (50컬럼 → 10컬럼, 배열) |
| **`agent_dataset`** | **9,175** | **에이전트용 최종 테이블** (개인 대상, 나이 정보 있음) |
| **`service_embedding`** | **9,175** | **사업별 벡터** (`service_id`로 `agent_dataset`과 매핑) |

## 전처리 규칙 (중요)

- **조건 그룹(직업·가구·소득·특수·생애)**: 그룹 안에서 **일부만 Y = 실제 제한** → 허용 대상 배열.
  전부 Y이거나 전부 빈칸이면 **제한 없음 = `NULL`**.
- `NULL`(제한 없음)과 `'해당없음'`(특수 신분이 없는 사람만 대상)은 **다른 뜻**입니다.
- 나이 `0~120` = 나이 제한 없음. 나이 정보가 없는 사업(대부분 법인용)은 `agent_dataset`에서 제외.
- `agent_dataset` = 나이 정보 있음 + 사업자·법인 전용 아님 + 사용자구분에 '개인' 포함.
- 제외 컬럼: `선정기준`(90% 비어 있음), `접수기관`(92% 비어 있음).

배열 값

| 컬럼 | 값 |
|---|---|
| `income_targets` | `0~50%`, `51~75%`, `76~100%`, `101~200%`, `200%초과` (기준 중위소득) |
| `job_targets` | 농업인, 어업인, 축산업인, 임업인, 초등학생, 중학생, 고등학생, 대학생, 해당없음, 직장인, 구직자 |
| `hh_targets` | 다문화가족, 북한이탈주민, 한부모가정, 1인가구, 해당없음, 다자녀가구, 무주택세대, 신규전입, 확대가족 |
| `special_targets` | 장애인, 국가보훈대상자, 질병/질환자 |
| `life_targets` | 예비부모/난임, 임산부, 출산/입양 |

## 임베딩 사양 (질문도 반드시 같은 방식으로)

| 항목 | 값 |
|---|---|
| 모델 | `intfloat/multilingual-e5-small` (sentence-transformers) |
| 차원 | 384 |
| 임베딩 문장 | `CONCAT_WS(' ', service_nm, service_field, purpose_summary, support_target, support_content)` |
| 접두어 | 문서 앞 `passage: `, 질문 앞 `query: ` |
| 정규화 | `normalize_embeddings=True` (곱 = 코사인 유사도) |
| 지문 | `service_embedding.doc_hash` = 위 임베딩 문장의 `md5` (동기화 때 변경 감지용) |

## DB와 벡터 매핑

```
agent_dataset (원본, 최신 정보)  ──service_id──  service_embedding (벡터, 검색용 색인)
```

- 벡터 테이블에는 `service_id`, `embedding`, `doc_hash`만 둡니다. 마감일·연락처·URL 등은 **답변할 때 항상 `agent_dataset`에서 읽습니다.**
- FK는 걸지 않았습니다. `preprocess.sql`이 `agent_dataset`을 DROP 후 다시 만들기 때문입니다.
- HNSW 인덱스는 만들지 않았습니다. 9,175건은 전체 비교로도 빠르고, HNSW + `WHERE` 조합은 결과가 10건보다 적게 나올 수 있습니다.

검색 SQL 형태 (`sql/after_load_vectors.sql`의 3번 참고)

```sql
SELECT a.service_nm, 1 - (e.embedding <=> :질문벡터) AS 유사도
FROM agent_dataset a
JOIN service_embedding e ON e.service_id = a.service_id
WHERE 25 BETWEEN a.age_start AND a.age_end
  AND (a.job_targets IS NULL OR '구직자' = ANY(a.job_targets))
  -- ... 나머지 자격 조건
ORDER BY e.embedding <=> :질문벡터
LIMIT 10;
```

## 처음부터 재현하기

환경: WSL Ubuntu 26.04, PostgreSQL 18 + pgvector 0.8.1 (포트 5433), Python 3.14

```bash
# 1. DB
sudo apt install -y postgresql-18 postgresql-18-pgvector python3-venv
# (포트 5433 설정, postgres 비밀번호 설정 후)

# 2. Python
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### A. 덤프 하나로 바로 시작 (추천)

`data/welfare_with_vectors.sql.gz` = 전처리 테이블 + `service_embedding`(벡터 9,175건) + pgvector 확장까지 모두 포함.
서버에 pgvector만 설치되어 있으면 복원 한 번으로 벡터 검색까지 됩니다.

```bash
createdb -h 127.0.0.1 -p 5433 -U postgres welfare
gunzip -c data/welfare_with_vectors.sql.gz | psql -h 127.0.0.1 -p 5433 -U postgres -d welfare -q -v ON_ERROR_STOP=1
psql -h 127.0.0.1 -p 5433 -U postgres -d welfare -f sql/after_load_vectors.sql   # 확인: 9175 | 9175 | 0 | 0 + 검색 예시
```

### A-2. 벡터 없이 전처리 DB만 받아서 벡터를 직접 넣기

```bash
createdb -h 127.0.0.1 -p 5433 -U postgres welfare
gunzip -c data/welfare.sql.gz | psql -h 127.0.0.1 -p 5433 -U postgres -d welfare -q -v ON_ERROR_STOP=1
psql -h 127.0.0.1 -p 5433 -U postgres -d welfare -c "CREATE EXTENSION vector;" -f sql/create_service_embedding.sql
python load_vectors.py                      # vectors.npy → service_embedding (9,175)
psql -h 127.0.0.1 -p 5433 -U postgres -d welfare -f sql/after_load_vectors.sql   # 지문 + 확인
```

### B. API 수집부터

| 순서 | 실행 | 결과 |
|---|---|---|
| 1 | `collect/fetch_public_service.py`, `collect/fetch_support_conditions.py` (API 키는 실행 시 입력 또는 `PUBLIC_DATA_KEY` 환경변수) | CSV 2개 (각 10,894건) |
| 2 | `sql/create_staging_public_service.sql` → `public_service.csv` 가져오기 | 10,894 |
| 3 | `sql/create_support_conditions.sql` → `support_conditions.csv` 가져오기 | 10,894 |
| 4 | `sql/create_support_conditions_clean.sql` | `support_conditions` |
| 5 | `sql/preprocess.sql` | 10,894 / 10,894 / 9,175 |
| 6 | `python build_vectors.py` (CPU 약 30분) | `data/vectors.npy` |
| 7 | `sql/create_service_embedding.sql` → `python load_vectors.py` → `sql/after_load_vectors.sql` | 9,175 / 9,175 / 0 / 0 |

CSV 가져오기 설정(pgAdmin): Encoding `UTF8`, Header 켜기, Escape `"`.

## 보안

- API 키와 DB 비밀번호는 코드에 없습니다. 실행할 때 입력하거나 환경변수(`PUBLIC_DATA_KEY`, `PGPASSWORD`)로 넘깁니다.
- 각 스크립트의 DB 접속 포트: `build_vectors.py`·`recommend.py` 기본 5432, `load_vectors.py` 기본 5433 (`PGPORT`로 변경).

## 다음 단계

1. `recommend.py` 검색을 numpy → SQL(`<=>`)로 변경
2. 동기화 스크립트: 새 사업 추가 / `doc_hash`가 바뀐 사업 재임베딩 / 삭제된 사업 제거
3. LLM 답변 붙이기 (RAG)
4. 클라우드: RDS(또는 Azure PostgreSQL) + pgvector, 동기화는 쿠버네티스 CronJob

## 출처

행정안전부, 공공데이터포털 「대한민국 공공서비스(혜택) 정보」 (https://www.data.go.kr/data/15143273/openapi.do)
