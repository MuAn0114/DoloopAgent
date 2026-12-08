"""실제 원문 검색·확인 안내. 검증되지 않은 JA 코드로 자격을 판정하지 않는다."""
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from app.rag.search_graph import make_database_graph
from app.rag.explanation_guard import guard_explanation

NOTICE = ('검색 결과는 관련 사업 후보입니다. 자격과 신청 가능 여부는 확정하지 않았으며 '
          '공식 안내에서 기준일·예외·세부 조건을 확인해야 합니다.')
EXPLANATION_NOTICE = ('모델이 생성한 검증 전 설명입니다. 원문과 다른 내용이 있을 수 있으며 '
                      '자격 판정이나 공식 안내가 아닙니다.')

class RecommendationState(TypedDict, total=False):
    query: str
    profile: dict
    results: list
    skipped: int
    include_explanations: bool


PROFILE_FIELDS = ('age', 'gender', 'job', 'household', 'income', 'special', 'life')
UNVERIFIABLE = ['region', 'selection_criteria']
MATCHED_REASON = '입력한 항목은 정부24 지원조건 코드와 일치합니다. 지역·선정기준·기준일은 공고에서 확인하세요.'
NO_PROFILE_REASON = '자격 항목(나이·성별·직업·가구·소득·특수·생애)을 입력하지 않아 지원조건 코드로 거르지 않았습니다. 공고에서 자격을 확인하세요.'


def build_search_query(query, profile):
    """지역·직업·관심 분야는 검색 힌트일 뿐이다. 자격 필터는 검색 그래프의 JA 코드 조건이 맡는다."""
    terms = [query]
    for name in ('region', 'job'):
        value = str(profile.get(name) or '').strip()
        if value and not (name == 'job' and value == '해당없음'):
            terms.append(value)
    terms.extend(str(value).strip() for value in profile.get('interests', []) if str(value).strip())
    return ' '.join(terms)[:600]


def _provided(profile):
    return [f for f in PROFILE_FIELDS if profile.get(f) not in (None, '')]


def eligibility_summary(program, profile):
    """JA 코드로 걸러진 항목과 코드로 확인할 수 없는 항목을 나눠 알린다."""
    verified = _provided(profile)
    return {
        'status': 'conditions_matched' if verified else 'no_profile',
        'verified_fields': verified,
        'not_provided_fields': [f for f in PROFILE_FIELDS if f not in verified],
        'unverifiable': list(UNVERIFIABLE),
        'support_target_original': program.get('target_description'),
        'selection_criteria_original': (program.get('source_fields') or {}).get('selection_criteria'),
        'reason': MATCHED_REASON if verified else NO_PROFILE_REASON,
    }


def make_recommendation_graph(programs, vectors, embedder, model=None):
    """기존 DB 검색 그래프를 재사용한다. 모델 설명은 명시 요청 시에만 생성한다."""
    search_graph = make_database_graph(programs, vectors, embedder)

    def retrieve(state):
        query = build_search_query(state['query'], state.get('profile', {}))
        found = search_graph.invoke({'query': query, 'profile': state.get('profile', {})})
        return {'results': found['results'], 'skipped': found.get('skipped', 0)}

    def compare(state):
        return {'results': [
            {**hit, 'eligibility': eligibility_summary(hit['program'], state.get('profile', {}))}
            for hit in state['results']
        ]}

    def explain(state):
        results = []
        # 요청당 최대 3번만 모델을 호출한다. 조건 판정은 모델이 바꿀 수 없다.
        for hit in state['results'][:3]:
            p = hit['program']
            source_fields = p.get('source_fields') or {}
            if not any((p.get('target_description'), p.get('benefit_description'), source_fields.get('selection_criteria'))):
                results.append({**hit, 'llm_explanation_status': 'insufficient_evidence',
                                'llm_explanation_notice': '공고의 지원 대상·내용·선정 기준이 부족해 추가 확인이 필요합니다.'})
                continue
            # 모델에는 사업 근거만 보낸다. 사용자 프로필은 포함하지 않는다.
            facts = {'title': p['title'], 'benefit': (p.get('benefit_description') or '')[:2000], 'status': 'unknown',
                     'verified_fields': _provided(state.get('profile') or {}),
                     'conditions': [
                         {'field': 'support_target', 'status': 'unknown',
                          'reason': '지원 대상 원문: ' + (p.get('target_description') or '없음')[:2000]},
                         {'field': 'selection_criteria', 'status': 'unknown',
                          'reason': '선정 기준 원문: ' + (source_fields.get('selection_criteria') or '없음')[:2000]},
                     ]}
            guarded = guard_explanation(model.explain(facts), p)
            results.append({**hit, 'experimental_llm_explanation': guarded['text'],
                            'llm_explanation_status': guarded['status'],
                            'llm_explanation_notice': EXPLANATION_NOTICE})
        return {'results': results}

    graph = StateGraph(RecommendationState)
    graph.add_node('retrieve', retrieve)
    graph.add_node('compare', compare)
    graph.add_node('explain', explain)
    graph.add_edge(START, 'retrieve')
    graph.add_conditional_edges('retrieve', lambda state: 'compare' if state['results'] else 'end',
                                {'compare': 'compare', 'end': END})
    graph.add_conditional_edges('compare', lambda state: 'explain' if state.get('include_explanations') else 'end',
                                {'explain': 'explain', 'end': END})
    graph.add_edge('explain', END)
    return graph.compile()
