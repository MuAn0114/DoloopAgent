# RDS 2대에 맞춘 DB 코드 분리 설계

## 의도

지원사업 DB와 벡터 DB를 각각 RDS PostgreSQL 한 대씩으로 옮긴다. 이에 맞춰 두 가지를 한다.

- 코드에서 어느 코드가 어느 DB를 쓰는지 폴더만 보고 알 수 있게 나눈다.
- 초기화와 SSL 설정을 DB별로 따로 할 수 있게 한다.

이번 작업은 기능을 바꾸지 않는다. 바뀌는 것은 경로 정리와 설정 두 가지(SSL, 초기화 대상 선택)다.

## 사용자가 정한 것

A안: 코드 폴더 분리, DB별 초기화와 SSL, `rds/` 안내 폴더까지 모두 한다.

## 구조

```text
app/common/
  db_connection.py   두 DB가 함께 쓰는 접속 함수 connect_db(kind)와 SSL 설정
  db_cli.py          python -m app.common.db_cli: init [--db program|vector|all], backfill, import-csv, index
  program_db/        RDS ① 지원사업 DB 전용
    connection.py    connect() = connect_db('PROGRAM')
    schema.py        SCHEMA, initialize()
    programs.py, users.py, csv_import.py
  vector_db/         RDS ② 벡터 DB 전용
    connection.py    connect() = connect_db('VECTOR')
    schema.py        SCHEMA (pgvector 확장 포함), initialize()
    store.py
  embedding/         임베딩 모델 (DB 아님)
    embedding.py, indexer.py, evaluate.py
rds/                 RDS 운영 자료 (코드 아님)
  README.md, program-db.env.example, vector-db.env.example
```

## 설계자 판단

- **이전 경로를 남기지 않는다.** `app.common.db`와 `app.common.vectors`는 지우고, 모든 import와 문서를 새 경로로 바꾼다. 옛 경로를 이어 주는 파일을 두면 같은 기능이 두 경로로 존재하게 되어 헷갈리기 때문이다.
- **SSL 설정.**
  - `PROGRAM_DB_SSLMODE`와 `VECTOR_DB_SSLMODE`를 읽는다. 허용값은 disable, allow, prefer, require, verify-ca, verify-full이다. 그 밖의 값은 설정 오류로 처리한다.
  - 값을 지정하지 않으면 libpq 기본값(prefer)을 쓴다.
  - `*_DB_SSLROOTCERT`를 지정하면 그대로 넘긴다. RDS CA 번들로 verify-full을 쓸 때 필요하다.
- **초기화 대상 선택.** `init`의 기본값은 `all`이라서 기존 k8s Job과 compose는 그대로 동작한다. 벡터 DB는 `CREATE EXTENSION`을 실행하므로 `rds_superuser` 권한이 있는 계정으로 `--db vector`를 따로 실행할 수 있다.
- **k8s 설정.** `k8s/config.yaml`에 두 SSLMODE를 `require`로 넣는다.
- **로컬 Docker.** compose는 SSL 설정을 넣지 않는다. 로컬 DB는 SSL이 없다.
