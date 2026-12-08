# JA 자격 필터 + e5 임베딩 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 정부24 JA 지원조건으로 계산한 조건 컬럼으로 추천 후보를 거르고, e5-small 임베딩으로 거리순 정렬하며, 바뀐 사업만 다시 임베딩한다.

**Architecture:** 조건은 PROGRAM DB `programs`에 컬럼으로 저장(수집 시 같은 트랜잭션에서 계산). 검색은 PROGRAM DB에서 후보 `source_id` → VECTOR DB에서 그 ID 안에서 코사인 거리순(2단계, DB 간 JOIN 없음). 임베딩은 기존 큐 → Worker 증분 구조를 유지하고 모델만 교체.

**Tech Stack:** Python 3.12, FastAPI, LangGraph, psycopg 3, PostgreSQL + pgvector, fastembed(ONNX), unittest.

**Spec:** `docs/superpowers/specs/2026-12-07-ja-filter-e5-embedding-design.md`

## Global Constraints

- 스키마 변경은 `ADD COLUMN IF NOT EXISTS`와 `schema_version` 6으로만. DROP/TRUNCATE/DELETE로 기존 데이터를 지우지 않는다.
- `MODEL_ID = 'intfloat/multilingual-e5-small'`, `DIMENSIONS = 384`. 문서 `'passage: '`, 질문 `'query: '` 접두어.
- 조각: 400토큰, 겹침 50토큰. 접두어+특수 토큰 포함 512 이하.
- `content_hash` 필드 = `title`, `service_field`, `purpose_summary`, `target_description`, `benefit_description`.
- 미입력 프로필 항목은 필터를 걸지 않는다. SQL 값은 전부 파라미터로 전달.
- Worker·LangGraph 이미지에 torch를 추가하지 않는다. fastembed로 e5를 못 올리면 멈추고 사용자에게 보고.
- 테스트 명령: `python -m unittest discover -s tests -v`. DB 통합 테스트는 `RUN_DB_INTEGRATION=1`.
- 커밋 메시지 끝에 세션 지시의 Co-Authored-By / Claude-Session 두 줄.

## Review Focus

1. JA 값이 `'Y'`, `' y '`, `True`, 정수 나이(`19`), 문자열 나이(`'19'`), 빈 문자열로 섞여 와도 같은 결과 → Task 1 테스트 `test_value_forms`.
2. 해시 규칙이 바뀐 뒤 `record_hash`가 같은 재수집 → 저장된 `content_hash`도 새 규칙으로 갱신되어 Worker 작업이 `superseded`되지 않음 → Task 2 `test_upsert_refreshes_derived_columns_when_record_unchanged`.
3. 마이그레이션 후 사용자가 직업을 비워서 저장 → `initialize()`를 다시 실행해도 예전 `employment`로 다시 채워지지 않음 → Task 6 `test_profile_migration_runs_once`.
4. 조건에 맞는 사업이 0건 → 벡터 DB를 조회하지 않고 빈 결과 → Task 4 `test_no_eligible_ids_skips_vector_search`.
5. 같은 사업의 여러 조각이 상위에 걸림 → 한 건으로 합치고 가장 높은 유사도 사용, 10건을 채우도록 충분히 가져옴 → Task 4 `test_chunks_merge_to_best_similarity`.

---

### Task 1: JA → 조건 컬럼 계산

**Files:**
- Create: `app/common/conditions.py`
- Test: `tests/test_conditions.py`

**Interfaces:**
- Produces:
  - `CONDITION_COLUMNS: tuple[str, ...]` = `('age_start','age_end','gender_target','income_targets','job_targets','hh_targets','special_targets','life_targets','business_only','personal_target','conditions_status')`
  - `derive_conditions(conditions_raw: list[dict], user_type: str | None) -> dict` (키 = `CONDITION_COLUMNS`)
  - 값 목록 상수: `INCOME_VALUES`, `JOB_VALUES`, `HOUSEHOLD_VALUES`, `SPECIAL_VALUES`, `LIFE_VALUES` (각각 새 코드 README 순서의 tuple)

