"""별도 테스트 DB·실제 CPU 임베딩·브라우저를 쓰는 선택적 UI 통합 테스트."""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

from app.storage.connection import connect_db
from app.storage.schema import initialize


class FakeModel(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        raw=json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'지원 대상은 공고 원문에서 확인해야 합니다.'}]}]},ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def log_message(self, *args): pass


def unused_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


@unittest.skipUnless(os.getenv('RUN_UI_BROWSER')=='1' and os.getenv('RUN_DB_INTEGRATION')=='1'
                     and os.getenv('RUN_REAL_EMBEDDING')=='1', '브라우저·별도 테스트 DB·임베딩 캐시 필요')
class UiBrowserIntegration(unittest.TestCase):
    def test_collection_worker_and_model_on_real_web_page(self):
        if not shutil.which('node') or not shutil.which('chromium'):
            self.skipTest('Node와 Chromium이 필요합니다')
        initialize()
        prefix='browser-'+uuid4().hex
        ids=[prefix+'-0',prefix+'-1']
        model=ThreadingHTTPServer(('127.0.0.1',0),FakeModel)
        thread=threading.Thread(target=model.serve_forever,daemon=True);thread.start()
        port=unused_port()
        env=os.environ.copy()
        env.update({'INGESTION_SAVE_DB':'true','MODEL_PROVIDER':'external',
                    'OPENAI_API_URL':f'http://127.0.0.1:{model.server_port}/v1/responses',
                    'OPENAI_API_KEY':'test-key','OPENAI_MODEL':'synthetic-test','WORKER_POLL_SECONDS':'1',
                    'BROWSER_TEST_IDS':','.join(ids),'BROWSER_TEST_PORT':str(port)})
        server_code="""import os,uvicorn
from app.gov24_ingestion.api import create_ingestion_app
from tests.support import FakePageClient
client=FakePageClient()
ids=os.environ['BROWSER_TEST_IDS'].split(',')
for endpoint in client.payload:
 for n,row in enumerate(client.payload[endpoint]['data']): row['서비스ID']=ids[n]
uvicorn.run(create_ingestion_app(client,'live'),host='127.0.0.1',port=int(os.environ['BROWSER_TEST_PORT']),log_level='error')
"""
        web=subprocess.Popen([sys.executable,'-c',server_code],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        worker=subprocess.Popen([sys.executable,'-m','app.document_worker'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        browser_code="""const {chromium}=require('playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/chromium',args:['--no-sandbox']});
 const page=await browser.newPage();
 await page.goto(process.env.TEST_URL,{waitUntil:'networkidle'});
 await page.locator('.operations-details > summary').click();
 await page.click('#collect');
 await page.waitForFunction(()=>document.querySelector('#saved').textContent.includes('saved'),null,{timeout:12000});
 await page.waitForFunction(()=>document.querySelector('#jobs-message').textContent.includes('완료: 2'),null,{timeout:30000});
 await page.fill('#recommend-query','주거 지원');
 await page.locator('#recommend-form button[type=submit]').click();
 await page.waitForFunction(()=>document.querySelector('#recommend-results').textContent.includes('외부 LLM 설명'),null,{timeout:30000});
 if(!(await page.locator('#recommend-results').textContent()).includes('추가 확인')) throw Error('자격 확인 안내 누락');
 await browser.close();
})().catch(e=>{console.error(e.message);process.exit(1)});
"""
        try:
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz',timeout=1): break
                except OSError: time.sleep(0.1)
            browser_env=env.copy();browser_env['TEST_URL']=f'http://127.0.0.1:{port}/'
            result=subprocess.run(['node','-e',browser_code],env=browser_env,text=True,capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
        finally:
            for p in (web,worker):
                p.terminate()
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)
            model.shutdown();thread.join(timeout=5);model.server_close()
            with connect_db('VECTOR') as conn:conn.execute('DELETE FROM document_vectors WHERE source_id=ANY(%s)',(ids,))
            with connect_db('PROGRAM') as conn:
                conn.execute('DELETE FROM document_jobs WHERE source_id=ANY(%s)',(ids,))
                conn.execute('DELETE FROM programs WHERE source_id=ANY(%s)',(ids,))

if __name__=='__main__':
    unittest.main()
