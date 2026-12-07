# 설계: JA 자격 필터 + e5 임베딩 재구성

- 날짜: 2026-12-07
- 브랜치: `feat/pod-split`
- 기준 자료: 사용자가 준 `build_vectors.zip`(이하 "새 코드": `sql/preprocess.sql`, `sql/create_support_conditions_clean.sql`, `build_vectors.py`, `recommend.py`, `README.md`)

## 1. 목적

지금 추천은 의미 검색만 하고 자격은 모두 `unknown`이다. 사용자가 프로필을 입력해도 받을 수 없는 사업이 섞여 나온다.
새 코드의 "조건은 SQL로 거르고, 의미는 벡터로 정렬" 방식을 기존 두 DB·큐·Worker 구조 위에 옮긴다.
사용자가 JA 코드 의미를 원본에서 직접 확인했으므로 JA 코드는 **자격 필터로 신뢰**한다.

## 2. 목표 / 비목표 / 실패 기준

목표
- JA 지원조건으로 계산한 조건 컬럼을 `programs`에 저장하고 추천 검색에 하드 필터로 적용한다.
- 임베딩 모델을 `intfloat/multilingual-e5-small`로 바꾸고, 내용이 바뀐 사업만 다시 임베딩하는 증분 구조를 유지한다.
- 사업 설명이 잘리지 않도록 조각 나누기를 유지한다.
- 프로필을 새 코드 형식(나이·성별·직업·가구·소득·특수·생애)으로 바꾼다.

비목표
- 지역 자격 판정(JA 코드에 지역이 없다). 선정기준 원문 해석.
- HNSW 등 근사 인덱스.
- 새 코드의 일괄 처리 방식(DROP/TRUNCATE, `.npy` 파일, pgAdmin CSV 수동 가져오기).
- LLM 설명 기능 변경(사실 전달 형식만 맞춘다).

실패 기준(기술적으로 동작해도 실패)
- 미입력 항목 때문에 사업이 결과에서 빠진다.
- 수집을 다시 돌렸는데 내용이 같은 사업이 다시 임베딩된다.
- 어떤 조각이라도 모델 최대 길이를 넘어 뒷부분이 잘린다.
- 기존 데이터(사업·회원·작업 기록)가 지워진다.
- MiniLM 벡터와 e5 벡터가 한 검색에서 섞인다.

## 3. 제약

- 두 DB는 분리되어 있다(PROGRAM: `programs`·큐·회원, VECTOR: `document_vectors`). DB 간 JOIN 불가.
- 스키마 변경은 `ALTER ... ADD COLUMN IF NOT EXISTS`와 `schema_version`으로만 한다. `initialize()`는 여러 번 실행된다.
- Worker·LangGraph 이미지는 `fastembed`만 설치한다(torch 없음).
- 이 개발 환경에서는 `huggingface.co` 접근이 막혀 있다. 실제 모델 다운로드가 필요한 검증(ONNX 로딩, 실제 토크나이저 길이, 모델 품질 비교)은 네트워크 허용을 받거나 사용자 PC에서 실행한다. 단위 테스트는 가짜 임베더·토크나이저로 돌린다.
- 실제 정부24 데이터 덤프는 zip에 없다(`data/` 폴더 누락). 품질 비교 스크립트는 사용자 DB에서 실행한다.

## 4. 접근 방법 (검토한 대안)

| 대안 | 내용 | 결론 |
|---|---|---|
| A. 새 코드 그대로 이식 | `agent_dataset`/`service_embedding` 테이블, SQL 전처리, `.npy` 일괄 적재 | 탈락: DB 간 JOIN 불가, DROP/TRUNCATE로 서비스 중단, 증분 큐와 충돌 |
| B. 조건을 벡터 DB에 복제 | `document_vectors`에 조건 컬럼을 넣어 한 SQL로 필터+정렬 | 탈락: 조건만 바뀌어도 벡터 DB를 다시 써야 하고, 조각마다 조건이 중복됨 |
| **C. 조건은 `programs`, 검색은 2단계** | PROGRAM DB에서 후보 ID → VECTOR DB에서 그 ID 안에서 거리순 | **선택**: 기존 구조 유지, 조건 변경 시 재임베딩 없음 |

