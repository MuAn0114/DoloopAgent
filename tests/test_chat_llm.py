import json
import unittest

import httpx

from app.rag.chat_llm import public_conditions, reply_ok, understand, write_reply
from app.rag.errors import ModelUnavailableError
from app.rag.llm import OpenAIModel


class FakeModel:
    def __init__(self, out):
        self.out, self.calls, self.instructions = out, [], []

    def complete(self, instructions, input, max_output_tokens):
        self.instructions.append(instructions)
        self.calls.append(input)
        return self.out


class ChatLlmTest(unittest.TestCase):
    C = {'age': 27, 'income': '0~50%', 'special': '장애인', 'life': '임산부', 'job': None, 'interests': []}

    def test_public_conditions_drop_sensitive(self):
        self.assertEqual(public_conditions(self.C), {'age': 27})

    def test_understand_sends_only_message_and_public_conditions(self):
        m = FakeModel('{"set": {"job": "구직자"}, "clear": ["age"], "topic": "청년"}')
        self.assertEqual(understand(m, '구직 중이야', self.C), {'set': {'job': '구직자'}, 'clear': ['age'], 'topic': '청년'})
        for word in ('0~50%', '장애인', '임산부'):
            self.assertNotIn(word, m.calls[0])
        self.assertIn('"set"', m.instructions[0])

    def test_understand_accepts_fenced_json_and_rejects_garbage(self):
        self.assertEqual(understand(FakeModel('```json\n{"set": {}, "clear": [], "topic": null}\n```'), 'x', {})['set'], {})
        for bad in ('그냥 문장', '[1,2]', '{"set": "x"}'):
            with self.assertRaises(ValueError):
                understand(FakeModel(bad), 'x', {})

    def test_write_reply_input_excludes_sensitive(self):
        m = FakeModel('[1] 추천해요')
        write_reply(m, [{'role': 'user', 'content': '안녕'}], self.C, [{'program': {'title': 'A', 'target_description': 't'}}])
        for word in ('0~50%', '장애인', '임산부'):
            self.assertNotIn(word, m.calls[0])

    def test_reply_ok(self):
        rs = [{'program': {'title': '청년 월세 지원'}}, {'program': {'title': '구직활동 지원금'}}]
        self.assertTrue(reply_ok('[1] 청년 월세 지원을 추천해요.', rs))
        self.assertFalse(reply_ok('[3] 다른 사업도 있어요.', rs))
        self.assertFalse(reply_ok('「청년 창업 대출」도 좋아요.', rs))
        self.assertFalse(reply_ok('[1] 신청 자격이 충족합니다.', rs))

    def test_reply_ok_checks_bracketed_and_other_quoted_names(self):
        rs = [{'program': {'title': '청년 월세 지원'}}, {'program': {'title': '구직활동 지원금'}}]
        for text in ('[청년 창업 대출]도 좋아요.', '‘청년 창업 대출’도 좋아요.', "'청년 창업 대출'도 좋아요.",
                     '《청년 창업 대출》도 좋아요.'):
            self.assertFalse(reply_ok(text, rs), text)
        for text in ('[1] [청년 월세 지원]을 추천해요.', '‘구직활동 지원금’도 있어요.', "'청년 월세'도 봐요.",
                     '《청년 월세 지원》을 보세요.', '[1] [참고] 확인해 보세요.'):
            self.assertTrue(reply_ok(text, rs), text)

    def test_write_reply_history_has_only_user_messages(self):
        m = FakeModel('[1] 추천해요')
        messages = [{'role': 'user', 'content': f'u{i}'} for i in range(8)]
        messages.insert(7, {'role': 'assistant', 'content': '비밀 답변'})
        write_reply(m, messages, {}, [{'program': {'title': 'A'}}])
        history = json.loads(m.calls[0])['history']
        self.assertEqual(history, [{'role': 'user', 'content': f'u{i}'} for i in range(2, 8)])


class OpenAIModelCompleteTest(unittest.TestCase):
    def test_explain_still_works(self):
        seen = []

        def handler(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={'status': 'completed', 'output': [
                {'type': 'message', 'content': [{'type': 'output_text', 'text': '설명입니다'}]}]})

        model = OpenAIModel('k', 'm', client=httpx.Client(transport=httpx.MockTransport(handler)))
        self.assertEqual(model.explain({'a': 1}), '설명입니다')
        self.assertEqual(set(seen[0]), {'model', 'instructions', 'input', 'max_output_tokens'})
        self.assertEqual(seen[0]['max_output_tokens'], 300)

    def test_complete_raises_on_500(self):
        model = OpenAIModel('k', 'm', client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(500))))
        with self.assertRaises(ModelUnavailableError):
            model.complete('i', 'x', 10)


if __name__ == '__main__':
    unittest.main()
