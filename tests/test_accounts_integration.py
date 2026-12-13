"""회원 저장소와 메인화면 조회 SQL을 실제 테스트 DB에서 검증한다."""
import os
import unittest
import uuid
from datetime import date


@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 테스트 DB가 필요합니다')
class AccountsDbTest(unittest.TestCase):
    def setUp(self):
        from app.common.db_cli import initialize
        initialize()
        self.tag = uuid.uuid4().hex[:8]

    def tearDown(self):
        from app.common.db_connection import connect_db
        with connect_db('PROGRAM') as conn:
            conn.execute('DELETE FROM users WHERE email LIKE %s', (f'%{self.tag}%',))
            conn.execute('DELETE FROM programs WHERE source_id LIKE %s', (f'IT-{self.tag}-%',))

    def test_user_session_profile_roundtrip(self):
        from app.common.program_db.users import UserStore
        store, email = UserStore(), f'it-{self.tag}@example.com'
        uid = store.create(email, 'hash')
        self.assertIsNotNone(uid)
        self.assertIsNone(store.create(email, 'hash'))
        self.assertEqual(store.find_by_email(email)['id'], uid)
        store.create_session(uid, f'tok-{self.tag}', 14)
        self.assertEqual(store.user_for_session(f'tok-{self.tag}')['email'], email)
        self.assertIsNone(store.get_profile(uid))
        profile = {'age': 30, 'gender': '여', 'job': '직장인', 'household': None, 'income': '0~50%', 'special': '해당없음',
                   'life': None, 'region': '부산', 'interests': ['보건·의료']}
        store.save_profile(uid, profile)
        store.save_profile(uid, {**profile, 'age': 31})
        self.assertEqual(store.get_profile(uid), {**profile, 'age': 31})
        store.delete_session(f'tok-{self.tag}')
        self.assertIsNone(store.user_for_session(f'tok-{self.tag}'))

    def test_google_identity_creates_once_and_refuses_taken_email(self):
        from app.common.program_db.users import UserStore
        store, email = UserStore(), f'g-{self.tag}@example.com'
        uid, created = store.login_identity('google', f'sub-{self.tag}', email)
        self.assertTrue(created)
        self.assertEqual(store.login_identity('google', f'sub-{self.tag}', email), (uid, False))
        self.assertIsNone(store.find_by_email(email)['password_hash'])
        store.create(f'pw-{self.tag}@example.com', 'hash')
        self.assertIsNone(store.login_identity('google', f'other-{self.tag}', f'pw-{self.tag}@example.com'))

    def test_profile_migration_runs_once(self):
        from app.common.db_connection import connect_db
        from app.common.db_cli import initialize
        from app.common.program_db.users import UserStore
        store = UserStore(); uid = store.create(f'mig-{self.tag}@example.com', 'hash')
        try:
            with connect_db('PROGRAM') as conn:
                conn.execute('DELETE FROM schema_version WHERE version=7')
                conn.execute("INSERT INTO user_profiles(user_id, employment, income_band) VALUES (%s,%s,%s)",
                             (uid, '재직자', '기준 중위소득 50% 이하'))
            initialize()
            got = store.get_profile(uid)
            self.assertEqual((got['job'], got['income']), ('직장인', '0~50%'))
            with connect_db('PROGRAM') as conn:
                conn.execute('UPDATE user_profiles SET job=NULL, income=NULL WHERE user_id=%s', (uid,))
            initialize()
            got = store.get_profile(uid)
            self.assertEqual((got['job'], got['income']), (None, None))
        finally:
            initialize()

    def test_expired_session_is_rejected(self):
        from app.common.program_db.users import UserStore
        store = UserStore(); uid = store.create(f'exp-{self.tag}@example.com', 'hash')
        store.create_session(uid, f'old-{self.tag}', -1)
        self.assertIsNone(store.user_for_session(f'old-{self.tag}'))

    def test_by_field_and_closing_soon(self):
        from app.common.program_db.programs import ProgramStore
        store = ProgramStore()
        def rec(n, period, field):
            return {'source_id': f'IT-{self.tag}-{n}', 'title': f'테스트 {n}', 'origin': 'test', 'application_period': period,
                    'source_fields': {'service_field': field}}
        store.upsert_many([rec(1, '2099.01.01 ~ 2099.03.31', f'분야{self.tag}'), rec(2, '2099. 2. 1. ~ 2. 10.', f'분야{self.tag}'),
                           rec(3, '2000.01.01 ~ 2000.02.01', '기타'), rec(4, '2099.01.01 ~ 예산 소진 시', '기타')])
        self.assertEqual({r['source_id'] for r in store.by_field(f'분야{self.tag}', 10)}, {f'IT-{self.tag}-1', f'IT-{self.tag}-2'})
        mine = [r for r in store.closing_soon(date(2098, 12, 1), 1000) if r['source_id'].startswith(f'IT-{self.tag}')]
        self.assertEqual([(r['source_id'], r['deadline']) for r in mine],
                         [(f'IT-{self.tag}-2', '2099-02-10'), (f'IT-{self.tag}-1', '2099-03-31')])


if __name__ == '__main__': unittest.main()
