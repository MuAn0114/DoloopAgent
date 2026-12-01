# 정부·지자체 지원사업 추천 에이전트 — Mock MVP

가상 JSON 지원사업을 조회하고 조건을 비교하는 FastAPI + LangGraph 예제입니다. 반환하는 조건 일치는 **가상 데이터의 확인된 조건**에 대한 결과이며 실제 신청 자격을 확정하지 않습니다. 서비스는 모의 자료만 제공하며 실제 사업을 찾지 않습니다.

## 현재 흐름

```mermaid
flowchart LR
    A[사용자 또는 n8n] -->|POST /recommend| B[FastAPI]
    B --> C[LangGraph: 관심 분야 검색]
    C -->|후보 있음| D[규칙 기반 자격 비교]
    D --> E[Mock 또는 OpenAI 설명 모델]
    E --> F[조건 결과 · 확인 필요 사항]
    C -->|후보 없음| G[빈 목록 반환]
    F --> B
    H[(가상 JSON)] --> C
```

요청의 관심 분야가 비어 있으면 전체를, 있으면 분야가 정확히 일치하는 가상 사업만 반환합니다. 검색 결과가 없으면 모델을 호출하지 않습니다. `match`, `mismatch`, `unknown`은 각각 확인된 조건 일치, 확인된 조건 불일치, 추가 확인 필요입니다. 하나라도 불일치하면 `mismatch`, 불일치 없이 불명확한 조건이 있으면 `unknown`입니다.

연령 기준일, 시군구 포함관계, 취업상태 정의의 차이, 소득 산정, 기간 만료, 예외·중복사업 등 실제 자격 규칙은 미구현입니다. 가상 JSON의 출처와 수집 시각은 null로 명시합니다. 모델이 생성한 설명은 부정확할 수 있으며 구조화된 비교 결과를 바꾸지 않습니다.

## 폴더와 책임

```text
app/
  main.py                    FastAPI 앱 생성 및 오류 응답
  models.py                  API 프로필·요청·응답 모델
  config.py, errors.py       설정과 공통 오류
  domain/program.py          지원사업 데이터 모델
  repositories/programs.py   저장소 인터페이스와 JSON 구현
  services/eligibility.py   가상 조건 비교
  services/recommendation.py 비교 결과를 응답 데이터로 조립
  langgraph_workflow/graph.py LangGraph 노드·빈 결과 분기
  llm_providers/providers.py 모델 인터페이스·Mock·OpenAI API 구현
  graph.py, llm.py           이전 경로 호환용 진입점
 data/programs.json          실제 사업이 아닌 가상 데이터
 n8n/README.md               n8n 수집 워크플로 연동 계획 (미구현)
 tests/test_api.py           조건·LangGraph·HTTP·설정 테스트
 docs/                      Draw.io 아키텍처 자료
```

`langgraph_workflow`는 추천 작업의 실행 순서와 분기를 관리하고, `llm_providers`는 Mock과 외부 LLM 호출을 담당합니다. `n8n` 폴더에는 정기 수집 워크플로 계획만 있으며 실제 워크플로는 아직 구현되지 않았습니다. `app/graph.py`와 `app/llm.py`는 리팩터링 이전 경로로 불러오는 코드를 위한 호환용 파일입니다.

## 로컬 실행: Mock 모드

Python 3.12 권장. 패키지 설치에 네트워크가 필요하며 클라우드나 클러스터를 생성하지 않습니다.

```bash
cd DoloopAgent
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

다른 터미널에서 가상의 정보로 요청합니다.

```bash
curl -X POST http://127.0.0.1:8000/recommend \
  -H 'Content-Type: application/json' \
  -d '{"profile":{"age":25,"region":"서울특별시","employment":"구직중","interests":["주거","교육"]}}'
```

`http://127.0.0.1:8000/docs`에서 API 문서를, `/healthz`에서 준비 상태를 확인할 수 있습니다. 프로필은 데이터베이스에 저장하지 않습니다.

### 요청에서 응답까지

