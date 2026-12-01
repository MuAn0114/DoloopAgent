"""python -m app.storage.cli: DB 생성 후 초기화, CSV 가져오기, 인덱싱."""
import argparse
import json
from app.storage.schema import initialize
from app.storage.csv_import import import_csv
from app.vector_search.indexer import index_programs

def main():
    parser = argparse.ArgumentParser(description='지원사업 및 문서 검색 DB 관리')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    imp = sub.add_parser('import-csv')
    imp.add_argument('--public', required=True); imp.add_argument('--conditions', required=True)
    idx = sub.add_parser('index'); idx.add_argument('--limit', type=int, default=20)
    args = parser.parse_args()
    if args.command == 'init':
        initialize(); result = {'status': 'ok'}
    elif args.command == 'import-csv': result = import_csv(args.public, args.conditions)
    else: result = index_programs(args.limit)
    print(json.dumps(result, ensure_ascii=False))
    if result.get('failed', 0): raise SystemExit(1)

if __name__ == '__main__': main()
