"""네트워크 없이 화면, 수집 요청 경로와 민감정보 오류 처리를 검증한다."""
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.collector.api import create_app as create_ingestion_app
from app.web.api import create_app as gateway_app
from app.collector.client import CollectionError, RateLimitError
from tests.support import FakePageClient



class IngestionWebTest(unittest.TestCase):
    def test_page_and_empty_latest_do_not_collect(self):
        class NoCalls:
            def fetch(self, *args): raise AssertionError('새로고침은 수집하지 않아야 합니다')
        page = TestClient(gateway_app())
        self.assertEqual(page.get('/').status_code, 200)
        self.assertIn('공공서비스 수집 확인', page.get('/').text)
        self.assertEqual(page.get('/static/app.js').status_code, 200)
        client = TestClient(create_ingestion_app(NoCalls(), 'test'))
        self.assertEqual(client.get('/ingestion/latest').json()['status'], 'not_started')

    def test_n8n_and_direct_origin_and_latest(self):
        client = TestClient(create_ingestion_app(FakePageClient(), 'test'))
        first = client.post('/ingestion/n8n').json()
        self.assertEqual(first['origin'], 'n8n_endpoint')
        self.assertEqual(first['mode'], 'test')
        self.assertEqual(client.get('/ingestion/latest').json(), first)
        direct = client.post('/ingestion/direct').json()
        self.assertEqual(direct['origin'], 'direct')
        self.assertEqual(client.get('/ingestion/latest').json(), direct)
        self.assertEqual(direct['results'][0]['change'], 'unchanged')

    def test_key_missing_never_falls_back_to_fixture(self):
        with patch.dict('os.environ', {'GOV24_SERVICE_KEY': ''}):
            client = TestClient(create_ingestion_app())
            response = client.post('/ingestion/n8n')
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['results'], [])
            self.assertEqual(response.json()['mode'], 'live')
            self.assertEqual(client.get('/ingestion/latest').json()['status'], 'failed')

    def test_failure_does_not_disclose_external_error(self):
        class Fails:
            def fetch(self, *args): raise CollectionError('TEST_FAKE_SECRET')
        client = TestClient(create_ingestion_app(Fails(), 'test'))
        response = client.post('/ingestion/direct')
        self.assertEqual(response.status_code, 502)
        self.assertNotIn('TEST_FAKE_SECRET', response.text)
        self.assertNotIn('TEST_FAKE_SECRET', client.get('/ingestion/latest').text)

    def test_rate_limit_and_cross_origin(self):
        class Limited:
            def fetch(self, *args): raise RateLimitError('sensitive')
        client = TestClient(create_ingestion_app(Limited(), 'test'))
        self.assertEqual(client.post('/ingestion/direct').status_code, 429)
        self.assertEqual(client.post('/ingestion/direct', headers={'Origin':'https://elsewhere.example'}).status_code, 403)

    def test_workflow_uses_n8n_path_and_safe_dom_rendering(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / 'app/web/static/app.js').read_text()
        self.assertNotIn('innerHTML', script)
        self.assertIn('textContent', script)
        self.assertIn("['http:', 'https:']", script)
        workflow = (root / 'n8n/workflows/gov24_collection_preview.json').read_text()
        self.assertIn('/ingestion/n8n', workflow)
        self.assertNotIn('GOV24_SERVICE_KEY', workflow)

    def test_n8n_path_reports_database_save_failure_without_leaking_error(self):
        # 테스트용 주입 데이터만 사용하며 실제 API나 DB를 호출하지 않는다.
        with patch.dict('os.environ', {'INGESTION_SAVE_DB': 'true'}), \
             patch('app.common.program_db.programs.ProgramStore') as store:
            store.return_value.upsert_many.side_effect = RuntimeError('TEST_FAKE_SECRET')
            client = TestClient(create_ingestion_app(FakePageClient(), 'live'))
            response = client.post('/ingestion/n8n')
            self.assertEqual(response.json()['status'], 'partial')
            self.assertEqual(response.json()['database']['status'], 'failed')
            self.assertEqual(response.json()['origin'], 'n8n_endpoint')
            self.assertNotIn('TEST_FAKE_SECRET', response.text)


if __name__ == '__main__': unittest.main()
