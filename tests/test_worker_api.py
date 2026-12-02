"""작업 상태 API와 로컬 모델 요청 흐름을 외부 서비스 없이 검증한다."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.gov24_ingestion.api import create_ingestion_app
from tests.test_real_recommendation import components, example


class LocalModelServer(BaseHTTPRequestHandler):
    requests = []
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.__class__.requests.append(json.loads(body))
        result = json.dumps({'choices': [{'message': {'content': '지원 대상은 공고 원문에서 확인해야 합니다.'}}]}, ensure_ascii=False).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(result))); self.end_headers(); self.wfile.write(result)
    def log_message(self, *args): pass


class WorkerApiTest(unittest.TestCase):
    def test_queue_status_and_retry(self):
        with patch('app.job_queue.store.JobQueue') as factory:
            factory.return_value.summary.return_value = {'counts': {'pending':1}, 'recent_jobs':[], 'workers':[]}
            factory.return_value.retry_failed.return_value = True
            client = TestClient(create_ingestion_app())
            self.assertEqual(client.get('/jobs/status').json()['counts']['pending'], 1)
            self.assertEqual(client.post('/jobs/5/retry').json()['status'], 'queued')
            self.assertEqual(client.post('/jobs/5/retry', headers={'Origin':'https://other.example'}).status_code, 403)
            factory.return_value.retry_failed.return_value = False
            self.assertEqual(client.post('/jobs/5/retry').status_code, 409)

    def test_web_local_model_call_with_test_server_and_no_profile(self):
        LocalModelServer.requests=[]
        server=ThreadingHTTPServer(('127.0.0.1',0), LocalModelServer)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        programs,vectors,embedder=components(example())
        try:
            env={'MODEL_PROVIDER':'local','LOCAL_LLM_BASE_URL':f'http://127.0.0.1:{server.server_port}/v1',
                 'LOCAL_LLM_MODEL':'synthetic-test'}
            with patch('app.storage.programs.ProgramStore', return_value=programs), \
                 patch('app.vector_search.store.VectorStore', return_value=vectors), \
                 patch('app.vector_search.embedding.get_embedder', return_value=embedder), \
                 patch.dict('os.environ', env):
                client=TestClient(create_ingestion_app())
                response=client.post('/database/recommend',json={'query':'주거','profile':{'age':25,'income_band':'비공개'},'include_explanations':True})
                self.assertEqual(response.status_code,200)
                result=response.json()['results'][0]
                self.assertEqual(result['eligibility']['status'],'unknown')
                self.assertEqual(result['llm_explanation_status'],'unverified')
                self.assertIn('공고 원문',result['experimental_llm_explanation'])
                facts=json.loads(LocalModelServer.requests[0]['messages'][1]['content'])
                self.assertNotIn('age',facts)
                self.assertNotIn('income_band',facts)
                self.assertNotIn('비공개',str(facts))
        finally:
            server.shutdown();thread.join(timeout=5);server.server_close()

    def test_external_mode_does_not_call_external_provider(self):
        programs,vectors,embedder=components(example())
        with patch('app.storage.programs.ProgramStore', return_value=programs), \
             patch('app.vector_search.store.VectorStore', return_value=vectors), \
             patch('app.vector_search.embedding.get_embedder', return_value=embedder), \
             patch('app.llm_providers.providers.OpenAIModel') as external, \
             patch.dict('os.environ', {'MODEL_PROVIDER':'external'}):
            response=TestClient(create_ingestion_app()).post('/database/recommend', json={'query':'주거','include_explanations':True})
            self.assertEqual(response.status_code,503)
            external.assert_not_called()

    def test_local_server_down_is_reported_without_fake_response(self):
        server=ThreadingHTTPServer(('127.0.0.1',0), LocalModelServer)
        port=server.server_port
        server.server_close()
        programs,vectors,embedder=components(example())
        env={'MODEL_PROVIDER':'local','LOCAL_LLM_BASE_URL':f'http://127.0.0.1:{port}/v1',
             'LOCAL_LLM_MODEL':'synthetic-test'}
        with patch('app.storage.programs.ProgramStore', return_value=programs), \
             patch('app.vector_search.store.VectorStore', return_value=vectors), \
             patch('app.vector_search.embedding.get_embedder', return_value=embedder), patch.dict('os.environ',env):
            response=TestClient(create_ingestion_app()).post('/database/recommend',json={'query':'주거','include_explanations':True})
            self.assertEqual(response.status_code,503)
            self.assertEqual(response.json()['results'],[])
            self.assertNotIn(str(port),response.text)

if __name__ == '__main__':
    unittest.main()
