"""실제 데이터·외부 API 없이 학습 자료 생성과 로컬 어댑터를 검증한다."""
import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import httpx
import yaml

from training.prepare import prepare, cluster_records
from training.validate import validate
from training.compare import compare
from app.config import Settings
from app.errors import ConfigurationError, ModelUnavailableError
from app.llm_providers.providers import build_model
from app.llm_providers.local_server import LocalModel
from app.models import Recommendation


def write_csv(path, fields, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)


class TrainingPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        fields=['서비스ID','서비스명','지원대상','선정기준','지원내용','신청기한','상세조회URL']
        rows=[]; conditions=[]
        for i in range(80):
            token=hashlib.sha256(str(i).encode()).hexdigest().translate(str.maketrans('0123456789','abcdefghij'))
            rows.append({'서비스ID':f'test-{i}','서비스명':f'테스트 사업 {i}','지원대상':'대상 '+token,
                         '선정기준':'공고 참조','지원내용':'내용 '+token[::-1], '신청기한':'확인 필요', '상세조회URL':''})
            conditions.append({'서비스ID':f'test-{i}','서비스명':f'테스트 사업 {i}','JA0110':'19'})
        # ID는 달라도 내용이 같은 공고는 같은 분할에 들어가야 한다.
        rows.append({**rows[0], '서비스ID':'test-duplicate-content', '서비스명':'다른 제목'})
        conditions.append({'서비스ID':'test-duplicate-content','서비스명':'다른 제목','JA0110':'19'})
        rows.append({**rows[1], '서비스ID':'test-contact','지원내용':'문의 010-1234-5678'})
        conditions.append({'서비스ID':'test-contact','서비스명':'테스트','JA0110':'19'})
        self.public=self.root/'public.csv';self.conditions=self.root/'conditions.csv'
        write_csv(self.public,fields,rows)
        write_csv(self.conditions,['서비스ID','서비스명','JA0110'],conditions)
        self.out=self.root/'generated'
        self.report=prepare(self.public,self.conditions,self.out,max_programs=100)

    def tearDown(self): self.tmp.cleanup()

    def test_format_source_groups_and_unverified_codes(self):
        result=validate(self.out)
        self.assertEqual(result['status'],'ok')
        self.assertEqual(self.report['excluded']['contact_pattern'],1)
        meta=[json.loads(x) for x in (self.out/'metadata.jsonl').read_text().splitlines()]
        pairs={m['source_id']:m['split'] for m in meta}
        self.assertEqual(pairs['test-0'],pairs['test-duplicate-content'])
        train=''.join((self.out/f'{s}.json').read_text() for s in ('train','validation','test'))
        self.assertNotIn('JA0110',train)
        self.assertTrue(all(not m['human_reviewed'] for m in meta))
        with self.assertRaises(FileExistsError): prepare(self.public,self.conditions,self.out,100)

    def test_validation_detects_tampered_answer(self):
        path=self.out/'train.json';data=json.loads(path.read_text());data[0]['output']='임의 조작';path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): validate(self.out)

    def test_near_duplicate_clusters(self):
        text=''.join(chr(0xac00+(i*73)%2000) for i in range(300))
        a={'지원대상':text,'지원내용':text[::-1]}
        b={'지원대상':text,'지원내용':text[::-1][:-1]+'가'}
        self.assertEqual(len(cluster_records([a,b],threshold=0.90)),1)

    def test_compare_aligned_outputs_and_reject_mismatch(self):
        expected=json.loads((self.out/'test.json').read_text())[:2]
        def make(path, records):
            path.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in records))
        rows=[{'prompt':'test-'+str(i),'label':row['output'],'predict':row['output']} for i,row in enumerate(expected)]
        base=self.root/'base.jsonl';adapter=self.root/'adapter.jsonl';make(base,rows);make(adapter,rows)
        result=compare(self.out,base,adapter)
        self.assertEqual(result['examples_compared'],2)
        rows[0]['prompt']='different';make(adapter,rows)
        with self.assertRaisesRegex(ValueError,'일치하지'): compare(self.out,base,adapter)

    def test_yaml_configs_are_consistent(self):
        root=Path(__file__).resolve().parents[1]/'training/configs'
        train=yaml.safe_load((root/'qwen25_lora_pilot.yaml').read_text())
        base=yaml.safe_load((root/'qwen25_base_predict.yaml').read_text())
        adapter=yaml.safe_load((root/'qwen25_adapter_predict.yaml').read_text())
        self.assertEqual(train['template'],'qwen')
        self.assertEqual(train['max_steps'],20)
        self.assertEqual(train['eval_dataset'],'welfare_validation')
        self.assertEqual(base['eval_dataset'],adapter['eval_dataset'])
        self.assertEqual(base['model_revision'],adapter['model_revision'])
        self.assertEqual(adapter['adapter_name_or_path'],train['output_dir'])


class LocalProviderTest(unittest.TestCase):
    def recommendation(self):
        return Recommendation(id='test',title='테스트',status='unknown',reasons=[],benefit='원문',
            apply_period='확인 필요',source_url=None,collected_at=None,updated_at=None,
            freshness='확인 필요',missing_information=['age'],explanation='')

    def test_opt_in_client_and_settings(self):
        seen=[]
        def handler(request):
            seen.append(request)
            return httpx.Response(200,json={'choices':[{'message':{'content':'확인 필요'}}]})
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            model=LocalModel('http://localhost:9010/v1','test-model',client)
            self.assertEqual(model.explain(self.recommendation()),'확인 필요')
            self.assertEqual(seen[0].url.path,'/v1/chat/completions')
            self.assertEqual(self.recommendation().status,'unknown')
        built=build_model(Settings(model_provider='local',local_llm_base_url='http://localhost:9010',local_llm_model='name'))
        self.assertIsInstance(built,LocalModel)
        with self.assertRaises(ConfigurationError): LocalModel('http://name:password@localhost','model')

    def test_failure_is_sanitized(self):
        with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(500,text='secret-error'))) as client:
            model=LocalModel('http://localhost:9010','model',client)
            with self.assertRaises(ModelUnavailableError) as ctx: model.explain(self.recommendation())
            self.assertNotIn('secret-error',str(ctx.exception))

if __name__=='__main__': unittest.main()