- [ ] **Step 1: Write failing tests** (`tests/test_conditions.py`, unittest)
  - `test_partial_group_is_restriction`: `{'JA0327':'Y','JA0320':'Y'}` → `job_targets == ['대학생','구직자']` (JA 코드 순서)
  - `test_all_or_none_is_no_restriction`: 소득 5개 모두 Y → `income_targets is None`; 아무 것도 없음 → `None`
  - `test_none_value_is_real_value`: `{'JA0322':'Y'}` → `job_targets == ['해당없음']`; `{'JA0410':'Y'}` → `hh_targets == ['해당없음']`
  - `test_gender_only`: `JA0101`만 → `'남'`; `JA0102`만 → `'여'`; 둘 다/없음 → `None`
  - `test_age`: `JA0110='19'`, `JA0111=34` → `(19, 34)`; `JA0111=''` → `age_end is None`
  - `test_business_only`: `JA1101`만 Y → `True`; 소상공인 6개 모두 Y → `False`; 법인 `JA2101`만 → `True`
  - `test_personal_target`: `'개인, 소상공인'` → `True`; `'법인/시설/단체'` → `False`; `None` → `None`
  - `test_status`: `[]` → `'missing'` + 모든 조건 컬럼 None/False 기본(`business_only False`); 행 2개 → `'ambiguous'` + 동일; 1개 → `'ok'`
  - `test_value_forms`: `'Y'`, `' y '`, `True` 는 참, `''`, `None`, `'N'` 은 거짓
- [ ] **Step 2: Run** `python -m unittest tests.test_conditions -v` → FAIL (`ModuleNotFoundError`)
- [ ] **Step 3: Implement** `derive_conditions`. JA 코드 → 이름 매핑은 `create_support_conditions_clean.sql`과 같다. 그룹 규칙: 1개 이상이면서 전체 개수 미만이 Y일 때만 목록.
- [ ] **Step 4: Run** 같은 명령 → PASS
- [ ] **Step 5: Commit** `feat: derive eligibility columns from JA support conditions`

### Task 2: 수집·저장·해시·백필

**Files:**
- Modify: `app/collector/normalize.py` (`SOURCE_COLUMNS`에 `'user_type': '사용자구분'`)
- Modify: `app/common/db/schema.py` (programs 컬럼 추가, version 6)
- Modify: `app/common/db/programs.py` (`prepare`, `upsert_many`, 새 `backfill`)
- Modify: `app/common/db/cli.py` (`backfill` 명령)
- Test: `tests/test_two_db.py`, `tests/test_real_recommendation.py`(해시 테스트 수정), `tests/test_two_db_integration.py`

**Interfaces:**
- Consumes: `derive_conditions`, `CONDITION_COLUMNS` (Task 1)
- Produces:
  - `EMBED_FIELDS = ('title','service_field','purpose_summary','target_description','benefit_description')` in `programs.py`
  - `prepare(record) -> dict` 결과에 `CONDITION_COLUMNS` 키 포함
  - `ProgramStore.backfill(limit: int | None = 500, after: str | None = None) -> {'scanned': int, 'changed': int, 'last_id': str | None}`
  - CLI: `python -m app.common.db.cli backfill [--limit N] [--all]`
- 스키마 컬럼 타입: `age_start int, age_end int, gender_target text, income_targets text[], job_targets text[], hh_targets text[], special_targets text[], life_targets text[], business_only boolean NOT NULL DEFAULT false, personal_target boolean, conditions_status text`

