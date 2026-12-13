"""회원가입·로그인(이메일·Google)·검색 기본값과 메인화면용 사업 조회. 웹을 서빙하는 gateway에서만 연다."""
import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import httpx
from anyio import CapacityLimiter, to_thread
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.common.http_guard import check_origin
from app.common.profile_options import INTERESTS, OPTIONS, RecommendationProfile as ProfileBody

COOKIE = 'doloop_session'
SESSION_DAYS = 14
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}
OAUTH_COOKIE = 'doloop_oauth'
GOOGLE_AUTH = 'https://accounts.google.com/o/oauth2/v2/auth'
GOOGLE_TOKEN = 'https://oauth2.googleapis.com/token'
GOOGLE_USERINFO = 'https://openidconnect.googleapis.com/v1/userinfo'


def google_config():
    """(client_id, client_secret, redirect_uri). 하나라도 없으면 Google 로그인을 끈다."""
    values = tuple(os.getenv(k, '').strip() for k in ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET', 'GOOGLE_REDIRECT_URI'))
    return values if all(values) else None


def hash_password(password):
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **SCRYPT)
    return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${salt.hex()}${key.hex()}"


def verify_password(password, stored):
    try:
        _, n, r, p, salt, key = stored.split('$')
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(actual.hex(), key)
    except (ValueError, AttributeError):
        return False


# 존재하지 않는 이메일도 같은 시간만큼 해시해 가입 여부를 응답 시간으로 알 수 없게 한다.
DUMMY_HASH = hash_password(secrets.token_hex(8))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


