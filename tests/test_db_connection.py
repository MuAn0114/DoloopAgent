"""DB 접속 옵션과 init 대상 선택: 실제 DB 없이 확인한다."""
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from app.common import db_cli
from app.common.db_connection import connection_options

BASE = {'PROGRAM_DB_PASSWORD': 'p', 'VECTOR_DB_PASSWORD': 'v'}


class ConnectionOptionsTest(unittest.TestCase):
    def test_sslmode_unset_is_left_to_libpq(self):
        with patch.dict(os.environ, BASE, clear=True):
            options = connection_options('PROGRAM')
        self.assertNotIn('sslmode', options)
        self.assertNotIn('sslrootcert', options)

    def test_each_db_reads_its_own_ssl_settings(self):
        env = {**BASE, 'PROGRAM_DB_SSLMODE': 'require',
               'VECTOR_DB_SSLMODE': 'verify-full', 'VECTOR_DB_SSLROOTCERT': '/certs/rds.pem'}
        with patch.dict(os.environ, env, clear=True):
            program, vector = connection_options('PROGRAM'), connection_options('VECTOR')
        self.assertEqual(program['sslmode'], 'require')
        self.assertNotIn('sslrootcert', program)
        self.assertEqual((vector['sslmode'], vector['sslrootcert']), ('verify-full', '/certs/rds.pem'))

    def test_unknown_sslmode_is_rejected(self):
        with patch.dict(os.environ, {**BASE, 'VECTOR_DB_SSLMODE': 'on'}, clear=True):
            with self.assertRaises(ValueError):
                connection_options('VECTOR')

    def test_host_and_defaults(self):
        with patch.dict(os.environ, {**BASE, 'PROGRAM_DB_HOST': 'program.rds', 'PROGRAM_DB_PORT': '5432'}, clear=True):
            options = connection_options('PROGRAM')
        self.assertEqual((options['host'], options['port'], options['dbname'], options['user']),
                         ('program.rds', 5432, 'welfare', 'welfare'))

    def test_missing_password_and_unknown_kind(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                connection_options('PROGRAM')
            with self.assertRaises(ValueError):
                connection_options('OTHER')


class InitTargetTest(unittest.TestCase):
    def run_init(self, *argv):
        with patch('app.common.program_db.schema.initialize') as program, \
             patch('app.common.vector_db.schema.initialize') as vector, \
             patch('sys.argv', ['db_cli', 'init', *argv]), redirect_stdout(io.StringIO()):
            db_cli.main()
        return program.call_count, vector.call_count

    def test_targets(self):
        self.assertEqual(self.run_init('--db', 'program'), (1, 0))
        self.assertEqual(self.run_init('--db', 'vector'), (0, 1))
        self.assertEqual(self.run_init(), (1, 1))

    def test_unknown_target_rejected(self):
        with self.assertRaises(SystemExit):
            self.run_init('--db', 'other')
        with self.assertRaises(ValueError):
            db_cli.initialize('other')


@unittest.skipUnless(os.getenv('RUN_DB_INTEGRATION') == '1', '별도 테스트 DB가 필요합니다')
class PoolTest(unittest.TestCase):
    def test_reuses_connections_and_waits_when_full(self):
        import threading
        from app.common.db_connection import connect_db
        # 이 테스트 전용 풀(접속 옵션이 다르면 새 풀)을 쓰려고 연결 제한 시간을 바꾼다.
        with patch.dict(os.environ, {'DB_POOL_MAX': '2', 'PROGRAM_DB_SSLMODE': 'prefer'}):
            pids = set()
            def use():
                with connect_db('PROGRAM') as conn:
                    pids.add(conn.execute('SELECT pg_backend_pid() AS pid, pg_sleep(0.05)').fetchone()['pid'])
            threads = [threading.Thread(target=use) for _ in range(10)]
            for t in threads: t.start()
            for t in threads: t.join()
            # 동시 10개 요청도 연결 2개로 나눠 쓴다.
            self.assertEqual(len(pids), 2)
            # 실패한 트랜잭션은 롤백돼 다음 사용에 영향을 주지 않는다.
            with self.assertRaises(Exception):
                with connect_db('PROGRAM') as conn: conn.execute('SELECT 1/0')
            with connect_db('PROGRAM') as conn: self.assertEqual(conn.execute('SELECT 1 AS one').fetchone()['one'], 1)


if __name__ == '__main__':
    unittest.main()
