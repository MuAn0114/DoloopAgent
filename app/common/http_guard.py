"""FastAPI·공고 수집·LangGraph 세 웹 서비스가 함께 쓰는 요청 검사."""
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def check_origin(request: Request):
    # 다른 사이트가 사용자의 브라우저로 쓰기 요청(수집 실행, 회원가입 등)을 보내는 것을 막는다.
    origin = request.headers.get('origin')
    if origin and urlsplit(origin).netloc != request.headers.get('host'):
        raise HTTPException(status_code=403, detail='허용되지 않은 요청 출처입니다.')


def hide_validation_input(app: FastAPI):
    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        # 기본 검증 오류는 입력값을 되돌릴 수 있으므로 프로필 원문을 포함하지 않는다.
        return JSONResponse(status_code=422, content={'message': '입력 형식과 길이를 확인하세요.'})
