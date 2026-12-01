"""네트워크 없는 단위 테스트에서만 생성하는 가상의 API 응답."""
from copy import deepcopy

DATA = {
 'serviceList': {'data': [
   {'서비스ID':'TEST-001','서비스명':'테스트 주거','소관기관명':'테스트 기관','지원내용':'테스트 내용','상세조회URL':None},
   {'서비스ID':'TEST-002','서비스명':'테스트 교육','소관기관명':'테스트 기관','지원내용':'테스트 내용','상세조회URL':None}]},
 'serviceDetail': {'data': [
   {'서비스ID':'TEST-001','서비스명':'테스트 주거','지원대상':'테스트 대상'},
   {'서비스ID':'TEST-002','서비스명':'테스트 교육','지원대상':'테스트 대상'}]},
 'supportConditions': {'data': [
   {'서비스ID':'TEST-001','JA0110':19}, {'서비스ID':'TEST-002','JA0110':18}]},
}

class FakePageClient:
    def __init__(self): self.payload = deepcopy(DATA)
    def fetch(self, endpoint, page, per_page):
        data = self.payload[endpoint]['data']
        return {'page':page,'perPage':per_page,'matchCount':len(data),
                'data':data[(page-1)*per_page:page*per_page]}
