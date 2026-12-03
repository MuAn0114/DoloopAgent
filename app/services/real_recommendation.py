"""실제 원문 검색·확인 안내. 검증되지 않은 JA 코드로 자격을 판정하지 않는다."""
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from app.langgraph_workflow.database_graph import make_database_graph
from app.models import Finding, Recommendation
from app.services.explanation_guard import guard_explanation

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


def build_search_query(query, profile):
    """지역·관심 분야·고용 상태는 검색 힌트일 뿐 자격 필터가 아니다."""
    terms = [query]
    for name in ('region', 'employment'):
        if profile.get(name):
            terms.append(str(profile[name]).strip())
    terms.extend(str(value).strip() for value in profile.get('interests', []) if str(value).strip())
    return ' '.join(terms)[:600]


def unverified_comparison(program, profile):
    """현재 원문의 조건은 사람이 확인해야 한다. 누락은 일치로 간주하지 않는다."""
    available = [field for field in ('age', 'region', 'employment', 'income_band', 'interests') if profile.get(field) is not None and profile.get(field) != [] and profile.get(field) != '']
    missing = [field for field in ('age', 'region', 'employment', 'income_band', 'interests') if field not in available]
    return {
        'status': 'unknown',
        'reason': '사업별 자격 조건과 기준일이 검증된 규칙으로 변환되지 않아 추가 확인이 필요합니다.',
        'support_target_original': program.get('target_description'),
        'selection_criteria_original': (program.get('source_fields') or {}).get('selection_criteria'),
        'provided_profile_fields': available,
        'not_provided_profile_fields': missing,
        'profile_note': '미입력 항목은 참고용이며 모든 사업에 필수인 것은 아닙니다. 입력값도 아직 자격 판정에 사용하지 않습니다.',
    }


def make_recommendation_graph(programs, vectors, embedder, model=None):
    """기존 DB 검색 그래프를 재사용한다. 모델 설명은 명시 요청 시에만 생성한다."""
    search_graph = make_database_graph(programs, vectors, embedder)

    def retrieve(state):
        query = build_search_query(state['query'], state.get('profile', {}))
        found = search_graph.invoke({'query': query})
        return {'results': found['results'], 'skipped': found.get('skipped', 0)}

    def compare(state):
        return {'results': [
            {**hit, 'eligibility': unverified_comparison(hit['program'], state.get('profile', {}))}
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
            reasons = [
                Finding(field='support_target', status='unknown',
                        reason='지원 대상 원문: ' + (p.get('target_description') or '없음')[:2000]),
                Finding(field='selection_criteria', status='unknown',
                        reason='선정 기준 원문: ' + ((p.get('source_fields') or {}).get('selection_criteria') or '없음')[:2000]),
            ]
            recommendation = Recommendation(
                id=p['source_id'], title=p['title'], benefit=(p.get('benefit_description') or '')[:2000],
                status='unknown', reasons=reasons, apply_period=p.get('application_period') or '확인 필요',
                source_url=p.get('source_url'), collected_at=str(p['collected_at']) if p.get('collected_at') else None,
                updated_at=str(p['source_updated_at']) if p.get('source_updated_at') else None,
                freshness='확인 필요', missing_information=['자격 조건 및 기준일'], explanation='',
            )
            guarded = guard_explanation(model.explain(recommendation), p)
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
