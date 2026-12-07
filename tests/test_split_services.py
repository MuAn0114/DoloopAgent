"""분리된 서비스의 경로와 게이트웨이 오류 처리를 외부 네트워크 없이 검증한다."""
import os
import unittest
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from app.collector.api import create_app as collector_app
from app.rag.api import create_app as rag_app
from app.web.api import create_app as gateway_app


class SplitServicesTest(unittest.TestCase):
    def test_services_only_expose_their_role(self):
        collector = TestClient(collector_app())
        rag = TestClient(rag_app())
        self.assertEqual(collector.get('/healthz').status_code, 200)
        self.assertEqual(collector.post('/database/recommend',json={'query':'test'}).status_code, 404)
        self.assertEqual(rag.get('/healthz').status_code, 200)
        self.assertEqual(rag.post('/ingestion/n8n').status_code, 404)

    def test_gateway_forwards_to_configured_service_and_failure_is_sanitized(self):
        seen=[]
        def handler(request):
            seen.append((str(request.url),request.content))
            if request.url.host == 'collector':
                return httpx.Response(200,json={'status':'complete','results':[]})
            if request.url.host == 'langgraph':
                return httpx.Response(200,json={'results':[], 'notice':'추가 확인 필요'})
            raise httpx.ConnectError('SECRET-URL')
        env={'COLLECTOR_URL':'http://collector:3001','LANGGRAPH_URL':'http://langgraph:3002'}
        with patch.dict(os.environ,env):
            client=TestClient(gateway_app(httpx.MockTransport(handler)))
            self.assertEqual(client.post('/ingestion/direct').json()['status'],'complete')
            self.assertEqual(client.post('/database/recommend',json={'query':'지원'}).json()['results'],[])
            self.assertEqual(client.post('/chat',json={'messages':[{'role':'user','content':'주거'}]}).json()['results'],[])
            self.assertEqual([x[0] for x in seen],['http://collector:3001/ingestion/direct','http://langgraph:3002/database/recommend','http://langgraph:3002/chat'])
            self.assertEqual(client.post('/chat',headers={'Origin':'https://other.example'},json={'messages':[]}).status_code,403)
            self.assertEqual(client.post('/database/recommend',headers={'Origin':'https://other.example'},json={'query':'지원'}).status_code,403)
            with patch.dict(os.environ,{'LANGGRAPH_URL':'http://down:1'}):
                error=client.post('/database/recommend',json={'query':'개인정보'});self.assertEqual(error.status_code,503)
                self.assertNotIn('개인정보',error.text);self.assertNotIn('SECRET-URL',error.text)
            with patch.dict(os.environ,{'COLLECTOR_URL':'http://down:1'}):
                error=client.post('/ingestion/direct');self.assertEqual(error.status_code,503)
                self.assertEqual(error.json()['status'],'failed')

if __name__=='__main__': unittest.main()
