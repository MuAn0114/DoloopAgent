"""네트워크와 실제 DB가 필요 없는 두 저장소 연결 단위 테스트."""
import unittest
from app.common.db.csv_import import make_records
from app.common.db.programs import prepare
from app.rag.search_graph import make_database_graph

class FakePrograms:
    def __init__(self, rows): self.rows = rows
    def get_many(self, ids): return {r['source_id']:r for r in self.rows if r['source_id'] in ids}
class FakeEmbedder:
    def chunks(self, text): return [text]
    def embed_passages(self, texts): return [[0.1] * 384 for _ in texts]
    def embed_query(self, text): return [0.1] * 384
class FakeVectors:
    def __init__(self, hits=None): self.hits, self.hashes = hits or [], {}
    def current_hash(self, sid, model): return self.hashes.get(sid)
    def replace(self, sid, model, source_hash, chunks, vectors): self.hashes[sid] = source_hash
    def search(self, model, vector, limit): return self.hits

class TwoDbTest(unittest.TestCase):
    def test_csv_join_and_duplicate_rejection(self):
        rows = [{'서비스ID':'A','서비스명':'가상','지원내용':'지원'}, {'서비스ID':'B','서비스명':'반복'}, {'서비스ID':'B','서비스명':'반복2'}]
        cond = [{'서비스ID':'A','서비스명':'가상','JA0110':'19'}]
        records, rejected, missing = make_records(rows, cond)
        self.assertEqual(rejected, 2); self.assertEqual(missing, 0)
        self.assertEqual(records[0]['conditions_raw'], [{'JA0110':'19'}])
        self.assertIsNone(records[0]['collected_at'])

    def test_hash_excludes_timestamps_but_tracks_content(self):
        row = {'source_id':'A','title':'가상','origin':'csv','conditions_raw':[]}
        a = prepare(row); b = prepare({**row, 'collected_at':'2025-01-01T00:00:00Z'})
        self.assertEqual(a['record_hash'], b['record_hash'])
        self.assertNotEqual(a['content_hash'], prepare({**row, 'title':'변경'})['content_hash'])

    def test_content_hash_uses_embed_fields_only(self):
        row = {'source_id':'A','title':'가상','origin':'csv','conditions_raw':[], 'organization':'기관',
               'source_fields':{'service_field':'분야','selection_criteria':'기준'}}
        base = prepare(row)['content_hash']
        other = prepare({**row, 'organization':'다른', 'conditions_raw':[{'JA0110':'20'}],
                         'source_fields':{'service_field':'분야','selection_criteria':'다른 기준'}})
        self.assertEqual(base, other['content_hash'])
        changed = prepare({**row, 'source_fields':{'service_field':'다른 분야','selection_criteria':'기준'}})
        self.assertNotEqual(base, changed['content_hash'])

    def test_prepare_adds_condition_columns(self):
        row = prepare({'source_id':'A','title':'가상','origin':'csv',
                       'conditions_raw':[{'JA0110':'20','JA0111':'39','JA0327':'Y'}],
                       'source_fields':{'user_type':'개인'}})
        self.assertEqual(row['age_start'], 20)
        self.assertEqual(row['job_targets'], ['구직자'])
        self.assertIs(row['personal_target'], True)

    def test_cross_db_graph_skips_stale_and_missing(self):
        row = prepare({'source_id':'A','title':'가상','origin':'csv'})
        hits = [dict(source_id='MISSING',source_hash='x',content='x',similarity=0.9),
                dict(source_id='A',source_hash='stale',content='x',similarity=0.8),
                dict(source_id='A',source_hash=row['content_hash'],content='y',similarity=0.7)]
        graph = make_database_graph(FakePrograms([row]), FakeVectors(hits), FakeEmbedder())
        result = graph.invoke({'query':'가상 검색'})
        self.assertEqual(result['skipped'], 2)
        self.assertEqual(result['results'][0]['status'], 'unknown')
        self.assertEqual(result['results'][0]['program']['source_id'], 'A')

    def test_empty_graph_does_not_return_results(self):
        graph = make_database_graph(FakePrograms([]), FakeVectors(), FakeEmbedder())
        self.assertEqual(graph.invoke({'query':'없음'})['results'], [])

if __name__ == '__main__': unittest.main()
