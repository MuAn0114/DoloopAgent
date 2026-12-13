"""회원·검색 기본값·메인화면 API를 DB 없이 검증한다."""
import base64
import hashlib
import os
import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from app.web.accounts import COOKIE, hash_password, verify_password
from app.web.api import create_app
from app.common.program_db.programs import deadline


class FakeUsers:
    def __init__(self): self.users, self.sessions, self.profiles = {}, {}, {}
    def create(self, email, password_hash):
        if any(u['email'] == email for u in self.users.values()): return None
        uid = len(self.users) + 1; self.users[uid] = {'id': uid, 'email': email, 'password_hash': password_hash}; return uid
    def login_identity(self, provider, subject, email):
        key = (provider, subject)
        if key in getattr(self, 'identities', {}): return self.identities[key], False
        uid = self.create(email, None)
        if uid is None: return None
        self.identities = {**getattr(self, 'identities', {}), key: uid}; return uid, True
    def find_by_email(self, email): return next((u for u in self.users.values() if u['email'] == email), None)
    def create_session(self, user_id, token_hash, days): self.sessions[token_hash] = user_id
    def user_for_session(self, token_hash):
        uid = self.sessions.get(token_hash); return self.users[uid] if uid else None
    def delete_session(self, token_hash): self.sessions.pop(token_hash, None)
    def get_profile(self, user_id): return self.profiles.get(user_id)
    def save_profile(self, user_id, profile): self.profiles[user_id] = profile


class FakePrograms:
    def by_field(self, field, limit): return [{'source_id': 'A', 'title': 'a', 'field': field}][:limit]
    def closing_soon(self, today, limit): return [{'source_id': 'B', 'title': 'b', 'deadline': '2099-01-01'}]


