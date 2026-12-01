"""공공데이터 수집 확인용 로컬 API. 추천 API와는 독립적이다."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.gov24_ingestion.client import Gov24Client
from app.gov24_ingestion.runtime import CollectionRuntime
from app.gov24_ingestion.store import MemoryPreviewStore

WEB_DIR = Path(__file__).parent / 'web'

class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)


def create_ingestion_app(client=None, mode='live') -> FastAPI:
    # 서비스는 실제 API만 사용하며 테스트에서만 대체 클라이언트를 주입한다.
    if mode not in ('live', 'test') or (mode == 'test' and client is None):
        raise ValueError('실제 API 모드 또는 테스트 클라이언트가 필요합니다.')
    def make_client():
        return client if client is not None else Gov24Client(os.getenv('GOV24_SERVICE_KEY', '').strip())

    runtime = CollectionRuntime(make_client, MemoryPreviewStore(), mode)
    app = FastAPI(title='공공서비스 수집 확인 (로컬 전용)')
    app.mount('/static', StaticFiles(directory=WEB_DIR), name='static')

    def check_origin(request: Request):
        # 브라우저의 다른 사이트가 사용자의 수집 버튼을 대신 누르는 것을 막는다.
        origin = request.headers.get('origin')
        if origin and urlsplit(origin).netloc != request.headers.get('host'):
            raise HTTPException(status_code=403, detail='허용되지 않은 요청 출처입니다.')

    @app.get('/')
    def index():
        return FileResponse(WEB_DIR / 'index.html')

    @app.get('/healthz')
    def health():
        return {'status': 'ok', 'mode': mode, 'persistent': False,
                'key_configured': bool(os.getenv('GOV24_SERVICE_KEY', '').strip()) if client is None else None}

    @app.post('/recommend', status_code=410)
    def retired_recommend():
        return {'detail': '가상 데이터 추천은 제거됐습니다. 실제 데이터 검색은 /database/search를 이용하세요.'}

    @app.get('/ingestion/latest')
    def latest():
        """호출만으로 정부 API를 다시 요청하지 않는다."""
        return runtime.latest()

    @app.get('/database/programs')
    def database_programs():
        try:
            from app.storage.programs import ProgramStore
            return {'source': 'program_db', 'results': ProgramStore().list(20)}
        except Exception:
            return JSONResponse(status_code=503, content={'message': '지원사업 DB 연결 또는 초기화 상태를 확인하세요.', 'results': []})

    @app.post('/database/search')
    def database_search(body: SearchRequest, request: Request):
        check_origin(request)
        if not body.query.strip():
            raise HTTPException(status_code=422, detail='검색어를 입력하세요.')
        try:
            from app.langgraph_workflow.database_graph import make_database_graph
            from app.storage.programs import ProgramStore
            from app.vector_search.embedding import get_embedder
            from app.vector_search.store import VectorStore
            result = make_database_graph(ProgramStore(), VectorStore(), get_embedder()).invoke({'query': body.query.strip()})
            return {'source': 'vector_db_and_program_db', 'notice': '의미 검색 결과이며 신청 자격을 확정하지 않습니다.', **result}
        except Exception:
            return JSONResponse(status_code=503, content={'message': 'DB 또는 임베딩 모델 설정과 인덱싱 상태를 확인하세요.', 'results': []})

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


app = create_ingestion_app()
