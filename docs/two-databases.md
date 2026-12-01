# 독립된 지원사업 DB와 문서 검색 DB

## 구조와 현재 범위

```text
CSV 가져오기 ─┐                         ┌─ CLI 인덱싱 ─────────┐
n8n → 수집 API ─┴→ 지원사업 DB (PostgreSQL)               ↓
                                        문서 검색 DB (PostgreSQL + pgvector)
검색 요청 → LangGraph → 벡터 검색 → 사업 ID → 지원사업 DB 조회 → 결과
```

`compose.yaml`은 서로 독립적인 두 PostgreSQL 인스턴스, 각각 다른 포트와 영속 볼륨을 사용한다. 같은 pgvector 이미지에서 시작하지만 지원사업 DB에는 vector 확장을 활성화하지 않는다. 프로그램과 검색 DB는 외래 키나 분산 트랜잭션을 공유하지 않는다. 같은 `source_id`로 애플리케이션에서 연결한다.

- `app/storage/connection.py`: 서로 다른 DB의 환경변수와 연결.
- `app/storage/schema.py`: 버전 1 테이블 생성. 이후 스키마 변경은 별도 마이그레이션이 필요하며 기존 테이블을 자동 업그레이드하지 않는다.
- `app/storage/csv_import.py`, `programs.py`: CSV 연결, 사업 정보 중복 제거·저장.
- `app/vector_search/embedding.py`, `indexer.py`, `store.py`: 토큰 기준 분리, 실제 임베딩, 검색 DB 저장·조회.
- `app/langgraph_workflow/database_graph.py`: 문서 검색 → 사업 DB 결합·검증 → 결과 반환 분기.
- `app/gov24_ingestion/api.py`, `runtime.py`: 기존 수집 화면, DB 목록·검색 API와 선택적 수집 저장.

첨부 CSV 분석 결과: 두 파일 모두 UTF-8 계열이며 각각 10,894행이다. 두 파일의 `서비스ID`는 각각 빠진 값과 중복이 없고 양쪽 ID가 모두 일치한다. `서비스명`은 중복이 있어 키로 사용하지 않는다. `public_service.csv`는 `서비스명`, `소관기관명`, `지원대상`, `지원내용`, `신청기한`, `상세조회URL`, `수정일시` 등의 열을 포함하고, `support_conditions.csv`는 `서비스ID`와 JA 코드 열을 포함한다. 본 파일에서는 위 주요 열의 빈 값이 없었지만 실제 내용의 정확성이나 최신성을 검증한 것은 아니다. JA 코드는 원문 그대로 저장하고 의미를 해석해 자격 판정에 쓰지 않는다. CSV의 원본 수집 시각은 알 수 없어 `collected_at`은 비워두고 가져온 시각 `imported_at`을 기록한다.

CSV 원본은 첨부 파일이며 이용 조건을 별도로 확인하지 못해 배포 압축 파일에 포함하지 않는다. 직접 `data/imports/`에 넣는다. 실제 API 응답 역시 국가·지자체 전체를 대표한다고 보장하지 않는다.

## 로컬 실행

Python 3.12, Docker와 Compose가 필요하다. 다음은 개발자 본인의 컴퓨터에서 실행한다. DB 포트는 `127.0.0.1`에만 연결된다. 기존 `.env`가 있다면 덮어쓰지 말고 아래 변수만 추가한다.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp -n .env.example .env
# .env에 PROGRAM_DB_PASSWORD와 VECTOR_DB_PASSWORD를 서로 다르게 입력
# 수집 결과를 DB에 저장하려면 INGESTION_SAVE_DB=true
# 셸에서 source할 수 있도록 비밀번호는 특수문자 이스케이프에 주의
set -a
source .env
set +a

docker compose up -d --wait
python -m app.storage.cli init
mkdir -p data/imports
# 첨부한 public_service.csv, support_conditions.csv를 data/imports에 복사
python -m app.storage.cli import-csv --public data/imports/public_service.csv --conditions data/imports/support_conditions.csv
```

`init`은 두 DB에 각각 스키마를 생성한다. 두 DB가 준비되기 전에는 재시도한다. 같은 CSV를 재실행하면 변경하지 않은 데이터는 `unchanged`로 반환한다. 원본이 빠진 ID는 삭제하지 않는다. CSV와 API 간 충돌은 가장 나중에 변경된 가져오기가 우선하므로 운영 전 출처별 최신성 정책이 필요하다.

```bash
# 최초에는 소량부터. 기존에 같은 내용으로 색인된 사업은 건너뛴다.
python -m app.storage.cli index --limit 20
# 다음 실행에서 미처리·변경 사업을 이어서 20건 색인
python -m app.storage.cli index --limit 20
uvicorn app.gov24_ingestion.api:app --host 127.0.0.1 --port 3000
```

웹 주소는 `http://127.0.0.1:3000/`이다. `저장된 사업 확인`과 `벡터 검색 테스트`를 이용한다. `app.main:app`은 동일한 실제 수집·검색 앱이며 예전 가상 추천 경로는 제거되었다. 로컬 주소는 실행한 컴퓨터에서만 열린다. 이 API는 개발용으로 인증이 없으므로 공개하지 않는다.

```bash
curl -s http://127.0.0.1:3000/database/programs
curl -X POST http://127.0.0.1:3000/database/search \
  -H 'Content-Type: application/json' -d '{"query":"청년 주거 지원"}'
python -m unittest discover -s tests -v
```

