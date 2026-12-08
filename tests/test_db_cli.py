"""db_cli 인자 검증: DB 없이 확인한다."""
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from app.common import db_cli as cli


def run(*argv):
    with patch('sys.argv', ['cli', *argv]), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        cli.main()


class BackfillArgsTest(unittest.TestCase):
    def test_non_positive_limit_rejected(self):
        for value in ('0', '-1'):
            with patch('app.common.program_db.programs.ProgramStore') as store:
                with self.assertRaises(SystemExit) as ctx:
                    run('backfill', '--limit', value)
                self.assertEqual(ctx.exception.code, 2)
                store.assert_not_called()

    def test_after_is_passed_to_store(self):
        with patch('app.common.program_db.programs.ProgramStore') as store:
            store.return_value.backfill.return_value = {'scanned': 0, 'changed': 0, 'last_id': 'X'}
            run('backfill', '--limit', '10', '--after', 'X')
            store.return_value.backfill.assert_called_once_with(10, after='X')

    def test_all_ignores_limit(self):
        with patch('app.common.program_db.programs.ProgramStore') as store:
            store.return_value.backfill.return_value = {'scanned': 0, 'changed': 0, 'last_id': None}
            run('backfill', '--all')
            store.return_value.backfill.assert_called_once_with(None, after=None)


if __name__ == '__main__':
    unittest.main()
