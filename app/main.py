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
        result = graph.invoke({'profile': request.profile})
        return {
            'notice': '가상 데이터 기반 테스트이며 신청 자격 확정이 아닙니다. AI 설명은 검증이 필요합니다.',
            'model': settings.model_provider,
            'recommendations': result['recommendations'],
        }

    return application


app = create_app()