class Broken:
    def __getattr__(self, name):
        def fail(*args): raise RuntimeError('TEST_FAKE_SECRET')
        return fail


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.users = FakeUsers()
        self.client = TestClient(create_app(users=self.users, programs=FakePrograms()))

    def signup(self, email='Me@Example.com', password='password123'):
        return self.client.post('/auth/signup', json={'email': email, 'password': password})

    def test_password_hash_roundtrip(self):
        stored = hash_password('비밀번호123')
        self.assertTrue(verify_password('비밀번호123', stored))
        self.assertFalse(verify_password('wrong-pass', stored))
        self.assertFalse(verify_password('x', 'garbage'))
        self.assertNotIn('비밀번호123', stored)

    def test_signup_login_logout_and_cookie_flags(self):
        response = self.signup()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['user']['email'], 'me@example.com')
        cookie = response.headers['set-cookie'].lower()
        self.assertIn('httponly', cookie); self.assertIn('samesite=lax', cookie)
        # 세션 토큰 원문은 저장소에 남지 않는다.
        self.assertNotIn(self.client.cookies[COOKIE], self.users.sessions)
        self.assertEqual(self.client.get('/auth/me').json()['user']['email'], 'me@example.com')
        self.assertEqual(self.signup().status_code, 409)

        self.client.post('/auth/logout')
        self.assertIsNone(self.client.get('/auth/me').json()['user'])
        self.assertEqual(self.client.post('/auth/login', json={'email': 'me@example.com', 'password': 'wrong-pass'}).status_code, 401)
        self.assertEqual(self.client.post('/auth/login', json={'email': 'nobody@example.com', 'password': 'password123'}).status_code, 401)
        self.assertEqual(self.client.post('/auth/login', json={'email': 'ME@example.com', 'password': 'password123'}).status_code, 200)
        self.assertIsNotNone(self.client.get('/auth/me').json()['user'])

    def test_auth_runs_at_most_four_at_once_and_other_pages_stay_up(self):
        import threading, time
        from unittest.mock import patch
        running, peak, lock = [0], [0], threading.Lock()
        def slow_verify(*_):
            with lock: running[0] += 1; peak[0] = max(peak[0], running[0])
            time.sleep(0.2)
            with lock: running[0] -= 1
            return False
        # 실제 서버처럼 이벤트 루프 하나에서 요청을 동시에 처리한다.
        with TestClient(create_app(users=FakeUsers(), programs=FakePrograms())) as client, \
             patch('app.web.accounts.verify_password', slow_verify):
            login = lambda: client.post('/auth/login', json={'email': 'a@b.co', 'password': 'password123'})
            threads = [threading.Thread(target=login) for _ in range(12)]
            for t in threads: t.start()
            time.sleep(0.05)
            started = time.perf_counter()
            self.assertEqual(client.get('/profile/options').status_code, 200)
            self.assertLess(time.perf_counter() - started, 0.15)
            for t in threads: t.join(timeout=5)
        self.assertEqual(peak[0], 4)

    def test_input_validation_and_cross_origin(self):
        self.assertEqual(self.signup(email='not-an-email').status_code, 422)
        self.assertEqual(self.signup(password='short').status_code, 422)
        blocked = self.client.post('/auth/signup', json={'email': 'a@b.co', 'password': 'password123'},
                                   headers={'Origin': 'https://elsewhere.example'})
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(self.users.users, {})

    def test_profile_requires_login_and_valid_options(self):
        options = self.client.get('/profile/options').json()
        self.assertIn('서울', options['region']); self.assertIn('고용·창업', options['interests'])
        self.assertEqual(self.client.get('/me/profile').status_code, 401)
        self.assertEqual(self.client.put('/me/profile', json={'region': '서울'}).status_code, 401)
        self.signup()
        profile = {'age': 27, 'gender': '여', 'job': '구직자', 'income': '0~50%', 'region': '서울', 'interests': ['고용·창업']}
        self.assertEqual(self.client.put('/me/profile', json=profile).status_code, 200)
        saved = self.client.get('/me/profile').json()['profile']
        full = {'age': None, 'gender': None, 'job': None, 'household': None, 'income': None, 'special': None,
                'life': None, 'region': None, 'interests': []}
        self.assertEqual(saved, {**full, **profile})
        for extra in ({'special': '해당없음'}, {'life': '해당없음'}, {'job': '해당없음'}):
            self.assertEqual(self.client.put('/me/profile', json={**profile, **extra}).status_code, 200, extra)
        self.assertEqual(self.client.put('/me/profile', json=profile).status_code, 200)
        self.assertEqual(self.client.put('/me/profile', json={**profile, 'job': '우주인'}).status_code, 422)
        self.assertEqual(self.client.put('/me/profile', json={'employment': '구직자'}).status_code, 422)
        self.assertEqual(self.client.put('/me/profile', json={**profile, 'region': '화성'}).status_code, 422)
        self.assertEqual(self.client.put('/me/profile', json={**profile, 'interests': ['임의']}).status_code, 422)
        self.assertEqual(self.client.put('/me/profile', json={**profile, 'age': 200}).status_code, 422)
        self.assertEqual(self.client.get('/me/profile').json()['profile'], saved)

    def test_home_program_endpoints(self):
        self.assertEqual(self.client.get('/programs/by-field', params={'field': '주거·자립'}).json()['results'][0]['field'], '주거·자립')
        self.assertEqual(self.client.get('/programs/by-field', params={'field': '없는분야'}).status_code, 422)
        self.assertEqual(self.client.get('/programs/closing-soon').json()['results'][0]['source_id'], 'B')

    def test_db_failure_is_sanitized(self):
        client = TestClient(create_app(users=Broken(), programs=Broken()))
        for response in (client.post('/auth/signup', json={'email': 'a@b.co', 'password': 'password123'}),
                         client.get('/programs/closing-soon'),
                         client.get('/programs/by-field', params={'field': '생활안정'})):
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('TEST_FAKE_SECRET', response.text)

    def test_deadline_parsing(self):
        cases = {
            '2026. 3. 3.(화) ~ 2026. 9. 2.(수) / 6개월간': date(2026, 9, 2),
            '2026. 1. 1. ~ 12. 31.(예산소진 시 종료)': date(2026, 12, 31),
            '2026.04.06.(월) 10:00~04.24.(금) 18:00': date(2026, 4, 24),
            '(1차) 2026년 5월 22일~6월 22일 (2차) 2026년 8월 12일~ 9월 9일': date(2026, 9, 9),
            '2026년 7월 15일까지 신청': date(2026, 7, 15),
            '2025-07-14 ~ 예산소진 시까지': None,
            '검사일로부터 6개월 이내(2026. 1. 1. 이후인 건에 한하여 지원)': None,
            '2026.01.01 ~ 2026.02.30': None,
            '상시신청': None, None: None,
        }
        for text, expected in cases.items():
            self.assertEqual(deadline(text), expected, text)

