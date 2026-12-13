"""Exercise -N diagnostics without compiling a project."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc
from compat.mparm import parse_mparm

PROJECT = ROOT / 'build/mparm-cli-edges/No such manifest.mppar'
MANIFEST = b'[DEVICE]\r\nName=STM32H743VI\r\nClock=16000000\r\n'


class MparmProjectReadTests(unittest.TestCase):
    def test_driver_includes_option_and_path(self):
        for args in (['-N', str(PROJECT)], ['-n' + str(PROJECT)]):
            stderr = StringIO()
            with self.subTest(args=args), redirect_stderr(stderr), patch('apc.build') as build:
                with patch.object(Path, 'read_bytes', side_effect=FileNotFoundError('missing')):
                    status = apc.main(['mparm', '--', *args])
                self.assertEqual(status, 1)
                self.assertIn(f'MPARM001: Cannot read -N project {PROJECT}: missing', stderr.getvalue())
                build.assert_not_called()

    def test_unreadable_during_parse_and_recheck(self):
        for reads in (1, 2):
            events = [MANIFEST] * reads + [PermissionError('denied')]
            with self.subTest(reads=reads), patch.object(Path, 'read_bytes', side_effect=events):
                with self.assertRaisesRegex(ValueError, r'^MPARM001: Cannot read -N project .*: denied'):
                    parse_mparm(['-N', str(PROJECT)])

    def test_changed_project_keeps_specific_diagnostic(self):
        with patch.object(Path, 'read_bytes', side_effect=[MANIFEST, MANIFEST, MANIFEST + b'\n']):
            with self.assertRaisesRegex(ValueError, r'^MPARM001: The .mppar changed'):
                parse_mparm(['-N', str(PROJECT)])

    def test_valid_project_still_parses(self):
        with patch.object(Path, 'read_bytes', return_value=MANIFEST):
            project, _, _, meta = parse_mparm(['-N', str(PROJECT), '-fo16'])
        self.assertEqual(project, PROJECT)
        self.assertEqual(meta['clockOptionHz'], 16_000_000)


if __name__ == '__main__':
    unittest.main()