사용자가 C(앞서 제안한 방향)를 선택했다.

## 5. 사용자가 정한 사항

1. 모델: `intfloat/multilingual-e5-small`(384차원). 문서 `passage: `, 질문 `query: ` 접두어. fastembed ONNX 커스텀 모델로 우선 시도하고, 안 되면 이유를 보고하고 sentence-transformers.
2. 테이블: 위 C안. 비파괴 확장.
3. 임베딩 문장 = 사업명, 서비스분야, 서비스목적요약, 지원대상, 지원내용(새 코드의 5개 필드). 내용 해시가 같으면 임베딩하지 않는다. 조건만 바뀌면 재임베딩 없이 컬럼만 갱신.
4. 조각 나누기 유지. e5 512토큰 안에서 자르고, 잘리지 않음을 테스트로 증명.
5. 프로필: 새 코드 형식. 지역·관심 분야는 필터가 아닌 검색 힌트로 유지.
6. 필터: 미입력 = 필터 없음. "해당 없음"을 고를 때만 제한. 남성 전용·여성 전용 모두 처리.
7. JA 매핑은 `create_support_conditions_clean.sql`을 그대로 쓴다.
8. 모델 품질 비교 스크립트(MiniLM vs e5, 상위 10개 적중률).

## 6. 설계

### 6.1 JA → 조건 컬럼 (`app/common/conditions.py`, 새 파일)

입력: `programs.conditions_raw`(JA 코드 dict 목록), `source_fields.user_type`.
출력 dict(모두 `programs` 컬럼):

| 컬럼 | 타입 | 계산 |
|---|---|---|
| `age_start`, `age_end` | int | `JA0110`, `JA0111`. 빈 값이면 NULL. 숫자·문자열 모두 허용 |
| `gender_target` | text | 남성만 Y → `'남'`, 여성만 Y → `'여'`, 그 외 NULL |
| `income_targets` | text[] | 5개 중 1~4개 Y → 그 목록, 0개 또는 5개 → NULL |
| `job_targets` | text[] | 11개 중 1~10개 |
| `hh_targets` | text[] | 9개 중 1~8개 |
| `special_targets` | text[] | 3개 중 1~2개 |
| `life_targets` | text[] | 3개 중 1~2개 |
| `business_only` | bool | 소상공인 그룹(6) 또는 법인 그룹(7)이 "일부만 Y" |
| `personal_target` | bool | `user_type`에 '개인' 포함 → true, 값이 있는데 없음 → false, 값 없음 → NULL |
| `conditions_status` | text | `ok` / `missing`(JA 행 없음) / `ambiguous`(JA 행 2개 이상) |

- 코드 → 이름 매핑은 새 코드 SQL과 같다(예: `JA0327 → 구직자`, `JA0322 → 해당없음`, `JA0410 → 해당없음`).
- 값 `'Y'`(앞뒤 공백 제거, 대소문자 무시)만 참.
- `ambiguous`/`missing`이면 모든 조건 컬럼은 NULL → 아래 기본 필터에서 추천 대상 제외(새 코드와 같은 결과: 나이 정보 없음).
- 새 코드에 없던 남성 전용(`gender_target='남'`)을 추가한다(사용자 요청 8번).

### 6.2 `사용자구분` 수집 추가

지금 수집기는 `사용자구분`을 저장하지 않는다(`SOURCE_COLUMNS`에 없음). `user_type: '사용자구분'`을 추가한다.
- `record_hash`가 바뀌므로 다음 수집 때 사업 행이 갱신된다. `content_hash`(임베딩 대상)에는 포함하지 않으므로 재임베딩은 없다.
- 다시 수집하기 전까지 `personal_target`은 NULL이며, NULL은 제외하지 않는다(사업자·법인 전용은 JA 그룹으로 이미 걸러진다).

