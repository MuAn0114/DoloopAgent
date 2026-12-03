"""공공데이터 수집 확인용 로컬 API. 추천 API와는 독립적이다."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.gov24_ingestion.client import Gov24Client
from app.gov24_ingestion.runtime import CollectionRuntime
from app.gov24_ingestion.store import MemoryPreviewStore

WEB_DIR = Path(__file__).parent / 'web'

class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)

class RecommendationProfile(BaseModel):
    age: int | None = Field(default=None, ge=0, le=120)
    region: str | None = Field(default=None, max_length=80)
    employment: str | None = Field(default=None, max_length=80)
    income_band: str | None = Field(default=None, max_length=80)
    interests: list[str] = Field(default_factory=list, max_length=10)

class RealRecommendationRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    profile: RecommendationProfile = Field(default_factory=RecommendationProfile)
    # 이전 클라이언트가 명시적으로 외부 모델 호출을 거부한 경우 무시하지 않는다.
    include_explanations: bool | None = None

def create_ingestion_app(client=None, mode='live') -> FastAPI:
    # 서비스는 실제 API만 사용하며 테스트에서만 대체 클라이언트를 주입한다.
    if mode not in ('live', 'test') or (mode == 'test' and client is None):
        raise ValueError('실제 API 모드 또는 테스트 클라이언트가 필요합니다.')
    def make_client():
        return client if client is not None else Gov24Client(os.getenv('GOV24_SERVICE_KEY', '').strip())

    runtime = CollectionRuntime(make_client, MemoryPreviewStore(), mode)
    app = FastAPI(title='공공서비스 수집 확인 (로컬 전용)')
    app.mount('/static', StaticFiles(directory=WEB_DIR), name='static')

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        # 기본 검증 오류는 입력값을 되돌릴 수 있으므로 프로필 원문을 포함하지 않는다.
        return JSONResponse(status_code=422, content={'message': '입력 형식과 길이를 확인하세요.'})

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

    @app.get('/jobs/status')
    def job_status():
        """사업 DB의 영속 큐를 조회한다. 작업을 실행하지 않는다."""
        try:
            from app.job_queue.store import JobQueue
            return JobQueue().summary()
        except Exception:
            return JSONResponse(status_code=503, content={'message': '작업 큐 DB 연결 또는 초기화 상태를 확인하세요.'})

    @app.post('/jobs/{job_id}/retry')
    def retry_job(job_id: int, request: Request):
        check_origin(request)
        if job_id < 1:
            raise HTTPException(status_code=422, detail='작업 번호를 확인하세요.')
        try:
            from app.job_queue.store import JobQueue
            if not JobQueue().retry_failed(job_id):
                raise HTTPException(status_code=409, detail='현재 버전의 실패 작업만 재시도할 수 있습니다.')
            return {'status': 'queued', 'message': '작업을 다시 대기열에 등록했습니다.'}
        except HTTPException:
            raise
        except Exception:
            return JSONResponse(status_code=503, content={'message': '작업 큐를 확인하세요.'})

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

    @app.post('/database/recommend')
    def real_recommend(body: RealRecommendationRequest, request: Request):
        """검색 근거를 외부 모델에 전달하며 자격 판정은 보류한다."""
        check_origin(request)
        if not body.query.strip() or any(len(interest) > 80 for interest in body.profile.interests):
            raise HTTPException(status_code=422, detail='검색어와 관심 분야 길이를 확인하세요.')
        if body.include_explanations is False:
            raise HTTPException(status_code=422, detail='모델 없이 검색하려면 /database/search를 사용하세요.')
        from app.errors import ConfigurationError, ModelUnavailableError
        from app.services.real_recommendation import NOTICE, make_recommendation_graph

        class LazyModel:
            def explain(self, recommendation):
                # 검색 결과가 없을 때는 설정을 읽거나 모델을 호출하지 않는다.
                from app.config import Settings
                from app.llm_providers.providers import build_model
                return build_model(Settings.from_env()).explain(recommendation)
        try:
            from app.storage.programs import ProgramStore
            from app.vector_search.embedding import get_embedder
            from app.vector_search.store import VectorStore
            graph = make_recommendation_graph(ProgramStore(), VectorStore(), get_embedder(), LazyModel())
            result = graph.invoke({'query': body.query.strip(), 'profile': body.profile.model_dump(),
                                   'include_explanations': True})
            return {'source': 'vector_db_and_program_db', 'notice': NOTICE,
                    'explanations_requested': True,
                    'message': None if result['results'] else '관련 검색 결과가 없습니다.',
                    'results': result['results'], 'skipped': result.get('skipped', 0)}
        except (ConfigurationError, ModelUnavailableError):
            return JSONResponse(status_code=503, content={'message': '외부 LLM API 설정 또는 연결에 실패했습니다. 관리자에게 설정과 서비스 상태 확인을 요청하세요.', 'results': []})
        except Exception:
            return JSONResponse(status_code=503, content={'message': '검색 DB 또는 임베딩 설정을 확인하세요.', 'results': []})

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