`/database/search`에서 LangGraph는 실제 벡터 검색과 두 DB 결합을 실행한다. DB 조건 코드의 의미를 아직 검증하지 않았으므로 각 결과는 `unknown`이며 자격을 확정하지 않는다. 유사도는 관련도이며 자격 점수가 아니다. 점수 기준값이나 검색 품질의 정답률은 아직 검증하지 않았다. 색인하지 않은 사업은 검색되지 않고, 상위 60개 문서 조각 중 최대 10개 사업을 반환하므로 모든 관련 사업의 누락 없는 검색을 보장하지 않는다.

## 임베딩과 DB 일관성

기본 모델은 [paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)의 [Qdrant ONNX 변환 모델](https://huggingface.co/Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q)이다. 모델 카드 기준 Apache-2.0, 다국어이며 fastembed는 384차원, CPU 실행을 지원한다. 모델 파일은 대략 0.22GB로 안내되며 첫 실행에 인터넷, 다운로드 시간과 디스크 공간이 필요하다. 변환 모델 및 라이선스는 배포 시 다시 확인한다. 100토큰 조각과 15토큰 겹침으로 모델의 128토큰 입력 제한을 고려한다. 외부 임베딩 API를 호출하지 않으므로 임베딩 텍스트는 이 로컬 모델에 입력된다. 모델 파일을 다운로드하는 것은 별개의 네트워크 요청이다.

사업의 검색 텍스트가 바뀌면 해시가 달라져 다음 `index` 실행에서 재생성된다. 사업별 기존 벡터 삭제와 새 벡터 저장은 문서 DB 내부의 한 트랜잭션이다. 두 DB를 묶는 트랜잭션은 없다. 벡터 DB 실패 시 `failed`를 보고하고 명령이 실패하며, 같은 명령을 다시 실행하면 처리되지 않은 사업을 재시도한다. 색인 이후 원본이 바뀐 데이터와 원본이 삭제된 벡터는 검색 시 건너뛴다. 동시 수정 중의 모든 경합을 완전히 방지하는 운영용 동기화는 아니다. 모델 ID는 DB에 저장되나 모델 공급자가 같은 이름으로 파일을 바꾸면 자동 감지하지 못한다. 모델/차원 변경 시 스키마 마이그레이션, 기존 벡터 제거 및 전체 재색인을 계획해야 한다.

## n8n 및 실제 API

기존 수집 서비스에서 `INGESTION_SAVE_DB=true`로 명시하면 실제 API 수집 결과를 지원사업 DB에 저장한다. 테스트용 Mock은 DB에 저장하지 않는다. 수집과 DB 저장 상태는 별개로 반환하며, 이번 수집의 사업은 저장 직후 자동 색인된다. CSV 초기 전체 색인이나 복구는 CLI를 사용할 수 있다. 작업 큐나 별도 Worker는 아직 없다. API가 실패하면 Mock으로 대체하지 않는다. n8n은 `/ingestion/n8n`을 호출하지만 이 로컬 경로는 호출자를 인증하지 않는다. 실제 n8n 실행 여부는 n8n 기록으로 확인해야 한다. 정부 API, n8n 스케줄과 수집 연동의 실제 동작 여부는 별도 검증해야 한다.

정부 API의 키는 수집 서비스의 환경변수에만 설정한다. 쿼리 인증 특성상 프록시 등의 URL 로그에 키가 기록될 위험이 있으므로 운영 전 로그 정책과 인증·접근 제어를 별도로 구성해야 한다. `n8n/README.md`의 수동 가져오기 안내도 참고한다.

## 클라우드와 비용

Kubernetes에서는 두 PostgreSQL을 각각 StatefulSet, Service, PVC로 분리하는 구성을 고려한다. StatefulSet은 Pod의 안정적인 이름·저장소 연결에 유리하고 PVC는 Pod 재시작 이후에도 데이터를 남기는 데 필요하다. 비밀번호는 Secret, 민감하지 않은 주소는 ConfigMap을 사용하고 서비스 간 접근을 제한한다. PVC는 백업과 동일하지 않다. 복원 테스트, 두 DB의 백업 시점 및 재색인 계획이 필요하다. 실제 클러스터 구성·배포, TLS, DB 복제 및 운영용 인증은 이 프로젝트에서 수행하지 않았다.

PostgreSQL과 pgvector 자체는 오픈소스이며 로컬에서 시작할 수 있다. 클라우드에서는 DB 두 개에 필요한 컴퓨팅, 저장 공간, 백업, 네트워크, 복제에 따라 비용이 발생할 수 있다. 관리형 DB는 패치·백업 등을 제공할 수 있지만 제공자와 요금제에 따라 조건이 달라 확인이 필요하다.

## 이번 검증 기록

로컬 테스트에서 PostgreSQL 16 인스턴스 두 개를 독립 실행했다. 테스트 환경의 디스크 제한으로 배포용 Compose의 기본 이미지 대신, 지원사업 DB는 `postgres:16-alpine`, 검색 DB는 PostgreSQL 16 Alpine에 pgvector 0.8.1을 임시 빌드한 이미지를 사용했다. 따라서 `compose.yaml`의 문법은 확인했지만 그 기본 이미지 조합의 실행 자체는 검증하지 않았다.

첨부 CSV 10,894건을 가져왔고 재가져오기 시 10,894건 모두 변경 없음으로 확인했다. 실제 임베딩 모델로 소량 색인한 뒤 LangGraph 및 FastAPI 검색, 두 DB 재시작 후 데이터 보존을 확인했다. 이 소량 색인은 전체 검색 품질이나 정책 자격 판정을 검증한 것이 아니다. `RUN_DB_INTEGRATION=1 python -m unittest discover -s tests -v`는 실행 가능한 두 테스트 DB에 가상 데이터를 쓰고 해당 테스트 데이터를 정리한다. 정부 API 인증 호출, 실제 n8n 실행, 정기 수집 및 클라우드 배포는 검증하지 않았다.