### 6.3 `programs` 스키마 (schema_version 6)

`ALTER TABLE programs ADD COLUMN IF NOT EXISTS` 로 6.1의 컬럼을 추가한다. 기존 컬럼은 유지한다.

### 6.4 내용 해시와 증분 임베딩

- `content_hash` = 5개 필드(`title`, `service_field`, `purpose_summary`, `target_description`, `benefit_description`)의 sha256. `organization`, `selection_criteria`는 빠진다.
- `ProgramStore.upsert_many`: 조건 컬럼을 같은 트랜잭션에서 함께 저장한다. `record_hash`가 같아도 저장된 `content_hash`나 조건 컬럼이 다시 계산한 값과 다르면 갱신한다(해시 규칙 변경 후 큐 작업이 계속 `superseded`되는 문제 방지).
- 큐 등록 규칙은 그대로다: `(source_id, content_hash, model_id)`가 이미 완료됐으면 다시 등록하지 않는다. Worker는 벡터 DB에 같은 해시가 있으면 임베딩하지 않는다.
- 조건(JA)만 바뀐 경우: `record_hash`는 바뀌고 `content_hash`는 같다 → 행과 조건 컬럼만 갱신, 큐는 `changed=False`라서 재등록 안 됨.

### 6.5 기존 데이터 전환 명령

`python -m app.common.db.cli backfill --limit N`
- `programs`를 `source_id` 순서로 `N`건씩 읽어 `content_hash`와 조건 컬럼을 다시 계산해 저장한다. 사업 내용은 바꾸지 않는다. 여러 번 실행해도 결과가 같다.
- 바뀐 개수를 출력한다. 모든 행을 처리할 때까지 반복 실행하거나 `--all`.

모델 교체 후 첫 전체 임베딩은 기존 `python -m app.common.jobs_cli enqueue-existing --limit 1000`을 반복 실행한다(새 `MODEL_ID` 기준으로 작업 기록이 없는 사업만 등록). 기존 MiniLM 벡터는 `model_id`가 달라서 검색에 섞이지 않으며 지우지 않는다.

### 6.6 임베딩 모델 (`app/common/vectors/embedding.py`)

- `MODEL_ID = 'intfloat/multilingual-e5-small'`, `DIMENSIONS = 384`.
- fastembed `TextEmbedding.add_custom_model`로 등록(ONNX 파일 `onnx/model.onnx`, mean pooling, 정규화). 등록 정보는 실제 다운로드로 검증하고, 실패하면 사용자에게 보고한 뒤 sentence-transformers로 바꾼다.
- `embed_passages(texts)`는 `passage: `, `embed_query(text)`는 `query: `를 붙인다. 기존 `embed()`는 호출처를 모두 바꾸고 없앤다. 접두어를 빠뜨리는 실수를 막기 위해 테스트용 가짜 임베더도 같은 두 메서드를 쓴다.

### 6.7 조각 나누기

- 모델 토크나이저로 나눈다. 조각 크기 400토큰, 겹침 50토큰.
- 저장하는 `content`에는 접두어를 넣지 않고, 임베딩할 때만 붙인다.
- 테스트: 접두어 + 특수 토큰을 포함한 길이가 512 이하인지 확인. 단위 테스트는 가짜 토크나이저로 경계를 검증하고, 실제 토크나이저 검증은 모델을 받을 수 있는 환경에서 별도 테스트(`skipUnless`)로 실행한다.
- 텍스트 형식은 기존처럼 `라벨: 값` 줄 단위로 둔다(조각마다 어느 항목의 내용인지 남기기 위해; 필드 구성은 새 코드와 같다).

### 6.8 검색 2단계 (`app/rag/search_graph.py`, `app/common/vectors/store.py`, `ProgramStore`)

1. `ProgramStore.eligible_ids(profile)`: 기본 필터 + 프로필 필터로 `source_id` 목록.
   - 기본(항상): `age_start IS NOT NULL AND age_end IS NOT NULL AND NOT business_only AND personal_target IS NOT FALSE`
