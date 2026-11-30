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
  agent/graph.py             LangGraph 노드·빈 결과 분기
  ai/models.py               모델 인터페이스·Mock·OpenAI API 구현
  graph.py, llm.py           이전 경로 호환용 진입점
 data/programs.json          실제 사업이 아닌 가상 데이터
 tests/test_api.py           조건·LangGraph·HTTP·설정 테스트
 k8s/app.yaml                Mock 설정 및 배포 예시 (미배포)
 infra/terraform/            공급자 미정 자리 표시자 (미적용)
 .github/workflows/ci.yml    검사·테스트 예시 (미실행)
 docs/                      아키텍처 자료
```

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

`.env`는 Git 및 Docker 빌드 컨텍스트에서 제외합니다. 환경변수를 관리하는 다른 안전한 방법도 사용할 수 있습니다. 입력하는 값의 셸 문법에 주의하고 신뢰하지 않는 `.env`를 `source`하지 마세요.

- `MODEL_PROVIDER=mock`: 기본값. 키 없이 고정 테스트 설명을 반환합니다.
- `MODEL_PROVIDER=external`: 예시 제공자 OpenAI의 **Responses API**를 사용합니다. `OPENAI_API_KEY`와 계정에서 사용 가능한 `OPENAI_MODEL`을 반드시 지정해야 합니다. 미설정 시 서버 시작에 실패하며 API를 호출하지 않습니다. 제공자 미정 상태에서 선택한 교체 가능한 예시 구현입니다.
- `MODEL_PROVIDER=local`: 자체 모델 서버는 아직 구현되지 않아 시작 시 명확한 오류를 반환합니다. 추후 `ExplanationModel` 구현체와 `build_model`에 연결합니다.

외부 모델이 선택된 상태에서 후보가 있는 추천 요청을 보내면 OpenAI에 사업명과 규칙 비교 결과 및 확인 필요 항목을 전송합니다. 원본 사용자 프로필 전체는 보내지 않지만, 비교 결과로 일부 정보가 유추될 수 있으므로 실제 개인정보를 사용하기 전에 동의·전송 범위를 별도로 검토해야 합니다. 호출 시 모델과 사용량에 따른 요금이 발생할 수 있습니다. [OpenAI Responses API 안내](https://platform.openai.com/overview)와 [요금](https://platform.openai.com/pricing/)을 확인하세요. API 응답은 오류 시 상세 내용이나 키를 노출하지 않고 502로 처리합니다. 자동 Mock 전환은 하지 않습니다.

외부 API의 생성 문장은 신뢰할 수 없는 보조 설명입니다. 원본 데이터 검증, 프롬프트 주입 방어, 정책별 정답 평가 및 유해·허위 설명 검토가 완료되기 전 실제 자격 안내에 사용하지 마세요. 구현 테스트는 `httpx.MockTransport`로 요청을 가로채므로 외부 API를 호출하지 않습니다.

## n8n 연동 계획

현재 구현된 `POST /recommend`에 위 JSON을 보내면 `notice`, `model`, `recommendations`를 받습니다. 향후 같은 Kubernetes 네임스페이스의 n8n HTTP Request 노드가 `http://welfare-agent/recommend`로 요청할 수 있습니다. 사용자 기반 추천 호출 예시이며 **신규 공고 수집용 API는 아닙니다**.

매일 09:00 Asia/Seoul 수집은 추후 Schedule Trigger → 정부 API 조회 → 신규/변경 확인 → 전용 수집 서비스/저장소로 연결합니다. 현재 스케줄과 수집·갱신 API는 없습니다. 구체적인 수집 데이터는 [행정안전부 공공서비스 혜택 정보](https://www.data.go.kr/data/15113968/openapi.do)의 접근 조건과 필드를 확인해 연동합니다. 한 출처가 모든 사업을 포함한다고 가정하지 않습니다.

## 향후 배포 및 검증

- `Dockerfile`: Mock 앱용 이미지 정의. `docker build -t welfare-agent:local-test .`는 로컬 이미지 빌드이며 베이스 이미지·패키지 다운로드가 필요합니다. 컨테이너 실행·클라우드 배포는 하지 않습니다.
- `k8s/app.yaml`: `MODEL_PROVIDER=mock` ConfigMap, Deployment와 ClusterIP Service 예시. 외부 모델을 사용할 때는 Kubernetes Secret 등으로 키를 주입하고 접근 권한을 제한해야 합니다. 실제 배포 전 이미지 레지스트리, 인증, 네트워크 및 Secret 관리를 준비해야 합니다.
- `infra/terraform/environments/dev/main.tf`: 제공자가 정해지기 전의 빈 설정. `terraform fmt -check`, 초기화 후 `terraform validate`는 코드 검증이고 `terraform apply`는 실제 인프라 변경입니다. 원격 state 암호화·접근 제한·잠금과 CI 인증은 공급자 선택 후 설계합니다.
- `.github/workflows/ci.yml`: 저장소 루트 기준 검사·단위 테스트만 정의합니다. GitHub Actions에서 수동 실행할 때만 동작하며, push 시 자동으로 실행되지 않습니다. 이미지 푸시, Terraform 적용, CD는 없습니다.

## 향후 개발 및 평가

1. 공공 API 접근·데이터 권한을 확인하고 수집 데이터를 원본과 함께 정규화합니다.
2. 매일 09:00 수집과 중복·변경 감지, 저장, 실패 재처리를 구현합니다.
3. 명확한 필터·키워드 검색을 우선 구축하고 필요성이 확인되면 벡터 검색을 추가합니다.
4. 실제 공고별 기준일·예외·소득 등 조건과 출처를 표현하고 평가셋을 만듭니다.
5. 검색 재현율, 조건 일치 오판, 불확실 조건 처리, 출처 정확도와 최신성을 평가합니다.
6. 운영 환경에서는 입력 최소화, 저장 기간, 암호화, 권한과 모델 전송 정책을 결정합니다.
