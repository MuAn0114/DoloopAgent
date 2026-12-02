# 문서 Worker·작업 큐·로컬 모델 실행 안내

이 기능은 **로컬 개발·학습용**이다. 실제 자격 판정·전체 공고 수집·서비스 공개용 인증은 구현하지 않았다. 이 작업 환경에서는 사용자의 WSL GPU와 학습된 어댑터에 접근할 수 없어 실제 LLM 및 Docker Desktop 연결을 검증하지 못했다.

## 전체 흐름

```text
n8n 수동 실행 / 활성화 후 매일 09:00 Asia/Seoul
   → 수집 API → 정부24 API (API별 최대 2페이지 × 10건)
   → 공고 정규화
   → 지원사업 DB: 공고 저장 + 문서 작업 큐 등록 (같은 트랜잭션)
   → 별도 document-worker: 작업 선점 → 최신 원문 조회 → 조각·임베딩
   → 벡터 DB 저장 → 작업 완료 기록
   → FastAPI + LangGraph: 질문 임베딩 → 벡터 검색 → 사업 원문 결합
   → 선택한 경우 WSL의 로컬 LLM에서 검증 전 설명 생성 → 웹
```

사용자가 눌러 실행하는 웹 직접 수집은 같은 저장·큐 처리를 사용하지만 n8n을 거치지 않는다. `ingestion/n8n` 경로는 호출자를 인증하지 않는다. 실행 여부는 n8n에서 확인한다.

## 왜 Redis가 아닌 PostgreSQL 큐인가?

Redis를 별도로 두는 방법도 검토했다. 지금은 이미 사용하는 **지원사업 PostgreSQL의 `document_jobs` 테이블을 영속 큐**로 쓴다. 이유는 공고 저장과 작업 등록을 같은 DB 트랜잭션에 넣어 둘 사이의 등록 누락을 줄이고, 작은 팀이 별도 Redis 운영·복구를 관리하지 않도록 하기 위해서다. 따라서 **큐 전용 Redis 컨테이너·Pod는 없고**, 독립적인 `document-worker` 컨테이너는 있다.

단점은 DB가 큐의 부하도 처리하고, PostgreSQL과 큐가 함께 중단된다는 점이다. Worker는 기본 3초마다 DB를 확인하므로 즉시 메시지 전달을 보장하지 않는다. 다수 Worker·대량 처리·독립 확장이 필요할 때는 Redis 등과 트랜잭셔널 아웃박스, 전달 보장, 백업·모니터링을 별도로 설계해야 한다.

## 작업 등록·중복·실패·복구

- `ProgramStore.upsert_many(..., enqueue=True)`: 사업 저장과 `(사업ID, 내용 해시, 임베딩 모델)` 작업 등록이 같은 DB 트랜잭션이다. 등록 실패 시 정상 커밋으로 보고하지 않는다. 연결이 커밋 순간 끊기면 클라이언트가 성공 여부를 알 수 없으므로 DB 상태를 재확인해야 한다.
- 내용이 같고 동일 작업이 있으면 새 작업을 중복 생성하지 않는다. 기존 DB에 작업 기록이 없는 사업은 첫 수집 때 큐에 등록하고, Worker가 기존 벡터의 해시를 확인해 같으면 다시 임베딩하지 않는다.
- 내용이 달라지거나 과거 내용으로 돌아오면 현재 버전을 큐에 등록한다. Worker는 처리 전과 저장 직전 사업 버전을 다시 확인한다. 마지막 확인 시 사업 DB 행을 잠그고 벡터를 저장해 오래된 Worker가 최신 버전을 덮어쓰지 않게 한다. 검색도 벡터 해시가 최신 사업과 다르면 결과에서 제외한다.
- Worker는 `FOR UPDATE SKIP LOCKED`로 작업을 가져오고 기본 300초 임대를 받는다. 중단되면 임대 만료 후 남은 시도 횟수 이내에서 재시도하고, 한도를 소진하면 실패로 표시한다. 정확히 한 번만 실행되는 것은 아니다. 오래 걸리면 중복 계산이 생길 수 있지만 임대를 잃은 이전 Worker는 완료·저장을 확정할 수 없다. 한 번의 실패 후 대기하고 최대 3회 시도 후 `failed`로 표시한다.
- 벡터 DB 저장과 큐 완료 기록은 서로 다른 DB라 단일 분산 트랜잭션이 아니다. 벡터 저장 직후 Worker가 죽으면 같은 작업이 다시 실행될 수 있다. 현재 벡터 해시가 동일하면 Worker가 재임베딩을 건너뛴다. DB 복원·수동 변경·다른 쓰기 경로까지 포함한 정확히 한 번 처리나 완전한 무손실은 보장하지 않는다. `app.vector_search.indexer`의 직접 호출을 실행 중인 Worker와 병행하지 말 것.
- 기존 CSV 가져오기는 자동으로 큐에 등록하지 않는다. 기존 사업 중 큐 기록이 없는 일부는 아래 수동 명령으로 등록한다. 동일 해시의 완료 작업이 있는데 벡터만 유실된 경우 특정 사업 재확인 명령을 사용한다.
- 큐와 작업 상태는 `program-data` 볼륨에 저장된다. DB나 볼륨이 정상 보존되는 한 프로세스 재시작 후 남는다. 볼륨은 백업이 아니다. Worker 최근 갱신 시각은 장시간 임베딩 동안 늦어질 수 있으며 생존을 확정하지 않는다. 오래된 heartbeat 행 자동 삭제는 아직 없다.

