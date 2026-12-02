"""생성한 SFT 예시와 출처 메타데이터, 그룹 분리의 정합성을 점검한다."""
import argparse
import json
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

from training.prepare import FIELDS, SENSITIVE, UNKNOWN_ANSWER, cluster_records, fingerprint, valid_url, normalize
from app.storage.csv_import import read_csv, make_records


def validate(directory, public_file=None, conditions_file=None, tokenizer_json=None):
    directory = Path(directory)
    if bool(public_file) != bool(conditions_file):
        raise ValueError('원본 확인에는 두 CSV가 모두 필요합니다.')
    source_rows = None
    if public_file:
        report = json.loads((directory/'report.json').read_text(encoding='utf-8'))
        if hashlib.sha256(Path(public_file).read_bytes()).hexdigest() != report['source_sha256']['public'] or hashlib.sha256(Path(conditions_file).read_bytes()).hexdigest() != report['source_sha256']['conditions']:
            raise ValueError('원본 CSV의 SHA-256이 생성 기록과 다릅니다.')
        public, conditions = read_csv(public_file), read_csv(conditions_file)
        joined, _, _ = make_records(public, conditions)
        valid_ids = {x['source_id'] for x in joined}
        source_rows = {x['서비스ID'].strip():x for x in public if (x.get('서비스ID') or '').strip() in valid_ids}
    tokenizer = None
    if tokenizer_json:
        from tokenizers import Tokenizer
        tokenizer = Tokenizer.from_file(str(tokenizer_json)); tokenizer.no_truncation()
    dataset_info = json.loads((directory/'dataset_info.json').read_text(encoding='utf-8'))
    datasets = {}
    for split in ('train', 'validation', 'test'):
        spec = dataset_info[f'welfare_{split}']
        if spec['file_name'] != f'{split}.json' or spec['formatting'] != 'alpaca':
            raise ValueError('dataset_info 파일 경로나 형식이 올바르지 않습니다.')
        if spec['columns'] != {'prompt':'instruction','query':'input','response':'output','system':'system'}:
            raise ValueError('LlamaFactory 필드 매핑을 확인하세요.')
        datasets[split] = json.loads((directory/f'{split}.json').read_text(encoding='utf-8'))
        if not isinstance(datasets[split], list) or not datasets[split]:
            raise ValueError('데이터 분할이 비어 있거나 배열이 아닙니다.')
    meta = [json.loads(x) for x in (directory/'metadata.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
    if len(meta) != sum(map(len, datasets.values())): raise ValueError('메타데이터 건수가 일치하지 않습니다.')
    grouped = {'source_id':defaultdict(set), 'group_id':defaultdict(set), 'content_fingerprint':defaultdict(set)}
    seen, example_ids, case_counts, rows_by_id, max_tokens = set(), set(), Counter(), {}, 0
    for m in meta:
        split, index, sid = m['split'], m['row_index'], m['source_id']
        if split not in datasets or not isinstance(index,int) or not 0 <= index < len(datasets[split]):
            raise ValueError('메타데이터의 분할 또는 행 번호가 올바르지 않습니다.')
        if (split,index) in seen: raise ValueError('중복된 메타데이터 행입니다.')
        seen.add((split,index))
        if m['example_id'] in example_ids: raise ValueError('중복된 예시 ID입니다.')
        example_ids.add(m['example_id'])
        if m['human_reviewed'] is not False or m['generated'] is not True:
            raise ValueError('자동 생성·미검수 표기가 올바르지 않습니다.')
        for field in grouped: grouped[field][m[field]].add(split)
        row = datasets[split][index]
        if set(row) != {'system','instruction','input','output'} or not all(isinstance(v,str) and v for v in row.values()):
            raise ValueError('Alpaca 예시 필드를 확인하세요.')
        fields = json.loads(row['input'])
        if set(fields) != set(FIELDS): raise ValueError('원문 필드 형식이 올바르지 않습니다.')
        if SENSITIVE.search(' '.join(x or '' for x in fields.values())): raise ValueError('연락처 패턴이 탐지되었습니다.')
        if fields['상세조회URL'] is not None and valid_url(fields['상세조회URL']) != fields['상세조회URL']:
            raise ValueError('출처 URL 형식이 올바르지 않습니다.')
        if fingerprint(fields) != m['content_fingerprint']: raise ValueError('원문 지문이 일치하지 않습니다.')
        if source_rows is not None:
            if sid not in source_rows: raise ValueError('원본 CSV에 사업 ID가 없습니다.')
            original={k: normalize(source_rows[sid].get(k)) for k in FIELDS}
            original['상세조회URL']=valid_url(original['상세조회URL'])
            if fields != {k: original[k] or None for k in FIELDS}:
                raise ValueError('학습 입력이 원본 CSV와 다릅니다.')
        if tokenizer is not None:
            n=len(tokenizer.encode('\n'.join(row.values())).ids)
            max_tokens=max(max_tokens,n)
            if n>1948: raise ValueError('입력·정답이 토큰 예산을 초과합니다.')
        if m['case_type'] == 'extract':
            target=json.loads(row['output'])
            if target != {k: fields[k] for k in FIELDS if k != '서비스명'}:
                raise ValueError('발췌 답변이 입력 원문과 다릅니다.')
        elif m['case_type'] == 'missing_profile':
            if row['output'] != UNKNOWN_ANSWER: raise ValueError('정보 부족 답변이 예상과 다릅니다.')
        else: raise ValueError('확인되지 않은 학습 유형입니다.')
        case_counts[m['case_type']] += 1
        rows_by_id[sid] = {**fields, '_id':sid}
    if any(len(splits)>1 for field in grouped.values() for splits in field.values()):
        raise ValueError('사업 ID 또는 유사 문서 그룹이 분할 사이에 중복되었습니다.')
    # 생성 시의 유사도 기준을 재계산해, 서로 다른 분할에 유사한 원문이 섞였는지 확인한다.
    for group in cluster_records(list(rows_by_id.values())):
        splits = set().union(*(grouped['source_id'][r['_id']] for r in group))
        if len(splits) > 1: raise ValueError('유사도 기준을 넘는 공고가 다른 분할에 있습니다.')
    return {'status':'ok','examples':{k:len(v) for k,v in datasets.items()},
            'unique_programs':len(rows_by_id),'case_types':dict(case_counts),
            'source_csv_verified':source_rows is not None,
            'tokenizer_verified':tokenizer is not None,'max_tokens_excluding_template':max_tokens if tokenizer else None,
            'notice':'형식과 일부 정합성 검사일 뿐 사람 검수·개인정보·자격 정답 검증을 대신하지 않습니다.'}


def main():
    p=argparse.ArgumentParser();p.add_argument('--data-dir',default='training/generated')
    p.add_argument('--public');p.add_argument('--conditions');p.add_argument('--tokenizer-json')
    args=p.parse_args()
    print(json.dumps(validate(args.data_dir,args.public,args.conditions,args.tokenizer_json),ensure_ascii=False,indent=2))

if __name__ == '__main__': main()
