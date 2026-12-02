"""환경변수로 향후 모델 연동을 설정한다."""

import os
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    """기본은 LLM 비활성. 외부 모드에는 API 키와 모델명이 필요하다."""
    model_provider: str = 'disabled'
    openai_api_key: str = ''
    openai_model: str = ''
    local_llm_base_url: str = ''
    local_llm_model: str = ''

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> 'Settings':
        """환경변수를 설정 객체로 변환한다. .env 파일은 자동 로드하지 않는다."""
        env = os.environ if env is None else env
        return cls(
            model_provider=env.get('MODEL_PROVIDER', 'disabled').strip().lower(),
            openai_api_key=env.get('OPENAI_API_KEY', '').strip(),
            openai_model=env.get('OPENAI_MODEL', '').strip(),
            local_llm_base_url=env.get('LOCAL_LLM_BASE_URL', '').strip(),
            local_llm_model=env.get('LOCAL_LLM_MODEL', '').strip(),
        )
