"""실제 경로와 LLM 연결 설정을 검증한다. 외부 네트워크 호출 없음."""
import unittest
from fastapi.testclient import TestClient
from app.main import create_app
from app.config import Settings
from app.errors import ConfigurationError
from app.llm_providers.providers import build_model
from app.domain.program import Program
from app.models import Profile
from app.services.eligibility import EligibilityEvaluator

class ApiTest(unittest.TestCase):
    def test_retired_mock_endpoint_cannot_return_fake_data(self):
        client = TestClient(create_app())
        response = client.post('/recommend', json={'profile': {'age':25}})
        self.assertEqual(response.status_code, 410)
        self.assertIn('/database/search', response.json()['detail'])
        self.assertEqual(client.get('/healthz').status_code, 200)

    def test_unknown_conditions_do_not_become_eligible(self):
        program = Program(id='test', title='검증', benefit='검증', category='주거')
        status, findings = EligibilityEvaluator().evaluate(Profile(age=25), program)
        self.assertEqual(status, 'unknown')
        self.assertTrue(all(f.status == 'unknown' for f in findings))

    def test_model_settings_fail_explicitly(self):
        with self.assertRaisesRegex(ConfigurationError, '비활성화'):
            build_model(Settings())
        with self.assertRaisesRegex(ConfigurationError, 'OPENAI_API_KEY'):
            build_model(Settings(model_provider='external'))
        with self.assertRaisesRegex(ConfigurationError, 'LOCAL_LLM_BASE_URL'):
            build_model(Settings(model_provider='local'))
        with self.assertRaises(ConfigurationError):
            build_model(Settings(model_provider='mock'))