1. `app/main.py`: FastAPI가 요청을 검증하고 프로필을 그래프에 전달합니다.
2. `app/langgraph_workflow/graph.py`: `search`가 JSON 저장소에서 사업을 검색합니다. 후보가 없으면 `empty`로 분기해 모델 호출 없이 종료합니다.
3. `compare`는 `RecommendationService`와 `EligibilityEvaluator`를 통해 사용자와 사업의 가상 조건을 비교합니다.
4. `explain`은 모델이 생성한 설명만 결과에 추가합니다. 기본 `MockModel`은 고정된 테스트 문장을 반환합니다.
5. FastAPI가 안내 문구와 결과를 반환합니다. 규칙 비교 결과는 모델 설명과 별도로 유지됩니다.

위 요청에서 주거 사업의 응답 항목은 다음과 같은 형태입니다. 아래는 항목 구조를 설명하는 예시이며, 가상 자료라 URL과 수집 시각은 없습니다.

```json
{
  "id": "sample-001",
  "title": "가상 청년 주거 지원",
  "status": "unknown",
  "reasons": [
    {"field": "age", "status": "match", "reason": "가상 연령 조건 19~34세와 비교했습니다."},
    {"field": "region", "status": "match", "reason": "가상 지역 조건을 정확히 비교했습니다."},
    {"field": "employment", "status": "match", "reason": "가상 공고에서 취업 상태 조건이 없다고 명시했습니다."},
    {"field": "income_band", "status": "unknown", "reason": "공고의 소득 조건이 불명확합니다."}
  ],
  "benefit": "가상 주거비 지원",
  "apply_period": "확인 필요",
  "source_url": null,
  "collected_at": null,
  "updated_at": null,
  "freshness": "확인 불가: 가상 데이터",
  "missing_information": ["income_band"],
  "explanation": "가상 데이터와 규칙을 이용한 테스트 결과입니다. 실제 신청 자격은 공식 공고를 확인하세요."
}
```

실제 응답은 이 항목들을 `notice`, `model`, `recommendations`로 감쌉니다. 관심 분야에 맞는 사업이 없으면 `recommendations`는 빈 배열이고 `notice`에 안내가 표시됩니다.

## 모델 선택과 외부 API

설정은 환경변수로 읽으며 `.env` 파일을 자동으로 읽지 않습니다. 예시 파일을 복사해 **본인 환경에서만** 설정하고, 셸에서 직접 불러올 수 있습니다.

