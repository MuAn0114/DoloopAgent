"""FastAPI 요청을 받아 추천 그래프를 실행하고 결과를 반환한다."""

from fastapi import FastAPI, Request as HttpRequest
from fastapi.responses import JSONResponse

from app.langgraph_workflow.graph import make_graph
from app.llm_providers.providers import ExplanationModel, build_model
from app.config import Settings
from app.errors import ModelUnavailableError
from app.models import Request, Response
from app.repositories.programs import JsonProgramRepository, ProgramRepository
from app.services.eligibility import EligibilityEvaluator
from app.services.recommendation import RecommendationService


def create_app(settings: Settings | None = None, repository: ProgramRepository | None = None,
               model: ExplanationModel | None = None) -> FastAPI:
    """설정·저장소·모델을 조립한다. 테스트에서는 대체 객체를 전달할 수 있다."""
    settings = settings or Settings.from_env()
    repository = repository or JsonProgramRepository(settings.data_path)
    model = model or build_model(settings)
    graph = make_graph(repository, RecommendationService(EligibilityEvaluator()), model)
    application = FastAPI(title='지원사업 추천 Mock API')

    @application.exception_handler(ModelUnavailableError)
    def model_error(_request: HttpRequest, _exc: ModelUnavailableError):
        return JSONResponse(status_code=502, content={'detail': '외부 모델 응답을 처리할 수 없습니다. 관리자 설정과 서비스 상태를 확인하세요.'})

    @application.get('/healthz')
    def health():
        return {'status': 'ok', 'model': settings.model_provider}

    @application.post('/recommend', response_model=Response)
    def recommend(request: Request):
        # FastAPI가 Profile을 검증한 뒤 LangGraph의 시작 상태로 전달한다.
        result = graph.invoke({'profile': request.profile})
        notice = '가상 데이터 기반 테스트이며 신청 자격 확정이 아닙니다. AI 설명은 검증이 필요합니다.'
        if not result['recommendations']:
            notice += ' 관심 분야와 일치하는 가상 지원사업을 찾지 못했습니다.'
        return {
            'notice': notice,
            'model': settings.model_provider,
            'recommendations': result['recommendations'],
        }

    return application


app = create_app()