class GoogleLoginTest(unittest.TestCase):
    ENV = {'GOOGLE_CLIENT_ID': 'cid', 'GOOGLE_CLIENT_SECRET': 'csecret',
           'GOOGLE_REDIRECT_URI': 'http://localhost:3000/auth/google/callback'}

    def setUp(self):
        self.users, self.calls = FakeUsers(), []
        self.userinfo = {'sub': 'g-1', 'email': 'Me@Gmail.com', 'email_verified': True}
        def google(request):
            self.calls.append(request)
            if request.url.path == '/token': return httpx.Response(200, json={'access_token': 'at'})
            return httpx.Response(200, json=self.userinfo)
        self.client = TestClient(create_app(transport=httpx.MockTransport(google), users=self.users, programs=FakePrograms()),
                                 follow_redirects=False)
        patcher = patch.dict(os.environ, self.ENV); patcher.start(); self.addCleanup(patcher.stop)

    def start(self):
        response = self.client.get('/auth/google/login')
        self.assertEqual(response.status_code, 302)
        return parse_qs(urlparse(response.headers['location']).query)

    def test_disabled_without_settings(self):
        with patch.dict(os.environ, {'GOOGLE_CLIENT_SECRET': ''}):
            self.assertEqual(self.client.get('/auth/google/login').status_code, 404)
            self.assertFalse(self.client.get('/auth/me').json()['google_login'])
        self.assertTrue(self.client.get('/auth/me').json()['google_login'])

    def test_login_creates_user_then_reuses_it(self):
        query = self.start()
        self.assertEqual(query['client_id'], ['cid']); self.assertEqual(query['code_challenge_method'], ['S256'])
        response = self.client.get('/auth/google/callback', params={'code': 'c', 'state': query['state'][0]})
        self.assertEqual(response.headers['location'], '/#/onboarding')
        self.assertEqual(self.client.get('/auth/me').json()['user']['email'], 'me@gmail.com')
        # PKCE: 토큰 요청의 verifier가 처음 보낸 challenge와 맞아야 한다.
        verifier = parse_qs(self.calls[0].content.decode())['code_verifier'][0]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(challenge, query['code_challenge'][0])
        self.assertEqual(self.calls[1].headers['authorization'], 'Bearer at')
        query = self.start()
        response = self.client.get('/auth/google/callback', params={'code': 'c', 'state': query['state'][0]})
        self.assertEqual(response.headers['location'], '/#/')
        self.assertEqual(len(self.users.users), 1)
        # Google로만 가입한 회원은 비밀번호 로그인이 안 된다.
        self.assertEqual(self.client.post('/auth/login', json={'email': 'me@gmail.com', 'password': 'password123'}).status_code, 401)

    def test_rejects_bad_state_unverified_email_and_taken_email(self):
        self.start()
        response = self.client.get('/auth/google/callback', params={'code': 'c', 'state': 'forged'})
        self.assertEqual(response.headers['location'], '/#/login?error=google')
        self.assertEqual(self.calls, [])
        self.userinfo['email_verified'] = False
        response = self.client.get('/auth/google/callback', params={'code': 'c', 'state': self.start()['state'][0]})
        self.assertEqual(response.headers['location'], '/#/login?error=google')
        self.userinfo['email_verified'] = True
        self.client.post('/auth/signup', json={'email': 'me@gmail.com', 'password': 'password123'})
        self.client.cookies.clear()
        response = self.client.get('/auth/google/callback', params={'code': 'c', 'state': self.start()['state'][0]})
        self.assertEqual(response.headers['location'], '/#/login?error=email_taken')
        self.assertIsNone(self.client.get('/auth/me').json()['user'])

    def test_google_failure_is_sanitized(self):
        self.client = TestClient(create_app(transport=httpx.MockTransport(lambda r: httpx.Response(500, text='TEST_FAKE_SECRET')),
                                            users=self.users, programs=FakePrograms()), follow_redirects=False)
        response = self.client.get('/auth/google/callback', params={'code': 'c', 'state': self.start()['state'][0]})
        self.assertEqual(response.headers['location'], '/#/login?error=google')
        self.assertNotIn('TEST_FAKE_SECRET', response.text)


if __name__ == '__main__': unittest.main()
