"""모델 구현은 app.ai.models로 이동했다."""
from app.ai.models import ExplanationModel as Model, MockModel, build_model
from app.config import Settings


def get_model(name: str) -> Model:
    return build_model(Settings(model_provider=name))


__all__ = ['Model', 'MockModel', 'get_model']
