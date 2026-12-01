from typing import TypedDict
from langgraph.graph import END, START, StateGraph

from app.llm_providers.providers import ExplanationModel
from app.models import Profile, Recommendation
from app.domain.program import Program
from app.repositories.programs import ProgramRepository
from app.services.recommendation import RecommendationService


class State(TypedDict, total=False):
    profile: Profile
    candidates: list[Program]
    recommendations: list[Recommendation]


def make_graph(repository: ProgramRepository, service: RecommendationService, model: ExplanationModel):
    def search(state: State) -> dict:
        return {'candidates': repository.find(state['profile'].interests)}

    def route_candidates(state: State) -> str:
        return 'compare' if state['candidates'] else 'empty'

    def compare(state: State) -> dict:
        return {'recommendations': service.evaluate(state['profile'], state['candidates'])}

    def explain(state: State) -> dict:
        return {'recommendations': [r.model_copy(update={'explanation': model.explain(r)}) for r in state['recommendations']]}

    def empty(state: State) -> dict:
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
