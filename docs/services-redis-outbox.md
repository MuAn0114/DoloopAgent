# 서비스 분리와 Redis Outbox 전환 안내

기준: Git 커밋 `442cf0b`. 기존에는 한 앱이 웹·수집·LangGraph를 실행했고 `document_jobs`가 PostgreSQL 큐였습니다. 새 구조에서는 웹 `api`, 수집 `ingestion`, 추천 `langgraph`, `document-worker`가 별도 프로세스이며 Redis가 알림을 전달합니다. PostgreSQL의 `document_jobs`와 `document_outbox`가 작업 상태와 복구의 기준입니다. Compose의 `outbox-relay`는 별도 컨테이너이고, Kubernetes에서는 작업 큐 Pod에 Redis와 함께 사이드카로 둡니다. 매니페스트와 AKS 배포 순서는 [k8s/README.md](../k8s/README.md)에 있습니다.

## 처리와 복구

1. 수집 시 사업과 `document_jobs`, `document_outbox`를 같은 PostgreSQL 트랜잭션에 저장합니다. DB 저장이 실패하면 전체가 롤백됩니다.
2. 전달기가 Outbox 행을 잠그고 Redis sorted set에 작업 ID를 보냅니다. Redis가 중단되면 DB의 Outbox를 남기고 재시도합니다.
3. Worker가 Redis에서 ID를 받은 뒤 PostgreSQL에서 해당 작업을 임대합니다. 여러 알림이 있어도 같은 유효 임대는 하나만 발급됩니다.
4. Worker는 현재 사업 해시를 확인하고 임베딩합니다. 최종 쓰기 시 사업과 작업을 다시 잠가 오래된 Worker가 최신 내용을 덮어쓰지 못하게 합니다. 벡터 저장 후 DB 작업을 완료합니다.
5. 완료되지 않은 대기 작업과 임대가 만료된 작업은 기본 30초마다 다시 Redis에 전달됩니다. Redis가 성공을 응답한 직후 저장 내용을 유실하더라도 DB 기준으로 재전달합니다. Redis에는 원문 대신 작업 ID만 들어갑니다.

DB 상태와 벡터 DB는 별도 트랜잭션이므로 정확히 한 번 실행을 보장하지 않습니다. 벡터 저장 후 상태 저장 전에 죽으면 재실행하며 같은 해시는 건너뜁니다. 오래 걸리는 작업은 임대 만료로 다시 계산될 수 있고, Redis 재전달과 Worker 재시도 사이에 지연이 있습니다. PostgreSQL 영속 데이터가 손실되면 복구를 보장할 수 없으며 DB 백업이 필요합니다. 완료된 벡터 DB가 나중에 유실된 경우 자동 감지하지 않으므로 아래 재확인 명령을 사용하세요. 외부 LLM을 사용하는 RAG 요청은 별도 복구 큐로 바뀐 것이 아닙니다.

Redis는 AOF `appendfsync everysec`로 구성되어 직전 쓰기 일부를 잃을 수 있습니다. DB 기준 재전달이 이를 보완하지만, 백업·복구와 이중화 자체를 대체하지 않습니다. 기본 구성은 로컬 내부 네트워크 전용입니다. 운영 환경에서는 Redis 접근 제어·인증·TLS, 내부 API 인증과 네트워크 정책을 별도로 구성해야 합니다. n8n에서 수집 주소를 읽기 위해 환경변수 접근을 허용하므로 n8n 편집 권한을 제한하고 비밀값을 n8n 환경변수에 넣지 마세요.

## 기존 데이터 전환 전

1. 기존 프로젝트 경로와 Compose 프로젝트 이름을 유지하세요. `program-data`, `vector-data`, `n8n-data` 볼륨 이름은 기존과 같고 `redis-data`만 새로 추가됩니다. 임베딩 모델은 이미지에 들어 있어 예전 `model-cache` 볼륨은 더 이상 쓰지 않습니다(남아 있어도 지울 필요는 없습니다). 프로젝트 이름/경로가 달라지면 빈 볼륨이 만들어질 수 있습니다. `docker compose ls`, `docker volume ls`로 이름을 확인하세요.
2. `.env`, CSV, 학습 결과와 모델을 복사해 보관하고 지원사업 DB·벡터 DB·n8n 데이터를 각각 백업·복원 검증하세요. DB는 쓰기를 중지한 후 다음과 같이 덤프할 수 있습니다. 파일에는 실제 데이터가 있으므로 Git이나 채팅에 올리지 마세요.

```bash
cd ~/DoloopAgent/welfare-agent
mkdir -p local-backups
backup_dir=$(mktemp -d local-backups/pre-outbox.XXXXXX)
docker compose exec -T program-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup_dir/program.dump"
docker compose exec -T vector-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$backup_dir/vector.dump"
```

n8n은 예약을 중지한 다음 기존 `n8n-data` 볼륨을 별도로 백업하세요. 두 DB의 덤프와 n8n 백업은 일관된 시점과 복원 가능성을 직접 확인해야 합니다.

