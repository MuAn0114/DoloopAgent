"""
data/vectors.npy 를 DB의 service_embedding 테이블에 넣기 (임베딩을 다시 계산하지 않음)

실행 : python load_vectors.py
준비 : service_embedding 테이블이 있어야 함 (create_service_embedding.sql)
"""
import getpass
import os

import numpy as np
import psycopg

vectors = np.load("data/vectors.npy")                    # (9175, 384)
service_ids = np.load("data/service_ids.npy")            # 같은 순서의 service_id

password = os.environ.get("PGPASSWORD") or getpass.getpass("DB 비밀번호 (5433): ")
with psycopg.connect(
    host="127.0.0.1",
    port=int(os.environ.get("PGPORT", "5433")),          # WSL PostgreSQL + pgvector
    dbname="welfare",
    user="postgres",
    password=password,
) as conn:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE service_embedding")        # 다시 실행해도 중복되지 않게 비우고 넣음
        with cur.copy("COPY service_embedding (service_id, embedding) FROM STDIN") as copy:
            for sid, vec in zip(service_ids, vectors):
                # pgvector 는 '[0.1,0.2,...]' 모양의 글자를 vector 로 받음
                copy.write_row((str(sid), "[" + ",".join(f"{x:.7g}" for x in vec) + "]"))
    count = conn.execute("SELECT COUNT(*) FROM service_embedding").fetchone()[0]
    print(f"service_embedding 저장 완료: {count}건")