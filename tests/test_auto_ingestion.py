"""테스트에서만 가짜 응답을 주입해 자동 색인과 실패 분기를 검증한다."""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.collector.api import create_app as create_ingestion_app
from tests.support import FakePageClient

class AutoIngestionTest(unittest.TestCase):
    def run_collection(self, program_store):
        with patch.dict('os.environ', {'INGESTION_SAVE_DB':'true'}), \
             patch('app.common.program_db.programs.ProgramStore', return_value=program_store), \
             patch('app.common.embedding.embedding.get_embedder', side_effect=AssertionError('수집 API가 임베딩하면 안 됨')):
            return TestClient(create_ingestion_app(FakePageClient(), 'live')).post('/ingestion/n8n').json()

    def test_collection_saves_and_registers_jobs_without_direct_embedding(self):
        calls=[]
        class Programs:
            def get_many(self, ids): return {}
            def upsert_many(self, rows, enqueue=False, preserve_missing=False):
                calls.append(('saved_and_queued', [r['source_id'] for r in rows], enqueue, preserve_missing))
                return {'new':len(rows), 'queue':{'registered':len(rows), 'already_registered':0}}
        result=self.run_collection(Programs())
        self.assertEqual(result['database']['status'], 'saved')
        self.assertEqual(result['queue']['status'], 'queued')
        self.assertEqual(result['indexing']['status'], 'unverified')
        self.assertEqual(calls, [('saved_and_queued',['TEST-001','TEST-002'],True,True)])

    def test_transaction_failure_does_not_report_saved(self):
        class Programs:
            def get_many(self, ids): return {}
            def upsert_many(self, rows, enqueue=False, preserve_missing=False): raise RuntimeError('TEST_SECRET')
        result=self.run_collection(Programs())
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['database']['status'], 'failed')
        self.assertEqual(result['queue']['status'], 'failed')
        self.assertNotIn('TEST_SECRET', str(result))

    def test_partial_api_collection_preserves_existing_csv_fields(self):
        class Programs:
            def get_many(self, ids):
                old = {'source_fields': {'selection_criteria': '기존 기준'}, 'conditions_raw': [],
                       'target_description': None, 'benefit_description': None,
                       'application_period': None, 'source_url': None, 'source_updated_at': None}
                return {sid: old for sid in ids}
            def upsert_many(self, rows, enqueue=False, preserve_missing=False):
                self.rows = rows
                self.preserve_missing = preserve_missing
                return {'updated': len(rows), 'queue': {'registered':len(rows), 'already_registered':0}}
        programs = Programs()
        result = self.run_collection(programs)
        self.assertEqual(result['database']['status'], 'saved')
        self.assertTrue(programs.preserve_missing)  # 실제 병합은 DB 트랜잭션 안에서 검증한다.

    def test_workflow_code_checks_failures(self):
        import shutil
        if not shutil.which('node'): self.skipTest('node is unavailable')
        path=Path(__file__).resolve().parents[1]/'n8n/workflows/gov24_collection_preview.json'
        workflow=json.loads(path.read_text())
        node=next(n for n in workflow['nodes'] if n['name']=='결과 상태 확인')
        code=node['parameters']['jsCode']
        script="""const fs=require('fs');const code=fs.readFileSync(0,'utf8');
          const run=new Function('$input',code);
          const input=x=>({first:()=>({json:x})});
          let ok=run(input({status:'partial',database:{status:'saved'},queue:{status:'queued'},indexing:{status:'pending'}}));
          if(ok[0].json.status!=='partial') process.exit(2);
          try{run(input({status:'partial',database:{status:'saved'},queue:{status:'failed'}}));process.exit(3)}catch(e){}
        """
        result=subprocess.run(['node','-e',script],input=code,text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
