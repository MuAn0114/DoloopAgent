"""임베딩 모델 품질 비교(읽기 전용). 직접 만든 '질문 -> 정답 서비스ID' 사례로 모델별 적중률을 비교한다.

사례 파일 형식: [{"query": "...", "expected": ["서비스ID", ...]}]
자격 필터는 적용하지 않고 임베딩 유사도 순위만 평가한다. DB에는 SELECT만 실행한다.
"""
import argparse
import json
import os
import sys

from app.common.embedding import embedding
from app.common.embedding.indexer import document_text

MINILM_ID = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
MINILM_CHUNK_TOKENS = 100
MINILM_CHUNK_OVERLAP = 15


def score(rankings, expected, k=10):
    """질문별 순위(서비스ID 목록)와 정답 집합으로 hit_at_k, mrr를 계산한다.

    hit_at_k: 상위 k개에 정답이 하나라도 있는 질문의 비율.
    mrr: 상위 k개 안의 첫 정답 순위 역수의 평균(없으면 0).
    정답 목록이 비어 있는 질문은 채점에서 제외한다.
    """
    hits, reciprocal, total = 0, 0.0, 0
    for query, ranked in rankings.items():
        wanted = expected.get(query)
        if not wanted: continue
        total += 1
        for rank, source_id in enumerate(ranked[:k], start=1):
            if source_id in wanted:
                hits += 1
                reciprocal += 1 / rank
                break
    if not total: return {'hit_at_k': 0.0, 'mrr': 0.0}
    return {'hit_at_k': hits / total, 'mrr': reciprocal / total}


def _normalize(vector):
    norm = sum(x * x for x in vector) ** 0.5
    return [x / norm for x in vector] if norm else list(vector)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def rank_programs(embedder, programs, queries, k=10, text_of=document_text):
    """조각별 최고 유사도(정규화 벡터의 내적)로 사업 순위를 매긴다. 자격 필터는 없다."""
    chunk_vectors = []
    for program in programs:
        parts = embedder.chunks(text_of(program))
        vectors = [_normalize(v) for v in embedder.embed_passages(parts)] if parts else []
        chunk_vectors.append((program['source_id'], vectors))
    rankings = {}
    for query in queries:
        q = _normalize(embedder.embed_query(query))
        scored = [(max((_dot(q, v) for v in vectors), default=float('-inf')), source_id)
                  for source_id, vectors in chunk_vectors]
        scored.sort(key=lambda item: -item[0])
        rankings[query] = [source_id for _, source_id in scored[:k]]
    return rankings


class E5Embedder:
    """운영 Embedder(e5, 접두어, 400/50 조각)를 그대로 쓰는 어댑터."""
    name = 'e5'

    def __init__(self):
        self._inner = embedding.Embedder()

    def chunks(self, text): return self._inner.chunks(text)
    def embed_passages(self, texts): return self._inner.embed_passages(texts)
    def embed_query(self, text): return self._inner.embed_query(text)


class MiniLMEmbedder:
    """이전 모델(paraphrase-multilingual-MiniLM): 접두어 없음, 100토큰/15겹침 조각."""
    name = 'minilm'

    def __init__(self):
        from fastembed import TextEmbedding
        from tokenizers import Tokenizer
        self.model = TextEmbedding(model_name=MINILM_ID, cache_dir=os.getenv('FASTEMBED_CACHE_PATH', '.fastembed_cache'),
                                   threads=2, cuda=False)
        self.split_tokenizer = Tokenizer.from_str(self.model.model.tokenizer.to_str())
        self.split_tokenizer.no_truncation()

    def chunks(self, text):
        tokens = self.split_tokenizer.encode(text, add_special_tokens=False)
        return embedding.split_tokens(tokens.offsets, text, MINILM_CHUNK_TOKENS, MINILM_CHUNK_OVERLAP)

    def embed_passages(self, texts):
        return [v.tolist() for v in self.model.embed(texts, batch_size=16)]

    def embed_query(self, text):
        return self.embed_passages([text])[0]


EMBEDDERS = {'minilm': MiniLMEmbedder, 'e5': E5Embedder}


def load_programs(limit=None):
    """사업 DB에서 읽기만 한다."""
    from app.common.db_connection import connect_db
    sql, params = 'SELECT * FROM programs ORDER BY source_id', ()
    if limit:
        sql, params = sql + ' LIMIT %s', (limit,)
    with connect_db('PROGRAM') as conn:
        return conn.execute(sql, params).fetchall()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='임베딩 모델별 검색 품질을 비교한다(읽기 전용). 사례 파일의 expected에 실제 서비스ID 값을 직접 채워 넣어야 한다.')
    parser.add_argument('--cases', required=True, help='[{"query": "...", "expected": ["서비스ID"]}] JSON 파일 (예: docs/eval_cases.example.json)')
    parser.add_argument('--models', default='minilm,e5', help='쉼표로 구분한 모델 이름: minilm, e5')
    parser.add_argument('--k', type=int, default=10)
    parser.add_argument('--limit', type=int, default=None, help='평가에 쓸 사업 수 상한(기본: 전체)')
    args = parser.parse_args(argv)
    with open(args.cases, encoding='utf-8') as f:
        cases = json.load(f)
    queries = [c['query'] for c in cases]
    expected = {c['query']: set(c.get('expected') or []) for c in cases}
    programs = load_programs(args.limit)
    for name in (m.strip() for m in args.models.split(',') if m.strip()):
        if name not in EMBEDDERS:
            parser.error(f'알 수 없는 모델: {name}')
        rankings = rank_programs(EMBEDDERS[name](), programs, queries, args.k)
        result = score(rankings, expected, args.k)
        print(json.dumps({'model': name, **result, 'queries': sum(1 for q in queries if expected[q]),
                          'programs': len(programs)}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    sys.exit(main())
