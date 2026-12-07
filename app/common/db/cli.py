"""python -m app.common.db.cli: DB 생성 후 초기화, CSV 가져오기, 인덱싱."""
import argparse
import json
from app.common.db.schema import initialize
from app.common.db.csv_import import import_csv

def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('1 이상의 정수여야 합니다.')
    return number


def main():
    parser = argparse.ArgumentParser(description='지원사업 및 문서 검색 DB 관리')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    imp = sub.add_parser('import-csv')
    imp.add_argument('--public', required=True); imp.add_argument('--conditions', required=True)
    idx = sub.add_parser('index'); idx.add_argument('--limit', type=int, default=20)
    bf = sub.add_parser('backfill'); bf.add_argument('--limit', type=positive_int, default=500)
    bf.add_argument('--after', default=None, help='이 source_id 다음부터 처리'); bf.add_argument('--all', action='store_true')
    args = parser.parse_args()
    if args.command == 'init':
        initialize(); result = {'status': 'ok'}
    elif args.command == 'backfill':
        from app.common.db.programs import ProgramStore
        result = ProgramStore().backfill(None if args.all else args.limit, after=args.after)
    elif args.command == 'import-csv': result = import_csv(args.public, args.conditions)
    else:
        # 기존 index 명령도 실제 임베딩은 Worker에 맡긴다.
        from app.common.jobs import JobQueue
        result = {'registered': JobQueue().enqueue_existing(args.limit), 'status': 'queued'}
    print(json.dumps(result, ensure_ascii=False))
    if result.get('failed', 0): raise SystemExit(1)

if __name__ == '__main__': main()
