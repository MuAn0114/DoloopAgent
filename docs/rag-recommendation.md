# RAG 추천과 외부 LLM API 실행 안내

## 어떤 기능인가요?

n8n 또는 웹이 정부24를 수집합니다. 지원사업 원문 저장과 PostgreSQL 작업 큐 등록은 한 트랜잭션이며, 별도 Worker가 큐를 읽어 CPU 임베딩과 벡터 DB 저장을 수행합니다. 추천 요청은 LangGraph의 검색 → 조건 확인 → 외부 LLM 설명 순서로 진행됩니다. 최신 사업 내용과 벡터 해시가 다른 오래된 검색 결과는 제외합니다.

검색 결과는 자격 판정이 아닙니다. 지역·고용 상태·관심 분야는 검색 힌트이며 나이와 소득은 아직 자격 규칙으로 비교하지 않습니다. 모든 후보는 `unknown` / 추가 확인 필요입니다. 사업의 지원대상·지원내용·선정기준이 모두 없으면 LLM 호출을 건너뜁니다. 검색 결과가 없으면 LLM을 호출하지 않습니다. 호출 비용·지연을 제한하기 위해 설명 대상은 검색 결과 상위 최대 3건입니다. 일부 위험 표현 차단은 사실 검증기가 아닙니다. 공식 출처와 기준일을 확인하세요.

외부 API로 **사업명, 지원 내용, 지원대상·선정기준 일부**가 전달됩니다. 사용자 프로필과 검색어는 보내지 않습니다. 사업 원문 자체에 민감정보가 들어갈 가능성은 따로 확인하세요. 모델 설정이 없거나 API에 실패하면 화면에 오류가 표시되고 가짜 설명으로 대체하지 않습니다.

## 1. 기존 데이터와 설정 보호

기존 프로젝트에서 `git status`를 확인하고 직접 수정한 코드와 DB·n8n 데이터를 백업한 후 변경 파일을 적용하세요. `.env`, CSV, `training/runs/`, `models/`, Docker 볼륨을 덮어쓰거나 삭제하지 마세요. DB를 재생성하지 않고 같은 Compose 프로젝트 경로와 이름을 유지해야 기존 볼륨을 사용할 수 있습니다. `docker compose down -v`를 실행하지 마세요. 자동 마이그레이션은 기존 스키마를 확장하며, 먼저 DB 백업과 스키마 권한을 확인해야 합니다.

## 2. 환경변수 설정

프로젝트 루트의 기존 `.env`를 본인 컴퓨터에서 편집하세요. 파일 전체를 채팅이나 Git에 올리지 마세요. `.env`가 없는 경우에만 `.env.example`을 복사하세요.

```bash
cd ~/DoloopAgent/welfare-agent
[ -f .env ] || cp .env.example .env
```

`.env`에서 다음 값을 본인의 값으로 설정합니다. 예시의 자리표시자를 실제 값으로 바꾸고 다른 줄은 유지하세요.

```dotenv
INGESTION_SAVE_DB=true
GOV24_SERVICE_KEY=본인의_정부24_인증키
PROGRAM_DB_PASSWORD=기존_지원사업DB_비밀번호
VECTOR_DB_PASSWORD=기존_벡터DB_비밀번호
MODEL_PROVIDER=external
OPENAI_API_URL=https://api.openai.com/v1/responses
OPENAI_MODEL=사용할_모델명
OPENAI_API_KEY=본인의_외부API_키
```

`OPENAI_API_URL`은 Responses API 전체 주소입니다. 기본은 OpenAI 공식 HTTPS 주소이며, 다른 제공자는 Responses API 요청·응답을 지원하는 HTTPS 주소일 때만 동작합니다. 키와 모델명은 사용자가 제공자의 계정과 모델 접근 권한을 확인해 설정해야 합니다. 로컬 테스트 서버에 한해 loopback HTTP가 허용됩니다. 외부 유료 API 호출은 사용자 추천 요청 시 발생하고 비용이 들 수 있습니다. 외부 URL과 키를 브라우저나 워크플로 JSON에 넣지 마세요.

## 3. 서비스 실행

