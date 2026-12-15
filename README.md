# 정부·지자체 지원사업 RAG 추천

정부24 지원사업을 수집하고, 대화형 화면(`#/search`)에서 사용자의 말로 조건을 모아 JA 조건 필터 → 벡터 검색 → 지원사업 DB 원문 순서로 사업을 고른 뒤 외부 LLM이 답장을 쓰는 개발용 서비스입니다. 사업 카드는 항상 검색 결과로 그리며 LLM은 사업을 고르지 않습니다. 검색 결과는 후보이며 **신청 자격을 확정하지 않습니다.** JA 지원조건 코드로 확인한 항목(나이·성별·직업·가구·소득·특수·생애)만 반영하고, 지역·선정기준·기준일은 공고에서 확인해야 합니다.

```text
n8n → 공고 수집 서비스 → 지원사업 DB + Outbox → Redis → 문서 Worker → 벡터 DB
웹 → FastAPI 게이트웨이 → LangGraph 서비스 → 벡터 검색 + 사업 원문 → 외부 LLM API
```

기준 버전은 `442cf0b`입니다. 기존 단일 API를 웹 게이트웨이·공고 수집·LangGraph 서비스로 나누고, PostgreSQL 작업 상태와 Outbox를 기준으로 Redis에 문서 작업을 전달합니다. Compose에는 Outbox 전달 컨테이너가 별도로 있으며, Kubernetes 8개 Pod 구성([k8s/README.md](k8s/README.md))에서는 작업 큐 Pod에 Redis와 함께 사이드카로 배치합니다.

**기존 서비스를 사용 중이라면 바로 실행하지 말고 [전환·복구 안내](docs/services-redis-outbox.md)를 먼저 읽어 주세요.** 기존 Worker와 새 Worker가 동시에 동작하지 않도록 중지하고 데이터를 백업한 뒤 전환해야 합니다. 기존 `.env`, CSV, DB·n8n 볼륨과 학습 결과는 삭제하지 마세요. `docker compose down -v`는 사용하지 않습니다.

- 웹/API: `http://localhost:3000`
- n8n: `http://localhost:5678` (수동 확인 후 시작·활성화)
- 정부24 수집은 API별 페이지당 100건, 최대 200페이지까지 조회해 전체(2026-12 기준 약 10,900건)를 가져옵니다. 결과가 `partial`이면 일부 API·페이지가 빠진 것입니다.
- `MODEL_PROVIDER=disabled`(기본값)이면 외부 LLM 없이 검색 결과만 보여줍니다. AI 설명은 `external`로 설정했을 때만 생성합니다.
- 대화 추천: `MODEL_PROVIDER=disabled`이면 외부 AI 없이 규칙으로 조건을 뽑고 정해진 간단한 문장으로 답합니다. 대화 내용은 `MODEL_PROVIDER=external`일 때만 외부 LLM으로 전송됩니다. 이때 사용자가 쓴 문장, 대화에서 모은 나이·성별·직업·가구·지역·관심 분야·주제, 검색된 공고 일부가 전달됩니다. 저장된 소득·특수·생애 조건은 외부 LLM에 보내지 않고 JA 검색 필터에만 씁니다. 대화 기록은 서버에 저장하지 않으며 새로고침하면 사라집니다. LLM 호출이 실패하면 규칙 기반 답으로 대신합니다.
- 최신 데이터, 실제 지원 자격과 AI 설명은 공식 공고에서 확인해야 합니다.

## 폴더 구성 (`app/`, Pod별)

| 폴더 | Pod | 하는 일 |
|---|---|---|
| `collector/` | 2. 공고 수집 | 정부24 API 호출·정규화·사업 저장·작업 등록 |
| `relay/` | 3. 작업 큐 (사이드카) | Outbox → Redis 전달 |
| `worker/` | 4. 문서 처리 Worker | 임베딩 생성 → 벡터 DB 저장 |
| `web/` | 5. FastAPI | 화면(`static/`)·회원·요청 전달 |
| `rag/` | 6. LangGraph RAG | 검색·추천 그래프, 외부 LLM 설명 |
| `common/` | 여러 Pod 공용 | `program_db/`(지원사업 DB), `vector_db/`(벡터 DB), `embedding/`(임베딩 모델), `db_connection.py`·`db_cli.py`(두 DB 접속·관리), 작업 큐, 프로필 옵션 |

두 DB를 각각 Azure Database for PostgreSQL로 옮기는 방법은 [azure-db/README.md](azure-db/README.md)를 참고하세요.

## 실행

`.env`의 DB·정부24·외부 LLM 설정을 확인한 뒤 [전환 안내](docs/services-redis-outbox.md)에 따라 기존 Worker를 중지하고 다음 서비스를 시작합니다. 기존에 실행 중인 n8n의 활성 워크플로는 사용자가 직접 확인해야 합니다.

```bash
docker compose --profile automation up -d --build program-db vector-db redis ingestion outbox-relay document-worker langgraph api
docker compose --profile automation ps
```

