# 정부·지자체 지원사업 RAG 추천

정부24에서 수집한 사업을 PostgreSQL과 벡터 DB에 저장하고 LangGraph 검색 결과를 외부 LLM에 전달해 추천 설명을 생성하는 개발용 서비스입니다. **검색 결과는 지원사업 후보이며 신청 자격을 확정하지 않습니다.**

```text
n8n 또는 웹 → 수집 API → 지원사업 DB + 문서 작업 큐
                                ↓
                         별도 Worker → 벡터 DB
웹 → FastAPI → LangGraph → 벡터 검색 + 사업 원문 조회 → 외부 LLM API → 웹
```

큐는 지원사업 DB 안의 테이블이고 Worker는 별도 컨테이너입니다. 이 서비스의 외부 LLM 연결은 기존에 구현한 **OpenAI Responses API** 형식을 사용합니다. 모든 OpenAI 호환 Chat Completions 제공자가 같은 형식인 것은 아닙니다. 원본 검색과 설명 흐름은 [RAG·외부 API 사용법](docs/rag-recommendation.md)을 참고하세요.

- 기존 `.env`, CSV, DB 볼륨, 학습 파일과 LoRA 어댑터를 보존하세요. `docker compose down -v`는 사용하지 않습니다.
- 정부24 수집은 각 API에서 최대 2페이지, 페이지당 10건입니다. 모든 사업이나 변경사항의 수집을 보장하지 않으며 `partial`은 일부 수집입니다.
- 외부 LLM은 검색된 공고 일부를 받습니다. 사용자 프로필은 전송하지 않으며 지역·취업 상태·관심 분야는 로컬 검색 힌트입니다. 나이는 현재 자격 판정에 사용하지 않습니다.
- 생성 설명은 원문과 다를 수 있습니다. 자격은 `unknown`이며 공식 공고에서 확인해야 합니다.
- `MODEL_PROVIDER=disabled` 기본값에서는 외부 모델이 호출되지 않습니다. 추천하려면 아래 문서대로 직접 설정해야 합니다. 검색 결과가 없으면 모델을 호출하지 않습니다.
- 기존 n8n 워크플로가 활성화된 경우 컨테이너를 시작하면 기존 예약이 실행될 수 있습니다. [n8n 안내](n8n/README.md)에 따라 중복 여부를 먼저 확인하세요.

## 실행 및 중지

상세 설정과 기존 데이터 보존 방법은 [실행 안내](docs/rag-recommendation.md)를 참고하세요.

```bash
docker compose --profile automation up -d --build program-db vector-db ingestion document-worker
docker compose --profile automation ps
docker compose --profile automation stop
```

웹은 `http://localhost:3000`, n8n은 `http://localhost:5678`입니다. `docker compose stop`은 DB 볼륨을 삭제하지 않습니다.

## 테스트

```bash
python -m unittest discover -s tests -v
```

기본 테스트는 외부 API와 DB를 호출하지 않습니다. 선택적 통합 테스트는 반드시 별도 테스트 DB 두 개를 사용하세요. 실제 정부24, 외부 LLM, 사용자의 Docker·n8n 운영 환경은 별도 확인이 필요합니다.

[아키텍처 그림](docs/benefits-ai-architecture-rag-external.drawio) · [두 DB와 작업 복구](docs/two-databases.md) · [수집·Worker 상세](docs/worker-queue-local-llm.md) · [학습 자료 보존](training/README.md)
