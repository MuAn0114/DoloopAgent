"""Swagger 기준 페이지 조회. 인증키는 서비스 프로세스 환경에서만 주입한다."""
from dataclasses import dataclass
from typing import Any, Protocol
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE_URL = 'https://api.odcloud.kr/api/gov24/v3'
ENDPOINTS = ('serviceList', 'serviceDetail', 'supportConditions')


class CollectionError(RuntimeError):
    """인증키나 외부 응답 본문 없이 사용자에게 전달할 수 있는 오류."""


class MissingKeyError(CollectionError):
    """서비스 실행 환경에 API 키가 없을 때 발생한다."""


class RateLimitError(CollectionError):
    """공공데이터 API가 HTTP 429를 반환한 경우다."""


class PageClient(Protocol):
    def fetch(self, endpoint: str, page: int, per_page: int) -> dict[str, Any]: ...


class _NoRedirect(HTTPRedirectHandler):
    """인증키가 포함된 요청을 다른 주소로 자동 전달하지 않는다."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Gov24Client:
    """고정된 공식 HTTPS 주소에서만 조회한다. 일반 인증키를 한 번 인코딩한다."""
    def __init__(self, key: str, opener=None):
        if not key:
            raise MissingKeyError('실제 조회 모드에는 GOV24_SERVICE_KEY가 필요합니다.')
        self._key = key
        self._opener = opener or build_opener(_NoRedirect())

    def fetch(self, endpoint: str, page: int, per_page: int) -> dict[str, Any]:
        if endpoint not in ENDPOINTS:
            raise CollectionError('허용되지 않은 API입니다.')
        query = urlencode({'page': page, 'perPage': per_page, 'returnType': 'JSON', 'serviceKey': self._key})
        request = Request(f'{BASE_URL}/{endpoint}?{query}', method='GET')
        # 예외에 요청 URL·응답 본문을 포함하면 인증키가 기록될 수 있다.
        try:
            with self._opener.open(request, timeout=20) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise CollectionError('응답 크기가 미리보기 제한을 초과했습니다.')
            decoded = raw.decode('utf-8')
            # API가 키를 그대로 또는 URL 인코딩 형태로 반환하면 결과를 저장하지 않는다.
            if self._key in decoded or quote(self._key, safe='') in decoded:
                raise CollectionError('민감한 값이 응답에 포함되어 수집을 중단했습니다.')
            body = json.loads(decoded)
        except HTTPError as exc:
            if exc.code == 429:
                raise RateLimitError('API 호출 제한에 도달했습니다. 이용 한도를 확인하세요.') from None
            raise CollectionError(f'공공데이터 API가 오류를 반환했습니다. HTTP {exc.code}') from None
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            raise CollectionError('공공데이터 API 연결 또는 JSON 응답 처리에 실패했습니다.') from None
        if not isinstance(body, dict):
            raise CollectionError('공공데이터 API 응답 형식이 올바르지 않습니다.')
        return body


@dataclass(frozen=True)
class Pages:
    records: list[dict[str, Any]]
    complete: bool
    requests: int


def collect_pages(client: PageClient, endpoint: str, per_page: int = 100, max_pages: int = 200) -> Pages:
    """끝 페이지 또는 상한까지만 조회한다. 상한 도달은 전체 수집 성공이 아니다."""
    # 2026-12 전체 약 10,900건(100건 × 109페이지). 상한은 그 약 2배.
    if endpoint not in ENDPOINTS or not 1 <= per_page <= 100 or not 1 <= max_pages <= 200:
        raise ValueError('허용된 API, 페이지 크기 1~100, 최대 페이지 1~200을 사용하세요.')
    records: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        body = client.fetch(endpoint, page, per_page)
        data = body.get('data')
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise CollectionError('API 응답에 유효한 data 목록이 없습니다.')
        if len(data) > per_page:
            raise CollectionError('API 페이지 크기가 요청 범위를 초과했습니다.')
        records.extend(data)
        # 전체 페이지 정보가 없으면 짧은 페이지 또는 빈 페이지까지 조회한다.
        count = body.get('matchCount')
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            count = None
        if count is not None and len(records) > count:
            raise CollectionError('API 결과 수가 전체 건수와 일치하지 않습니다.')
        if count is not None:
            if len(records) == count:
                return Pages(records, True, page)
            # 전체 건수가 남았는데 페이지가 짧으면 누락 가능성을 표시한다.
            if len(data) < per_page:
                return Pages(records, False, page)
        elif len(data) < per_page:
            # matchCount가 없을 때만 짧은 페이지를 마지막 페이지로 추정한다.
            return Pages(records, True, page)
    return Pages(records, False, max_pages)
