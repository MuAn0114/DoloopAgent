"""검색 → 조건 비교 → 설명의 실행 순서와 빈 검색 결과 분기를 정의한다."""

from typing import TypedDict
from langgraph.graph import END, START, StateGraph

from app.llm_providers.providers import ExplanationModel
from app.models import Profile, Recommendation
from app.domain.program import Program
from app.repositories.programs import ProgramRepository
from app.services.recommendation import RecommendationService


class State(TypedDict, total=False):
    """노드들이 공유하는 사용자 정보, 사업 후보, 추천 결과."""
    profile: Profile
    candidates: list[Program]
    recommendations: list[Recommendation]


def make_graph(repository: ProgramRepository, service: RecommendationService, model: ExplanationModel):
    """저장소·비교 서비스·설명 모델을 받아 실행 가능한 LangGraph를 만든다."""
    def search(state: State) -> dict:
        """관심 분야를 저장소에 전달하고 사업 후보를 상태에 기록한다."""
        return {'candidates': repository.find(state['profile'].interests)}

    def route_candidates(state: State) -> str:
        """후보가 없으면 조건 비교와 모델 호출을 건너뛴다."""
        return 'compare' if state['candidates'] else 'empty'

    def compare(state: State) -> dict:
        """사용자와 각 후보의 가상 자격 조건을 비교한다."""
        return {'recommendations': service.evaluate(state['profile'], state['candidates'])}

    def explain(state: State) -> dict:
        """모델이 설명만 채우며 규칙 비교 상태와 근거는 그대로 보존한다."""
        return {'recommendations': [r.model_copy(update={'explanation': model.explain(r)}) for r in state['recommendations']]}

    def empty(state: State) -> dict:
        """검색 결과가 없을 때 빈 추천 목록을 반환한다."""
        return {'recommendations': []}

    builder = StateGraph(State)
    builder.add_node('search', search)
    builder.add_node('compare', compare)
    builder.add_node('explain', explain)
    builder.add_node('empty', empty)
    builder.add_edge(START, 'search')
    builder.add_conditional_edges('search', route_candidates, {'compare': 'compare', 'empty': 'empty'})
    builder.add_edge('compare', 'explain')
    builder.add_edge('explain', END)
    builder.add_edge('empty', END)
    return builder.compile()
