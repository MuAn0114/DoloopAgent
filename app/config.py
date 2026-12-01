"""환경변수로 모델과 가상 데이터 경로를 설정한다."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    """기본은 Mock 모드. 외부 모드에만 API 키와 모델명이 필요하다."""
    model_provider: str = 'mock'
    openai_api_key: str = ''
    openai_model: str = ''
    data_path: Path = Path(__file__).resolve().parent.parent / 'data' / 'programs.json'

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> 'Settings':
        """환경변수를 설정 객체로 변환한다. .env 파일은 자동 로드하지 않는다."""
        env = os.environ if env is None else env
        return cls(
            model_provider=env.get('MODEL_PROVIDER', 'mock').strip().lower(),
            openai_api_key=env.get('OPENAI_API_KEY', '').strip(),
            openai_model=env.get('OPENAI_MODEL', '').strip(),
        )
