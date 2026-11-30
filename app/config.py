import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    model_provider: str = 'mock'
    openai_api_key: str = ''
    openai_model: str = ''
    data_path: Path = Path(__file__).resolve().parent.parent / 'data' / 'programs.json'

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> 'Settings':
        env = os.environ if env is None else env
        return cls(
            model_provider=env.get('MODEL_PROVIDER', 'mock').strip().lower(),
            openai_api_key=env.get('OPENAI_API_KEY', '').strip(),
            openai_model=env.get('OPENAI_MODEL', '').strip(),
        )
