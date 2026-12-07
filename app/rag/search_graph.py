"""실제 데이터 검색 그래프. 출처와 조건 원문을 보존하고 자격은 미확인으로 둔다."""
from typing import TypedDict
from langgraph.graph import START, END, StateGraph
from app.common.vectors.embedding import MODEL_ID

class SearchState(TypedDict, total=False):
    query: str
    hits: list
    results: list
    skipped: int

def make_database_graph(programs, vectors, embedder):
    def search(state):
        query_vector = embedder.embed_query(state['query'])
        return {'hits': vectors.search(MODEL_ID, query_vector, 60)}
    def combine(state):
        hits = state['hits']
        rows = programs.get_many(list({hit['source_id'] for hit in hits}))
        output, seen, skipped = [], set(), 0
        for hit in hits:
            row = rows.get(hit['source_id'])
            # 오래된 벡터나 삭제된 사업은 결과에 섞지 않는다.
            if not row or row['content_hash'] != hit['source_hash']:
                skipped += 1
                continue
            if hit['source_id'] in seen: continue
            seen.add(hit['source_id'])
            output.append({'program': row, 'similarity': float(hit['similarity']),
                           'matched_text': hit['content'], 'status': 'unknown',
                           'reason': '지원조건 코드와 원문은 아직 자격 규칙으로 검증되지 않아 추가 확인이 필요합니다.'})
            if len(output) == 10: break
        return {'results': output, 'skipped': skipped}
    def empty(_state): return {'results': [], 'skipped': 0}
    graph = StateGraph(SearchState)
    graph.add_node('search', search); graph.add_node('combine', combine); graph.add_node('empty', empty)
    graph.add_edge(START, 'search')
    graph.add_conditional_edges('search', lambda s: 'combine' if s['hits'] else 'empty', {'combine':'combine', 'empty':'empty'})
    graph.add_edge('combine', END); graph.add_edge('empty', END)
    return graph.compile()