- [ ] **Step 1: Write failing tests**
  - `test_two_db.py::test_content_hash_uses_embed_fields_only`: `organization`·`selection_criteria`·`conditions_raw`만 바꾸면 `content_hash` 같음, `service_field` 바꾸면 다름
  - `test_two_db.py::test_prepare_adds_condition_columns`: `conditions_raw=[{'JA0110':'20','JA0111':'39','JA0327':'Y'}]`, `source_fields={'user_type':'개인'}` → `age_start==20`, `job_targets==['구직자']`, `personal_target is True`
  - `test_real_recommendation.py::test_api_normalization_keeps_documented_fields_and_prefers_detail`에 `'사용자구분': '개인'` → `source_fields['user_type']=='개인'` 추가. `test_csv_preserves_source_fields_and_hashes_search_fields`의 선정기준 해시 단언을 "바뀌지 않음"으로 수정
  - 통합(`test_two_db_integration.py`): `test_upsert_refreshes_derived_columns_when_record_unchanged` — 행을 넣은 뒤 SQL로 `content_hash='old'`, `job_targets=NULL`로 바꾸고 같은 레코드 `upsert_many` → 두 값 복구 + 통계 `unchanged`; `test_condition_only_change_does_not_requeue` — `enqueue=True`로 저장, 작업을 `completed`로 바꾼 뒤 JA만 바꿔 저장 → `queue.registered == 0`, 컬럼 갱신; `test_backfill_idempotent` — 두 번째 `backfill(None)`의 `changed == 0`
- [ ] **Step 2: Run** 단위 테스트 → FAIL
- [ ] **Step 3: Implement**
  - `prepare`: `content_hash = digest({k: 값 for k in EMBED_FIELDS if 값})` (`service_field`·`purpose_summary`는 `source_fields`에서). 조건 컬럼은 `derive_conditions(row['conditions_raw'], row['source_fields'].get('user_type'))`.
  - `upsert_many`: `record_hash`가 같아도 저장값과 `content_hash`/조건 컬럼이 다르면 그 컬럼들만 UPDATE(통계는 `unchanged`). INSERT/UPDATE에 조건 컬럼 포함.
  - `backfill`: `source_id > after` 순서로 `limit`건 `FOR UPDATE`, 다시 계산해 다른 행만 UPDATE. 큐는 건드리지 않는다.
- [ ] **Step 4: Run** 단위 + `RUN_DB_INTEGRATION=1` 통합 → PASS
- [ ] **Step 5: Commit** `feat: store eligibility columns and hash only embedded fields`

### Task 3: e5 임베딩과 조각 나누기

**Files:**
- Modify: `app/common/vectors/embedding.py`, `app/common/vectors/indexer.py`, `app/worker/worker.py`, `app/rag/search_graph.py`(질문 임베딩 호출만)
- Test: `tests/test_embedding.py` (new), `tests/test_two_db.py`(FakeEmbedder), 그 밖에 `embed(` 를 쓰는 테스트 가짜

**Interfaces:**
- Produces:
  - `MODEL_ID`, `DIMENSIONS`, `CHUNK_TOKENS = 400`, `CHUNK_OVERLAP = 50`, `MAX_TOKENS = 512`
  - `split_tokens(offsets: list[tuple[int,int]], text: str, size: int, overlap: int) -> list[str]` (순수 함수, 토크나이저 없이 테스트 가능)
  - `Embedder.chunks(text) -> list[str]`, `Embedder.embed_passages(texts) -> list[list[float]]`, `Embedder.embed_query(text) -> list[float]`
  - `document_text(row) -> str`: `사업명/서비스분야/서비스목적요약/지원대상/지원내용` 라벨 줄, 빈 값 제외
- 가짜 임베더(테스트)는 `chunks`, `embed_passages`, `embed_query` 세 메서드를 갖는다.

