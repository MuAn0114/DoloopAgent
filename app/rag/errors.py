class ConfigurationError(ValueError):
    """실행 설정이 빠졌거나 잘못되었다."""


class ModelUnavailableError(RuntimeError):
    """외부 모델이 응답하지 않거나 응답 형식이 올바르지 않다."""
