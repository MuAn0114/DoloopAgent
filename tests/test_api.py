import json
import unittest
import httpx
from fastapi.testclient import TestClient

from app.llm_providers.providers import MockModel, OpenAIModel, build_model
from app.config import Settings
from app.domain.program import Program
from app.errors import ConfigurationError
from app.main import create_app
from app.models import Profile
from app.services.eligibility import EligibilityEvaluator


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(create_app(Settings()))

    def test_all_known_conditions_match(self):
        response = self.client.post('/recommend', json={'profile': {'age': 25, 'employment': '구직중', 'interests': ['교육']}})
        self.assertEqual(response.status_code, 200)
        result = response.json()['recommendations'][0]
        self.assertEqual(result['status'], 'match')
        self.assertEqual(result['missing_information'], [])
        self.assertIn('가상', result['explanation'])
        self.assertIsNone(result['source_url'])

    def test_mismatch_wins_over_unknown(self):
        response = self.client.post('/recommend', json={'profile': {'age': 80, 'region': '부산광역시', 'interests': ['주거']}})
        result = response.json()['recommendations'][0]
        self.assertEqual(result['status'], 'mismatch')
        self.assertIn('income_band', result['missing_information'])
        self.assertEqual({f['field'] for f in result['reasons'] if f['status'] == 'mismatch'}, {'age', 'region'})

    def test_missing_user_information(self):
        result = self.client.post('/recommend', json={'profile': {'interests': ['교육']}}).json()['recommendations'][0]
        self.assertEqual(result['status'], 'unknown')
        self.assertIn('age', result['missing_information'])
        self.assertIn('employment', result['missing_information'])

    def test_no_candidate_does_not_call_model(self):
        class FailingModel:
            def explain(self, recommendation):
                raise AssertionError('빈 결과에서 모델을 호출해서는 안 됨')
        client = TestClient(create_app(Settings(), model=FailingModel()))
        response = client.post('/recommend', json={'profile': {'interests': ['농업']}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['recommendations'], [])
        self.assertIn('찾지 못했습니다', response.json()['notice'])

    def test_fastapi_graph_calls_injected_repository_and_model(self):
        calls = []

        class RecordingRepository:
            def find(self, interests):
                calls.append(('search', interests))
                return [Program(id='fake', title='가상 교육', benefit='가상', category='교육',
                                age_min=18, age_max=39, regions=['전국'],
                                employment_rule='none', income_rule='none')]

        class RecordingModel:
            def explain(self, recommendation):
                calls.append(('explain', recommendation.status))
                return '가상 설명'

        client = TestClient(create_app(Settings(), repository=RecordingRepository(), model=RecordingModel()))
        response = client.post('/recommend', json={'profile': {'age': 25, 'interests': ['교육']}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(calls, [('search', ['교육']), ('explain', 'match')])
        self.assertEqual(response.json()['recommendations'][0]['explanation'], '가상 설명')

    def test_validation(self):
        self.assertEqual(self.client.post('/recommend', json={'profile': {'age': -1}}).status_code, 422)
        self.assertEqual(self.client.get('/healthz').json()['model'], 'mock')

    def test_unknown_program_conditions_are_never_auto_matched(self):
        program = Program(id='test', title='가상', benefit='가상', category='주거')
        status, findings = EligibilityEvaluator().evaluate(Profile(age=25, region='서울특별시'), program)
        self.assertEqual(status, 'unknown')
        self.assertTrue(all(f.status == 'unknown' for f in findings))

    def test_provider_config(self):
        self.assertIsInstance(build_model(Settings()), MockModel)
        with self.assertRaisesRegex(ConfigurationError, 'OPENAI_API_KEY'):
            build_model(Settings(model_provider='external'))
        with self.assertRaisesRegex(ConfigurationError, '구현되지'):
            build_model(Settings(model_provider='local'))
        with self.assertRaises(ConfigurationError):
            build_model(Settings(model_provider='bad'))

    def test_external_api_transport_without_network(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(200, json={'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '조건을 확인하세요.'}]}]})
        http_client = httpx.Client(transport=httpx.MockTransport(handler))
        model = OpenAIModel('fake-test-key', 'test-model', client=http_client)
        client = TestClient(create_app(Settings(model_provider='external'), model=model))
        response = client.post('/recommend', json={'profile': {'age': 25, 'employment': '구직중', 'interests': ['교육']}})
        self.assertEqual(response.status_code, 200)
        recommendation = response.json()['recommendations'][0]
        self.assertEqual(recommendation['status'], 'match')
        self.assertEqual(recommendation['explanation'], '조건을 확인하세요.')
        self.assertEqual(len(requests), 1)
        payload = json.loads(requests[0].content)
        self.assertEqual(payload['model'], 'test-model')
        self.assertNotIn('25', payload['input'])
        http_client.close()

    def test_external_error_is_sanitized(self):
        http_client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(401, text='secret-error-details')))
        client = TestClient(create_app(Settings(model_provider='external'), model=OpenAIModel('fake', 'test', http_client)))
        response = client.post('/recommend', json={'profile': {'interests': ['교육']}})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('secret-error-details', response.text)
        http_client.close()


if __name__ == '__main__':
    unittest.main()
