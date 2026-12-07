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
from app.rag.chat_rules import extract


def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]


class FakeModel(BaseHTTPRequestHandler):
    fail=False
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or b'{}')
        # 조건 이해 요청은 지시문에 "set" 형식이 들어 있다. 규칙 추출 결과를 LLM 응답처럼 돌려준다.
        if '"set"' in body.get('instructions',''):
            text=json.dumps(extract(json.loads(body['input'])['message']),ensure_ascii=False)
        else:
            text='[1]번 사업을 추천해요. 지원 대상은 공고 원문에서 확인해야 합니다.'
        raw=json.dumps({'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':text}]}]},ensure_ascii=False).encode()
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
const say=async(t)=>{const n=await page.locator('#chat-log .chat-msg.bot').count();
  await page.fill('#chat-input',t);await page.locator('#chat-form button[type=submit]').click();
  await page.waitForFunction(k=>document.querySelectorAll('#chat-log .chat-msg.bot').length>k,n,{timeout:45000});
  return page.locator('#chat-log .chat-msg.bot').last();};
let bot=await say('50살');
if(!(await bot.textContent()).includes('조건에 맞는 사업이 없어요'))throw Error('나이 조건 밖 결과');
if(await bot.locator('article').count())throw Error('나이 조건 밖 사업 표시');
if(!(await page.locator('#chat-chips').textContent()).includes('50세'))throw Error('칩 누락');
await page.locator('#chat-chips .chip-x').first().click();
if((await page.locator('#chat-chips').textContent()).includes('50세'))throw Error('칩 삭제 실패');
bot=await say('25살 구직자 주거 지원');
if(!(await bot.locator('article').count()))throw Error('결과 없음');
if(!(await bot.locator('.chat-result-notice').textContent()).includes('확정하지'))throw Error('결과 안내 누락');
if(!(await bot.locator('.chat-text').textContent()).includes('[1]'))throw Error('LLM 답장 누락');
await bot.locator('article summary').first().click();
if(!(await bot.locator('article details').first().getAttribute('open')===''))throw Error('상세 펼침 실패');
await page.route('**/chat',async r=>{await new Promise(s=>setTimeout(s,800));await r.continue();});
const before=await page.locator('#chat-log .chat-msg.bot').count();
await page.fill('#chat-input','더 보여줘');await page.locator('#chat-form button[type=submit]').click();
if(!(await page.locator('#chat-clear').isDisabled()))throw Error('요청 중 모두 지우기 활성');
if(!(await page.locator('#chat-chips .chip-x').count()))throw Error('칩 없음');
if(await page.locator('#chat-chips .chip-x:not([disabled])').count())throw Error('요청 중 칩 지우기 활성');
await page.waitForFunction(k=>document.querySelectorAll('#chat-log .chat-msg.bot').length>k,before,{timeout:45000});
await page.unroute('**/chat');
if(await page.locator('#chat-clear').isDisabled())throw Error('응답 후 모두 지우기 비활성');
if(await page.locator('#chat-chips .chip-x[disabled]').count())throw Error('응답 후 칩 비활성');
if(!(await page.locator('#chat-notice').textContent()).includes('소득·특수·생애'))throw Error('안내 누락');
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
const n=await p.locator('#chat-log .chat-msg.bot').count();
await p.fill('#chat-input','25살 주거');await p.locator('#chat-form button[type=submit]').click();
await p.waitForFunction(k=>document.querySelectorAll('#chat-log .chat-msg.bot').length>k,n,{timeout:45000});
const bot=p.locator('#chat-log .chat-msg.bot').last();
if(process.env.EXPECT==='fallback'){
  if(!(await bot.locator('.chat-fallback').textContent()).includes('AI 연결에 실패해'))throw Error('대체 안내 누락');
  if(!(await bot.locator('article').count()))throw Error('규칙 모드 결과 없음');
}else{
  if(!(await bot.textContent()).includes('연결할 수 없'))throw Error('연결 오류 안내 누락');
  if(await bot.locator('article').count())throw Error('오류에서 가짜 결과 표시');
}
await b.close();})().catch(e=>{console.error(e.message);process.exit(1)});'''
            FakeModel.fail=True
            result=subprocess.run(['node','-e',error_browser],env={**browser_env,'EXPECT':'fallback'},text=True,capture_output=True,timeout=60)
            self.assertEqual(result.returncode,0,result.stderr)
            FakeModel.fail=False
            procs[1].terminate();procs[1].wait(timeout=5)
            result=subprocess.run(['node','-e',error_browser],env={**browser_env,'EXPECT':'down'},text=True,capture_output=True,timeout=60)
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