- [ ] **Step 1: Write failing tests** (`tests/test_embedding.py`)
  - `test_split_covers_text_with_overlap`: 토큰 1000개 offsets → 조각 3개, 각 ≤400, 이웃 조각이 50토큰 겹침, 마지막 조각이 텍스트 끝 포함
  - `test_short_text_single_chunk`, `test_empty_text_no_chunks`
  - `test_prefixes`: 가짜 fastembed 모델을 주입한 `Embedder`가 모델에 `'passage: 가'`, `'query: 나'`를 넘김
  - `test_document_text_fields`: 5개 필드만, 라벨 순서 고정, `organization`·`selection_criteria` 없음
  - `test_real_tokenizer_limit` (`@skipUnless(os.getenv('RUN_MODEL_TESTS')=='1')`): 실제 `Embedder().chunks(긴 한국어 3000자)` 각 조각에 `'passage: '`를 붙여 토큰화한 길이 ≤ 512, 그리고 실제 `embed_query` 길이 384·노름≈1
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement** fastembed `TextEmbedding.add_custom_model(model='intfloat/multilingual-e5-small', pooling=PoolingType.MEAN, normalization=True, sources=ModelSource(hf='intfloat/multilingual-e5-small'), dim=384, model_file='onnx/model.onnx')` (한 번만 등록). Worker는 `embed_passages(chunks)`, 검색 그래프는 `embed_query(query)`.
- [ ] **Step 4: Run** 단위 전체 → PASS. 네트워크 허용 시 `RUN_MODEL_TESTS=1 python -m unittest tests.test_embedding -v` → PASS. 실패하면 멈추고 보고.
- [ ] **Step 5: Commit** `feat: switch to multilingual-e5-small with 400-token chunks`

### Task 4: 2단계 검색과 필터

**Files:**
- Modify: `app/common/db/programs.py` (`eligible_ids`), `app/common/vectors/store.py` (`search`), `app/rag/search_graph.py`
- Test: `tests/test_eligibility_filter.py` (new, 통합), `tests/test_two_db.py` (그래프 단위)

**Interfaces:**
- Consumes: 조건 컬럼(Task 2), `embed_query`(Task 3), 값 목록 상수(Task 1)
- Produces:
  - `build_filter(profile: dict) -> tuple[str, list]` (WHERE 절, 파라미터) — 순수 함수
  - `ProgramStore.eligible_ids(profile: dict) -> list[str]`
  - `VectorStore.search(model_id, vector, limit, source_ids: list[str] | None = None)`
  - `make_database_graph(programs, vectors, embedder)`; 상태 입력 `{'query': str, 'profile': dict}` (profile 생략 가능)
- 필터 규칙은 spec 6.8 표 그대로. 기본 필터: `age_start IS NOT NULL AND age_end IS NOT NULL AND NOT business_only AND personal_target IS NOT FALSE`. 특수·생애의 `'해당없음'` → `컬럼 IS NULL`.
- 벡터 조회 개수: 200 (조각 합친 뒤 10건).

- [ ] **Step 1: Write failing tests**
  - 단위 `test_build_filter_*`: 빈 프로필 → 기본 필터만, 파라미터 0개; `{'job':'구직자'}` → `(job_targets IS NULL OR %s = ANY(job_targets))`, `['구직자']`; `{'special':'해당없음'}` → `special_targets IS NULL`; `{'gender':'여'}` → `(gender_target IS NULL OR gender_target = %s)`
  - 단위 `test_no_eligible_ids_skips_vector_search`: 가짜 programs가 `[]` 반환 → 가짜 vectors.search 호출 0회, 결과 `[]`
  - 단위 `test_chunks_merge_to_best_similarity`: 같은 ID 조각 0.6, 0.9 → 결과 1건, `similarity == 0.9`, `matched_text`는 0.9 조각
  - 통합 `test_eligibility_filter.py` (`RUN_DB_INTEGRATION=1`): 사업 6개(20~39세 제한 없음 / 남성 전용 / 여성 전용 / 구직자만 / 장애인만 / 사업자 전용) 저장 후 `eligible_ids`:
    - `{}` → 사업자 전용 빼고 5개
    - `{'age':19}` → 20~39 사업 제외; `{'age':20}`, `{'age':39}` 포함; `{'age':40}` 제외
    - `{'gender':'남'}` → 여성 전용 제외, 남성 전용 포함; `{'gender':'여'}` 반대
    - `{'job':'직장인'}` → 구직자만 제외; `{}` → 구직자만 포함(미입력)
    - `{'special':'해당없음'}` → 장애인만 제외; `{'special':'장애인'}` → 포함
  - 통합: `VectorStore.search(..., source_ids=[a])`는 `a` 조각만 반환
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement** 위 인터페이스. `search_graph.combine`은 기존 오래된 해시 제외를 유지.
- [ ] **Step 4: Run** 단위 + 통합 → PASS
- [ ] **Step 5: Commit** `feat: filter candidates by eligibility before vector ranking`