## 파일별 역할

- `app/storage/programs.py`, `schema.py`: 공고 저장, 기존 필드 보존, 트랜잭션·큐 스키마
- `app/job_queue/store.py`, `cli.py`: 작업 등록·선점·임대·완료·재시도·상태
- `app/document_worker/worker.py`, `__main__.py`: 작업을 읽고 기존 임베딩 코드를 사용
- `app/vector_search/embedding.py`, `indexer.py`, `store.py`: 384차원 CPU 임베딩과 벡터 저장·검색
- `app/gov24_ingestion/runtime.py`: 수집 요청을 저장·큐 등록까지만 처리
- `app/gov24_ingestion/api.py`, `web/`: 큐 상태와 재시도, 검색·LLM 테스트 화면
- `app/services/real_recommendation.py`, `app/llm_providers/local_server.py`: 검색·검증 전 LLM 설명
- `n8n/workflows/gov24_collection_preview.json`: 비활성 수집·큐 등록 워크플로
- `training/configs/qwen25_local_continued_api.yaml`: 사용자의 추가 학습 LoRA용 WSL API 설정

## WSL 적용과 DB 보존

배포 ZIP에는 `.env`, 기존 DB 볼륨, CSV, 학습 모델, 캐시가 없다. 기존 WSL 프로젝트에서 사용자가 직접 수정한 파일을 백업하고 ZIP의 변경 파일을 비교해 복사한다. 기존 `.env`, `training/runs/`, Docker 볼륨과 n8n 데이터를 삭제·초기화하지 않는다. `docker compose down -v`를 사용하지 않는다. 같은 Compose 프로젝트 경로/이름을 유지해야 기존 이름의 볼륨을 다시 사용할 수 있다. 볼륨 이름이 다르면 새 빈 DB가 열릴 수 있으니 `docker volume ls`와 Compose 프로젝트 이름을 먼저 확인한다.

기존에 활성화된 n8n 워크플로가 있으면 컨테이너 실행 중 예약이 계속 동작할 수 있다. 사용자가 n8n에서 상태를 직접 확인하고 필요한 경우 비활성화한 후 테스트한다. 코드는 워크플로를 자동 게시·활성화하지 않는다. 다음처럼 **DB·수집 API·Worker만** 먼저 실행할 수 있다(이미 실행 중인 n8n을 중지시키지는 않는다).

```bash
cd ~/DoloopAgent/welfare-agent
docker compose --profile automation up -d --build --wait program-db vector-db ingestion document-worker
docker compose --profile automation ps
```

기존 Dockerfile 이미지를 `welfare-agent-app:local`로 빌드해 수집 서비스와 Worker가 공유하며, Worker는 명령만 `python -m app.document_worker`로 다르다. DB가 준비된 후 수집 서비스가 `init`으로 DB 열과 큐 테이블을 추가한다. 마이그레이션에는 DB 사용자의 권한이 필요하다. 다운로드된 벡터 모델은 `model-cache` 볼륨에 저장되며 첫 사용 시 다운로드가 필요할 수 있다. 이 환경에서 사용자 Docker Compose 이미지 빌드는 검증하지 못했다.

기존 DB는 스키마 확장 전 백업한다. 두 DB가 별도인 만큼 백업 시점·복원·재색인을 함께 계획하고 일관된 백업을 위해 수집과 Worker 쓰기를 먼저 정지시킨다. 다음은 예시이며 사용자 WSL에서 직접 실행한다. 생성된 백업에는 사용자 데이터가 있을 수 있으므로 외부나 Git에 올리지 않는다.

