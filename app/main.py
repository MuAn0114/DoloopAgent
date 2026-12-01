"""기존 실행 경로도 실제 수집·검색 API를 제공한다. 가상 추천 API는 제거됐다."""
from app.gov24_ingestion.api import create_ingestion_app


def create_app():
    return create_ingestion_app()


app = create_app()
