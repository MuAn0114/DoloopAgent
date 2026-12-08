"""외부 네트워크 없이 큐와 RAG → 외부 API 연결을 검증한다."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.web.api import create_app as gateway_app
from app.rag.api import create_app as rag_app
from tests.test_real_recommendation import components, example


class FakeResponsesServer(BaseHTTPRequestHandler):
    requests = []
    fail = False
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        self.__class__.requests.append((self.path, json.loads(body)))
        result = json.dumps({'status':'completed','output':[{'type':'message','content':[
            {'type':'output_text','text':'지원 대상은 공고 원문에서 확인해야 합니다.'}]}]}, ensure_ascii=False).encode()
        self.send_response(500 if self.fail else 200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(result)))
        self.end_headers(); self.wfile.write(result)
    def log_message(self, *args): pass


class WorkerApiTest(unittest.TestCase):
    def test_queue_status_and_retry(self):
        with patch('app.common.jobs.JobQueue') as factory:
            factory.return_value.summary.return_value = {'counts': {'pending':1}, 'recent_jobs':[], 'workers':[]}
            factory.return_value.retry_failed.return_value = True
            client = TestClient(gateway_app())
            self.assertEqual(client.get('/jobs/status').json()['counts']['pending'], 1)
            self.assertEqual(client.post('/jobs/5/retry').json()['status'], 'queued')
            self.assertEqual(client.post('/jobs/5/retry', headers={'Origin':'https://other.example'}).status_code, 403)
            factory.return_value.retry_failed.return_value = False
            self.assertEqual(client.post('/jobs/5/retry').status_code, 409)

    def test_redis_outage_is_shown_without_leaking_connection_details(self):
        with patch('app.common.jobs.JobQueue') as factory, \
             patch('app.common.redis_queue.connect_redis', side_effect=RuntimeError('TEST_SECRET')), \
             patch.dict('os.environ', {'QUEUE_TRANSPORT':'redis'}):
            factory.return_value.summary.return_value = {'counts': {'pending':1}, 'recent_jobs':[], 'workers':[]}
            response=TestClient(gateway_app()).get('/jobs/status')
            self.assertEqual(response.json()['delivery']['status'],'unavailable')
            self.assertNotIn('TEST_SECRET',response.text)

    def test_rag_external_http_and_failure_without_sensitive_data(self):
        FakeResponsesServer.requests=[]; FakeResponsesServer.fail=False
        server=ThreadingHTTPServer(('127.0.0.1',0), FakeResponsesServer)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        programs,vectors,embedder=components(example())
        try:
            env={'MODEL_PROVIDER':'external','OPENAI_API_URL':f'http://127.0.0.1:{server.server_port}/v1/responses',
                 'OPENAI_API_KEY':'test-key','OPENAI_MODEL':'synthetic-test'}
            with patch('app.common.program_db.programs.ProgramStore', return_value=programs), \
                 patch('app.common.vector_db.store.VectorStore', return_value=vectors), \
                 patch('app.common.embedding.embedding.get_embedder', return_value=embedder), \
                 patch.dict('os.environ', env):
                client=TestClient(rag_app())
                body={'query':'주거','profile':{'age':25,'income':'0~50%'}}
                invalid=client.post('/database/recommend',json={'query':'주거','profile':{'age':'개인정보테스트'}})
                self.assertEqual(invalid.status_code,422)
                self.assertNotIn('개인정보테스트',invalid.text)
                denied=client.post('/database/recommend',json={**body,'include_explanations':False})
                self.assertEqual(denied.status_code,422)
                self.assertEqual(FakeResponsesServer.requests,[])
                response=client.post('/database/recommend',json=body)
                self.assertEqual(response.status_code,200)
                result=response.json()['results'][0]
                self.assertEqual(result['eligibility']['status'],'conditions_matched')
                self.assertEqual(result['llm_explanation_status'],'unverified')
                self.assertIn('공고 원문',result['experimental_llm_explanation'])
                path,payload=FakeResponsesServer.requests[0]
                self.assertEqual(path,'/v1/responses')
                facts=json.loads(payload['input'])
                self.assertEqual(facts['title'],'가상 주거')
                self.assertIn('기관 심사',str(facts))
                self.assertNotIn('비공개',str(payload)); self.assertNotIn('25',str(payload))
                FakeResponsesServer.fail=True
                failure=client.post('/database/recommend',json=body)
                self.assertEqual(failure.status_code,503)
                self.assertEqual(failure.json()['results'],[])
                self.assertNotIn('test-key',failure.text);self.assertNotIn('비공개',failure.text)
        finally:
            FakeResponsesServer.fail=False
            server.shutdown();thread.join(timeout=5);server.server_close()

    def test_empty_results_do_not_call_model(self):
        from tests.test_two_db import FakePrograms, FakeVectors, FakeEmbedder
        with patch('app.common.program_db.programs.ProgramStore', return_value=FakePrograms([])), \
             patch('app.common.vector_db.store.VectorStore', return_value=FakeVectors()), \
             patch('app.common.embedding.embedding.get_embedder', return_value=FakeEmbedder()), \
             patch('app.rag.llm.build_model') as build:
            response=TestClient(rag_app()).post('/database/recommend',json={'query':'없음'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['results'],[])
            build.assert_not_called()

if __name__ == '__main__': unittest.main()
