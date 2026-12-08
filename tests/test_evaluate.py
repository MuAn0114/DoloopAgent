import os
import unittest

from app.common.embedding.embedding import Embedder
from app.common.embedding.evaluate import MiniLMEmbedder, rank_programs, score


class FakeEmbedder:
    """사업명(텍스트)별로 정해진 조각과 벡터를 돌려주는 가짜 임베더."""
    vectors = {'a1': [1, 0], 'a2': [0, 1], 'b1': [0.6, 0.8], 'q': [0, 1]}

    def chunks(self, text):
        return text.split('|')

    def embed_passages(self, texts):
        return [self.vectors[t] for t in texts]

    def embed_query(self, text):
        return self.vectors[text]


class ScoreTest(unittest.TestCase):
    def test_score(self):
        rankings = {'q1': ['x', 'y', 'T', 'z'], 'q2': ['a', 'b']}
        expected = {'q1': {'T'}, 'q2': {'nope'}}
        result = score(rankings, expected, k=10)
        self.assertEqual(result['hit_at_k'], 0.5)
        self.assertAlmostEqual(result['mrr'], 1 / 6, places=4)

    def test_score_respects_k_and_skips_empty_expected(self):
        rankings = {'q1': ['x', 'y', 'T'], 'q2': ['a']}
        expected = {'q1': {'T'}, 'q2': set()}
        result = score(rankings, expected, k=2)
        self.assertEqual(result, {'hit_at_k': 0.0, 'mrr': 0.0})
        self.assertEqual(score({'q2': ['a']}, {'q2': set()}), {'hit_at_k': 0.0, 'mrr': 0.0})


class RankProgramsTest(unittest.TestCase):
    def test_rank_programs_uses_best_chunk(self):
        programs = [{'source_id': 'A', 'text': 'a1|a2'}, {'source_id': 'B', 'text': 'b1'}]
        # A의 두 번째 조각이 질문과 같아 최고 유사도 1.0, B는 0.8이다.
        ranked = rank_programs(FakeEmbedder(), programs, ['q'], k=10, text_of=lambda p: p['text'])
        self.assertEqual(ranked['q'], ['A', 'B'])

    def test_rank_programs_limits_k(self):
        programs = [{'source_id': 'A', 'text': 'a1'}, {'source_id': 'B', 'text': 'b1'}]
        ranked = rank_programs(FakeEmbedder(), programs, ['q'], k=1, text_of=lambda p: p['text'])
        self.assertEqual(ranked['q'], ['B'])


@unittest.skipUnless(os.getenv('RUN_MODEL_TESTS') == '1', '실제 모델 테스트는 RUN_MODEL_TESTS=1일 때만 실행한다.')
class RealModelSmokeTest(unittest.TestCase):
    def test_both_models_rank(self):
        programs = [{'source_id': 'rent', 'title': '청년 월세 지원', 'target_description': '무주택 청년'},
                    {'source_id': 'job', 'title': '구직자 취업 지원금', 'target_description': '구직자'},
                    {'source_id': 'med', 'title': '임산부 의료비 지원', 'target_description': '임산부'}]
        for cls in (MiniLMEmbedder, Embedder):
            ranked = rank_programs(cls(), programs, ['임산부 병원비'], k=3)
            self.assertEqual(len(ranked['임산부 병원비']), 3)


if __name__ == '__main__':
    unittest.main()
