> **현재 큐와 Worker 사용법은 [Worker·큐 문서](worker-queue-local-llm.md)를 우선하세요.** 색인은 별도 Worker가 처리하며 이 문서의 DB 명령은 기존 데이터를 덮어쓸 수 있으므로 주의합니다.

# 실제 지원사업 검색과 실험 모델 연결

이 기능은 개발·검수용입니다. 자격 조건 판정이나 실제 신청 가능 여부를 제공하지 않습니다. 새 사용자 입력은 별도로 저장하지 않지만, 실행 환경의 접속 기록·서버 보안은 운영 전에 검토해야 합니다.

## 구현된 흐름

```text
CSV 또는 정부24 API → 사업 DB (원문과 확인되지 않은 JA 원본)
                  → 영속 작업 큐 → 별도 Worker가 임베딩 → 벡터 DB
사용자 요청 → FastAPI POST /database/recommend → LangGraph
    → 의미 검색 → 사업 DB의 최신 원문 조회 → 조건 확인 보류
    → 선택: 실험용 LLM이 설명 초안 생성 → 원문·출처·상태 반환
```

CSV의 `서비스ID`로 두 파일을 연결합니다. 기존 필드 외에 사업 목적, 선정 기준, 신청 방법, 분야, 접수 기관, 등록일시를 `programs.source_fields`에 보관합니다. 정부24 API 수집 시에도 공식 Swagger에 명시된 해당 목록·상세 필드를 수집할 수 있으면 보존합니다. 부분 응답에서 빠진 추가 필드는 기존 DB 값으로 남깁니다. 단, 기존 값을 유지한 경우 해당 값이 최신이라는 보장은 없습니다. CSV에는 수집 시각이 없어 `collected_at`은 null로 두며 `imported_at`은 DB에 저장된 시각입니다. 출처 링크의 공식 여부나 대상 조건의 최신성은 자동으로 보증하지 않습니다.

색인 문서에는 사업명·기관·지원 대상·지원 내용과 가능한 사업 목적·선정 기준·분야가 포함됩니다. `source_id`와 원문 내용 해시로 벡터를 사업에 연결합니다. 사업 DB 내용이 바뀌고 벡터가 아직 갱신되지 않았다면 그 오래된 벡터는 검색 결과에서 제외합니다. 선택한 임베딩 모델이 바뀌지 않았어도 검색 텍스트가 바뀐 사업은 재색인해야 합니다.

지역·취업 상태·관심 분야는 로컬 임베딩 검색의 힌트로만 활용하며, 나이·소득은 자격 판정에 사용하지 않습니다. 어느 입력도 충족 여부를 결정하지 않습니다. JA 값, 나이 경계, 지역 및 소득 조건, 신청 기간, 예외와 기준일을 검증할 규칙이 아직 없으므로 모든 결과는 `unknown`입니다. 프로필의 미입력 목록은 참고용이며 그것이 각 사업의 필수 항목이라는 뜻이 아닙니다. 벡터 검색은 관련도를 보여줄 뿐이고 검색 결과가 모든 관련 사업을 포함한다고 보장하지 않습니다.

`include_explanations=true`는 상위 최대 세 사업에만 모델을 호출하며 결과가 없으면 호출하지 않습니다. 기본값은 false입니다. 서버에 전달하는 것은 사업명·지원 대상 원문·선정 기준 원문·지원 내용·신청 기한·출처·`unknown` 상태이며 사용자 프로필은 전달하지 않습니다. 다만 공고 원문에도 개인 정보가 있을 수 있습니다. `MODEL_PROVIDER=external`을 따로 설정하면 선택한 외부 API로 이 정보가 전송되므로 사용자가 동의하고 범위를 검토해야 합니다. 기본값 `disabled`에서는 어느 LLM도 호출하지 않습니다.

모델 답변은 `experimental_llm_explanation` 필드에 **검증 전 초안**으로 분리합니다. 일부 자격 확정 문구와 최근 확인한 대상 정보 충돌 문구를 차단하지만 단순 문구 검사로 모든 환각·오답을 막지 못하고 정상 답변도 차단할 수 있습니다. `blocked`면 안전한 안내만 돌려주며 `unverified`도 정확성을 검증한 뜻이 아닙니다. 자격 결과는 모델의 답변에 영향을 받지 않습니다. 인간 검수 없이 실서비스에 사용하지 마세요.

