# 정부·지자체 지원사업 수집 및 검색

정부24 공공서비스를 수집해 두 PostgreSQL에 사업 원문과 검색 벡터를 저장하고, LangGraph와 선택적 로컬 LLM을 시험하는 개발용 프로젝트입니다. **신청 자격은 확정하지 않습니다.**

```text
n8n 또는 웹 → 수집·정규화 API
     → 지원사업 DB에 원문 + 문서 작업 큐를 한 트랜잭션으로 저장
     → 별도 문서 Worker → CPU 임베딩 → 벡터 DB
     → FastAPI + LangGraph 검색 → 선택적 로컬 LLM 설명 → 웹
```

큐는 Redis가 아니라 지원사업 PostgreSQL의 테이블이며, 문서 Worker는 별도 컨테이너입니다. 같은 앱 이미지를 사용하지만 실행 명령이 다릅니다. 추가 학습된 로컬 LLM은 별도의 WSL 추론 서버로 시험하며 현재 프로젝트에 모델 파일은 포함하지 않습니다.

## 우선 읽기

[Worker·큐·WSL 모델 실행 방법](docs/worker-queue-local-llm.md)에 기존 DB 보존·백업, n8n 수동 실행, 상태 확인, Worker 복구, 사용자 WSL 어댑터 연결, 실행과 중지 명령이 있습니다. **기존 `.env`, DB 볼륨, n8n 데이터, 학습 모델을 지우지 마세요.** `docker compose down -v`는 사용하지 않습니다.

기존 n8n이 활성화되어 있으면 컨테이너가 실행되는 동안 예약이 계속 동작할 수 있으니 사용자가 직접 확인하세요. 변경된 워크플로는 비활성 상태로 제공되며 가져온 후 수동 테스트가 필요합니다. 이 프로젝트는 API별 최대 2페이지, 각 10건만 조회하므로 모든 정부·지자체 신규 공고를 보장하지 않습니다.

기존 CSV 가져오기는 사업 DB의 같은 ID를 CSV 값으로 갱신할 수 있고, 자동으로 큐에 등록하지 않습니다. 최신성·DB 백업을 확인하세요. 사용자 요청으로 일부 사업을 큐에 넣는 방법은 위 문서에 있습니다. 기존 `python -m app.storage.cli index --limit 20`은 이제 Worker 큐 등록 명령입니다.

- 웹/API `http://localhost:3000`: Compose 수집·검색 웹 (LLM 기본 비활성)
- 웹/API `http://localhost:3001`: 사용자 WSL에서 별도로 띄운 로컬 모델 테스트 앱 예시
- n8n `http://localhost:5678`: 사용자가 수동 실행·활성화
- `GET /jobs/status`: 지원사업 DB에 영속된 작업 요약. 수집 최근 결과는 별개 메모리임
- `POST /database/recommend`: 관련 사업 검색과 판정 보류; 선택 시 로컬 모델 초안

`/database/search` 및 기존 웹도 유지됩니다. 웹 모델 테스트는 `MODEL_PROVIDER=local`일 때만 호출하며, 결과는 검증 전 초안입니다. 입력 프로필을 저장하지 않지만 공고 일부가 설정된 모델 서버로 전송됩니다. 모델이 신청 자격을 확정하지 않도록 안내와 일부 문구 차단을 적용해도 완전한 사실 검증이 되지 않습니다. age·region 등 실제 조건 판정은 미구현입니다.

[검색과 원문 구조](docs/rag-recommendation.md), [두 DB](docs/two-databases.md), [n8n](n8n/README.md), [모델 학습](training/README.md)을 참고하세요. 실제 API 인증 호출, 사용자 WSL의 RTX 4080·LoRA 서버, n8n 실행과 실제 클라우드/Kubernetes 배포는 이 작업 환경에서 검증하지 않았습니다.

## 테스트

```bash
python -m unittest discover -s tests -v
```

기본 테스트는 외부 API나 DB 없이 실행되며 테스트용 가상 입력만 사용합니다. 별도 테스트 DB 두 개와 임베딩 캐시가 있으면 `RUN_DB_INTEGRATION=1 RUN_REAL_EMBEDDING=1`로 통합 테스트를 활성화할 수 있습니다. 테스트 DB는 실제 사용자 DB와 분리해야 합니다.
