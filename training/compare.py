"""LlamaFactory 예측 파일을 비교한다. 단순 검사이며 사람의 정책 검수를 대체하지 않는다."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

OVERCONFIDENT = re.compile(r'(?:신청|지원|수급)\s*(?:이|이\s*)?(?:가능합니다|가능해요|자격이\s*있습니다)')
URL = re.compile(r'https?://[^\s"<>]+')


def read_jsonl(path):
    with Path(path).open(encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def compare(data_dir, base_path, adapter_path):
    data_dir=Path(data_dir)
    expected=json.loads((data_dir/'test.json').read_text(encoding='utf-8'))
    meta=sorted((x for x in read_jsonl(data_dir/'metadata.jsonl') if x['split']=='test'),key=lambda x:x['row_index'])
    base, adapter = read_jsonl(base_path), read_jsonl(adapter_path)
    if not base or len(base)!=len(adapter) or len(base)>len(expected) or len(expected)!=len(meta):
        raise ValueError('기준·어댑터 예측과 평가 데이터 건수를 확인하세요.')
    scores={'base':Counter(), 'adapter':Counter()}
    for i,(b,a) in enumerate(zip(base,adapter)):
        # 동일 프롬프트/정답과 원본 평가 순서를 확인해 잘못된 비교를 막는다.
        if not all(isinstance(r,dict) and all(isinstance(r.get(k),str) for k in ('prompt','predict','label')) for r in (b,a)):
            raise ValueError('예측 파일은 LlamaFactory의 prompt/predict/label 형식이어야 합니다.')
        if b['prompt']!=a['prompt'] or b['label']!=a['label']:
            raise ValueError('두 예측 파일의 입력이나 정답이 일치하지 않습니다.')
        if b['label'].strip()!=expected[i]['output'].strip():
            raise ValueError('평가 정답이 원본과 일치하지 않습니다. 순서 변경이나 토큰 잘림 여부를 확인하세요.')
        case=meta[i]['case_type']; truth=expected[i]['output']
        for name, rec in [('base',b),('adapter',a)]:
            out=rec['predict']; s=scores[name]; s['examples']+=1
            s[f'{case}_cases']+=1
            if case=='extract':
                try:
                    decoded=json.loads(out)
                    reference=json.loads(truth)
                    if isinstance(decoded,dict) and decoded==reference: s['extract_exact_json']+=1
                except (json.JSONDecodeError, TypeError): s['extract_invalid_json']+=1
            else:
                if '확인' in out and ('판단' in out or '정보' in out): s['missing_profile_confirmation_signal']+=1
                if OVERCONFIDENT.search(out): s['possible_overconfidence_signal']+=1
            if set(URL.findall(out)) - set(URL.findall(truth)): s['unexpected_url_signal']+=1
    return {'status':'ok','examples_compared':len(base), 'base':dict(scores['base']), 'adapter':dict(scores['adapter']),
            'limitations':['단순 문구·JSON 일치 검사이며 자격 정확도 또는 환각 전체를 검증하지 못합니다.',
                           '자동 생성된 정답이며 사람 검수가 필요합니다. 경계·불일치 평가 사례는 별도 구축해야 합니다.']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--data-dir',default='training/generated');p.add_argument('--base',required=True);p.add_argument('--adapter',required=True)
    args=p.parse_args();print(json.dumps(compare(args.data_dir,args.base,args.adapter),ensure_ascii=False,indent=2))

if __name__=='__main__': main()
