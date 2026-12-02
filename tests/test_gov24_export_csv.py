"""실제 인증키·외부 API 없이 CSV 내보내기의 안전성과 연결을 확인한다."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError
from tools.gov24_export_csv import Client, ExportError, collect, export_all, translate_conditions, cell


class FakeClient:
    def __init__(self):
        self.data = {
            'serviceList': [{'서비스ID':'001', '서비스명':'가상 사업', '지원내용':'원본'},
                            {'서비스ID':'002', '서비스명':'=위험 수식'}],
            'serviceDetail': [{'서비스ID':'001', '지원대상':'가상 대상'}],
            'supportConditions': [{'서비스ID':'001', 'JA0110':19, 'JA0101':'0', 'JA9999':'1', 'JA000':'X'}],
        }
    def fetch(self, endpoint, page, per_page):
        rows = self.data[endpoint]
        return {'data': rows[(page-1)*per_page:page*per_page], 'matchCount':len(rows)}


class ExportTest(unittest.TestCase):
    def test_small_complete_export_and_official_descriptions(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)/'result'
            result = export_all(FakeClient(), out, 2, 2, 0)
            self.assertEqual(result['status'], 'partial')  # B의 상세·조건 데이터가 없다.
            with (out/'public_service.csv').open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]['지원대상'], '가상 대상')
            self.assertEqual(rows[0]['상세연결상태'], '연결')
            self.assertEqual(rows[1]['서비스명'], "'=위험 수식")
            self.assertEqual(rows[1]['상세연결상태'], '미수집 또는 확인 필요')
            with (out/'support_conditions_ko.csv').open(encoding='utf-8-sig', newline='') as f:
                translated = list(csv.DictReader(f))[0]
            self.assertEqual(translated['JA0110 (대상연령(시작))'], '19')
            self.assertEqual(translated['JA0101 (남성)'], '0')
            self.assertEqual(translated['JA9999 (공식 설명 확인 필요)'], '1')
            self.assertEqual(translated['JA000 (공식 설명 확인 필요)'], 'X')
            self.assertEqual(json.loads((out/'manifest.json').read_text())['status'], 'partial')
            with self.assertRaises(FileExistsError):
                export_all(FakeClient(), out, 2, 2, 0)

    def test_complete_requires_all_pages_and_matching_ids(self):
        fake = FakeClient()
        fake.data['serviceDetail'].append({'서비스ID': '002', '지원대상': '가상'})
        fake.data['supportConditions'].append({'서비스ID': '002', 'JA0110': 20})
        with tempfile.TemporaryDirectory() as d:
            result = export_all(fake, Path(d) / 'all', 2, 2, 0)
            self.assertEqual(result['status'], 'complete')

    def test_page_limit_is_partial_not_success(self):
        rows, result = collect(FakeClient(), 'serviceList', 1, 1, 0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['match_count'], 2)

    def test_missing_count_and_repeated_page_are_not_complete(self):
        class NoCount:
            def fetch(self, *args): return {'data': []}
        self.assertEqual(collect(NoCount(), 'serviceList', 2, 2, 0)[1]['status'], 'partial')
        class Repeats:
            def fetch(self, *args): return {'data': [{'서비스ID':'A'}], 'matchCount': 3}
        with self.assertRaises(ExportError):
            collect(Repeats(), 'serviceList', 1, 3, 0)

    def test_error_recorded_without_secret(self):
        class Broken(FakeClient):
            def fetch(self, endpoint, page, per_page):
                if endpoint == 'serviceDetail': raise ExportError('API 호출 제한')
                return super().fetch(endpoint, page, per_page)
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'result'
            result=export_all(Broken(), out, 2, 2, 0)
            self.assertEqual(result['status'], 'failed')
            self.assertTrue((out/'service_list.csv').exists())
            self.assertFalse((out/'public_service.csv').exists())
            self.assertEqual(json.loads((out/'manifest.json').read_text())['status'], 'failed')

    def test_no_api_url_or_key_in_http_error(self):
        class Opener:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 403, 'denied', {}, None)
        c=Client('FAKE_SECRET')
        c.opener=Opener()
        with self.assertRaises(ExportError) as exc:
            c.fetch('serviceList', 1, 10)
        self.assertNotIn('FAKE_SECRET', str(exc.exception))
        self.assertNotIn('http', str(exc.exception))

    def test_formula_safety_and_source_values_preserved(self):
        self.assertEqual(cell('  =2+2'), "'  =2+2")
        self.assertEqual(cell('0'), '0')
        self.assertEqual(cell(0), 0)
        translated, labels = translate_conditions([{'서비스ID':'A','JA0110':0,'JA0111':None}])
        self.assertEqual(translated[0]['JA0110 (대상연령(시작))'],0)
        self.assertIsNone(translated[0]['JA0111 (대상연령(종료))'])
        self.assertEqual(len(labels),48)

if __name__ == '__main__':
    unittest.main()
