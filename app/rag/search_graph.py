"""실제 데이터 검색 그래프. 출처와 조건 원문을 보존하고 자격은 미확인으로 둔다."""
from typing import TypedDict
from langgraph.graph import START, END, StateGraph
from app.common.embedding.embedding import MODEL_ID

class SearchState(TypedDict, total=False):
    query: str
    profile: dict
    ids: list
    hits: list
    results: list
    skipped: int

def make_database_graph(programs, vectors, embedder):
    def eligible(state):
        return {'ids': programs.eligible_ids(state.get('profile') or {})}
    def search(state):
        query_vector = embedder.embed_query(state['query'])
        return {'hits': vectors.search(MODEL_ID, query_vector, 200, source_ids=state['ids'])}
    def combine(state):
        hits = state['hits']
        rows = programs.get_many(list({hit['source_id'] for hit in hits}))
        best, skipped = {}, 0
        for hit in hits:
            row = rows.get(hit['source_id'])
            # 오래된 벡터나 삭제된 사업은 결과에 섞지 않는다.
            if not row or row['content_hash'] != hit['source_hash']:
                skipped += 1
                continue
            similarity = float(hit['similarity'])
            if hit['source_id'] not in best or similarity > best[hit['source_id']]['similarity']:
                best[hit['source_id']] = {'program': row, 'similarity': similarity,
                           'matched_text': hit['content'], 'status': 'conditions_filtered',
                           'reason': '정부24 지원조건 코드로 거른 결과입니다. 지역·선정기준·기준일은 공고에서 확인하세요.'}
        output = sorted(best.values(), key=lambda r: r['similarity'], reverse=True)[:10]
        return {'results': output, 'skipped': skipped}
    def empty(_state): return {'results': [], 'skipped': 0}
    graph = StateGraph(SearchState)
    graph.add_node('eligible', eligible); graph.add_node('search', search)
    graph.add_node('combine', combine); graph.add_node('empty', empty)
    graph.add_edge(START, 'eligible')
    graph.add_conditional_edges('eligible', lambda s: 'search' if s['ids'] else 'empty', {'search':'search', 'empty':'empty'})
    graph.add_conditional_edges('search', lambda s: 'combine' if s['hits'] else 'empty', {'combine':'combine', 'empty':'empty'})
    graph.add_edge('combine', END); graph.add_edge('empty', END)
    return graph.compile()