### Task 5: 새 프로필 형식과 추천 결과 표시

**Files:**
- Modify: `app/common/profile_options.py`, `app/rag/api.py`, `app/rag/recommend_graph.py`
- Test: `tests/test_real_recommendation.py`, `tests/test_worker_api.py`, `tests/test_auto_integration.py`(프로필 값만)

**Interfaces:**
- Consumes: 값 목록 상수(Task 1), `make_database_graph` 상태 `profile`(Task 4)
- Produces:
  - `RecommendationProfile` (pydantic, `model_config = ConfigDict(extra='forbid')`): `age: int|None (0~120)`, `gender: Literal['남','여']|None`, `job`, `household`, `income`, `special`, `life` (각 허용 값 Literal|None; `special`·`life`는 `'해당없음'` 포함), `region: str|None`, `interests: list[str]`
  - `OPTIONS = {'gender','job','household','income','special','life','region','interests'}` 각 선택지 목록
  - `invalid_fields(profile) -> list[str]` (region·interests 검사 유지)
  - `/database/search` 요청: `{'query': str, 'profile': RecommendationProfile 선택}`
  - `build_search_query(query, profile)`: 질문 + region + job + interests
  - 결과 `eligibility` 형식은 spec 6.10. `verified_fields` = 입력된 `age, gender, job, household, income, special, life`. `status` = 입력 항목이 하나라도 있으면 `'conditions_matched'`, 없으면 `'no_profile'`.
  - LLM facts: 기존 형식 + `'verified_fields': [...]`, 지원 대상·선정기준 조건은 계속 `'unknown'`.

- [ ] **Step 1: Write failing tests**
  - `test_profile_rejects_old_fields`: `/database/recommend`에 `profile={'employment':'구직자'}` → 422; `{'income':'0~50%'}` → 통과
  - `test_profile_rejects_unknown_value`: `{'job':'우주인'}` → 422
  - `test_search_accepts_profile`: `/database/search`에 `profile={'age':25}` → 그래프 상태에 `profile['age']==25` 전달(그래프 생성 함수 패치)
  - `test_eligibility_reports_verified_and_unverifiable`: 프로필 `{'age':25,'job':'구직자','region':'서울'}` → `verified_fields == ['age','job']`, `'region' in unverifiable`, `status == 'conditions_matched'`
  - `test_model_facts_exclude_profile`(기존 테스트 수정): facts에 `'서울'`, `25` 없음, `verified_fields` 있음
  - 기존 `'income_band': '비공개'` 사용 테스트 → `'income': '0~50%'`로 바꾸고 응답에 프로필 값이 그대로 노출되지 않는지 기존 단언 유지
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** 단위 전체 → PASS
- [ ] **Step 5: Commit** `feat: adopt JA-based profile fields for recommendations`

### Task 6: 회원 프로필 저장·마이그레이션·웹 화면

**Files:**
- Modify: `app/common/db/schema.py`, `app/common/db/users.py`, `app/web/accounts.py`(필요 시), `app/web/static/index.html`, `app/web/static/app.js`
- Test: `tests/test_accounts.py`, `tests/test_accounts_integration.py`, `tests/test_split_browser_integration.py`(선택지 이름이 바뀐 곳)

