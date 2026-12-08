"""RUN_DB_INTEGRATION=1: 자격 필터와 ID 제한 벡터 검색 통합 테스트."""
import os
import unittest
from uuid import uuid4
from app.common.db_connection import connect_db
from app.common.program_db.programs import ProgramStore
from app.common.db_cli import initialize
from app.common.vector_db.store import VectorStore
from app.common.embedding.embedding import MODEL_ID


@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 DB가 필요합니다')
class EligibilityFilterIntegration(unittest.TestCase):
    def setUp(self):
        initialize()
        tag = 'test-' + uuid4().hex
        names = ('age', 'male', 'female', 'seeker', 'disabled', 'biz', 'missing', 'ambig', 'corp',
                 'hh', 'inc', 'life')
        self.ids = {n: f'{tag}-{n}' for n in names}
        base = {'JA0110': '20', 'JA0111': '39'}
        conds = {'age': base, 'male': {**base, 'JA0101': 'Y'}, 'female': {**base, 'JA0102': 'Y'},
                 'seeker': {**base, 'JA0327': 'Y'}, 'disabled': {**base, 'JA0328': 'Y'},
                 'biz': {**base, 'JA1101': 'Y'}, 'hh': {**base, 'JA0404': 'Y'},
                 'inc': {**base, 'JA0201': 'Y'}, 'life': {**base, 'JA0302': 'Y'}}
        rows = {n: [conds[n]] for n in conds}
        rows.update(missing=[], ambig=[base, {**base, 'JA0101': 'Y'}], corp=[base])
        self.store = ProgramStore()
        self.store.upsert_many([{'source_id': self.ids[n], 'title': '가상 ' + n, 'origin': 'test',
                                 'conditions_raw': rows[n],
                                 'source_fields': {'user_type': '법인' if n == 'corp' else '개인'}} for n in names])
        self.addCleanup(self.cleanup)

    def cleanup(self):
        ids = list(self.ids.values())
        with connect_db('VECTOR') as conn: conn.execute('DELETE FROM document_vectors WHERE source_id = ANY(%s)', (ids,))
        with connect_db('PROGRAM') as conn: conn.execute('DELETE FROM programs WHERE source_id = ANY(%s)', (ids,))

    def found(self, profile):
        mine = set(self.ids.values())
        got = set(self.store.eligible_ids(profile)) & mine
        return {n for n, i in self.ids.items() if i in got}

    def test_empty_profile_excludes_only_business(self):
        self.assertEqual(self.found({}), {'age', 'male', 'female', 'seeker', 'disabled', 'hh', 'inc', 'life'})

    def test_missing_ambiguous_and_non_personal_always_excluded(self):
        for profile in ({}, {'age': 25}, {'special': '해당없음'}):
            got = self.found(profile)
            self.assertFalse(got & {'missing', 'ambig', 'corp', 'biz'}, profile)

    def test_household_income_life(self):
        self.assertIn('hh', self.found({'household': '1인가구'}))
        self.assertNotIn('hh', self.found({'household': '다자녀가구'}))
        self.assertIn('inc', self.found({'income': '0~50%'}))
        self.assertNotIn('inc', self.found({'income': '51~75%'}))
        self.assertIn('life', self.found({'life': '임산부'}))
        self.assertNotIn('life', self.found({'life': '해당없음'}))

    def test_special_none_admits_unrestricted_program(self):
        got = self.found({'special': '해당없음'})
        self.assertIn('age', got)
        self.assertNotIn('disabled', got)

    def test_age_bounds(self):
        self.assertNotIn('age', self.found({'age': 19}))
        self.assertIn('age', self.found({'age': 20}))
        self.assertIn('age', self.found({'age': 39}))
        self.assertNotIn('age', self.found({'age': 40}))

    def test_gender(self):
        m, f = self.found({'gender': '남'}), self.found({'gender': '여'})
        self.assertIn('male', m); self.assertNotIn('female', m)
        self.assertIn('female', f); self.assertNotIn('male', f)

    def test_job(self):
        self.assertNotIn('seeker', self.found({'job': '직장인'}))
        self.assertIn('seeker', self.found({'job': '구직자'}))
        self.assertIn('seeker', self.found({}))

    def test_special(self):
        self.assertNotIn('disabled', self.found({'special': '해당없음'}))
        self.assertIn('disabled', self.found({'special': '장애인'}))

    def test_search_restricted_to_source_ids(self):
        vectors = VectorStore()
        vec = [1.0] + [0.0] * 383
        a, b = self.ids['age'], self.ids['male']
        for sid in (a, b): vectors.replace(sid, MODEL_ID, 'h', ['조각'], [vec])
        hits = vectors.search(MODEL_ID, vec, 50, source_ids=[a])
        self.assertEqual({h['source_id'] for h in hits}, {a})
        both = {h['source_id'] for h in vectors.search(MODEL_ID, vec, 200)}
        self.assertTrue({a, b} <= both)


if __name__ == '__main__': unittest.main()