## 변경 파일

- `app/storage/csv_import.py`, `programs.py`, `schema.py`: CSV 매핑, 저장 및 비파괴 스키마 확장
- `app/gov24_ingestion/normalize.py`, `runtime.py`: API 원문 수집과 부분 데이터 보존
- `app/vector_search/indexer.py`: 검색 문서와 변경된 문서 색인
- `app/langgraph_workflow/database_graph.py`: 기존 벡터 검색 및 원문 결합
- `app/services/real_recommendation.py`: 새 추천 흐름과 판정 보류
- `app/services/explanation_guard.py`: 일부 위험 표현 차단 (완전한 사실 검증 아님)
- `app/gov24_ingestion/api.py`, `web/`: 로컬 API와 테스트 화면
- `app/llm_providers/local_server.py`: OpenAI 호환 추론 서버 요청
- `training/configs/qwen25_local_continued_api.yaml`: 사용자가 추가 학습한 어댑터를 불러오는 LlamaFactory 서버 예시

## WSL에 변경 반영하기

이 작업 환경은 사용자 WSL과 분리되어 있으며 학습 결과를 포함하지 않습니다. 제공된 업데이트 ZIP은 `.env`, CSV, DB 볼륨, 학습 결과, 모델 캐시·체크포인트를 포함하지 않습니다. ZIP에 포함된 **코드 파일은 기존 파일을 덮어쓰므로** 사용자 WSL에서 직접 수정한 내용이 있다면 먼저 백업·비교하세요. `training/runs/qwen25-lora-continued-1000/`의 기존 LoRA 어댑터와 `.llama_env314`는 삭제하지 마세요. Git 커밋·푸시는 하지 않습니다.

현재 Docker 설정을 사용한다면 변경된 코드가 이미지에 자동으로 반영되지 않습니다. 필요할 때만 프로젝트 폴더에서 `docker compose --profile automation up -d --build --wait`로 새 이미지를 만들고, 기존 n8n 활성화 상태를 유지할지 먼저 확인하세요. 이 명령은 기존 컨테이너를 재생성할 수 있습니다. DB 볼륨을 삭제하는 `down -v`는 실행하지 마세요. 애플리케이션 시작 시 스키마에 열을 추가하며 기존 데이터를 지우지 않습니다. 스키마 변경에는 DB 사용자 권한이 필요하고 백업을 권장합니다.

## DB·벡터 반영 주의

추가한 CSV 필드를 기존 사업에도 채우려면 해당 데이터를 다시 가져와야 합니다. **기존 `import-csv`는 같은 ID의 기존 DB 값을 CSV 값으로 갱신합니다.** 오래된 CSV를 사용하면 최신 API 값이 되돌아갈 수 있으므로 먼저 백업하고 CSV 시점·DB 내용을 비교하세요. 아래 전체 CSV 가져오기 예시는 기존 사용자 DB가 아닌 **빈 테스트 DB**에서만 사용합니다.

```bash
python -m app.storage.cli init
python -m app.storage.cli import-csv --public data/imports/public_service.csv --conditions data/imports/support_conditions.csv
python -m app.storage.cli index --limit 20
```

`index --limit 20`은 최대 20건을 큐에 등록하며, 별도 Worker가 이후 색인합니다. 모든 사업을 즉시 색인하지 않으며 범위를 늘리기 전 시간·리소스를 확인하세요. 이미 같은 내용이 색인된 문서는 Worker가 건너뜁니다. 기존 n8n 스케줄은 기존처럼 API별 최대 2페이지, 최대 20개 사업만 수집하고 색인하는 시험용 구성입니다. 전국의 모든 신규·수정 공고 수집을 보장하지 않습니다. API 누락만으로 기존 사업을 자동 삭제하지도 않습니다.

## 기본 실행: LLM 없이 실제 후보 확인

