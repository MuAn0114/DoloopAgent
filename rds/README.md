# 두 DB를 RDS로 옮기기

지원사업 DB와 벡터 DB를 **RDS PostgreSQL 인스턴스 2대**로 나눠 운영합니다. 코드는 DB별 폴더로 나뉘어 있어 환경변수만 바꾸면 됩니다.

| | ① 지원사업 DB | ② 벡터 DB |
|---|---|---|
| 코드 | `app/common/program_db/` | `app/common/vector_db/` |
| 스키마 | `program_db/schema.py` | `vector_db/schema.py` (pgvector) |
| 환경변수 | `PROGRAM_DB_*` | `VECTOR_DB_*` |
| 설정 예시 | [program-db.env.example](program-db.env.example) | [vector-db.env.example](vector-db.env.example) |
| 쓰는 Pod | 수집, outbox-relay, worker, FastAPI, LangGraph | worker, LangGraph |

임베딩 모델(`app/common/embedding/`)은 DB가 아니라 Pod 안에서 돌기 때문에 RDS와 상관없습니다. 두 DB 접속은 `app/common/db_connection.py` 한 곳에서 만듭니다.

## 1. RDS 만들기 (2대)

1. 엔진: PostgreSQL 16 (pgvector 지원 버전). 지원사업 DB는 `db.t4g.micro`부터, 벡터 DB는 벡터 수가 늘면 메모리가 큰 클래스로 올립니다.
2. 같은 VPC에 두고, 보안 그룹은 EKS 노드 보안 그룹에서 5432만 허용합니다. 퍼블릭 접근은 끕니다.
3. 초기 DB 이름은 `welfare`, `documents`로 만듭니다(다른 이름이면 `*_DB_NAME`을 바꿉니다).
4. 벡터 DB는 초기화 때 `CREATE EXTENSION vector`를 실행합니다. 마스터 계정 또는 `rds_superuser` 역할이 있는 계정으로 접속하세요.

### 연결 수

각 프로세스는 DB별 연결 풀을 쓰고, 풀 하나는 `DB_POOL_MAX`(기본 10)개까지 연결합니다. 모두 사용 중이면 5초 기다린 뒤 오류를 냅니다.
최대 연결 수는 대략 `Pod 수 × 10`입니다(지원사업 DB는 수집·전달기·worker·FastAPI·LangGraph가, 벡터 DB는 worker·LangGraph가 씁니다).
RDS 인스턴스의 `max_connections`보다 작게 유지하고, Pod를 늘리면 `DB_POOL_MAX`를 줄이거나 인스턴스를 키우세요.

## 2. SSL

RDS PostgreSQL 15 이상은 기본으로 SSL 접속만 받습니다(`rds.force_ssl=1`). `*_DB_SSLMODE`로 DB마다 따로 정합니다.

- `require`: 암호화만 합니다. `k8s/config.yaml`의 기본값입니다.
- `verify-full`: 서버 인증서까지 확인합니다. [RDS CA 번들](https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem)을 Pod에 넣고 `*_DB_SSLROOTCERT`에 경로를 적습니다.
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
pg_restore --no-owner -h <program RDS 엔드포인트> -U welfare -d welfare welfare.dump
```

벡터 DB는 옮기지 않고 새로 만들어도 됩니다. 비어 있는 벡터 DB를 초기화한 뒤 `python -m app.common.jobs_cli enqueue-existing`으로 다시 임베딩합니다. 옮기려면 RDS에서 먼저 `init --db vector`로 확장을 만든 뒤 같은 방법으로 `documents`를 복원합니다.
