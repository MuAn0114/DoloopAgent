"""5. FastAPI Pod: 웹 화면·회원·운영 조회를 직접 처리하고, 수집과 검색은 각 Pod로 전달한다."""
import os
from pathlib import Path
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from app.web.accounts import register_accounts
from app.common.http_guard import check_origin, hide_validation_input

WEB_DIR = Path(__file__).parent / 'static'


def create_app(transport=None, users=None, programs=None):
    app = FastAPI(title='Doloop')
    hide_validation_input(app)
    app.mount('/static', StaticFiles(directory=WEB_DIR), name='static')

    @app.get('/')
    def index():
        return FileResponse(WEB_DIR / 'index.html')

    @app.post('/recommend', status_code=410)
    def retired_recommend():
        return {'detail': '가상 데이터 추천은 제거됐습니다. 실제 데이터 검색은 /database/search를 이용하세요.'}

    @app.get('/database/programs')
    def database_programs():
        try:
            from app.common.program_db.programs import ProgramStore
            return {'source': 'program_db', 'results': ProgramStore().list(20)}
        except Exception:
            return JSONResponse(status_code=503, content={'message': '지원사업 DB 연결 또는 초기화 상태를 확인하세요.', 'results': []})

    @app.get('/jobs/status')
    def job_status():
        """사업 DB의 영속 큐를 조회한다. 작업을 실행하지 않는다."""
        try:
            from app.common.jobs import JobQueue
            result = JobQueue().summary()
            try:
                from app.common.redis_queue import connect_redis
                connect_redis().ping()
                result['delivery'] = {'status': 'available', 'message': 'Redis 연결 확인. 전달 및 작업 완료는 별도 확인이 필요합니다.'}
            except Exception:
                result['delivery'] = {'status': 'unavailable', 'message': 'Redis 연결 실패. DB에 등록된 작업은 복구 후 재전달됩니다.'}
            return result
        except Exception:
            return JSONResponse(status_code=503, content={'message': '작업 큐 DB 연결 또는 초기화 상태를 확인하세요.'})

    @app.post('/jobs/{job_id}/retry')
    def retry_job(job_id: int, request: Request):
        check_origin(request)
        if job_id < 1:
            raise HTTPException(status_code=422, detail='작업 번호를 확인하세요.')
        try:
            from app.common.jobs import JobQueue
            if not JobQueue().retry_failed(job_id):
                raise HTTPException(status_code=409, detail='현재 버전의 실패 작업만 재시도할 수 있습니다.')
            return {'status': 'queued', 'message': '작업을 다시 대기열에 등록했습니다.'}
        except HTTPException:
            raise
        except Exception:
            return JSONResponse(status_code=503, content={'message': '작업 큐를 확인하세요.'})

    @app.get('/healthz')
    def health():
        # 프로세스 생존 상태이며 하위 서비스의 준비를 보증하지 않는다.
        return {'status':'ok', 'service':'gateway'}

    register_accounts(app, users, programs)

    async def proxy(request: Request, env_name: str, suffix: str):
        check_origin(request)
        base = os.getenv(env_name, '').strip().rstrip('/')
        if not base:
            return JSONResponse(status_code=503, content={'status':'failed', 'message':'내부 서비스 주소 설정을 확인하세요.', 'results':[]})
        try:
            # 원문과 인증 정보는 로그에 남기지 않고, 브라우저의 민감한 헤더를 전달하지 않는다.
            # 전체 수집은 수 분 걸릴 수 있어 n8n과 같은 900초를 쓴다.
            read_timeout = 900.0 if env_name == 'COLLECTOR_URL' else 120.0
            async with httpx.AsyncClient(timeout=httpx.Timeout(read_timeout, connect=3.0),
                                         follow_redirects=False, trust_env=False, transport=transport) as client:
                response = await client.request(request.method, base + suffix, content=await request.body(),
                                               headers={'content-type':'application/json'})
                payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError('응답 형식 오류')
            return JSONResponse(status_code=response.status_code, content=payload)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, TypeError):
            message = '수집 서비스에 연결할 수 없습니다.' if env_name == 'COLLECTOR_URL' else '추천 서비스에 연결할 수 없습니다.'
            return JSONResponse(status_code=503, content={'status':'failed','message':message,'results':[]})

    @app.get('/ingestion/latest')
    async def latest(request: Request):
        return await proxy(request, 'COLLECTOR_URL', '/ingestion/latest')

    @app.post('/ingestion/direct')
    async def direct(request: Request):
        return await proxy(request, 'COLLECTOR_URL', '/ingestion/direct')

    @app.post('/ingestion/preview')
    async def preview(request: Request):
        return await proxy(request, 'COLLECTOR_URL', '/ingestion/preview')

    @app.post('/ingestion/n8n')
    async def legacy_n8n(request: Request):
        return await proxy(request, 'COLLECTOR_URL', '/ingestion/n8n')

    @app.post('/database/search')
    async def search(request: Request):
        return await proxy(request, 'LANGGRAPH_URL', '/database/search')

    @app.post('/database/recommend')
    async def recommend(request: Request):
        return await proxy(request, 'LANGGRAPH_URL', '/database/recommend')

    @app.post('/chat')
    async def chat(request: Request):
        return await proxy(request, 'LANGGRAPH_URL', '/chat')

    return app


app = create_app()
