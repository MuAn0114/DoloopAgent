"""규칙 기반 대화 조건 추출과 템플릿 답변을 확인한다."""
import unittest

from app.common.profile_options import OPTIONS
from app.rag.chat_rules import condition_terms, extract, rules_reply


class ChatRulesTest(unittest.TestCase):
    def test_age_forms(self):
        for text in ('27살이야', '27세', '만 27세 구직자'):
            self.assertEqual(extract(text)['set']['age'], 27)

    def test_year_and_out_of_range_are_not_age(self):
        self.assertNotIn('age', extract('2027년 지원사업')['set'])
        self.assertNotIn('age', extract('200살')['set'])

    def test_keywords(self):
        got = extract('서울 사는 여자고 취준 중인데 월세 지원 있어?')['set']
        self.assertEqual((got['region'], got['gender'], got['job']), ('서울', '여', '구직자'))
        self.assertEqual(got['interests'], ['주거·자립'])
        self.assertEqual(extract('임산부 지원')['set']['life'], '임산부')
        self.assertEqual(extract('장애인 지원')['set']['special'], '장애인')
        self.assertEqual(extract('혼자 살아')['set']['household'], '1인가구')

    def test_set_values_are_valid_options(self):
        got = extract('27살 남자 대학생 한부모 다자녀 보훈 출산 서울 생활비 의료')['set']
        for key, options in OPTIONS.items():
            values = got.get(key)
            for value in (values if isinstance(values, list) else [values] if values else []):
                self.assertIn(value, options)
        self.assertEqual(got['job'], '대학생')
        self.assertEqual(got['life'], '출산/입양')
        self.assertIn('임신·출산', got['interests'])

    def test_particle_strip_keeps_short_words(self):
        self.assertIn('아이', extract('아이 돌봄 지원')['topic'])
        self.assertTrue(extract('청년이 받을 수 있는 거')['topic'].startswith('청년'))

    def test_no_substring_false_positives(self):
        self.assertNotIn('household', extract('1인당 지원금')['set'])
        self.assertNotIn('job', extract('직장어린이집')['set'])
        self.assertEqual(extract('1인가구')['set']['household'], '1인가구')

    def test_spelling_variants(self):
        self.assertEqual(extract('1인 가구 지원')['set']['household'], '1인가구')
        for text in ('직장에 다녀요', '직장을 다녀요', '직장다니고 있어'):
            self.assertEqual(extract(text)['set']['job'], '직장인')

    def test_clear_is_empty(self):
        self.assertEqual(extract('서울')['clear'], [])

    def test_topic_is_leftover_words(self):
        self.assertEqual(extract('청년 지원 사업 찾아줘')['topic'], '청년')
        self.assertIsNone(extract('고마워 더 보여줘')['topic'])
        self.assertIsNone(extract('27살')['topic'])

    def test_reply_and_terms(self):
        c = {'age': 27, 'job': '구직자', 'income': '0~50%', 'interests': ['주거·자립'], 'topic': '청년'}
        self.assertEqual(condition_terms(c), ['27세', '구직자', '0~50%', '주거·자립', '“청년”'])
        self.assertEqual(rules_reply(c, []), '조건에 맞는 사업이 없어요. 위의 조건 칩에서 하나를 지워 보세요.')
        reply = rules_reply(c, [{'program': {'title': 'A'}}, {'program': {'title': 'B'}}])
        self.assertIn('2개', reply)
        self.assertIn('27세', reply)
        self.assertIn('사는 지역', reply)

    def test_reply_has_no_sensitive_values(self):
        c = {'age': 27, 'job': '구직자', 'region': '서울', 'income': '0~50%', 'special': '장애인',
             'life': '임산부', 'interests': ['주거·자립']}
        self.assertIn('0~50%', condition_terms(c))
        reply = rules_reply(c, [{'program': {'title': 'A'}}])
        for word in ('0~50%', '장애인', '임산부'):
            self.assertNotIn(word, reply)
        self.assertIn('27세', reply)

    def test_reply_without_terms(self):
        self.assertTrue(rules_reply({}, [{}]).startswith('지원사업을 1개 찾았어요.'))
        self.assertIn('나이를', rules_reply({}, [{}]))


if __name__ == '__main__':
    unittest.main()
