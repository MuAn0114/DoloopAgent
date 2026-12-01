"""기존 경로 호환용. 실제 모델 구현은 app.llm_providers에 있다."""
from app.llm_providers.providers import ExplanationModel as Model, MockModel, build_model
from app.config import Settings


def get_model(name: str) -> Model:
    return build_model(Settings(model_provider=name))


__all__ = ['Model', 'MockModel', 'get_model']
