"""격리된 DB·Redis·별도 서비스 프로세스를 통해 실제 웹에서 수집부터 추천까지 확인한다."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4
import redis
from app.common.db.connection import connect_db
from app.common.db.schema import initialize


def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]


class FakeModel(BaseHTTPRequestHandler):
    fail=False
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length',0)))
        raw=json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':'지원 대상은 공고 원문에서 확인해야 합니다.'}]}]},ensure_ascii=False).encode()
        self.send_response(500 if self.fail else 200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def log_message(self,*args):pass


@unittest.skipUnless(all(os.getenv(k)=='1' for k in ('RUN_DB_INTEGRATION','RUN_REAL_EMBEDDING','RUN_UI_BROWSER','RUN_REDIS_INTEGRATION')),'격리 DB·Redis·실제 임베딩·브라우저 필요')
class SplitBrowserIntegration(unittest.TestCase):
    def test_separate_services_outbox_worker_and_web(self):
        initialize()
        ids=['split-'+uuid4().hex for _ in range(2)]
        key='split-test:'+uuid4().hex
        collector_port,rag_port,api_port=free_port(),free_port(),free_port()
        model=ThreadingHTTPServer(('127.0.0.1',0),FakeModel)
        model_thread=threading.Thread(target=model.serve_forever,daemon=True);model_thread.start()
        env=os.environ.copy();env.update({'INGESTION_SAVE_DB':'true','MODEL_PROVIDER':'external',
            'OPENAI_API_URL':f'http://127.0.0.1:{model.server_port}/v1/responses',
            'OPENAI_API_KEY':'test-key','OPENAI_MODEL':'test-model',
            'COLLECTOR_URL':f'http://127.0.0.1:{collector_port}','LANGGRAPH_URL':f'http://127.0.0.1:{rag_port}',
            'QUEUE_TRANSPORT':'redis','REDIS_QUEUE_KEY':key,'WORKER_POLL_SECONDS':'1',
            'OUTBOX_POLL_SECONDS':'1','OUTBOX_REDELIVERY_SECONDS':'1',
            'BROWSER_TEST_IDS':','.join(ids),'BROWSER_TEST_PORT':str(collector_port)})
        collector_code='''import os,uvicorn
from app.collector.api import create_app
from tests.support import FakePageClient
client=FakePageClient();ids=os.environ['BROWSER_TEST_IDS'].split(',')
for endpoint in client.payload:
 for n,row in enumerate(client.payload[endpoint]['data']):row['서비스ID']=ids[n]
uvicorn.run(create_app(client,'live'),host='127.0.0.1',port=int(os.environ['BROWSER_TEST_PORT']),log_level='error')
'''
        commands=[[sys.executable,'-c',collector_code],
          [sys.executable,'-m','uvicorn','app.rag.api:app','--host','127.0.0.1','--port',str(rag_port),'--log-level','error'],
          [sys.executable,'-m','uvicorn','app.web.api:app','--host','127.0.0.1','--port',str(api_port),'--log-level','error'],
          [sys.executable,'-m','app.relay.dispatcher'],[sys.executable,'-m','app.worker']]
        procs=[subprocess.Popen(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) for cmd in commands]
        browser='''const {chromium}=require('playwright');
(async()=>{const browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),args:['--no-sandbox']});
const page=await browser.newPage();await page.goto(process.env.TEST_URL,{waitUntil:'networkidle'});
await page.goto(process.env.TEST_URL+'#/admin');await page.click('#collect');
await page.waitForFunction(()=>document.querySelector('#saved').textContent.includes('saved'),null,{timeout:20000});
await page.waitForFunction(()=>document.querySelector('#jobs-message').textContent.includes('완료: 2'),null,{timeout:45000});
await page.goto(process.env.TEST_URL+'#/search');
await page.fill('#recommend-query','주거 지원');await page.locator('#recommend-form button[type=submit]').click();
await page.waitForFunction(()=>document.querySelector('#recommend-results').textContent.includes('외부 LLM 설명'),null,{timeout:45000});
if(!(await page.locator('#recommend-results').textContent()).includes('추가 확인'))throw Error('확인 안내 누락');
const form=page.locator('#recommend-form');
if(!(await form.locator('select[name=gender] option').allTextContents()).includes('남'))throw Error('성별 선택지 누락');
if(!(await form.locator('select[name=special] option').allTextContents()).includes('해당 없음'))throw Error('해당 없음 선택지 누락');
await form.locator('[name=age]').fill('50');await form.locator('button[type=submit]').click();
await page.waitForFunction(()=>document.querySelector('#recommend-message').textContent.includes('관련 검색 결과가 없습니다'),null,{timeout:45000});
if(await page.locator('#recommend-results article').count())throw Error('나이 조건 밖 사업 표시');
await form.locator('[name=age]').fill('25');await form.locator('select[name=job]').selectOption('구직자');await form.locator('button[type=submit]').click();
await page.waitForFunction(()=>document.querySelectorAll('#recommend-results article').length>0,null,{timeout:45000});
await browser.close();})().catch(e=>{console.error(e.message);process.exit(1)});'''
        try:
            for port in (collector_port,rag_port,api_port):
                deadline=time.monotonic()+15
                while True:
                    try:
                        with urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz',timeout=1):break
                    except OSError:
                        if time.monotonic()>deadline:self.fail('분리된 서비스 시작 실패')
                        time.sleep(.1)
            browser_env=env.copy();browser_env['TEST_URL']=f'http://127.0.0.1:{api_port}/'
            result=subprocess.run(['node','-e',browser],env=browser_env,text=True,capture_output=True,timeout=90)
            self.assertEqual(result.returncode,0,result.stderr)
            with connect_db('PROGRAM') as c:
                rows=c.execute('SELECT status FROM document_jobs WHERE source_id=ANY(%s)',(ids,)).fetchall()
                self.assertEqual([r['status'] for r in rows].count('completed'),2)
            error_browser='''const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),args:['--no-sandbox']});
const p=await b.newPage();await p.goto(process.env.TEST_URL+'#/search',{waitUntil:'networkidle'});
await p.fill('#recommend-query','주거 지원');await p.locator('#recommend-form button[type=submit]').click();
await p.waitForFunction(()=>document.querySelector('#recommend-message').textContent.includes('실패')||document.querySelector('#recommend-message').textContent.includes('연결할 수 없습니다'),null,{timeout:45000});
if(await p.locator('#recommend-results article').count())throw Error('오류에서 가짜 결과 표시');await b.close();})().catch(e=>{console.error(e.message);process.exit(1)});'''
            FakeModel.fail=True
            result=subprocess.run(['node','-e',error_browser],env=browser_env,text=True,capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
            FakeModel.fail=False
            procs[1].terminate();procs[1].wait(timeout=5)
            result=subprocess.run(['node','-e',error_browser],env=browser_env,text=True,capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
        finally:
            FakeModel.fail=False
            for p in procs:
                p.terminate()
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)
            model.shutdown();model_thread.join(timeout=5);model.server_close()
            redis.Redis.from_url(env['REDIS_URL']).delete(key)
            with connect_db('VECTOR') as c:c.execute('DELETE FROM document_vectors WHERE source_id=ANY(%s)',(ids,))
            with connect_db('PROGRAM') as c:
                c.execute('DELETE FROM document_jobs WHERE source_id=ANY(%s)',(ids,));c.execute('DELETE FROM programs WHERE source_id=ANY(%s)',(ids,))

if __name__=='__main__':unittest.main()
