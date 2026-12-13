# 두 DB를 Azure Database for PostgreSQL로 옮기기

지원사업 DB와 벡터 DB를 **Azure Database for PostgreSQL 유연한 서버 2대**로 나눠 운영합니다. 코드는 DB별 폴더로 나뉘어 있어 환경변수만 바꾸면 됩니다.

| | ① 지원사업 DB | ② 벡터 DB |
|---|---|---|
| 코드 | `app/common/program_db/` | `app/common/vector_db/` |
| 스키마 | `program_db/schema.py` | `vector_db/schema.py` (pgvector) |
| 환경변수 | `PROGRAM_DB_*` | `VECTOR_DB_*` |
| 설정 예시 | [program-db.env.example](program-db.env.example) | [vector-db.env.example](vector-db.env.example) |
| 쓰는 Pod | 수집, outbox-relay, worker, FastAPI, LangGraph | worker, LangGraph |

임베딩 모델(`app/common/embedding/`)은 DB가 아니라 Pod 안에서 돌기 때문에 DB 서버와 상관없습니다. 두 DB 접속은 `app/common/db_connection.py` 한 곳에서 만듭니다.

## 1. 서버 만들기 (2대)

명령 예시는 [k8s/README.md](../k8s/README.md) 3절에 있습니다.

1. 버전 PostgreSQL 16. 지원사업 DB는 `Burstable Standard_B1ms`부터, 벡터 DB는 벡터 수가 늘면 메모리가 큰 SKU로 올립니다.
2. 네트워크: 시작은 공용 액세스 + 방화벽에서 AKS 송신 IP만 허용합니다. 운영에서는 비공개 액세스(VNet 통합)로 AKS와 같은 VNet에 두는 것이 안전합니다.
3. 관리자 이름을 `welfare`, `documents`로, 초기 DB도 같은 이름으로 만듭니다(다르면 `*_DB_USER`, `*_DB_NAME`을 바꿉니다). 비밀번호는 8자 이상, 대문자·소문자·숫자·특수문자 중 3종류 이상이어야 합니다.
4. 벡터 DB는 서버 매개변수 `azure.extensions`에 `VECTOR`를 넣어야 합니다. 넣지 않으면 초기화의 `CREATE EXTENSION vector`가 실패합니다. 관리자 계정(`azure_pg_admin`)으로 초기화하면 됩니다.

### 연결 수

각 프로세스는 DB별 연결 풀을 쓰고, 풀 하나는 `DB_POOL_MAX`(기본 10)개까지 연결합니다. 모두 사용 중이면 5초 기다린 뒤 오류를 냅니다.
최대 연결 수는 대략 `Pod 수 × 10`입니다(지원사업 DB는 수집·전달기·worker·FastAPI·LangGraph가, 벡터 DB는 worker·LangGraph가 씁니다).
서버의 `max_connections`(Standard_B1ms는 약 50, 그중 일부는 Azure 예약)보다 작게 유지하고, Pod를 늘리면 `DB_POOL_MAX`를 줄이거나 SKU를 키우세요.

## 2. SSL

유연한 서버는 기본으로 SSL 접속만 받습니다(`require_secure_transport=on`). `*_DB_SSLMODE`로 DB마다 따로 정합니다.

- `require`: 암호화만 합니다. `k8s/config.yaml`의 기본값입니다.
- `verify-full`: 서버 인증서까지 확인합니다. Microsoft 문서의 유연한 서버 루트 CA(DigiCert Global Root G2, Microsoft RSA Root CA 2017)를 한 파일로 합쳐 Pod에 넣고 `*_DB_SSLROOTCERT`에 경로를 적습니다.
- 값이 없으면 libpq 기본값(prefer)을 따릅니다. 로컬 compose는 SSL을 설정하지 않습니다.

허용하지 않는 값을 넣으면 접속 전에 오류로 멈춥니다.

## 3. 초기화

DB별로 따로 실행할 수 있습니다. 여러 번 실행해도 안전합니다.

```bash
python -m app.common.db_cli init --db program   # ① 지원사업 DB만
python -m app.common.db_cli init --db vector    # ② 벡터 DB만 (pgvector 확장 포함)
python -m app.common.db_cli init                # 둘 다 (기본값 all)
```

Kubernetes에서는 `k8s/db-init-job.yaml`이 둘 다 초기화합니다.

## 4. 기존 데이터 옮기기 (선택)

```bash
pg_dump -Fc -h 127.0.0.1 -p 15432 -U welfare welfare > welfare.dump
pg_restore --no-owner -h <program 서버>.postgres.database.azure.com -U welfare -d welfare welfare.dump
```

벡터 DB는 옮기지 않고 새로 만들어도 됩니다. 비어 있는 벡터 DB를 초기화한 뒤 `python -m app.common.jobs_cli enqueue-existing`으로 다시 임베딩합니다. 옮기려면 새 서버에서 먼저 `init --db vector`로 확장을 만든 뒤 같은 방법으로 `documents`를 복원합니다.
