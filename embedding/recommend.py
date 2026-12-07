"""
[B] 추천 단계: ① SQL로 자격 필터 -> ② 질문과 뜻이 비슷한 순으로 정렬 -> ③ 결과 표시

실행 : python recommend.py
준비 : build_vectors.py 를 먼저 실행해서 data/vectors.npy 가 있어야 함
"""
import getpass
import os

import numpy as np
import psycopg
from sentence_transformers import SentenceTransformer

MODEL_NAME = "intfloat/multilingual-e5-small"   # build_vectors.py 와 같은 모델이어야 함
TOP_N = 10                                      # 보여 줄 추천 개수

# ---------------------------------------------------------------- 사용자 조건 (여기만 바꾸면 됨)
PROFILE = {
    "age": 25,
    "gender": "남",          # '남' 또는 '여'
    "job": "구직자",          # 없으면 None
    "household": "1인가구",   # 없으면 None
    "income": "0~50%",       # 없으면 None
    "special": None,         # 예: '장애인', '국가보훈대상자', '질병/질환자'
    "life": None,            # 예: '예비부모/난임', '임산부', '출산/입양'
}

# 조건 컬럼과 PROFILE 키 연결
TARGET_COLUMNS = {
    "job_targets": "job",
    "hh_targets": "household",
    "income_targets": "income",
    "special_targets": "special",
    "life_targets": "life",
}


def connect():
    password = os.environ.get("PGPASSWORD") or getpass.getpass("DB 비밀번호: ")
    return psycopg.connect(
        host="127.0.0.1",
        port=int(os.environ.get("PGPORT", "5432")),
        dbname="welfare",
        user="postgres",
        password=password,
    )


def eligible_ids(conn, profile):
    """① SQL 필터: 조건에 맞는 사업의 service_id 목록"""
    where = ["%s BETWEEN age_start AND age_end"]
    params = [profile["age"]]

    for col, key in TARGET_COLUMNS.items():
        value = profile[key]
        if value is None:
            where.append(f"{col} IS NULL")                        # 해당 조건이 있는 사업 제외
        else:
            where.append(f"({col} IS NULL OR %s = ANY({col}))")   # 제한 없음 또는 허용 목록에 포함
            params.append(value)

    if profile["gender"] == "남":
        where.append("NOT women_only")                           # 여성 전용 사업 제외

    sql = "SELECT service_id FROM agent_dataset WHERE " + " AND ".join(where)
    return [r[0] for r in conn.execute(sql, params).fetchall()]


def rank(question, candidate_ids, model, vectors, service_ids):
    """② 유사도 정렬: 질문 벡터와 후보 사업 벡터의 코사인 유사도"""
    id_to_row = {sid: i for i, sid in enumerate(service_ids)}               # service_id -> 벡터 위치
    rows = [id_to_row[sid] for sid in candidate_ids if sid in id_to_row]    # 후보 사업의 벡터 위치
    q = model.encode(["query: " + question], normalize_embeddings=True)[0]  # e5 규칙: 질문 앞에 'query: '
    scores = vectors[rows] @ q                       # 정규화된 벡터라 곱하기 = 코사인 유사도
    order = np.argsort(-scores)[:TOP_N]              # 점수 높은 순
    return [(service_ids[rows[i]], float(scores[i])) for i in order]


def show(conn, ranked):
    """③ 결과 표시: 상위 사업의 상세 정보"""
    info = {
        r[0]: r[1:]
        for r in conn.execute(
            """SELECT service_id, service_nm, age_start, age_end, support_content, detail_url
               FROM agent_dataset WHERE service_id = ANY(%s)""",
            [[sid for sid, _ in ranked]],
        ).fetchall()
    }
    for n, (sid, score) in enumerate(ranked, 1):
        name, a1, a2, content, url = info[sid]
        content = " ".join((content or "").split())[:120]
        print(f"\n{n}. {name}  (유사도 {score:.3f}, {a1}~{a2}세)")
        print(f"   {content}...")
        print(f"   {url}")


# ---------------------------------------------------------------- 실행
if __name__ == "__main__":
    vectors = np.load("data/vectors.npy")                          # build_vectors.py 결과
    service_ids = [str(s) for s in np.load("data/service_ids.npy")]
    model = SentenceTransformer(MODEL_NAME, device="cpu")
    with connect() as conn:
        ids = eligible_ids(conn, PROFILE)
        print(f"① 조건에 맞는 사업: {len(ids)}건")

        while True:
            question = input("\n원하는 지원을 문장으로 입력 (끝내려면 엔터): ").strip()
            if not question:
                break
            ranked = rank(question, ids, model, vectors, service_ids)
            print(f"② 뜻이 가까운 상위 {len(ranked)}건")
            show(conn, ranked)