기존 FastAPI 실행 환경에 `requirements.txt`의 의존성과 두 DB가 준비되어 있어야 합니다. DB 비밀번호는 사용자 자신의 실행 환경에서만 설정하세요. `init`은 두 DB 스키마를 확인하고 필요한 열을 추가합니다.

```bash
cd ~/DoloopAgent/welfare-agent
source .venv/bin/activate
# 직접 작성한 .env의 값을 현재 프로세스에만 적용한다. 파일 내용은 출력하지 않는다.
set -a
source .env
set +a
python -m app.storage.cli init
uvicorn app.gov24_ingestion.api:app --host 127.0.0.1 --port 3001
```

포트 3001을 사용하므로 기존 Docker 수집 화면 3000과 구분됩니다. `http://localhost:3001`의 **사업 추천 흐름 테스트**를 사용하세요. 선택 입력은 예시 데이터로 시험하며, LLM 체크박스를 선택하지 않으면 서버에 모델이 없어도 검색이 동작합니다. 현재 API는 검색어와 조건을 반환값에 원문으로 다시 넣지 않으며 프로필을 별도 저장하지 않습니다.

```bash
curl -s http://127.0.0.1:3001/database/recommend \
  -H 'Content-Type: application/json' \
  -d '{"query":"주거 지원", "profile":{"age":25,"region":"서울","interests":["주거"]}}'
```

결과의 `program`에 DB 원문·출처, `eligibility.status`에 `unknown`이 나옵니다. `source_fields`에 원문을 추가한 행이 색인되지 않았다면 후보가 나오지 않을 수 있습니다. 같은 사업이 벡터 DB에 없는 경우도 먼저 색인해야 합니다.

## 사용자 WSL에서 학습한 어댑터로 모델 서버를 별도 실행

다음은 기존에 사용자가 학습한 어댑터 `training/runs/qwen25-lora-continued-1000/`와 GPU, LlamaFactory 0.9.4가 WSL에 있는 경우를 위한 예시입니다. **이 작업 환경에서는 실제 모델 서버 또는 WSL GPU를 검증하지 못했습니다.** 아래 명령은 사용자 컴퓨터에서 직접 실행해야 합니다. Python 3.14 호환 패치 파일이 `/tmp/welfare-python314-compat`에 남아 있어야 합니다. 없으면 이전에 안내한 방법으로 다시 만들어야 합니다.

터미널 A에서 로컬 추론 서버 실행 (기존 API_KEY 환경변수가 서버에 우연히 적용되지 않도록 해제; 127.0.0.1의 개발용 서버로만 사용):

```bash
cd ~/DoloopAgent/welfare-agent
source .llama_env314/bin/activate
env -u API_KEY API_HOST=127.0.0.1 API_PORT=8010 API_MODEL_NAME=welfare-local \
  PYTHONPATH="/tmp/welfare-python314-compat${PYTHONPATH:+:$PYTHONPATH}" \
  llamafactory-cli api training/configs/qwen25_local_continued_api.yaml
```

새 터미널 B에서 기존 FastAPI 앱을 직접 실행합니다. 기존 `.env` 값은 출력하지 않습니다. **기존 Docker 서비스 3000은 이 WSL 추론 서버의 127.0.0.1에 자동으로 접근하지 못하므로**, 이 예시는 WSL에서 앱을 포트 3001로 직접 실행합니다.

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

브라우저에서 `http://localhost:3001`을 열고 실험용 LLM 설명을 선택한 경우에만 추론 서버가 호출됩니다. 다른 터미널이나 컨테이너에 프로세스 환경변수는 자동 적용되지 않습니다. 서버가 준비되지 않거나 설정이 빠지면 오류를 반환하고 가짜 답으로 대체하지 않습니다. 테스트 후 서버들은 각각의 터미널에서 Ctrl+C로 종료합니다.

로컬 모델 서버는 인증을 끈 실험 설정이므로 외부 네트워크에 공개하지 마세요. Docker·Kubernetes 배포에서는 인증, 네트워크 제한, GPU와 볼륨, 모델 접근을 별도 설계해야 하며 아직 구현·검증하지 않았습니다.
