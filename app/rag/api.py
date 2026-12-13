"""6. LangGraph RAG Pod: 의미 검색과 (설정 시) 외부 LLM 설명."""
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.http_guard import check_origin, hide_validation_input
from app.common.profile_options import RecommendationProfile
from app.rag.chat_graph import ChatConditions

FALLBACK_NOTICE = 'AI 연결에 실패해 간단한 답으로 대신했어요.'


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    profile: RecommendationProfile = Field(default_factory=RecommendationProfile)


class RealRecommendationRequest(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    profile: RecommendationProfile = Field(default_factory=RecommendationProfile)
    # 이전 클라이언트가 명시적으로 외부 모델 호출을 거부한 경우 무시하지 않는다.
    include_explanations: bool | None = None


class ChatMessage(BaseModel):
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1, max_length=500)

    @field_validator('content')
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError('blank')
        return value


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    messages: list[ChatMessage] = Field(min_length=1, max_length=10)
    conditions: ChatConditions = Field(default_factory=ChatConditions)

    @model_validator(mode='after')
    def last_is_user(self):
        if self.messages[-1].role != 'user':
            raise ValueError('last message must be from user')
        return self


def create_app(warmup=False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        if warmup:
            # 모델을 올린 뒤에 요청을 받는다. 그동안 /healthz가 응답하지 않아 k8s가 트래픽을 보내지 않는다.
            try:
                from app.common.embedding.embedding import get_embedder
                get_embedder().embed_query('준비')
            except Exception:
                print('임베딩 모델을 미리 올리지 못했습니다. 첫 검색 때 다시 시도합니다.', flush=True)
        yield

    app = FastAPI(title='LangGraph RAG', lifespan=lifespan)
    hide_validation_input(app)

    @app.get('/healthz')
    def health():
        # 프로세스 생존 상태이며 DB·외부 모델의 준비를 보증하지 않는다.
        return {'status': 'ok', 'service': 'langgraph'}

    @app.post('/database/search')
    def database_search(body: SearchRequest, request: Request):
        check_origin(request)
        if not body.query.strip():
            raise HTTPException(status_code=422, detail='검색어를 입력하세요.')
        try:
            from app.rag.search_graph import make_database_graph
            from app.common.program_db.programs import ProgramStore
            from app.common.embedding.embedding import get_embedder
            from app.common.vector_db.store import VectorStore
            result = make_database_graph(ProgramStore(), VectorStore(), get_embedder()).invoke(
                {'query': body.query.strip(), 'profile': body.profile.model_dump()})
            return {'source': 'vector_db_and_program_db', 'notice': '의미 검색 결과이며 신청 자격을 확정하지 않습니다.', **result}
        except Exception:
            return JSONResponse(status_code=503, content={'message': 'DB 또는 임베딩 모델 설정과 인덱싱 상태를 확인하세요.', 'results': []})

    @app.post('/database/recommend')
    def real_recommend(body: RealRecommendationRequest, request: Request):
        """검색 근거를 외부 모델에 전달하며 자격 판정은 보류한다. 모델이 꺼져 있으면 검색 결과만 준다."""
        check_origin(request)
        if not body.query.strip() or any(len(interest) > 80 for interest in body.profile.interests):
            raise HTTPException(status_code=422, detail='검색어와 관심 분야 길이를 확인하세요.')
        if body.include_explanations is False:
            raise HTTPException(status_code=422, detail='모델 없이 검색하려면 /database/search를 사용하세요.')
        from app.rag.errors import ConfigurationError, ModelUnavailableError
        from app.rag.recommend_graph import NOTICE, make_recommendation_graph
        from app.rag.llm import build_model
        explain = os.getenv('MODEL_PROVIDER', 'disabled').strip().lower() != 'disabled'
        # 검색 결과가 없을 때는 설정을 읽거나 모델을 만들지 않는다.
        lazy_model = SimpleNamespace(explain=lambda facts: build_model().explain(facts))
        try:
            from app.common.program_db.programs import ProgramStore
            from app.common.embedding.embedding import get_embedder
            from app.common.vector_db.store import VectorStore
            graph = make_recommendation_graph(ProgramStore(), VectorStore(), get_embedder(), lazy_model)
            result = graph.invoke({'query': body.query.strip(), 'profile': body.profile.model_dump(),
                                   'include_explanations': explain})
            return {'source': 'vector_db_and_program_db', 'notice': NOTICE,
                    'explanations_requested': explain,
                    'message': None if result['results'] else '관련 검색 결과가 없습니다.',
                    'results': result['results'], 'skipped': result.get('skipped', 0)}
        except (ConfigurationError, ModelUnavailableError):
            return JSONResponse(status_code=503, content={'message': '외부 LLM API 설정 또는 연결에 실패했습니다. 관리자에게 설정과 서비스 상태 확인을 요청하세요.', 'results': []})
        except Exception:
            return JSONResponse(status_code=503, content={'message': '검색 DB 또는 임베딩 설정을 확인하세요.', 'results': []})

    @app.post('/chat')
    def chat(body: ChatRequest, request: Request):
        """대화에서 조건을 갱신하고 JA 필터·벡터 검색으로 사업을 고른다. 모델이 꺼져 있으면 규칙 모드다."""
        check_origin(request)
        try:
            from app.rag.chat_graph import make_chat_graph
            from app.rag.llm import build_model
            from app.rag.recommend_graph import NOTICE
            from app.common.program_db.programs import ProgramStore
            from app.common.embedding.embedding import get_embedder
            from app.common.vector_db.store import VectorStore
            enabled = os.getenv('MODEL_PROVIDER', 'disabled').strip().lower() != 'disabled'
            lazy_model = SimpleNamespace(complete=lambda *a, **k: build_model().complete(*a, **k)) if enabled else None
            graph = make_chat_graph(ProgramStore(), VectorStore(), get_embedder(), lazy_model)
            out = graph.invoke({'messages': [m.model_dump() for m in body.messages],
                                'conditions': body.conditions.model_dump()})
            return {'reply': out['reply'], 'conditions': out['conditions'], 'results': out['results'],
                    'mode': out['mode'], 'fallback': bool(out['fallback']),
                    'fallback_notice': FALLBACK_NOTICE if out['fallback'] else None, 'notice': NOTICE}
        except Exception:
            return JSONResponse(status_code=503, content={'message': '검색 DB 또는 임베딩 설정을 확인하세요.', 'results': []})

    return app


app = create_app(warmup=True)