2. `VectorStore.search(model_id, vector, limit, source_ids)`: `WHERE model_id=%s AND source_id = ANY(%s) ORDER BY embedding <=> q LIMIT limit`.
3. 결과 합치기: 해시가 다른(오래된) 벡터는 건너뛰고, 같은 사업의 조각은 가장 높은 유사도 하나로 합쳐 최대 10건.

`/database/search`(프로필 없음)도 같은 그래프를 쓰므로 기본 필터만 적용된다.

프로필 필터 규칙(값 = 사용자가 고른 값):

| 항목 | 미입력 | 값 선택 | "해당 없음" 선택 |
|---|---|---|---|
| 나이 | 필터 없음 | `값 BETWEEN age_start AND age_end` | - |
| 성별 | 필터 없음 | `gender_target IS NULL OR gender_target = 값` | - |
| 직업 | 필터 없음 | `job_targets IS NULL OR 값 = ANY(job_targets)` | 값 `'해당없음'`으로 같은 규칙(JA에 '해당없음'이 실제 값으로 있음) |
| 가구 | 필터 없음 | `hh_targets IS NULL OR 값 = ANY(hh_targets)` | 위와 같음 |
| 소득 | 필터 없음 | `income_targets IS NULL OR 값 = ANY(income_targets)` | - |
| 특수 | 필터 없음 | `special_targets IS NULL OR 값 = ANY(special_targets)` | `special_targets IS NULL` |
| 생애 | 필터 없음 | `life_targets IS NULL OR 값 = ANY(life_targets)` | `life_targets IS NULL` |

모든 값은 SQL 파라미터로 전달한다(문자열 조합 금지). 허용 값 목록 밖의 값은 API에서 422.

### 6.9 프로필 형식 (`app/common/profile_options.py`, `users.py`, 웹)

```
age: int|None, gender: '남'|'여'|None,
job: 직업 11개 중 하나|None, household: 가구 9개 중 하나|None,
income: '0~50%'|'51~75%'|'76~100%'|'101~200%'|'200%초과'|None,
special: '장애인'|'국가보훈대상자'|'질병/질환자'|'해당없음'|None,
life: '예비부모/난임'|'임산부'|'출산/입양'|'해당없음'|None,
region: 지역|None, interests: [분야]   # 검색 힌트만
```

- 화면: 각 선택 상자 첫 항목은 "선택 안 함"(미입력). 직업·가구 목록에는 '해당없음', 특수·생애 목록에는 '해당 없음'이 있다.
- `user_profiles`에 `gender, job, household, income, special, life` 컬럼 추가(schema_version 6). 기존 `employment, income_band`는 남겨 두지만 더 쓰지 않는다.
- 기존 값 전환(버전 6이 처음 적용될 때 한 번만): `재직자→직장인`, `구직자→구직자`, `대학생·대학원생→대학생`, `기준 중위소득 50% 이하→0~50%`. 나머지는 비워 둔다(구간이 맞지 않거나 뜻이 겹침).
- 검색 힌트 문장: 질문 + 지역 + 직업 + 관심 분야(기존 `build_search_query`와 같은 방식, `employment` 대신 `job`).
- 홈의 "맞춤 사업"과 프로필 요약 표시도 새 필드를 쓴다.

### 6.10 결과의 자격 표시

```
eligibility: {
  status: 'conditions_matched' | 'no_profile',
  verified_fields: [JA로 확인한 항목: 사용자가 입력한 age/gender/job/...],
  not_provided_fields: [...],
  unverifiable: ['region', 'selection_criteria'],
  support_target_original, selection_criteria_original,
  reason: '입력한 항목은 정부24 지원조건 코드와 일치합니다. 지역·선정기준·기준일은 공고에서 확인하세요.'
}
```
LLM에 보내는 사실은 지금처럼 사업 근거만 보낸다(프로필 미전송).