3. 기존 n8n 예약을 사용자 화면에서 비활성화하고 이전 수집 서비스와 Worker를 중지합니다. 기존 Compose 구성에서 다음을 실행하세요.

```bash
docker compose --profile automation stop n8n ingestion document-worker
```

이전 Worker와 새 Worker를 함께 실행하지 마세요. 처리 중이던 작업은 기존 임대가 만료될 때까지 기다립니다(기본 300초, 설정에 따라 다름). 시도 횟수를 다 쓴 작업은 실패 상태가 되며 수동 재시도가 필요합니다.

4. 기존 `.env`에 아래 설정을 추가하되 기존 비밀번호와 키를 바꾸지 마세요. `OPENAI_API_KEY`, `GOV24_SERVICE_KEY`, DB 비밀번호는 본인 컴퓨터에서만 설정합니다. 값 자체를 공유하지 마세요.

```dotenv
COLLECTOR_URL=http://ingestion:3001
LANGGRAPH_URL=http://langgraph:3002
REDIS_URL=redis://redis:6379/0
OUTBOX_POLL_SECONDS=3
OUTBOX_REDELIVERY_SECONDS=30
MODEL_PROVIDER=external
OPENAI_API_URL=https://api.openai.com/v1/responses
OPENAI_MODEL=사용할_모델명
OPENAI_API_KEY=본인의_외부_API_키
INGESTION_SAVE_DB=true
```

5. 기존 프로젝트에 변경 코드를 적용한 뒤 서비스만 시작합니다. 이 명령은 n8n을 새로 시작하지 않습니다.

```bash
docker compose --profile automation up -d --build program-db vector-db redis ingestion outbox-relay document-worker langgraph api
docker compose --profile automation ps
```

수집 서비스가 비파괴적으로 Outbox 테이블을 추가하고 기존 `pending`/`processing` 작업을 등록합니다. `processing`은 임대가 만료된 뒤 복구되며 `failed`는 자동으로 초기화하지 않습니다. 기존 작업이 DB에 남았는지 웹의 **수집 및 검색 현황 → 자세히 보기**에서 상태·전달 대기 수와 Redis 연결을 확인하세요. 연결 정상 표시만으로 전달기나 Worker 완료를 보장하지 않습니다.

```bash
docker compose --profile automation logs --tail=100 outbox-relay document-worker
# 실패한 현재 버전 작업만 작업 번호로 수동 재시도
docker compose --profile automation exec document-worker python -m app.common.jobs_cli retry-failed --job-id 1
# 벡터 DB만 유실된 특정 사업을 사용자가 선택해 재확인
docker compose --profile automation exec document-worker python -m app.common.jobs_cli requeue-current --source-id '<사업ID>'
```

기존 사업 중 큐 기록이 없는 일부만 등록하려면 `docker compose --profile automation exec document-worker python -m app.common.jobs_cli enqueue-existing --limit 20`을 사용합니다. 실패·대기 건수와 실제 벡터 결과를 점검하고 대량 재등록 전 백업하세요.

## n8n과 웹 확인

새 워크플로 `n8n/workflows/gov24_collection_preview.json`을 n8n에서 가져옵니다. 비활성이며 `COLLECTOR_URL` 환경변수로 `http://ingestion:3001`을 호출합니다. 예전 워크플로의 `ingestion:3000`은 새 수집 포트와 다릅니다. n8n을 시작하면 기존 활성 워크플로가 예약 시각에 실행될 수 있으므로 상태를 직접 확인하고 중복 워크플로를 비활성화하세요.

```bash
docker compose --profile automation up -d n8n
```

`http://localhost:5678`에서 수동 실행해 DB 저장과 Outbox 등록을 확인하고, 웹 `http://localhost:3000`에서 Redis 전달·Worker 결과를 확인한 뒤에만 사용자가 새 예약을 활성화합니다. `partial`은 일부 수집이고 Outbox 등록은 임베딩 완료가 아닙니다. 프로세스가 꺼져 있으면 오전 9시 실행과 누락 예약 보충은 보장되지 않습니다.

웹에서 질문과 정보를 입력하면 게이트웨이가 LangGraph에 전달합니다. 지역·취업·관심 분야는 검색 힌트이고, 나이·성별·직업·가구·소득·특수·생애는 JA 지원조건 코드로 확인한 항목만 후보 필터에 반영합니다. 지역·선정기준·기준일은 공고에서 확인해야 합니다. 사용자 프로필은 외부 LLM에 보내지 않지만 공고 일부는 전달됩니다. 관련 데이터가 없으면 모델 호출을 건너뜁니다. 실패는 오류로 표시하고 가짜 결과로 대체하지 않습니다. 설명은 검증 전이며 공식 공고 확인이 필요합니다.

## 롤백

