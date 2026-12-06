"""2. 공고 수집 Pod: 정부24 API 호출, 정규화, 사업 저장과 큐 등록."""
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.collector.client import Gov24Client
from app.collector.runtime import CollectionRuntime
from app.collector.store import MemoryPreviewStore
from app.common.http_guard import check_origin, hide_validation_input


def create_app(client=None, mode='live') -> FastAPI:
    # 서비스는 실제 API만 사용하며 테스트에서만 대체 클라이언트를 주입한다.
    if mode not in ('live', 'test') or (mode == 'test' and client is None):
        raise ValueError('실제 API 모드 또는 테스트 클라이언트가 필요합니다.')
    def make_client():
        return client if client is not None else Gov24Client(os.getenv('GOV24_SERVICE_KEY', '').strip())

    runtime = CollectionRuntime(make_client, MemoryPreviewStore(), mode)
    app = FastAPI(title='공고 수집')
    hide_validation_input(app)

    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'mode': mode, 'persistent': False,
                'key_configured': bool(os.getenv('GOV24_SERVICE_KEY', '').strip()) if client is None else None}

    @app.get('/ingestion/latest')
    def latest():
        """호출만으로 정부 API를 다시 요청하지 않는다."""
        return runtime.latest()

    def execute(request: Request, origin: str):
        check_origin(request)
        code, result = runtime.collect(origin)
        return JSONResponse(status_code=code, content=result)

    @app.post('/ingestion/direct')
    @app.post('/ingestion/preview')  # 이전 로컬 호출 경로와 호환
    def direct(request: Request):
        return execute(request, 'direct')

    @app.post('/ingestion/n8n')
    def n8n(request: Request):
        # 이 경로는 호출자를 인증하지 않는다. 경로만으로 n8n 실행을 증명할 수 없다.
        return execute(request, 'n8n_endpoint')

    return app


app = create_app()
