"""JA 지원조건 → 자격 컬럼 계산을 검증한다."""
import unittest

from app.common.conditions import CONDITION_COLUMNS, derive_conditions


def one(row, user_type='개인'):
    return derive_conditions([row], user_type)


class DeriveConditionsTest(unittest.TestCase):
    def test_partial_group_is_restriction(self):
        r = one({'JA0327': 'Y', 'JA0320': 'Y'})
        self.assertEqual(r['job_targets'], ['대학생', '구직자'])

    def test_all_or_none_is_no_restriction(self):
        r = one({f'JA020{i}': 'Y' for i in range(1, 6)})
        self.assertIsNone(r['income_targets'])
        self.assertIsNone(one({})['income_targets'])

    def test_none_value_is_real_value(self):
        self.assertEqual(one({'JA0322': 'Y'})['job_targets'], ['해당없음'])
        self.assertEqual(one({'JA0410': 'Y'})['hh_targets'], ['해당없음'])

    def test_gender_only(self):
        self.assertEqual(one({'JA0101': 'Y'})['gender_target'], '남')
        self.assertEqual(one({'JA0102': 'Y'})['gender_target'], '여')
        self.assertIsNone(one({'JA0101': 'Y', 'JA0102': 'Y'})['gender_target'])
        self.assertIsNone(one({})['gender_target'])

    def test_age(self):
        r = one({'JA0110': '19', 'JA0111': 34})
        self.assertEqual((r['age_start'], r['age_end']), (19, 34))
        self.assertIsNone(one({'JA0110': '19', 'JA0111': ''})['age_end'])
        self.assertIsNone(one({'JA0110': 'abc'})['age_start'])

    def test_business_only(self):
        self.assertTrue(one({'JA1101': 'Y'})['business_only'])
        biz = {c: 'Y' for c in ('JA1101', 'JA1102', 'JA1103', 'JA1201', 'JA1202', 'JA1299')}
        self.assertFalse(one(biz)['business_only'])
        self.assertTrue(one({'JA2101': 'Y'})['business_only'])

    def test_personal_target(self):
        self.assertTrue(derive_conditions([{}], '개인, 소상공인')['personal_target'])
        self.assertFalse(derive_conditions([{}], '법인/시설/단체')['personal_target'])
        self.assertIsNone(derive_conditions([{}], None)['personal_target'])

    def test_status(self):
        for raw, status in (([], 'missing'), ([{'JA0101': 'Y'}, {}], 'ambiguous')):
            r = derive_conditions(raw, '개인')
            self.assertEqual(r['conditions_status'], status)
            self.assertEqual(set(r), set(CONDITION_COLUMNS))
            self.assertFalse(r['business_only'])
            self.assertTrue(r['personal_target'])
            for k in CONDITION_COLUMNS:
                if k not in ('business_only', 'personal_target', 'conditions_status'):
                    self.assertIsNone(r[k], k)
        self.assertEqual(one({})['conditions_status'], 'ok')

    def test_value_forms(self):
        for v in ('Y', ' y ', True):
            self.assertEqual(one({'JA0101': v})['gender_target'], '남', v)
        for v in ('', None, 'N'):
            self.assertIsNone(one({'JA0101': v})['gender_target'], v)


class ConditionRobustnessTest(unittest.TestCase):
    def test_identical_rows_collapse_to_ok(self):
        row = {'JA0110': '20', 'JA0111': '39', 'JA0327': 'Y'}
        r = derive_conditions([dict(row), dict(row)], '개인')
        self.assertEqual(r['conditions_status'], 'ok')
        self.assertEqual(r['age_start'], 20)
        self.assertEqual(r['job_targets'], ['구직자'])

    def test_distinct_rows_stay_ambiguous(self):
        r = derive_conditions([{'JA0110': '20'}, {'JA0110': '30'}], '개인')
        self.assertEqual(r['conditions_status'], 'ambiguous')
        self.assertIsNone(r['age_start'])

    def test_age_accepts_integral_floats_and_strings(self):
        for v in (19.0, '19.0', ' 19 ', 19):
            self.assertEqual(one({'JA0110': v})['age_start'], 19, v)

    def test_age_rejects_non_integral_or_non_numeric(self):
        for v in (19.5, '19.5', 'abc', '', None, True, float('nan'), float('inf'), '1e2x'):
            self.assertIsNone(one({'JA0110': v})['age_start'], v)


if __name__ == '__main__':
    unittest.main()