**Interfaces:**
- Consumes: `RecommendationProfile`, `OPTIONS` (Task 5)
- Produces: `PROFILE_FIELDS = ('age','gender','job','household','income','special','life','region','interests')`
- 마이그레이션(버전 6이 없을 때 한 번만, `DO $$ ... IF NOT EXISTS (SELECT 1 FROM schema_version WHERE version=6) ...`): `재직자→직장인`, `구직자→구직자`, `대학생·대학원생→대학생`, `기준 중위소득 50% 이하→0~50%`. `employment`·`income_band` 컬럼은 남긴다.
- 화면: 프로필 템플릿에 성별·직업·가구·소득·특수 대상·생애 선택 상자(첫 항목 "선택 안 함"), 지역·관심 분야 유지. 특수·생애의 `'해당없음'`은 "해당 없음"으로 표시. 홈 "맞춤 사업"은 `/database/search`에 `{query: 힌트 문장 또는 '지원 사업', profile}`을 보내고, 프로필 항목이 하나라도 있으면 표시.

- [ ] **Step 1: Write failing tests**
  - `test_accounts.py::test_profile_requires_login_and_valid_options`를 새 필드로: 저장/조회 왕복, `{'job':'우주인'}` 422, `{'employment':'구직자'}` 422, 지역 `'화성'` 422
  - 통합 `test_profile_roundtrip_new_fields`: 새 필드 저장·조회
  - 통합 `test_profile_migration_runs_once`: 버전 6 행을 지우고 `employment='재직자'` 사용자 행 준비 → `initialize()` → `job=='직장인'`; `job=NULL`로 저장 → `initialize()` 다시 → 여전히 `NULL`
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run** 단위 + 통합 → PASS. 브라우저 통합 테스트가 이 환경에서 돌면 실행(`RUN_BROWSER_INTEGRATION` 등 파일의 조건 확인).
- [ ] **Step 5: Commit** `feat: store and edit JA-based profiles in the web app`

### Task 7: 모델 품질 비교 스크립트

**Files:**
- Create: `app/common/vectors/evaluate.py`, `docs/eval_cases.example.json`
- Test: `tests/test_evaluate.py`

**Interfaces:**
- Produces:
  - `score(rankings: dict[str, list[str]], expected: dict[str, set[str]], k: int = 10) -> {'hit_at_k': float, 'mrr': float}`
  - `rank_programs(embedder, programs: list[dict], queries: list[str], k: int) -> dict[str, list[str]]` (조각별 최고 유사도로 사업 순위, 자격 필터 없음)
  - CLI: `python -m app.common.vectors.evaluate --cases FILE --models minilm,e5` → 모델별 JSON 한 줄. `minilm`은 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`(fastembed 기본 지원, 접두어 없음, 128토큰 기준 100/15 조각)
  - 사례 파일 형식: `[{"query": "...", "expected": ["서비스ID", ...]}]`

- [ ] **Step 1: Write failing tests**: `test_score`(질문 2개, 하나는 3위 적중·하나는 미적중 → hit 0.5, mrr ≈ 0.1667), `test_rank_programs_uses_best_chunk`(가짜 임베더)
- [ ] **Step 2: Run** → FAIL
- [ ] **Step 3: Implement** (DB에는 읽기만)
- [ ] **Step 4: Run** → PASS
- [ ] **Step 5: Commit** `feat: add embedding model comparison script`

### Task 8: 문서와 전체 검증

**Files:**
- Modify: `README.md`, `docs/rag-recommendation.md`(조건 판정 설명이 있으면)

- [ ] **Step 1:** README에 전환 순서(이미지 재빌드 → `cli init` → `cli backfill --all` → 수집 1회 → `jobs_cli enqueue-existing --limit 1000` 반복 → `jobs_cli status`), 전환 중 검색 공백, 필터 규칙 요약, 품질 비교 사용법을 적는다. "자격을 확정하지 않는다" 문구를 "JA 코드로 확인한 항목만 반영, 지역·선정기준은 공고 확인"으로 고친다.
- [ ] **Step 2:** `python -m unittest discover -s tests -v` 전체 PASS, `RUN_DB_INTEGRATION=1`(+Redis 통합 조건) 전체 실행 결과를 그대로 기록
- [ ] **Step 3: Commit** `docs: describe eligibility filter and e5 cutover`
