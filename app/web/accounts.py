"""회원가입·로그인·검색 기본값과 메인화면용 사업 조회. 웹을 서빙하는 gateway에서만 연다."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

from anyio import CapacityLimiter, to_thread
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.common.http_guard import check_origin
from app.common.profile_options import INTERESTS, OPTIONS, RecommendationProfile as ProfileBody, invalid_fields

COOKIE = 'doloop_session'
SESSION_DAYS = 14
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
SCRYPT = {'n': 2 ** 14, 'r': 8, 'p': 1}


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


def register_accounts(app: FastAPI, users=None, programs=None):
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
            if not verify_password(body.password, user['password_hash'] if user else DUMMY_HASH) or not user:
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

    @app.get('/auth/me')
    def me(request: Request):
        try:
            user = current_user(request)
            return {'user': {'email': user['email']} if user else None,
                    'profile': user_store().get_profile(user['id']) if user else None}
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
        if invalid_fields(profile):
            raise HTTPException(status_code=422, detail='선택지에 있는 값만 저장할 수 있습니다.')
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
