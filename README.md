# 정부·지자체 지원사업 RAG 추천

정부24 지원사업을 수집하고 검색한 원문을 외부 LLM에 전달해 설명을 제공하는 개발용 서비스입니다. 검색 결과는 후보이며 **신청 자격을 확정하지 않습니다.**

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
- 사용자 프로필은 로컬 검색 힌트로 사용하고 외부 LLM에는 전송하지 않습니다. 공고 일부는 외부 API로 전송됩니다.
- 최신 데이터, 실제 지원 자격과 AI 설명은 공식 공고에서 확인해야 합니다.

## 폴더 구성 (`app/`, Pod별)

| 폴더 | Pod | 하는 일 |
|---|---|---|
| `collector/` | 2. 공고 수집 | 정부24 API 호출·정규화·사업 저장·작업 등록 |
| `relay/` | 3. 작업 큐 (사이드카) | Outbox → Redis 전달 |
| `worker/` | 4. 문서 처리 Worker | 임베딩 생성 → 벡터 DB 저장 |
| `web/` | 5. FastAPI | 화면(`static/`)·회원·요청 전달 |
| `rag/` | 6. LangGraph RAG | 검색·추천 그래프, 외부 LLM 설명 |
| `common/` | 여러 Pod 공용 | `db/`(지원사업 DB), `vectors/`(벡터 DB), 작업 큐, 프로필 옵션 |

## 실행

`.env`의 DB·정부24·외부 LLM 설정을 확인한 뒤 [전환 안내](docs/services-redis-outbox.md)에 따라 기존 Worker를 중지하고 다음 서비스를 시작합니다. 기존에 실행 중인 n8n의 활성 워크플로는 사용자가 직접 확인해야 합니다.

```bash
docker compose --profile automation up -d --build program-db vector-db redis ingestion outbox-relay document-worker langgraph api
docker compose --profile automation ps
```

종료는 `docker compose --profile automation stop`을 사용합니다. 서비스마다 Pod별 이미지(`Dockerfile`의 `--target`)를 쓰며, ECR·EKS 배포는 [k8s/README.md](k8s/README.md)를 참고하세요.

## 테스트

```bash
python -m unittest discover -s tests -v
```

기본 테스트는 실제 정부24·외부 LLM을 호출하지 않습니다. Redis·DB·브라우저 통합 테스트는 반드시 별도로 생성한 테스트 서버와 DB를 사용하세요. 자세한 실행, 장애 복구와 한계는 [전환·복구 안내](docs/services-redis-outbox.md), 과거 학습 자료는 [보관 안내](training/README.md)를 참고하세요.