```bash
cp .env.example .env
# .env에서 MODEL_PROVIDER, OPENAI_API_KEY, OPENAI_MODEL을 설정
set -a
source .env
set +a
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`.env`는 Git에서 제외합니다. 환경변수를 관리하는 다른 안전한 방법도 사용할 수 있습니다. 입력하는 값의 셸 문법에 주의하고 신뢰하지 않는 `.env`를 `source`하지 마세요.

- `MODEL_PROVIDER=mock`: 기본값. 키 없이 고정 테스트 설명을 반환합니다.
- `MODEL_PROVIDER=external`: 예시 제공자 OpenAI의 **Responses API**를 사용합니다. `OPENAI_API_KEY`와 계정에서 사용 가능한 `OPENAI_MODEL`을 반드시 지정해야 합니다. 미설정 시 서버 시작에 실패하며 API를 호출하지 않습니다. 제공자 미정 상태에서 선택한 교체 가능한 예시 구현입니다.
- `MODEL_PROVIDER=local`: 자체 모델 서버는 아직 구현되지 않아 시작 시 명확한 오류를 반환합니다. 추후 `ExplanationModel` 구현체와 `build_model`에 연결합니다.

외부 모델이 선택된 상태에서 후보가 있는 추천 요청을 보내면 OpenAI에 사업명과 규칙 비교 결과 및 확인 필요 항목을 전송합니다. 원본 사용자 프로필 전체는 보내지 않지만, 비교 결과로 일부 정보가 유추될 수 있으므로 실제 개인정보를 사용하기 전에 동의·전송 범위를 별도로 검토해야 합니다. 호출 시 모델과 사용량에 따른 요금이 발생할 수 있습니다. [OpenAI Responses API 안내](https://platform.openai.com/overview)와 [요금](https://platform.openai.com/pricing/)을 확인하세요. API 응답은 오류 시 상세 내용이나 키를 노출하지 않고 502로 처리합니다. 자동 Mock 전환은 하지 않습니다.

외부 API의 생성 문장은 신뢰할 수 없는 보조 설명입니다. 원본 데이터 검증, 프롬프트 주입 방어, 정책별 정답 평가 및 유해·허위 설명 검토가 완료되기 전 실제 자격 안내에 사용하지 마세요. 구현 테스트는 `httpx.MockTransport`로 요청을 가로채므로 외부 API를 호출하지 않습니다.

## n8n 연동 계획

현재 구현된 `POST /recommend`에 위 JSON을 보내면 `notice`, `model`, `recommendations`를 받습니다. 향후 n8n HTTP Request 노드에서 애플리케이션에 접근 가능한 주소로 요청할 수 있습니다. 사용자 기반 추천 호출 예시이며 **신규 공고 수집용 API는 아닙니다**.

매일 09:00 Asia/Seoul 수집은 추후 Schedule Trigger → 정부 API 조회 → 신규/변경 확인 → 전용 수집 서비스/저장소로 연결합니다. 현재 스케줄과 수집·갱신 API는 없습니다. 구체적인 수집 데이터는 [행정안전부 공공서비스 혜택 정보](https://www.data.go.kr/data/15113968/openapi.do)의 접근 조건과 필드를 확인해 연동합니다. 한 출처가 모든 사업을 포함한다고 가정하지 않습니다.

## 아키텍처

[Draw.io 아키텍처 파일](docs/benefits-ai-architecture-v2.drawio)을 diagrams.net에서 열어 편집할 수 있습니다. 공고 수집과 사용자 추천을 논리적인 영역으로 나눴습니다. 그림의 n8n 수집, 지원사업 DB, 벡터 검색, 자체 모델 서버 및 사용자 화면은 아직 구현하지 않았습니다. 외부 LLM 연동 코드는 있지만 실제 API 호출은 검증하지 않았습니다.

## 향후 개발 및 평가

| 목표 구성 요소 | 현재 상태와 연결 위치 |
| --- | --- |
| 1. FastAPI + LangGraph | Mock 추천 경로 구현. `app/main.py`, `app/langgraph_workflow/` |
| 2. n8n | 미구현. `n8n/README.md`의 09:00 Asia/Seoul 수집 흐름 참고 |
| 3. 공고 처리 서비스 | 미구현. 원본별 정규화·검증·신규/변경 확인 및 저장 기능을 별도로 추가 |
| 4. PostgreSQL + pgvector | 미구현. `ProgramRepository`의 DB 구현으로 JSON 저장소를 교체하고 검색 인터페이스를 추가 |
| 5. 외부 LLM | `OpenAIModel` 호출 코드와 가짜 전송 테스트 구현. 실제 API 호출 미검증 |
| 6. 문서 처리 Worker | 미구현. 저장된 신규·수정 공고에 대해 문서 분리와 임베딩을 수행 |
| 7. 작업 큐 | 미구현. 공고 처리 서비스와 Worker 사이에 작업 전달·재처리 추가 |
| 8. 자체 LLM 서버 | 미구현. `ExplanationModel` 구현체와 `build_model`에서 연결 |

권장 순서는 ① 공공 API의 접근·이용 조건 확인 ② 수집·정규화와 PostgreSQL 저장 ③ n8n 정기 실행 ④ 검색·외부 모델 평가 ⑤ 작업 큐와 문서 처리 Worker·벡터 검색 ⑥ 자체 모델 서버 연결입니다. 수집과 Worker는 중복 실행·실패 재처리 및 최신 공고의 출처 관리를 고려해야 합니다. 검색 재현율, 조건 오판, 불확실 조건 처리, 출처 정확도를 사람이 검수한 평가셋으로 확인합니다. 실제 개인정보를 사용하기 전에는 수집·보관·모델 전송 정책도 결정해야 합니다.
