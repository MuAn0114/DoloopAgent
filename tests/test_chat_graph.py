import json
import unittest

from app.common.program_db.csv_import import make_records
from app.common.program_db.programs import prepare
from app.rag.chat_graph import ChatConditions, make_chat_graph, merge, sanitize
from app.rag.chat_rules import rules_reply
from app.rag.errors import ModelUnavailableError
from tests.test_two_db import FakeEmbedder, FakePrograms, FakeVectors

EMPTY_REPLY = '조건에 맞는 사업이 없어요. 위의 조건 칩에서 하나를 지워 보세요.'


def row(i):
    rows = [{'서비스ID': f'P{i}', '서비스명': f'가상 주거 {i}', '서비스목적요약': '목적', '서비스분야': '주거',
             '지원대상': '대상', '지원내용': '내용'}]
    return prepare(make_records(rows, [{'서비스ID': f'P{i}', 'JA0110': '19', 'JA0111': '39'}])[0][0])


def build(count=1, ids=None, model=None):
    rows = [row(i) for i in range(count)]
    hits = [{'source_id': r['source_id'], 'source_hash': r['content_hash'], 'content': '원문',
             'similarity': 0.9 - i / 100} for i, r in enumerate(rows)]
    programs, embedder = FakePrograms(rows, ids=ids), FakeEmbedder()
    return make_chat_graph(programs, FakeVectors(hits), embedder, model), programs, embedder


def msg(text):
    return [{'role': 'user', 'content': text}]


class FakeModel:
    def __init__(self, understood='{"set":{},"clear":[],"topic":null}', reply='[1] 추천해요.', error=None):
        self.understood, self.reply, self.error, self.reply_calls = understood, reply, error, 0

    def complete(self, instructions, data, max_tokens=300):
        if self.error:
            raise self.error
        if '"set"' in instructions:
            return self.understood
        self.reply_calls += 1
        return self.reply


