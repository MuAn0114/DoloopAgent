import io
import json
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.gov24_ingestion.api import create_ingestion_app
from app.gov24_ingestion.client import CollectionError, Gov24Client, collect_pages
from app.gov24_ingestion.normalize import normalize
from app.gov24_ingestion.service import CollectionService
from tests.support import FakePageClient
from app.gov24_ingestion.store import MemoryPreviewStore



class Gov24IngestionTest(unittest.TestCase):
    def setUp(self):
        self.client = FakePageClient()

    def test_preview_new_then_unchanged(self):
        client = TestClient(create_ingestion_app(self.client, 'test'))
        response = client.post('/ingestion/preview')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['mode'], 'test')
        self.assertEqual(body['status'], 'complete')
        self.assertEqual([x['change'] for x in body['results']], ['new', 'new'])
        self.assertIsNone(body['results'][0]['program']['source_url'])
        self.assertIsNone(body['results'][0]['program']['conditions_extracted'])
        self.assertEqual(body['results'][0]['program']['conditions_raw'][0]['JA0110'], 19)
        self.assertEqual([x['change'] for x in client.post('/ingestion/preview').json()['results']], ['unchanged', 'unchanged'])
        # 애플리케이션 재시작은 메모리 상태를 보존하지 않는다.
        restarted = TestClient(create_ingestion_app(self.client, 'test'))
        self.assertEqual(restarted.post('/ingestion/preview').json()['results'][0]['change'], 'new')

    def test_changed_vs_unchanged_timestamp(self):
        rows = self.client.payload
        programs, _ = normalize(rows['serviceList']['data'], rows['serviceDetail']['data'], rows['supportConditions']['data'])
        store = MemoryPreviewStore()
        self.assertEqual(store.compare_and_update(programs)[0]['change'], 'new')
        changed_time = programs[0].model_copy(update={'collected_at': '다른 수집 시각'})
        self.assertEqual(store.compare_and_update([changed_time])[0]['change'], 'unchanged')
        changed_title = programs[0].model_copy(update={'title': '가상 수정 사업'})
        self.assertEqual(store.compare_and_update([changed_title])[0]['change'], 'changed')

    def test_missing_required_and_duplicate_list_id(self):
        rows = [{'서비스ID': 'A', '서비스명': '가상'}, {'서비스ID': 'A', '서비스명': '중복'}, {'서비스ID': '', '서비스명': '가상'}]
        programs, rejected = normalize(rows, [], [])
        self.assertEqual(len(programs), 1)
        self.assertEqual(len(rejected), 2)
        self.assertIsNone(programs[0].application_period)
        self.assertFalse(programs[0].conditions_found)

    def test_no_detail_is_partial_not_success(self):
        self.client.payload['serviceDetail']['data'] = []
        result = CollectionService(self.client, MemoryPreviewStore(), 'test').preview()
        self.assertEqual(result['status'], 'partial')
        self.assertFalse(result['results'][0]['program']['detail_found'])

    def test_empty_list(self):
        self.client.payload['serviceList']['data'] = []
        result = CollectionService(self.client, MemoryPreviewStore(), 'test').preview()
        self.assertEqual(result['results'], [])
        self.assertEqual(result['status'], 'complete')

    def test_pagination_complete_and_cap(self):
        class Pages:
            def __init__(self, total): self.total, self.called = total, []
            def fetch(self, endpoint, page, per_page):
                self.called.append(page)
                data = [{'서비스ID': str(n)} for n in range((page-1)*per_page, min(page*per_page, self.total))]
                return {'data': data, 'matchCount': self.total}
        small = Pages(3)
        result = collect_pages(small, 'serviceList', per_page=2)
        self.assertTrue(result.complete)
        self.assertEqual(len(result.records), 3)
        self.assertEqual(small.called, [1, 2])
        large = Pages(10)
        result = collect_pages(large, 'serviceList', per_page=2)
        self.assertFalse(result.complete)
        self.assertEqual(large.called, [1, 2])
        with self.assertRaises(ValueError):
            collect_pages(large, 'serviceList', max_pages=100)

    def test_short_page_with_more_advertised_results_is_partial(self):
        class ShortPage:
            def fetch(self, endpoint, page, per_page):
                return {'data': [{'서비스ID': 'A'}], 'matchCount': 10}
        result = collect_pages(ShortPage(), 'serviceList', per_page=2)
        self.assertFalse(result.complete)
        self.assertEqual(result.requests, 1)

    def test_invalid_page_and_live_mode_missing_key_fail_safely(self):
        class InvalidPage:
            def fetch(self, endpoint, page, per_page):
                return {'error': 'not a page'}
        with self.assertRaises(CollectionError):
            collect_pages(InvalidPage(), 'serviceList')
        with patch.dict('os.environ', {'GOV24_SERVICE_KEY': ''}):
            response = TestClient(create_ingestion_app(mode='live')).post('/ingestion/direct')
            self.assertEqual(response.status_code, 503)
            self.assertIn('GOV24_SERVICE_KEY', response.json()['message'])

    def test_api_failure_does_not_update_memory(self):
        store = MemoryPreviewStore()
        class Fails:
            def fetch(self, endpoint, page, per_page):
                if endpoint == 'supportConditions': raise CollectionError('가상 오류')
                return self_mock.fetch(endpoint, page, per_page)
        self_mock = self.client
        with self.assertRaises(CollectionError):
            CollectionService(Fails(), store, 'test').preview()
        result = CollectionService(self.client, store, 'test').preview()
        self.assertEqual(result['results'][0]['change'], 'new')

    def test_live_client_url_and_redacted_errors_without_network(self):
        secret = 'TEST_FAKE_SECRET+/='
        captured = []
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return b'{"data": [], "matchCount": 0}'
        class Opener:
            def open(self, request, timeout):
                captured.append(request.full_url)
                return Response()
        client = Gov24Client(secret, Opener())
        self.assertEqual(client.fetch('serviceList', 1, 10)['data'], [])
        self.assertEqual(parse_qs(urlsplit(captured[0]).query)['serviceKey'], [secret])
        self.assertIn('%2B%2F%3D', captured[0])
        class Limited:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 429, 'error includes '+secret, {}, io.BytesIO(secret.encode()))
        with self.assertRaises(CollectionError) as context:
            Gov24Client(secret, Limited()).fetch('serviceList', 1, 10)
        self.assertNotIn(secret, str(context.exception))
        class NetworkError:
            def open(self, request, timeout): raise URLError('failure with '+secret)
        with self.assertRaises(CollectionError) as context:
            Gov24Client(secret, NetworkError()).fetch('serviceList', 1, 10)
        self.assertNotIn(secret, str(context.exception))

    def test_api_failure_response_does_not_expose_secret(self):
        secret = 'TEST_FAKE_SECRET'
        class Failure:
            def fetch(self, endpoint, page, per_page): raise CollectionError('비밀 '+secret)
        response = TestClient(create_ingestion_app(Failure(), 'test')).post('/ingestion/preview')
        self.assertEqual(response.status_code, 502)
        self.assertNotIn(secret, response.text)
        self.assertEqual(response.json()['status'], 'failed')

    def test_workflow_is_inactive_and_does_not_embed_credentials(self):
        path = Path(__file__).resolve().parents[1] / 'n8n' / 'workflows' / 'gov24_collection_preview.json'
        text = path.read_text(encoding='utf-8')
        workflow = json.loads(text)
        self.assertFalse(workflow['active'])
        self.assertEqual(workflow['settings']['timezone'], 'Asia/Seoul')
        self.assertNotIn('serviceKey', text)
        nodes = {node['name'] for node in workflow['nodes']}
        for name, output in workflow['connections'].items():
            self.assertIn(name, nodes)
            for branches in output['main']:
                for edge in branches: self.assertIn(edge['node'], nodes)


if __name__ == '__main__': unittest.main()
