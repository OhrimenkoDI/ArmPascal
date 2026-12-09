"""Verify that the pinned source fix preserves the immediate LoadPG return."""

from pathlib import Path
import tempfile
import unittest

from compat.fixes import plan_fixes, prepare_fixed_sources
from compat.goz_shuttle_loadpg import FIX, SOURCE_SHA256, routine_bounds
from compat.project import read_source


SOURCE = (Path(__file__).resolve().parents[1]
          / 'legacy-snapshots/autonomy-20261206/GOZ-Shuttle/uTranslate.mpas')


@unittest.skipUnless(SOURCE.is_file(), 'GOZ-Shuttle snapshot is not installed')
class ShuttleLoadPGTests(unittest.TestCase):
    def setUp(self):
        self.source, _ = read_source(SOURCE)

    def test_selected_fix_only_changes_tail_with_stable_offsets(self):
        self.assertEqual(plan_fixes([SOURCE], [self.source], []), ({}, []))
        repaired, later, applied = prepare_fixed_sources([SOURCE], [self.source], [FIX])
        after, = repaired
        _, first, end = routine_bounds(self.source)
        self.assertEqual(len(after), len(self.source))
        self.assertEqual(after[:first], self.source[:first])
        self.assertEqual(after[end:], self.source[end:])
        self.assertEqual(after[first:end].strip(), '')
        self.assertEqual(after[first:end].count('\r\n'), self.source[first:end].count('\r\n'))
        self.assertIn('LoadPG(dval);', after)
        self.assertEqual(later, {})
        self.assertEqual(applied[0]['sha256'], SOURCE_SHA256)
        self.assertEqual(applied[0]['stage'], 'before-preprocess')

    def test_missing_duplicate_or_changed_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'FIX001.*exact|FIX001.*one unchanged'):
            plan_fixes([], [], [FIX])
        with self.assertRaisesRegex(ValueError, 'FIX001.*one unchanged'):
            plan_fixes([SOURCE, SOURCE], [self.source, self.source], [FIX])
        with self.assertRaisesRegex(ValueError, 'FIX001.*changed'):
            plan_fixes([SOURCE], [self.source + '\n'], [FIX])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / SOURCE.name
            path.write_bytes(SOURCE.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'FIX001.*one unchanged'):
                plan_fixes([path], [read_source(path)[0]], [FIX])

    def test_rejects_conditional_exit_signature_or_tail_structure(self):
        for old, new in (('begin\r\nexit;', 'begin\r\nif dval=0 then exit;'),
                         ('begin\r\nexit;', 'begin\r\n{$IFDEF X}exit;{$ENDIF}'),
                         ('Procedure LoadPG(dval:word);', 'Procedure LoadPG(dval:dword);'),
                         ('case dval of\r\n    0:begin', 'case dval of\r\n    0:begin begin')):
            with self.subTest(new=new), self.assertRaisesRegex(ValueError, 'FIX001'):
                self.assertIn(old, self.source)
                routine_bounds(self.source.replace(old, new))


if __name__ == '__main__':
    unittest.main()