먼저 새 n8n 예약을 비활성화하고 `n8n`, `ingestion`, `outbox-relay`, `document-worker`를 중지해 쓰기·전달을 멈춥니다. DB와 n8n의 현재 상태를 백업합니다. 기존 `processing` 임대는 만료될 때까지 기다립니다. 로컬 변경을 보존한 뒤 기존 버전 `442cf0b`의 코드와 Compose를 **같은 프로젝트 이름·같은 볼륨**으로 다시 실행하세요. 구버전은 기존 `document_jobs`를 직접 소비하며 추가된 Outbox 테이블은 그대로 남습니다. 새 Worker와 이전 Worker를 동시에 실행하지 마세요. Redis 알림이 남아 있어도 이전 버전은 이를 소비하지 않습니다. 롤백 절차는 실제 사용자 환경에서 별도 검증해야 합니다. 복원이 필요하면 백업본과 관리자의 절차를 사용하며 자동 데이터 삭제·DB 복원 명령을 실행하지 않습니다.

## 배포 및 자원 참고

8개 Pod는 n8n, 공고 수집, 작업 큐(Redis + Outbox 사이드카), 문서 Worker, FastAPI, LangGraph, 지원사업 DB·벡터 DB(Azure PostgreSQL)입니다. Compose에서는 사이드카가 별도 서비스라 9개 컨테이너가 보입니다. 이미지는 Pod별로 따로 빌드하며(`Dockerfile`의 `--target`) 크기는 수집·전달기·FastAPI 약 200MB, Worker·LangGraph는 임베딩 모델(약 470MB)을 포함해 약 1GB입니다. readiness/liveness와 Secret 분리는 `k8s/`에 있고, CPU·메모리 제한, 인증·암호화와 관측성은 실제 부하에 맞춰 정해야 합니다. 실제 AKS 클러스터·외부 LLM·정부24·n8n 예약은 검증하지 않았습니다.

아래는 **측정값이 아닌 초기 실험 예시**입니다. 작업 큐 Pod의 Outbox 사이드카 자원도 별도 요청해야 하고, 첫 임베딩 로딩·부하·장애 복구 중 피크에 따라 제한을 높여야 할 수 있습니다. DB 운영에서는 처리량·캐시·백업과 CPU 아키텍처를 고려하세요.

| 역할 | CPU 요청 / 제한 예시 | 메모리 요청 / 제한 예시 |
|---|---:|---:|
| FastAPI 게이트웨이 | 100m / 500m | 256Mi / 512Mi |
| LangGraph | 250m / 2000m | 768Mi / 2Gi |
| 공고 수집 | 100m / 500m | 256Mi / 768Mi |
| Outbox 사이드카 | 50m / 250m | 128Mi / 256Mi |
| 문서 Worker | 250m / 2000m | 768Mi / 2Gi |
| Redis | 100m / 500m | 128Mi / 512Mi |
| 지원사업 DB | 250m / 1000m | 256Mi / 1Gi |
| 벡터 DB | 250m / 1000m | 256Mi / 1Gi |
| n8n | 100m / 1000m | 512Mi / 1Gi |

임베딩 모델은 Worker·LangGraph 이미지에 들어 있어 Pod마다 내려받거나 공유 볼륨을 둘 필요가 없습니다. 로그의 민감정보, DB 암호화, 사용자 인증과 백업을 검토한 뒤 운영 환경을 설계해야 합니다.

## 이번 변경의 검증 범위

격리된 PostgreSQL 테스트 DB 2개, 별도 테스트용 Redis 프로세스, CPU 임베딩 캐시, 브라우저와 테스트용 외부 LLM 응답 서버로 분리 프로세스 간 전체 흐름을 확인했습니다. Redis 미연결·재시작·테스트 키 유실, 알림 중복, Worker 프로세스 종료 후 재처리, 이전 내용 덮어쓰기 방지, 기존 대기·실패 상태의 비파괴 이전을 테스트했습니다. `docker compose config -q`로 Compose 구문을 확인했습니다.

이후 Pod별 이미지 5종을 빌드해 별도 Compose 프로젝트에서 9개 컨테이너를 실행하고 CSV 적재 → 임베딩 → 벡터 검색 → 회원가입까지 확인했습니다. 실제 정부24·유료 외부 LLM·n8n 예약·Kubernetes 클러스터는 검증하지 않았습니다. 배포·사용 전 충분한 디스크가 있는 별도 환경에서 Docker 빌드와 전환·롤백을 먼저 실습하세요.

통합 테스트 플래그는 `RUN_DB_INTEGRATION=1`, `RUN_REDIS_INTEGRATION=1`, `RUN_REAL_EMBEDDING=1`, `RUN_UI_BROWSER=1`입니다. 반드시 테스트 전용 DB 비밀번호와 `REDIS_URL`, 임베딩 캐시를 따로 설정하세요. Redis 실제 재시작 테스트에는 별도로 준비한 테스트용 Redis 실행 파일 경로 `REDIS_TEST_SERVER_BIN`이 필요합니다. 테스트는 생성한 테스트 ID와 키만 정리하도록 작성했지만 실사용 DB·Redis를 대상으로 실행하지 마세요.