```bash
umask 077
mkdir -p local-backups
worker_backup_dir="$(mktemp -d local-backups/backup-XXXXXXXX)"
docker compose exec -T program-db sh -c 'exec pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$worker_backup_dir/program.sql"
docker compose exec -T vector-db sh -c 'exec pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$worker_backup_dir/vector.sql"
```

예시 명령이 성공했는지, 파일 크기와 별도 환경에서 복원되는지 사용자가 직접 확인한다. 이 명령은 n8n 데이터 백업이 아니다. n8n 계정·워크플로 볼륨도 별도로 백업해야 한다.

## 큐 상태와 수집 테스트

- 웹: `http://localhost:3000` → 문서 처리 작업 상태. 5초 간격으로 큐 요약과 최근 20개 작업을 읽는다. 실패한 현재 버전 작업은 버튼으로 다시 대기시킬 수 있다.
- `GET /jobs/status`: DB에 보관된 대기·재시도 대기·처리 중·완료·실패·이전 버전 건너뜀 건수와 최근 작업. `POST /jobs/{id}/retry`는 사용자 수동 재시도다.
- `GET /ingestion/latest`의 최근 수집 상세는 앱 프로세스 메모리다. 앱 재시작 후 사라진다. **큐 상태와 별개**다.
- n8n 새 JSON을 별도 워크플로로 가져와 수동 실행한다. 이전 버전 워크플로는 `indexing.complete`을 기대하므로 새 비동기 응답에서 실패할 수 있다. 새 워크플로의 `queue.status=queued`는 등록 확인이지 Worker 완료가 아니다. 실제 완료·실패는 웹/큐를 확인한다. 기존 워크플로와 중복 활성화하지 말고 사용자가 직접 관리한다.
- 기존에 저장한 사업 중 큐 기록이 없는 것부터 20건씩 수동 등록:

```bash
docker compose --profile automation exec document-worker python -m app.job_queue.cli enqueue-existing --limit 20
```

- 실패한 현재 버전 작업을 번호로 재시도:

```bash
docker compose --profile automation exec document-worker python -m app.job_queue.cli retry-failed --job-id 1
```

- 벡터만 유실된 특정 사업을 재확인할 때는 `python -m app.job_queue.cli requeue-current --source-id <사업ID>`를 Worker 컨테이너에서 사용한다. 민감한 ID를 로그·공유 채팅에 올리지 않는다. 대량으로 실행하지 않는다.
- 기존 `python -m app.storage.cli index --limit 20`도 이제 직접 색인하지 않고 작업 큐에 등록한다. Worker가 켜져 있어야 벡터가 생긴다.
- 정부 API의 실제 최신성·전체 범위는 보장되지 않는다. 수집은 최대 6회 요청이며 `partial`은 일부 수집이다. 수집 성공·큐 등록과 Worker의 최종 성공은 다른 상태다.

## WSL에서 학습한 자체 LLM 연결

기존 어댑터는 삭제·수정하지 않는다. 다음 파일은 사용자가 보여준 추가 학습 어댑터 경로를 가리키도록 **별도**로 추가했다.

```text
training/configs/qwen25_local_continued_api.yaml
→ training/runs/qwen25-lora-continued-1000/
```

LlamaFactory 서버는 기본 Qwen 모델과 LoRA 어댑터 둘 다 필요하다. Qwen 가중치가 캐시에 없다면 약 3.09GB의 가중치와 추가 모델 파일을 내려받을 수 있다. 인터넷·디스크·이용 권리를 확인한다. 학습·모델 병합·외부 LLM API는 실행하지 않는다.

### 터미널 A: WSL 로컬 모델 서버

```bash
cd ~/DoloopAgent/welfare-agent
source .llama_env314/bin/activate
ls training/runs/qwen25-lora-continued-1000/adapter_model.safetensors
python -c "import torch; print('GPU 사용 가능:', torch.cuda.is_available())"
```

GPU가 `True`이고 Python 3.14의 기존 호환 파일이 있을 때만 실행한다. `env -u API_KEY`는 로컬 실험에 한해 서버 인증을 사용하지 않도록 하므로, `127.0.0.1` 외부에 서버를 공개하지 않는다.