```bash
cd ~/DoloopAgent/welfare-agent
docker compose --profile automation up -d --build program-db vector-db ingestion document-worker
docker compose --profile automation ps
```

웹 `http://localhost:3000`의 **수집 및 검색 현황 → 자세히 보기**에서 수집, DB, Worker 상태를 확인합니다. 새 임베딩 모델 캐시가 없으면 Worker가 처음에 다운로드할 수 있습니다. 위 명령은 n8n을 새로 시작하지 않습니다. 이미 실행 중인 n8n이 있다면 기존 활성 워크플로가 예약대로 실행될 수 있습니다.

## 4. n8n 예약 설정

기존 활성 워크플로는 n8n을 켜면 예약 시간에 실행될 수 있습니다. 예약 시간과 중복 수집 여부를 고려해 다음 명령으로 직접 시작하세요.

```bash
docker compose --profile automation up -d n8n
```

`http://localhost:5678`에서 `n8n/workflows/gov24_collection_preview.json`을 가져옵니다. 워크플로는 비활성 상태이며 Asia/Seoul 오전 9시입니다. 기존에 같은 수집 워크플로가 활성화되어 있으면 중복 실행을 방지하도록 직접 비활성화하세요. 새 워크플로를 수동 실행하고 `status`, `database`, `queue`를 확인한 뒤 사용자가 직접 활성화합니다. `partial`은 일부 수집이고 큐 등록은 임베딩 완료가 아닙니다. 웹의 Worker 상태에서 실패를 확인하세요. PC 절전 또는 Docker가 꺼진 시간에는 실행되지 않으며 자동 보충은 없습니다. 실제 n8n 예약 실행은 별도 검증해야 합니다.

## 5. 추천 테스트

1. 웹의 직접 수집 또는 n8n 수동 실행으로 실제 데이터를 저장합니다. 이 수집은 페이지 상한이 있어 전체 목록이 아닙니다.
2. 웹의 **문서 처리 작업 상태**에서 완료·실패와 Worker 갱신 시각을 확인합니다.
3. 기존 DB에 있으나 큐에 등록되지 않은 사업은 필요한 만큼 다음 명령으로 등록합니다.

```bash
docker compose --profile automation exec document-worker python -m app.job_queue.cli enqueue-existing --limit 20
```

4. 웹의 **나에게 맞는 지원사업**에 질문과 필요한 정보를 입력해 실행합니다. 상위 최대 3건에 외부 LLM 설명을 요청합니다. 공식 공고 링크와 추가 확인 필요 문구를 확인하세요. 벡터 검색 테스트는 **수집 및 검색 현황 → 자세히 보기**에서 모델 없이 이용할 수 있습니다.

## 6. 오류와 종료

- 수집 실패: 웹 최근 수집 상태 및 `GOV24_SERVICE_KEY`, 정부24 서비스 상태 확인. 키를 공유하지 마세요.
- 큐 실패: 작업 상태에서 실패 건을 확인하고 현재 사업 버전의 재시도 버튼을 사용하세요. Worker 로그: `docker compose --profile automation logs --tail=100 document-worker`.
- 검색 결과 없음: 관련 사업의 DB 저장, Worker 완료, 벡터 DB 연결을 확인하세요. 완료된 큐가 있으나 벡터만 유실된 경우 `python -m app.job_queue.cli requeue-current --source-id <사업ID>`를 Worker 컨테이너에서 실행할 수 있습니다.
- 외부 LLM 오류: `MODEL_PROVIDER`, `OPENAI_API_URL`, 키 설정 여부, 모델 권한과 공급자 상태를 확인하세요. 비밀값을 출력하거나 캡처해 공유하지 마세요. 변경한 환경변수는 `docker compose --profile automation up -d --build program-db vector-db ingestion document-worker`로 컨테이너에 반영합니다.
- 종료: `docker compose --profile automation stop`. 실행 중인 컨테이너만 멈추며 볼륨을 삭제하지 않습니다.

실제 정부24와 외부 LLM, 사용자 컴퓨터의 Docker, 실제 n8n 예약은 별도로 확인해야 합니다.