def register_accounts(app: FastAPI, users=None, programs=None, transport=None):
    def user_store():
        if users is not None: return users
        from app.common.program_db.users import UserStore
        return UserStore()

    def program_store():
        if programs is not None: return programs
        from app.common.program_db.programs import ProgramStore
        return ProgramStore()

    def start_session(response: Response, user_id):
        token = secrets.token_urlsafe(32)
        user_store().create_session(user_id, token_hash(token), SESSION_DAYS)
        # 로컬 http 개발 환경을 위해 Secure는 설정으로 켠다. 운영(https)에서는 반드시 true.
        response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite='lax',
                            secure=os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true', path='/')

    def current_user(request: Request):
        token = request.cookies.get(COOKIE)
        return user_store().user_for_session(token_hash(token)) if token else None

    def require_user(request: Request):
        user = current_user(request)
        if not user:
            raise HTTPException(status_code=401, detail='로그인이 필요합니다.')
        return user

    def normalize_email(raw):
        email = raw.strip().lower()
        if not EMAIL.match(email):
            raise HTTPException(status_code=422, detail='이메일 형식을 확인하세요.')
        return email

    def db_unavailable():
        return JSONResponse(status_code=503, content={'message': '회원 DB 연결 또는 초기화 상태를 확인하세요.'})

    @app.get('/profile/options')
    def profile_options():
        return OPTIONS

    # 비밀번호 해시 1회에 메모리 16MiB·약 50ms가 든다. 가입·로그인은 전용 스레드 4개에서만 돌려서
    # 요청이 몰려도 메모리를 다 쓰거나 다른 화면 요청의 스레드를 차지하지 않게 한다(대기 요청은 스레드 없이 기다린다).
    auth_lane = CapacityLimiter(4)

    @app.post('/auth/signup', status_code=201)
    async def signup(body: Credentials, request: Request, response: Response):
        return await to_thread.run_sync(do_signup, body, request, response, limiter=auth_lane)

    @app.post('/auth/login')
    async def login(body: Credentials, request: Request, response: Response):
        return await to_thread.run_sync(do_login, body, request, response, limiter=auth_lane)

    def do_signup(body: Credentials, request: Request, response: Response):
        check_origin(request)
        email = normalize_email(body.email)
        try:
            user_id = user_store().create(email, hash_password(body.password))
            if user_id is None:
                raise HTTPException(status_code=409, detail='이미 가입된 이메일입니다.')
            start_session(response, user_id)
        except HTTPException:
            raise
        except Exception:
            return db_unavailable()
        return {'user': {'email': email}, 'profile': None}

    def do_login(body: Credentials, request: Request, response: Response):
        check_origin(request)
        email = normalize_email(body.email)
        try:
            user = user_store().find_by_email(email)
            # Google로만 가입한 회원(비밀번호 없음)도 같은 시간만큼 해시한다.
            stored = user['password_hash'] if user and user['password_hash'] else DUMMY_HASH
            if not verify_password(body.password, stored) or not user or not user['password_hash']:
                raise HTTPException(status_code=401, detail='이메일 또는 비밀번호가 맞지 않습니다.')
            start_session(response, user['id'])
            profile = user_store().get_profile(user['id'])
        except HTTPException:
            raise
        except Exception:
            return db_unavailable()
        return {'user': {'email': user['email']}, 'profile': profile}

    @app.post('/auth/logout')
    def logout(request: Request, response: Response):
        check_origin(request)
        token = request.cookies.get(COOKIE)
        if token:
            try: user_store().delete_session(token_hash(token))
            except Exception: pass  # DB 장애여도 브라우저 쿠키는 지운다.
        response.delete_cookie(COOKIE, path='/')
        return {'status': 'ok'}

    @app.get('/auth/google/login')
    def google_login():
        config = google_config()
        if not config:
            raise HTTPException(status_code=404, detail='Google 로그인이 설정되지 않았습니다.')
        client_id, _, redirect_uri = config
        # state는 CSRF, PKCE verifier는 코드 가로채기를 막는다. 둘 다 이 브라우저의 짧은 쿠키에만 둔다.
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        query = urlencode({'client_id': client_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
                           'scope': 'openid email', 'state': state, 'code_challenge': challenge,
                           'code_challenge_method': 'S256', 'prompt': 'select_account'})
        response = RedirectResponse(f'{GOOGLE_AUTH}?{query}', status_code=302)
        response.set_cookie(OAUTH_COOKIE, f'{state}.{verifier}', max_age=600, httponly=True, samesite='lax',
                            secure=os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true', path='/auth/google')
        return response

    def google_account(code, verifier, config):
        """인가 코드를 Google 계정(sub, 이메일)으로 바꾼다. 확인된 이메일이 아니면 None."""
        client_id, client_secret, redirect_uri = config
        # 토큰과 사용자 정보는 Google과 TLS로 직접 주고받으므로 ID 토큰 서명 검증 대신 userinfo를 쓴다.
        with httpx.Client(timeout=10.0, follow_redirects=False, transport=transport) as client:
            token = client.post(GOOGLE_TOKEN, data={'code': code, 'client_id': client_id, 'client_secret': client_secret,
                                                    'redirect_uri': redirect_uri, 'grant_type': 'authorization_code',
                                                    'code_verifier': verifier})
            token.raise_for_status()
            info = client.get(GOOGLE_USERINFO, headers={'Authorization': f"Bearer {token.json()['access_token']}"})
            info.raise_for_status()
            info = info.json()
        email = str(info.get('email') or '').strip().lower()
        if not info.get('sub') or info.get('email_verified') is not True or not EMAIL.match(email):
            return None
        return str(info['sub']), email

    @app.get('/auth/google/callback')
    def google_callback(request: Request, code: str = '', state: str = ''):
        def back(reason):
            response = RedirectResponse(f'/#/login?error={reason}', status_code=302)
            response.delete_cookie(OAUTH_COOKIE, path='/auth/google')
            return response
        config = google_config()
        saved_state, _, verifier = request.cookies.get(OAUTH_COOKIE, '').partition('.')
        if not config or not code or not state or not verifier or not hmac.compare_digest(saved_state, state):
            return back('google')
        try:
            account = google_account(code, verifier, config)
            if not account:
                return back('google')
            result = user_store().login_identity('google', *account)
            if result is None:
                return back('email_taken')
            user_id, created = result
            response = RedirectResponse('/#/onboarding' if created else '/#/', status_code=302)
            response.delete_cookie(OAUTH_COOKIE, path='/auth/google')
            start_session(response, user_id)
            return response
        except Exception:
            # 코드·토큰·Google 응답 원문은 남기지 않는다.
            return back('google')

    @app.get('/auth/me')
    def me(request: Request):
        try:
            user = current_user(request)
            return {'user': {'email': user['email']} if user else None,
                    'profile': user_store().get_profile(user['id']) if user else None,
                    'google_login': google_config() is not None}
        except Exception:
            return db_unavailable()

    @app.get('/me/profile')
    def get_profile(request: Request):
        try:
            return {'profile': user_store().get_profile(require_user(request)['id'])}
        except HTTPException:
            raise
        except Exception:
            return db_unavailable()

    @app.put('/me/profile')
    def put_profile(body: ProfileBody, request: Request):
        check_origin(request)
        profile = body.model_dump()
        try:
            user_store().save_profile(require_user(request)['id'], profile)
        except HTTPException:
            raise
        except Exception:
            return db_unavailable()
        return {'profile': profile}

    @app.get('/programs/by-field')
    def by_field(field: str, limit: int = 6):
        if field not in INTERESTS:
            raise HTTPException(status_code=422, detail='분야를 확인하세요.')
        try:
            return {'field': field, 'results': program_store().by_field(field, max(1, min(limit, 30)))}
        except Exception:
            return JSONResponse(status_code=503, content={'message': '지원사업 DB 연결 또는 초기화 상태를 확인하세요.', 'results': []})

    @app.get('/programs/closing-soon')
    def closing_soon(limit: int = 6):
        today = datetime.now(ZoneInfo('Asia/Seoul')).date()
        try:
            return {'notice': '신청기한 원문에 날짜가 적힌 사업만 표시합니다.',
                    'results': program_store().closing_soon(today, max(1, min(limit, 30)))}
        except Exception:
            return JSONResponse(status_code=503, content={'message': '지원사업 DB 연결 또는 초기화 상태를 확인하세요.', 'results': []})
