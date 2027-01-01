"""
[A] 준비 단계: agent_dataset 읽기 -> 임베딩 -> 파일로 저장

실행 : python build_vectors.py
결과 : data/vectors.npy      (9175 x 384 벡터)
       data/service_ids.npy  (벡터와 같은 순서의 service_id)
"""
import getpass
import os
import time

import numpy as np
import psycopg
from sentence_transformers import SentenceTransformer

MODEL_NAME = "intfloat/multilingual-e5-small"   # 한국어 지원 임베딩 모델 (384차원)
OUT_DIR = "data"                                # 결과 저장 폴더

# 임베딩할 텍스트를 SQL에서 만듦 (CONCAT_WS: NULL은 건너뛰고 공백으로 이어 붙임)
SQL = """
SELECT service_id,
       CONCAT_WS(' ', service_nm, service_field, purpose_summary,
                 support_target, support_content) AS doc
FROM agent_dataset
ORDER BY service_id
"""


def load_rows():
    password = os.environ.get("PGPASSWORD") or getpass.getpass("DB 비밀번호: ")
    with psycopg.connect(
        host="127.0.0.1",
        port=int(os.environ.get("PGPORT", "5432")),
        dbname="welfare",
        user="postgres",
        password=password,
    ) as conn:
        return conn.execute(SQL).fetchall()


def main():
    rows = load_rows()
    ids = [r[0] for r in rows]
    docs = ["passage: " + r[1] for r in rows]   # e5 모델 규칙: 문서 앞에 'passage: '
    print(f"DB에서 읽은 건수: {len(rows)}")

    print(f"모델 불러오는 중: {MODEL_NAME} (처음 한 번은 내려받기)")
    model = SentenceTransformer(MODEL_NAME, device="cpu")

    start = time.time()
    vectors = model.encode(
        docs,
        batch_size=32,
        normalize_embeddings=True,   # 길이를 1로 맞춤 -> 곱하기만 하면 코사인 유사도
        show_progress_bar=True,
        convert_to_numpy=True,
    ).astype(np.float32)
    print(f"임베딩 완료: {vectors.shape} / {time.time() - start:.0f}초")

    os.makedirs(OUT_DIR, exist_ok=True)
    np.save(os.path.join(OUT_DIR, "vectors.npy"), vectors)
    np.save(os.path.join(OUT_DIR, "service_ids.npy"), np.array(ids))
    print(f"저장 완료: {OUT_DIR}/vectors.npy, {OUT_DIR}/service_ids.npy")


if __name__ == "__main__":
    main()