### 6.11 품질 비교 스크립트

`python -m app.common.vectors.evaluate --cases eval_cases.json --models minilm,e5`
- 각 모델로 `programs` 전체를 메모리에서 임베딩(조각 포함)하고 질문마다 상위 10개에 기대 사업이 들어갔는지(hit@10)와 MRR을 출력한다. DB에 쓰지 않는다.
- 예시 질문 파일 `docs/eval_cases.example.json`(ID는 사용자가 채운다).

### 6.12 문서

README에 변경된 구조와 전환 순서를 적는다: 이미지 재빌드 → `cli init` → `cli backfill --all` → 수집 1회(사용자구분 반영) → `enqueue-existing` 반복 → 상태 확인.

### 6.13 전환 중 검색 공백

사용자 결정: **A. 그냥 전환**. 검색·Worker·큐는 계속 하나의 `MODEL_ID`를 쓴다. 전환 직후부터 e5 임베딩이 끝날 때까지 검색 결과가 비거나 일부만 나올 수 있으며, README 전환 안내에 이 사실과 진행 확인 방법(`jobs_cli status`)을 적는다. 기존 MiniLM 벡터는 지우지 않지만 해시가 바뀌므로 되돌리려면 다시 임베딩해야 한다.

## 7. 점검 기준

- 조건 계산 단위 테스트: 일부 Y / 전부 Y / 전부 빈칸 / 해당없음 / 남·여 전용 / 나이 빈값 / JA 행 0개·2개.
- 증분: 같은 내용 재수집 → 큐 등록 0, 설명 변경 → 그 사업만, 조건만 변경 → 등록 0 + 컬럼 갱신, 백필 반복 실행 → 두 번째는 변경 0.
- 조각: 모든 조각이 접두어 포함 512토큰 이하.
- 필터: 미입력, 해당 없음, 남성 전용, 여성 전용, 나이 경계값(start, end, 바깥).
- 기존 `tests/` 전체 통과. DB·Redis 통합 테스트는 로컬 PostgreSQL(pgvector)·Redis로 실행하고 결과를 그대로 보고한다. 브라우저 통합 테스트도 실행 가능한 범위에서 실행한다.

## 8. 설계자 결정 사항 (빌더 점검 후 추가)

- 전환 중 검색 공백: 사용자가 A(그냥 전환)를 선택했다. 6.13 참고.
- fastembed로 e5를 못 올리면 바로 sentence-transformers로 바꾸지 않는다. 그 지점에서 멈추고 사용자에게 이유를 보고한 뒤 torch 사용 여부를 묻는다(이미지 크기 증가 때문). 실제 모델 검증은 이 환경에 `huggingface.co` 접근 허용을 요청해서 하고, 거절되면 사용자 PC에서 실행할 명령을 남긴다.
- 홈의 "맞춤 사업"도 프로필 필터를 적용한다: `/database/search`가 선택 항목으로 `profile`을 받고(LLM 호출 없음), 홈은 저장된 프로필을 보낸다. 나이·성별·소득만 있어도 결과를 보여 준다.
- 품질 비교(6.11)는 배포 조건이 아니라 참고 보고다. 자격 필터 없이 전체 사업을 대상으로 순위를 매긴다(검색 품질만 비교).
- LLM에 보내는 사실은 `verified_fields`(코드로 확인한 항목 이름)만 추가하고, 지역·선정기준은 계속 `unknown`으로 보낸다. 설명 검사기(`explanation_guard`)의 단정 표현 차단은 그대로 둔다.
- `/database/recommend`와 `/me/profile`은 예전 필드(`employment`, `income_band`)를 받으면 422로 거부한다(조용히 필터가 빠지는 것을 막기 위해). 웹 화면이 유일한 호출자다.

## 9. 빌더에게 맡기는 것

- 파일·함수 이름의 세부, 테스트 배치.
- 웹 화면 배치와 문구(기존 디자인 유지).
- fastembed 커스텀 모델 등록의 세부 인자.
