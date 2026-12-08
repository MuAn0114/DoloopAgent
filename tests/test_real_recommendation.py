"""가상 입력으로 실제 추천 경로의 검색·보류·선택적 설명을 확인한다."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app.rag.api import create_app as create_ingestion_app
from app.common.program_db.csv_import import make_records
from app.common.program_db.programs import prepare
from app.common.embedding.indexer import document_text
from app.rag.recommend_graph import make_recommendation_graph
from app.rag.recommend_graph import build_search_query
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
        self.assertNotIn('기관 심사', document_text(row))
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
        self.assertEqual(result['eligibility']['status'], 'conditions_matched')
        self.assertEqual(result['eligibility']['selection_criteria_original'], '기관 심사')
        self.assertNotIn('experimental_llm_explanation', result)

    def test_no_profile_reason_text(self):
        row = example()
        output = make_recommendation_graph(*components(row), None).invoke({'query': '주거', 'profile': {}})
        self.assertEqual(output['results'][0]['eligibility']['reason'],
                         '자격 항목(나이·성별·직업·가구·소득·특수·생애)을 입력하지 않아 지원조건 코드로 거르지 않았습니다. 공고에서 자격을 확인하세요.')

    def test_search_query_skips_none_job_value(self):
        self.assertEqual(build_search_query('주거', {'job': '해당없음', 'region': '서울'}), '주거 서울')
        self.assertEqual(build_search_query('주거', {'job': '구직자'}), '주거 구직자')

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
        self.assertEqual(output['results'][0]['eligibility']['status'], 'no_profile')

    def test_model_draft_cannot_change_eligibility_or_receive_profile(self):
        class Model:
            def explain(self, facts):
                self.value = facts
                return '신청 가능합니다'  # 위험한 문장도 검증 전 초안으로 분리
        model = Model()
        graph = make_recommendation_graph(*components(example()), model)
        result = graph.invoke({'query': '주거', 'profile': {'age': 25, 'income': '0~50%', 'region': '서울'},
                               'include_explanations': True})['results'][0]
        self.assertEqual(result['eligibility']['status'], 'conditions_matched')
        self.assertEqual(result['llm_explanation_status'], 'blocked')
        self.assertNotIn('신청 가능합니다', result['experimental_llm_explanation'])
        self.assertIn('검증 전', result['llm_explanation_notice'])
        self.assertNotIn('0~50%', str(model.value))
        self.assertNotIn('서울', str(model.value))
        self.assertNotIn('25', str(model.value))
        self.assertEqual(model.value['verified_fields'], ['age', 'income'])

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
        with patch('app.common.program_db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vector_db.store.VectorStore', return_value=vectors), \
             patch('app.common.embedding.embedding.get_embedder', return_value=embedder), \
             patch('app.rag.llm.build_model') as model:
            model.return_value.explain.return_value = '공식 공고를 확인하세요.'
            client = TestClient(create_ingestion_app())
            response = client.post('/database/recommend', json={'query': '주거', 'profile': {'age': 25, 'income': '0~50%'}})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['results'][0]['eligibility']['status'], 'conditions_matched')
            self.assertNotIn('0~50%', response.text)
            self.assertEqual(client.post('/database/recommend', json={'query': ' '}).status_code, 422)

    def test_profile_rejects_old_fields(self):
        programs, vectors, embedder = components(example())
        with patch('app.common.program_db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vector_db.store.VectorStore', return_value=vectors), \
             patch('app.common.embedding.embedding.get_embedder', return_value=embedder), \
             patch.dict('os.environ', {'MODEL_PROVIDER': 'disabled'}):
            client = TestClient(create_ingestion_app())
            for old in ({'employment': '구직자'}, {'income_band': '잘 모름'}):
                self.assertEqual(client.post('/database/recommend', json={'query': '주거', 'profile': old}).status_code, 422)
            self.assertEqual(client.post('/database/recommend', json={'query': '주거', 'profile': {'income': '0~50%'}}).status_code, 200)

    def test_profile_rejects_unknown_value(self):
        client = TestClient(create_ingestion_app())
        for bad in ({'job': '우주인'}, {'region': '화성'}, {'interests': ['임의']}, {'special': '없음'}):
            self.assertEqual(client.post('/database/recommend', json={'query': '주거', 'profile': bad}).status_code, 422)

    def test_search_accepts_profile(self):
        seen = {}
        class Graph:
            def invoke(self, state):
                seen.update(state)
                return {'results': []}
        with patch('app.rag.search_graph.make_database_graph', return_value=Graph()), \
             patch('app.common.program_db.programs.ProgramStore'), patch('app.common.vector_db.store.VectorStore'), \
             patch('app.common.embedding.embedding.get_embedder'):
            response = TestClient(create_ingestion_app()).post('/database/search', json={'query': '주거', 'profile': {'age': 25}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(seen['profile']['age'], 25)

    def test_eligibility_reports_verified_and_unverifiable(self):
        graph = make_recommendation_graph(*components(example()), None)
        result = graph.invoke({'query': '주거', 'profile': {'age': 25, 'job': '구직자', 'region': '서울'},
                               'include_explanations': False})['results'][0]['eligibility']
        self.assertEqual(result['verified_fields'], ['age', 'job'])
        self.assertEqual(result['not_provided_fields'], ['gender', 'household', 'income', 'special', 'life'])
        self.assertIn('region', result['unverifiable'])
        self.assertEqual(result['status'], 'conditions_matched')

    def test_disabled_model_still_returns_search_results(self):
        programs, vectors, embedder = components(example())
        with patch('app.common.program_db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vector_db.store.VectorStore', return_value=vectors), \
             patch('app.common.embedding.embedding.get_embedder', return_value=embedder), \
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
        with patch('app.common.program_db.programs.ProgramStore', return_value=programs), \
             patch('app.common.vector_db.store.VectorStore', return_value=vectors), \
             patch('app.common.embedding.embedding.get_embedder', return_value=embedder), \
             patch.dict('os.environ', {'MODEL_PROVIDER': 'external', 'OPENAI_API_KEY': ''}):
            response = TestClient(create_ingestion_app()).post('/database/recommend',
                       json={'query': '주거', 'include_explanations': True})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()['results'], [])

if __name__ == '__main__':
    unittest.main()