class ChatGraphTest(unittest.TestCase):
    def run_graph(self, graph, text, conditions=None):
        return graph.invoke({'messages': msg(text), 'conditions': conditions or {}})

    def test_age_only_finds_programs_rules_mode(self):
        graph, programs, _ = build()
        out = self.run_graph(graph, '25살')
        self.assertEqual(out['conditions']['age'], 25)
        self.assertEqual(out['mode'], 'rules')
        self.assertEqual(len(out['results']), 1)
        self.assertFalse(out['fallback'])
        self.assertEqual(programs.profiles[0]['age'], 25)
        self.assertNotIn('topic', programs.profiles[0])

    def test_out_of_range_age_gives_empty_reply_without_model(self):
        model = FakeModel('{"set":{"age":50},"clear":[],"topic":null}')
        graph, _, _ = build(ids=[], model=model)
        out = self.run_graph(graph, '50살')
        self.assertEqual(out['results'], [])
        self.assertEqual(out['reply'], EMPTY_REPLY)
        self.assertEqual(model.reply_calls, 0)

    def test_cleared_condition_stays_cleared(self):
        graph, _, _ = build()
        out = self.run_graph(graph, '더 보여줘', {'age': None, 'topic': '청년'})
        self.assertIsNone(out['conditions']['age'])
        self.assertEqual(out['conditions']['topic'], '청년')

    def test_no_condition_words_keep_conditions_and_search(self):
        graph, _, _ = build()
        out = self.run_graph(graph, '고마워', {'age': 25, 'region': '서울'})
        self.assertEqual(out['conditions']['age'], 25)
        self.assertEqual(out['conditions']['region'], '서울')
        self.assertEqual(len(out['results']), 1)

    def test_everything_cleared_searches_generic(self):
        graph, _, embedder = build()
        out = self.run_graph(graph, '더 보여줘')
        self.assertEqual(embedder.queries, ['지원 사업'])
        self.assertEqual(len(out['results']), 1)

    def test_llm_out_of_option_values_dropped(self):
        model = FakeModel('{"set":{"job":"우주비행사","age":300,"region":"화성"},"clear":[],"topic":null}')
        graph, _, _ = build(model=model)
        out = self.run_graph(graph, '아무말')
        self.assertIsNone(out['conditions']['job'])
        self.assertIsNone(out['conditions']['age'])
        self.assertIsNone(out['conditions']['region'])
        self.assertEqual(out['mode'], 'llm')

    def test_llm_unparsable_falls_back(self):
        graph, _, _ = build(model=FakeModel('문장'))
        out = self.run_graph(graph, '25살')
        self.assertEqual((out['mode'], out['fallback']), ('rules', True))
        self.assertEqual(out['conditions']['age'], 25)

    def test_llm_failure_falls_back(self):
        graph, _, _ = build(model=FakeModel(error=ModelUnavailableError('x')))
        out = self.run_graph(graph, '25살')
        self.assertEqual((out['mode'], out['fallback']), ('rules', True))
        self.assertEqual(out['reply'], rules_reply(out['conditions'], out['results']))

    def test_reply_failure_falls_back(self):
        class M(FakeModel):
            def complete(self, instructions, data, max_tokens=300):
                if '"set"' in instructions:
                    return self.understood
                raise ModelUnavailableError('x')
        graph, _, _ = build(model=M())
        out = self.run_graph(graph, '25살')
        self.assertEqual((out['mode'], out['fallback']), ('rules', True))

    def test_blocked_reply_falls_back_to_rules_reply(self):
        graph, _, _ = build(model=FakeModel(reply='[1] 신청 자격이 충족합니다.'))
        out = self.run_graph(graph, '25살')
        self.assertEqual(out['reply'], rules_reply(out['conditions'], out['results']))
        self.assertEqual((out['mode'], out['fallback']), ('llm', False))

    def test_llm_mode_ok(self):
        graph, _, _ = build(model=FakeModel())
        out = self.run_graph(graph, '25살')
        self.assertEqual(out['reply'], '[1] 추천해요.')
        self.assertEqual((out['mode'], out['fallback']), ('llm', False))

    def test_interests_union_and_sensitive_kept_in_conditions(self):
        graph, programs, _ = build()
        out = self.run_graph(graph, '월세', {'interests': ['고용·창업'], 'income': '0~50%'})
        self.assertEqual(out['conditions']['interests'], ['고용·창업', '주거·자립'])
        self.assertEqual(out['conditions']['income'], '0~50%')
        self.assertEqual(programs.profiles[0]['income'], '0~50%')

    def test_results_capped_at_five(self):
        graph, _, _ = build(count=7)
        self.assertEqual(len(self.run_graph(graph, '25살')['results']), 5)

    def test_sanitize_drops_invalid_parts(self):
        out = sanitize({'set': {'age': True, 'gender': '남', 'bogus': 1, 'interests': ['없음'], 'job': 3},
                        'clear': ['age', 'nope', 5], 'topic': ' ' + 'ㄱ' * 150})
        self.assertEqual(out['set'], {'gender': '남'})
        self.assertEqual(out['clear'], ['age'])
        self.assertEqual(len(out['topic']), 100)
        self.assertEqual(sanitize({'set': {}, 'clear': 'age', 'topic': '  '}),
                         {'set': {}, 'clear': [], 'topic': None})

    def test_sensitive_values_never_reach_model(self):
        sensitive = ('0~50%', '장애인', '임산부')

        class Recorder(FakeModel):
            def __init__(self):
                super().__init__()
                self.inputs = []

            def complete(self, instructions, data, max_tokens=300):
                self.inputs.append(data)
                return super().complete(instructions, data, max_tokens)

        model = Recorder()
        graph, _, _ = build(model=model)
        conditions = {'age': 27, 'income': '0~50%', 'special': '장애인', 'life': '임산부'}
        messages = [{'role': 'user', 'content': '안녕'},
                    {'role': 'assistant', 'content': rules_reply(conditions, [{}]) + ' 0~50%·장애인·임산부 조건'},
                    {'role': 'user', 'content': '더 보여줘'}]
        out = graph.invoke({'messages': messages, 'conditions': conditions})
        self.assertEqual(out['mode'], 'llm')
        self.assertEqual(model.reply_calls, 1)
        self.assertEqual(len(model.inputs), 2)
        for data in model.inputs:
            for word in sensitive:
                self.assertNotIn(word, data)

    def test_understand_ignores_earlier_user_messages(self):
        class AgeIfSeen(FakeModel):
            def __init__(self):
                super().__init__()
                self.understand_inputs = []

            def complete(self, instructions, data, max_tokens=300):
                if '"set"' in instructions:
                    self.understand_inputs.append(data)
                    if '27살' in data:
                        return '{"set":{"age":27},"clear":[],"topic":null}'
                return super().complete(instructions, data, max_tokens)

        model = AgeIfSeen()
        graph, _, _ = build(model=model)
        messages = [{'role': 'user', 'content': '27살'}, {'role': 'assistant', 'content': '...'},
                    {'role': 'user', 'content': '더 보여줘'}]
        out = graph.invoke({'messages': messages, 'conditions': {'age': None}})
        self.assertEqual(len(model.understand_inputs), 1)
        self.assertNotIn('27살', model.understand_inputs[0])
        self.assertIsNone(out['conditions']['age'])

    def test_merge_clear_then_set(self):
        out = merge({'age': 20, 'interests': ['생활안정'], 'topic': 'a'},
                    {'set': {'gender': '여'}, 'clear': ['age', 'interests'], 'topic': None})
        self.assertIsNone(out['age'])
        self.assertEqual(out['interests'], [])
        self.assertEqual(out['gender'], '여')
        self.assertEqual(out['topic'], 'a')


if __name__ == '__main__':
    unittest.main()
