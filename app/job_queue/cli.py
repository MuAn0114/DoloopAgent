"""기존 DB의 제한된 사업을 큐에 등록하거나 실패 작업을 다시 대기시킨다."""
import argparse
import json
from app.job_queue.store import JobQueue


def main():
    parser = argparse.ArgumentParser(description='문서 작업 큐 관리')
    sub = parser.add_subparsers(dest='command', required=True)
    backfill = sub.add_parser('enqueue-existing')
    backfill.add_argument('--limit', type=int, default=20)
    retry = sub.add_parser('retry-failed')
    retry.add_argument('--job-id', type=int, required=True)
    recheck = sub.add_parser('requeue-current')
    recheck.add_argument('--source-id', required=True)
    sub.add_parser('status')
    args = parser.parse_args()
    queue = JobQueue()
    if args.command == 'enqueue-existing':
        result = {'registered': queue.enqueue_existing(args.limit)}
    elif args.command == 'retry-failed':
        result = {'requeued': queue.retry_failed(args.job_id)}
    elif args.command == 'requeue-current':
        result = {'registered': queue.requeue_current(args.source_id)}
    else:
        result = queue.summary()
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == '__main__':
    main()
