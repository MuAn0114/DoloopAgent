"""실제 경로와 LLM 연결 설정을 검증한다. 외부 네트워크 호출 없음."""
import unittest
from fastapi.testclient import TestClient
from app.main import create_app
from app.config import Settings
from app.errors import ConfigurationError
from app.llm_providers.providers import build_model

class ApiTest(unittest.TestCase):
    def test_retired_mock_endpoint_cannot_return_fake_data(self):
        client = TestClient(create_app())
        response = client.post('/recommend', json={'profile': {'age':25}})
        self.assertEqual(response.status_code, 410)
        self.assertIn('/database/search', response.json()['detail'])
        self.assertEqual(client.get('/healthz').status_code, 200)

    def test_model_settings_fail_explicitly(self):
        with self.assertRaisesRegex(ConfigurationError, '비활성화'):
            build_model(Settings())
        with self.assertRaisesRegex(ConfigurationError, 'OPENAI_API_KEY'):
            build_model(Settings(model_provider='external'))
        with self.assertRaisesRegex(ConfigurationError, '지원하지 않는'):
            build_model(Settings(model_provider='local'))
        with self.assertRaises(ConfigurationError):
            build_model(Settings(model_provider='mock'))
        with self.assertRaisesRegex(ConfigurationError, 'OPENAI_API_URL'):
            build_model(Settings(model_provider='external', openai_api_key='test', openai_model='test',
                                 openai_api_url='http://other.example/v1/responses'))
