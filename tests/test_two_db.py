"""네트워크와 실제 DB가 필요 없는 두 저장소 연결 단위 테스트."""
import unittest
from app.common.program_db.csv_import import make_records
from app.common.program_db.programs import prepare, build_filter
from app.rag.search_graph import make_database_graph

class FakePrograms:
    def __init__(self, rows, ids=None): self.rows, self.ids, self.profiles = rows, ids, []
    def eligible_ids(self, profile):
        self.profiles.append(profile)
        return [r['source_id'] for r in self.rows] if self.ids is None else self.ids
    def get_many(self, ids): return {r['source_id']:r for r in self.rows if r['source_id'] in ids}
class FakeEmbedder:
    def __init__(self): self.queries = []
    def chunks(self, text): return [text]
    def embed_passages(self, texts): return [[0.1] * 384 for _ in texts]
    def embed_query(self, text):
        self.queries.append(text); return [0.1] * 384
class FakeVectors:
    def __init__(self, hits=None): self.hits, self.hashes, self.calls = hits or [], {}, []
    def current_hash(self, sid, model): return self.hashes.get(sid)
    def replace(self, sid, model, source_hash, chunks, vectors): self.hashes[sid] = source_hash
    def search(self, model, vector, limit, source_ids=None):
        self.calls.append((limit, source_ids)); return self.hits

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
        self.assertEqual(result['results'][0]['status'], 'conditions_filtered')
        self.assertEqual(result['results'][0]['reason'], '정부24 지원조건 코드로 거른 결과입니다. 지역·선정기준·기준일은 공고에서 확인하세요.')
        self.assertEqual(result['results'][0]['program']['source_id'], 'A')

    def test_empty_graph_does_not_return_results(self):
        graph = make_database_graph(FakePrograms([]), FakeVectors(), FakeEmbedder())
        self.assertEqual(graph.invoke({'query':'없음'})['results'], [])

    def test_build_filter_empty_profile_base_only(self):
        sql, params = build_filter({})
        self.assertEqual(sql, 'age_start IS NOT NULL AND age_end IS NOT NULL AND NOT business_only AND personal_target IS NOT FALSE')
        self.assertEqual(params, [])
        self.assertEqual(build_filter({'age': None, 'job': '', 'region': '서울'}), (sql, []))

    def test_build_filter_rules(self):
        sql, params = build_filter({'job': '구직자'})
        self.assertIn('(job_targets IS NULL OR %s = ANY(job_targets))', sql); self.assertEqual(params, ['구직자'])
        sql, params = build_filter({'special': '해당없음'})
        self.assertIn('special_targets IS NULL', sql); self.assertEqual(params, [])
        sql, params = build_filter({'gender': '여'})
        self.assertIn('(gender_target IS NULL OR gender_target = %s)', sql); self.assertEqual(params, ['여'])
        sql, params = build_filter({'age': 20})
        self.assertIn('%s BETWEEN age_start AND age_end', sql); self.assertEqual(params, [20])
        sql, params = build_filter({'job': '해당없음'})
        self.assertIn('(job_targets IS NULL OR %s = ANY(job_targets))', sql); self.assertEqual(params, ['해당없음'])

    def test_no_eligible_ids_skips_vector_search(self):
        class Boom(FakeEmbedder):
            def embed_query(self, text): raise AssertionError('embedder called')
        vectors = FakeVectors([dict(source_id='A',source_hash='x',content='x',similarity=0.9)])
        graph = make_database_graph(FakePrograms([], ids=[]), vectors, Boom())
        self.assertEqual(graph.invoke({'query':'가상'})['results'], [])
        self.assertEqual(vectors.calls, [])

    def test_graph_passes_profile_and_ids(self):
        row = prepare({'source_id':'A','title':'가상','origin':'csv'})
        programs, vectors = FakePrograms([row]), FakeVectors()
        make_database_graph(programs, vectors, FakeEmbedder()).invoke({'query':'가상', 'profile': {'age': 30}})
        self.assertEqual(programs.profiles, [{'age': 30}])
        self.assertEqual(vectors.calls, [(200, ['A'])])

    def test_chunks_merge_to_best_similarity(self):
        row = prepare({'source_id':'A','title':'가상','origin':'csv'})
        hits = [dict(source_id='A',source_hash=row['content_hash'],content='낮음',similarity=0.6),
                dict(source_id='A',source_hash=row['content_hash'],content='높음',similarity=0.9)]
        results = make_database_graph(FakePrograms([row]), FakeVectors(hits), FakeEmbedder()).invoke({'query':'가상'})['results']
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['similarity'], 0.9); self.assertEqual(results[0]['matched_text'], '높음')

if __name__ == '__main__': unittest.main()