종료는 `docker compose --profile automation stop`을 사용합니다. 서비스마다 Pod별 이미지(`Dockerfile`의 `--target`)를 쓰며, AKS 배포는 [k8s/README.md](k8s/README.md)를 참고하세요.

## 자격 필터와 e5 임베딩 전환

검색 후보는 JA 코드 기반으로 먼저 거릅니다. 프로필에 없는 항목은 필터하지 않고, 특수·생애 '해당없음'은 그런 제한이 없는 사업만 남깁니다. 직업·가구의 '해당없음'은 실제 JA 값입니다. 성별은 남성 전용·여성 전용을 구분하고, 나이 정보가 없는 사업, 사업자·법인 전용, 사용자구분이 개인이 아닌 사업은 항상 제외합니다. 지역과 선정기준은 JA 코드로 확인하지 않으므로 "공고 확인 필요"로 표시됩니다.

대화 화면의 조건 칩(회원은 저장된 프로필로 처음 채워짐)이 이 필터에 들어갑니다. 칩의 ✕로 지운 조건은 다음 메시지부터 필터에서 빠집니다. 칩에 있는 소득·특수·생애 조건도 필터에는 쓰지만 외부 LLM에는 보내지 않습니다. 화면에는 "대화 내용은 외부 AI로 전송돼요. 저장된 소득·특수·생애 조건은 보내지 않고 검색 필터에만 써요."라고 안내합니다.

임베딩은 `intfloat/multilingual-e5-small`(400토큰 조각, 50토큰 겹침, `passage:`/`query:` 접두어)로 바뀌었습니다. 모델은 이미지를 빌드할 때 받아 worker·langgraph 이미지의 `/opt/models`에 넣으므로, 실행 중에는 huggingface.co에 접속하지 않습니다(`HF_HUB_OFFLINE=1`). 빌드하는 곳에서만 huggingface.co와 CDN(예: `us.aws.cdn.hf.co`)에 접속할 수 있으면 됩니다. 기존 MiniLM 벡터는 벡터 DB에 남지만 더 이상 쓰지 않고, 되돌리려면 다시 임베딩해야 합니다.

**전환 순서** (e5 벡터가 만들어질 때까지 검색 결과가 없거나 일부만 나옵니다)

```bash
docker compose --profile automation up -d --build program-db vector-db redis ingestion outbox-relay document-worker langgraph api   # 이미지 재빌드 (n8n은 시작하지 않음)
docker compose --profile automation exec ingestion python -m app.common.db_cli init            # programs 조건 컬럼(v6), 프로필 컬럼·1회 프로필 이전(v7)
docker compose --profile automation exec ingestion python -m app.common.db_cli backfill --all  # content_hash·조건 컬럼 재계산
curl -X POST http://127.0.0.1:3000/ingestion/direct      # 수집 1회 실행(api가 ingestion으로 전달): 사용자구분(user_type)을 저장합니다
docker compose --profile automation exec document-worker python -m app.common.jobs_cli enqueue-existing --limit 1000   # 0건이 등록될 때까지 반복
docker compose --profile automation exec document-worker python -m app.common.jobs_cli status   # 현재 모델(e5) 처리 현황 확인
```

수집 단계는 `.env`의 `INGESTION_SAVE_DB=true`와 `GOV24_SERVICE_KEY`가 필요합니다(Compose 기본값은 `false`라서 DB에 저장하지 않습니다).

`backfill`은 `--all` 대신 `--limit N`(1 이상)으로 한 페이지만 처리할 수 있고, 결과의 `last_id`를 `--after <source_id>`에 넘겨 다음 페이지를 이어서 처리합니다.

Kubernetes에서는 `db-init` Job이 `init`을 실행합니다. 나머지는 해당 Pod에서 `kubectl exec`로 실행합니다.

```bash
kubectl exec deploy/ingestion -- python -m app.common.db_cli backfill --all
kubectl port-forward svc/api 3000:3000   # 다른 터미널에서: curl -X POST http://127.0.0.1:3000/ingestion/direct
kubectl exec deploy/document-worker -- python -m app.common.jobs_cli enqueue-existing --limit 1000
kubectl exec deploy/document-worker -- python -m app.common.jobs_cli status
```

**모델 품질 비교**: `docs/eval_cases.example.json`을 복사해 실제 서비스ID로 채운 뒤 실행합니다.

```bash
python -m app.common.embedding.evaluate --cases my_cases.json --models minilm,e5
```

## 테스트

```bash
python -m unittest discover -s tests -v
```

기본 테스트는 실제 정부24·외부 LLM을 호출하지 않습니다. Redis·DB·브라우저 통합 테스트는 반드시 별도로 생성한 테스트 서버와 DB를 사용하세요. 브라우저 테스트(`tests/test_split_browser_integration.py`)는 Playwright 기본 Chromium을 쓰며, 다른 브라우저 파일을 쓰려면 `CHROMIUM_PATH`를 지정하세요. 자세한 실행, 장애 복구와 한계는 [전환·복구 안내](docs/services-redis-outbox.md), 과거 LLM 학습 자료는 GitHub `archive/pre-rag-cleanup-20261204` 브랜치에 보관돼 있습니다.
