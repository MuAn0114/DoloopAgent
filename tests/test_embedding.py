import os
import unittest

from app.common.embedding.embedding import CHUNK_OVERLAP, CHUNK_TOKENS, MAX_TOKENS, Embedder, split_tokens
from app.common.embedding.indexer import document_text


def offsets_for(n):
    # 토큰마다 글자 두 개와 공백 하나를 차지하는 가상 오프셋
    return [(i * 3, i * 3 + 2) for i in range(n)]


class GetEmbedderTest(unittest.TestCase):
    def test_concurrent_first_calls_load_model_once(self):
        import threading, time
        from unittest.mock import patch
        from app.common.embedding import embedding
        made = []
        def slow_embedder():
            time.sleep(0.2); made.append(1); return object()
        with patch.object(embedding, 'Embedder', slow_embedder), patch.object(embedding, '_embedder', None):
            got = []
            threads = [threading.Thread(target=lambda: got.append(embedding.get_embedder())) for _ in range(8)]
            for t in threads: t.start()
            for t in threads: t.join()
        self.assertEqual(len(made), 1)
        self.assertEqual(len({id(g) for g in got}), 1)


class SplitTokensTest(unittest.TestCase):
    def test_split_covers_text_with_overlap(self):
        offsets = offsets_for(1000)
        text = ''.join(f'{i % 10}{i % 10} ' for i in range(1000))
        parts = split_tokens(offsets, text, CHUNK_TOKENS, CHUNK_OVERLAP)
        self.assertEqual(len(parts), 3)
        # 조각마다 토큰 수(두 글자 단위)가 400 이하다.
        starts = [0, 350, 700]
        for part, start in zip(parts, starts):
            end = min(start + 400, 1000)
            self.assertEqual(part, text[offsets[start][0]:offsets[end - 1][1]].strip())
            self.assertLessEqual(len(part.split()), 400)
        # 이웃 조각은 50토큰 겹친다.
        self.assertEqual(parts[0].split()[-50:], parts[1].split()[:50])
        self.assertEqual(parts[1].split()[-50:], parts[2].split()[:50])
        self.assertTrue(parts[-1].endswith(text.strip()[-2:]))

    def test_short_text_single_chunk(self):
        self.assertEqual(split_tokens(offsets_for(3), 'aa aa aa', 400, 50), ['aa aa aa'])

    def test_rejects_bad_size_or_overlap(self):
        for size, overlap in ((400, 400), (400, 450), (0, 0), (-5, 0)):
            with self.assertRaises(ValueError):
                split_tokens(offsets_for(30), 'x ' * 30, size, overlap)

    def test_empty_text_no_chunks(self):
        self.assertEqual(split_tokens([], '', 400, 50), [])


class FakeModel:
    def __init__(self): self.seen = []
    def embed(self, texts, batch_size=16):
        texts = list(texts)
        self.seen.append(texts)
        import numpy as np
        return [np.array([0.5, 0.25]) for _ in texts]


class PrefixTest(unittest.TestCase):
    def test_prefixes(self):
        model = FakeModel()
        embedder = Embedder(model=model)
        self.assertEqual(embedder.embed_passages(['가']), [[0.5, 0.25]])
        self.assertEqual(embedder.embed_query('나'), [0.5, 0.25])
        self.assertEqual(model.seen, [['passage: 가'], ['query: 나']])


class DocumentTextTest(unittest.TestCase):
    def test_document_text_fields(self):
        row = {'title': '사업', 'organization': '기관명', 'target_description': '대상', 'benefit_description': '혜택',
               'source_fields': {'service_field': '분야', 'purpose_summary': '목적', 'selection_criteria': '기준'}}
        self.assertEqual(document_text(row), '사업명: 사업\n서비스분야: 분야\n서비스목적요약: 목적\n지원대상: 대상\n지원내용: 혜택')
        text = document_text(row)
        self.assertNotIn('기관명', text)
        self.assertNotIn('기준', text)

    def test_empty_values_skipped(self):
        self.assertEqual(document_text({'title': '사업', 'source_fields': {}}), '사업명: 사업')


@unittest.skipUnless(os.getenv('RUN_MODEL_TESTS') == '1', '실제 모델 테스트는 RUN_MODEL_TESTS=1 이 필요합니다')
class RealModelTest(unittest.TestCase):
    def test_real_tokenizer_limit(self):
        embedder = Embedder()
        words = ['청년', '주거', '지원', '사업', '소득', '기준', '신청', '방법']
        text = ' '.join(words[i % 8] + str(i) for i in range(700))[:3000]
        self.assertEqual(len(text), 3000)
        parts = embedder.chunks(text)
        self.assertGreater(len(parts), 1)
        for part in parts:
            ids = embedder.split_tokenizer.encode('passage: ' + part, add_special_tokens=True).ids
            self.assertLessEqual(len(ids), MAX_TOKENS)
        vector = embedder.embed_query('청년 주거 지원')
        self.assertEqual(len(vector), 384)
        self.assertAlmostEqual(sum(x * x for x in vector) ** 0.5, 1.0, places=3)
