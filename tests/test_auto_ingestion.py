"""테스트에서만 가짜 응답을 주입해 자동 색인과 실패 분기를 검증한다."""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.gov24_ingestion.api import create_ingestion_app
from app.vector_search.indexer import index_selected
from tests.support import FakePageClient

class AutoIngestionTest(unittest.TestCase):
    def run_collection(self, program_store, indexer):
        with patch.dict('os.environ', {'INGESTION_SAVE_DB':'true'}), \
             patch('app.storage.programs.ProgramStore', return_value=program_store), \
             patch('app.vector_search.indexer.index_selected', side_effect=indexer):
            return TestClient(create_ingestion_app(FakePageClient(), 'live')).post('/ingestion/n8n').json()

    def test_collection_saves_then_indexes_only_collected_ids(self):
        calls=[]
        class Programs:
            def get_many(self, ids): return {}
            def upsert_many(self, rows):
                calls.append(('saved', [r['source_id'] for r in rows])); return {'new':len(rows)}
        def indexing(ids, programs):
            calls.append(('indexed', ids)); return {'indexed':2,'unchanged':0,'failed':0,'missing':0,'unprocessed':0}
        result=self.run_collection(Programs(), indexing)
        self.assertEqual(result['database']['status'], 'saved')
        self.assertEqual(result['indexing']['status'], 'complete')
        self.assertEqual(calls, [('saved',['TEST-001','TEST-002']), ('indexed',['TEST-001','TEST-002'])])

    def test_index_failure_does_not_hide_saved_data(self):
        class Programs:
            def get_many(self, ids): return {}
            def upsert_many(self, rows): return {'new':len(rows)}
        def indexing(ids, programs): raise RuntimeError('TEST_SECRET')
        result=self.run_collection(Programs(), indexing)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['database']['status'], 'saved')
        self.assertEqual(result['indexing']['status'], 'failed')
        self.assertNotIn('TEST_SECRET', str(result))

    def test_changed_hash_and_missing_ids(self):
        class Programs:
            def get_many(self, ids):
                return {'A':{'source_id':'A','content_hash':'same','title':'A'},
                        'B':{'source_id':'B','content_hash':'changed','title':'B'}}
        class Vectors:
            def current_hash(self, sid, model): return 'same'
            def replace(self, sid, model, hash_, chunks, vectors): self.saved=sid
        class Embeddings:
            def chunks(self, text): return [text]
            def embed(self, chunks): return [[1.0] * 384]
        vectors=Vectors()
        result=index_selected(['A','B','C','B'], Embeddings(), Programs(), vectors)
        self.assertEqual((result['unchanged'],result['indexed'],result['missing']), (1,1,1))
        self.assertEqual(vectors.saved,'B')

    def test_no_records_does_not_initialize_model(self):
        with patch('app.vector_search.indexer.get_embedder', side_effect=AssertionError('모델을 호출하면 안 됨')):
            self.assertEqual(index_selected([])['indexed'],0)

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
          let ok=run(input({status:'partial',database:{status:'saved'},indexing:{status:'complete'}}));
          if(ok[0].json.status!=='partial') process.exit(2);
          try{run(input({status:'partial',database:{status:'saved'},indexing:{status:'failed'}}));process.exit(3)}catch(e){}
        """
        result=subprocess.run(['node','-e',script],input=code,text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
