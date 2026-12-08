"""/chat 엔드포인트: 검증, 규칙 모드, 폴백 안내, 오류 비노출."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.rag.api import create_app
from app.rag.recommend_graph import NOTICE

USER = {'role': 'user', 'content': 'a'}


class FakeGraph:
    def __init__(self, out=None, error=None):
        self.out, self.error, self.seen = out, error, None

    def invoke(self, state):
        self.seen = state
        if self.error:
            raise self.error
        return self.out


def result(**over):
    out = {'reply': '답', 'conditions': {'job': None}, 'results': [], 'mode': 'rules',
           'fallback': False, 'messages': ['internal'], 'changes': {'x': 1}}
    return {**out, **over}


def call(graph, body, env='disabled'):
    seen = {}

    def make(programs, vectors, embedder, model=None):
        seen['model'] = model
        return graph

    with patch.dict(os.environ, {'MODEL_PROVIDER': env}), \
            patch('app.rag.chat_graph.make_chat_graph', make), \
            patch('app.common.program_db.programs.ProgramStore'), \
            patch('app.common.vector_db.store.VectorStore'), \
            patch('app.common.embedding.embedding.get_embedder'):
        response = TestClient(create_app()).post('/chat', json=body)
    return response, seen


class ChatApiTest(unittest.TestCase):
    def test_validation(self):
        bodies = [{'messages': []}, {'messages': [{'role': 'user', 'content': '  '}]},
                  {'messages': [{'role': 'user', 'content': 'x' * 501}]},
                  {'messages': [USER] * 11},
                  {'messages': [{'role': 'assistant', 'content': 'a'}]},
                  {'messages': [{'role': 'system', 'content': 'a'}]},
                  {'messages': [USER], 'conditions': {'job': '우주비행사'}},
                  {'messages': [USER], 'extra': 1}]
        for body in bodies:
            graph = FakeGraph(result())
            response, _ = call(graph, body)
            self.assertEqual(response.status_code, 422, body)
            self.assertNotIn('우주비행사', response.text)
            self.assertIsNone(graph.seen)

    def test_rules_mode_when_disabled(self):
        graph = FakeGraph(result())
        response, seen = call(graph, {'messages': [USER]})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(seen['model'])
        data = response.json()
        self.assertEqual(set(data), {'reply', 'conditions', 'results', 'mode', 'fallback', 'fallback_notice', 'notice'})
        self.assertEqual(data['mode'], 'rules')
        self.assertIsNone(data['fallback_notice'])
        self.assertEqual(data['notice'], NOTICE)
        self.assertEqual(graph.seen['messages'], [USER])

    def test_model_built_lazily_when_enabled(self):
        _, seen = call(FakeGraph(result(mode='llm')), {'messages': [USER]}, env='external')
        self.assertIsNotNone(seen['model'])
        self.assertTrue(callable(seen['model'].complete))

    def test_fallback_notice(self):
        response, _ = call(FakeGraph(result(fallback=True)), {'messages': [USER]})
        self.assertEqual(response.json()['fallback_notice'], 'AI 연결에 실패해 간단한 답으로 대신했어요.')

    def test_db_failure_is_503_without_details(self):
        response, _ = call(FakeGraph(error=RuntimeError('SECRET')), {'messages': [USER]})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('SECRET', response.text)
        self.assertEqual(response.json(), {'message': '검색 DB 또는 임베딩 설정을 확인하세요.', 'results': []})


if __name__ == '__main__':
    unittest.main()
