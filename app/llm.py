"""추후 모델 연결을 위한 기존 경로. 현재 실제 검색 경로는 LLM을 호출하지 않는다."""
from app.llm_providers.providers import ExplanationModel as Model, build_model
from app.config import Settings


def get_model(name: str) -> Model:
    return build_model(Settings(model_provider=name))


__all__ = ['Model', 'get_model']
