"""기존 경로 호환용. 실제 LangGraph 구현은 app.langgraph_workflow에 있다."""
from app.langgraph_workflow.graph import make_graph

__all__ = ['make_graph']
