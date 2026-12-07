"""가상 입력으로 실제 추천 경로의 검색·보류·선택적 설명을 확인한다."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.rag.api import create_app as create_ingestion_app
from app.common.db.csv_import import make_records
from app.common.db.programs import prepare
from app.common.vectors.indexer import document_text
from app.rag.recommend_graph import make_recommendation_graph
from tests.test_two_db import FakeEmbedder, FakePrograms, FakeVectors


def example():
    rows = [{'서비스ID': 'A', '서비스명': '가상 주거',
             '서비스목적요약': '가상 주거 목적', '선정기준': '기관 심사',
             '신청방법': '방문 신청', '서비스분야': '주거', '지원대상': '가상 대상',
             '지원내용': '가상 내용'}]
    record = make_records(rows, [{'서비스ID': 'A', 'JA0110': '19'}])[0][0]
    return prepare(record)


def components(row):
    hit = {'source_id': row['source_id'], 'source_hash': row['content_hash'], 'content': '가상 원문', 'similarity': 0.8}
    return FakePrograms([row]), FakeVectors([hit]), FakeEmbedder()


class RealRecommendationTest(unittest.TestCase):
    def test_csv_preserves_source_fields_and_hashes_search_fields(self):
        row = example()
        self.assertEqual(row['source_fields']['application_method'], '방문 신청')
        self.assertEqual(row['source_fields']['selection_criteria'], '기관 심사')
        self.assertEqual(row['conditions_raw'], [{'JA0110': '19'}])
        self.assertIn('선정 기준: 기관 심사', document_text(row))
        modified = prepare({**row, 'source_fields': {**row['source_fields'], 'selection_criteria': '새 기준'}})
        self.assertEqual(row['content_hash'], modified['content_hash'])
        changed_url = prepare({**row, 'source_url': 'https://example.org/'})
        self.assertEqual(row['content_hash'], changed_url['content_hash'])

    def test_api_normalization_keeps_documented_fields_and_prefers_detail(self):
        from app.collector.normalize import normalize
        listed = [{'서비스ID': 'A', '서비스명': '가상', '서비스목적요약': '목적', '신청방법': '목록 방법', '사용자구분': '개인'}]
        details = [{'서비스ID': 'A', '선정기준': '상세 기준', '신청방법': '상세 방법'}]
        programs, rejected = normalize(listed, details, [])
        self.assertEqual(rejected, [])
        self.assertEqual(programs[0].source_fields['purpose_summary'], '목적')
        self.assertEqual(programs[0].source_fields['selection_criteria'], '상세 기준')
        self.assertEqual(programs[0].source_fields['application_method'], '상세 방법')
        self.assertEqual(programs[0].source_fields['user_type'], '개인')

    def test_graph_does_not_interpret_codes_or_call_model_by_default(self):
        class NoModel:
            def explain(self, _): raise AssertionError('모델은 요청하지 않음')
        row = example()
        graph = make_recommendation_graph(*components(row), NoModel())
        output = graph.invoke({'query': '주거', 'profile': {'age': 18, 'region': '서울'}, 'include_explanations': False})
        result = output['results'][0]
        self.assertEqual(result['eligibility']['status'], 'unknown')
        self.assertEqual(result['eligibility']['selection_criteria_original'], '기관 심사')
        self.assertNotIn('experimental_llm_explanation', result)

    def test_no_results_never_calls_model(self):
        class NoModel:
            def explain(self, _): raise AssertionError('빈 결과에는 모델 불필요')
        graph = make_recommendation_graph(FakePrograms([]), FakeVectors(), FakeEmbedder(), NoModel())
        self.assertEqual(graph.invoke({'query': '없음', 'profile': {}, 'include_explanations': True})['results'], [])

    def test_missing_program_evidence_never_calls_model(self):
        class NoModel:
            def explain(self, _): raise AssertionError('근거가 없으면 모델 호출 불가')
        row = prepare({'source_id':'A', 'title':'내용 없는 사업', 'origin':'csv'})
        graph = make_recommendation_graph(*components(row), NoModel())
        output = graph.invoke({'query':'주거', 'profile':{}, 'include_explanations':True})
        self.assertEqual(output['results'][0]['llm_explanation_status'], 'insufficient_evidence')
        self.assertEqual(output['results'][0]['eligibility']['status'], 'unknown')

    def test_model_draft_cannot_change_eligibility_or_receive_profile(self):
        class Model:
            def explain(self, facts):
                self.value = facts
                return '신청 가능합니다'  # 위험한 문장도 검증 전 초안으로 분리
        model = Model()
        graph = make_recommendation_graph(*components(example()), model)
        result = graph.invoke({'query': '주거', 'profile': {'age': 25, 'income_band': '비공개'},
                               'include_explanations': True})['results'][0]
        self.assertEqual(result['eligibility']['status'], 'unknown')
        self.assertEqual(result['llm_explanation_status'], 'blocked')
        self.assertNotIn('신청 가능합니다', result['experimental_llm_explanation'])
        self.assertIn('검증 전', result['llm_explanation_notice'])
        self.assertNotIn('비공개', str(model.value))
        self.assertNotIn('25', str(model.value))

    def test_guard_blocks_known_contradiction_and_allows_noncommittal_draft(self):
        from app.rag.explanation_guard import guard_explanation
        program = {'target_description': '시청각 장애인 및 일반인'}
        risky = '공식 공고에서 신청 대상 여부에 대한 정보가 제공되지 않았습니다.'
        self.assertEqual(guard_explanation(risky, program)['status'], 'blocked')
        safe = '지원 대상은 공고 원문을 확인하고 사용자 정보를 추가로 살펴봐야 합니다.'
        self.assertEqual(guard_explanation(safe, program)['status'], 'unverified')

    def test_fastapi_calls_real_graph_without_echoing_profile(self):
        row = example()
        programs, vectors, embedder = components(row)
        with patch('app.common.db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vectors.store.VectorStore', return_value=vectors), \
             patch('app.common.vectors.embedding.get_embedder', return_value=embedder), \
             patch('app.rag.llm.build_model') as model:
            model.return_value.explain.return_value = '공식 공고를 확인하세요.'
            client = TestClient(create_ingestion_app())
            response = client.post('/database/recommend', json={'query': '주거', 'profile': {'age': 25, 'income_band': '비공개'}})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['results'][0]['eligibility']['status'], 'unknown')
            self.assertNotIn('비공개', response.text)
            self.assertEqual(client.post('/database/recommend', json={'query': ' '}).status_code, 422)

    def test_disabled_model_still_returns_search_results(self):
        programs, vectors, embedder = components(example())
        with patch('app.common.db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vectors.store.VectorStore', return_value=vectors), \
             patch('app.common.vectors.embedding.get_embedder', return_value=embedder), \
             patch('app.rag.llm.build_model') as build, \
             patch.dict('os.environ', {'MODEL_PROVIDER': 'disabled'}):
            response = TestClient(create_ingestion_app()).post('/database/recommend', json={'query': '주거'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['results'][0]['program']['title'], '가상 주거')
            self.assertFalse(response.json()['explanations_requested'])
            self.assertNotIn('experimental_llm_explanation', response.json()['results'][0])
            build.assert_not_called()

    def test_model_configuration_failure_is_sanitized(self):
        programs, vectors, embedder = components(example())
        with patch('app.common.db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vectors.store.VectorStore', return_value=vectors), \
             patch('app.common.vectors.embedding.get_embedder', return_value=embedder), \
             patch.dict('os.environ', {'MODEL_PROVIDER': 'external', 'OPENAI_API_KEY': ''}):
            response = TestClient(create_ingestion_app()).post('/database/recommend',
                       json={'query': '주거', 'include_explanations': True})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['results'], [])

if __name__ == '__main__':
    unittest.main()