```bash
if [ ! -f /tmp/welfare-python314-compat/sitecustomize.py ]; then
  echo '기존 Python 3.14 호환 파일을 먼저 복구하세요.'
else
  env -u API_KEY API_HOST=127.0.0.1 API_PORT=8010 API_MODEL_NAME=welfare-local \
    PYTHONPATH="/tmp/welfare-python314-compat${PYTHONPATH:+:$PYTHONPATH}" \
    llamafactory-cli api training/configs/qwen25_local_continued_api.yaml
fi
```

서버 로그에서 어댑터가 로드됐는지 직접 확인한다. `GET /v1/models`가 응답한다고 원하는 어댑터가 적용됐다는 뜻은 아니다. API 서버를 실행할 GPU나 Python 호환성은 사용자 WSL에서만 확인할 수 있다.

### 터미널 B: 같은 웹 앱을 WSL에서 직접 실행

Docker 컨테이너 안의 `127.0.0.1`은 WSL 모델 서버가 아니다. Docker Desktop의 `host.docker.internal` 및 WSL localhost 전달은 이 환경에서 검증하지 못했으므로 작동한다고 가정하지 않는다. 우선 웹 앱도 WSL에서 직접 실행해 모델 서버와 같은 `127.0.0.1`을 쓰고, 기존 Docker 앱 3000과 충돌하지 않는 3001을 사용한다. 두 앱과 Docker Worker는 같은 DB 포트에 연결된다.

```bash
cd ~/DoloopAgent/welfare-agent
source .venv/bin/activate
set -a
source .env
set +a
export MODEL_PROVIDER=local
export LOCAL_LLM_BASE_URL=http://127.0.0.1:8010/v1
export LOCAL_LLM_MODEL=welfare-local
python -m app.storage.cli init
uvicorn app.gov24_ingestion.api:app --host 127.0.0.1 --port 3001
```

`http://localhost:3001`에서 검색한 뒤 **자체 LLM 설명 요청**을 직접 선택한다. 검색 결과가 없으면 LLM을 호출하지 않고, 검색 결과가 있으면 상위 최대 3건에만 호출한다. 모델 요청에는 공고 일부와 판정 보류 상태가 전달되며 사용자 프로필 자체는 전송하지 않는다. 공고에도 민감 정보가 들어 있을 수 있다. 서버가 꺼졌거나 설정이 잘못되면 오류를 표시하며 가짜 답변으로 대체하지 않는다. 임베딩은 CPU로 동작하므로 GPU 없이도 수집·검색 경로를 사용할 수 있다.

`experimental_llm_explanation`은 **검증 전 초안**이다. 일부 문구 차단은 완전한 사실 검증이 아니고 오답 또는 정상 답변 차단이 생길 수 있다. 실제 지원 자격은 확인되지 않았으며 `unknown`으로 분리한다. 기본값 `MODEL_PROVIDER=disabled`이고 웹 테스트는 `local`만 허용한다. 검색에는 지역·취업·관심 분야를 힌트로 쓰지만 자격 필터가 아니다. 나이·소득 등의 자동 자격 비교는 미구현이다.

Ctrl+C로 각 WSL 서버를 종료할 수 있다. Docker 컨테이너를 멈출 때는 `docker compose --profile automation stop`을 사용한다. 이미 활성화된 n8n 예약 상태를 먼저 확인하며, 어느 경우에도 `down -v`를 쓰지 않는다.

## 이미지·리소스

```bash
docker image ls
docker stats --no-stream
nvidia-smi
```

`docker image ls`는 이미지, `docker stats`는 실행 중 컨테이너의 RAM/CPU이고 `nvidia-smi`는 GPU 전체 현황이다. LLM 추론 중과 전을 비교해야 한다. 이미지 크기·볼륨·RAM·VRAM은 서로 다르다. 두 DB는 같은 이미지를 공유하되 별도 볼륨을 가진다.

## Kubernetes로 옮길 때

수집 API와 문서 Worker는 별도 Deployment, n8n은 별도 Deployment, 두 PostgreSQL은 각각 StatefulSet·Service·PVC 또는 관리형 DB를 검토한다. 이 설계의 큐는 지원사업 DB 테이블이므로 **별도 Redis Pod가 없다.** Worker는 외부 요청을 받지 않으므로 보통 Service가 필요하지 않다. LLM 서버는 별도 GPU 노드의 Deployment/Service와 읽기 권한이 제한된 모델 볼륨을 검토한다. Secret·TLS, 서비스 인증, 네트워크 정책, 백업·복구·큐 적체 감시, 장시간 작업 임대 갱신 및 고가용성은 운영 전 추가해야 한다. Kubernetes 배포·선언 파일 적용은 하지 않았다.
