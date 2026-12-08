"""실제 경로와 LLM 연결 설정을 검증한다. 외부 네트워크 호출 없음."""
import unittest
from fastapi.testclient import TestClient
from app.web.api import create_app
from app.rag.errors import ConfigurationError
from app.rag.llm import build_model

class ApiTest(unittest.TestCase):
    def test_health(self):
        self.assertEqual(TestClient(create_app()).get('/healthz').status_code, 200)

    def test_model_settings_fail_explicitly(self):
        with self.assertRaisesRegex(ConfigurationError, '비활성화'):
            build_model({})
        with self.assertRaisesRegex(ConfigurationError, 'OPENAI_API_KEY'):
            build_model({'MODEL_PROVIDER': 'external'})
        with self.assertRaisesRegex(ConfigurationError, '지원하지 않는'):
            build_model({'MODEL_PROVIDER': 'local'})
        with self.assertRaises(ConfigurationError):
            build_model({'MODEL_PROVIDER': 'mock'})
        with self.assertRaisesRegex(ConfigurationError, 'OPENAI_API_URL'):
            build_model({'MODEL_PROVIDER': 'external', 'OPENAI_API_KEY': 'test', 'OPENAI_MODEL': 'test',
                         'OPENAI_API_URL': 'http://other.example/v1/responses'})
