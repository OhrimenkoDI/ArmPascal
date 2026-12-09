"""Verify the GOZ-G2T-specific pinned LoadPG isolation."""

from pathlib import Path
import unittest

from compat.fixes import plan_fixes, prepare_fixed_sources
from compat.goz_shuttle_loadpg import FIX as SHUTTLE_FIX, G2T_FIX, G2T_SOURCE_SHA256, routine_bounds
from compat.project import read_source


SOURCE = (Path(__file__).resolve().parents[1]
          / 'legacy-snapshots/autonomy-20261206/GOZ-G2T/uTranslate.mpas')


@unittest.skipUnless(SOURCE.is_file(), 'GOZ-G2T snapshot is not installed')
class G2TLoadPGTests(unittest.TestCase):
    def setUp(self):
        self.source, _ = read_source(SOURCE)

    def test_selected_fix_only_spaces_the_exact_unreachable_tail(self):
        self.assertEqual(plan_fixes([SOURCE], [self.source], []), ({}, []))
        (prepared,), later, applied = prepare_fixed_sources([SOURCE], [self.source], [G2T_FIX])
        start, first, end = routine_bounds(self.source, fix=G2T_FIX)
        self.assertEqual((self.source.count('\n',0,start),self.source.count('\n',0,first),
                          self.source.count('\n',0,end)), (746,750,841))
        self.assertEqual(prepared[:first], self.source[:first])
        self.assertEqual(prepared[end:], self.source[end:])
        self.assertEqual(len(prepared), len(self.source))
        self.assertEqual(prepared[first:end].strip(), '')
        self.assertEqual(prepared[first:end].count('\r\n'),self.source[first:end].count('\r\n'))
        self.assertEqual(later,{})
        self.assertEqual(applied[0]['sha256'],G2T_SOURCE_SHA256)
        self.assertEqual(applied[0]['id'],G2T_FIX)

    def test_requires_the_matching_profile_and_unique_unchanged_source(self):
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-shuttle-load-pg-exit.*unchanged'):
            plan_fixes([SOURCE],[self.source],[SHUTTLE_FIX])
        shuttle = SOURCE.parents[1]/'GOZ-Shuttle'/SOURCE.name
        if shuttle.is_file():
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-g2t-load-pg-exit.*unchanged'):
                plan_fixes([shuttle],[read_source(shuttle)[0]],[G2T_FIX])
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-g2t-load-pg-exit.*unchanged'):
            plan_fixes([SOURCE,SOURCE],[self.source,self.source],[G2T_FIX])
        with self.assertRaisesRegex(ValueError,'FIX001.*changed'):
            plan_fixes([SOURCE],[self.source + '\n'],[G2T_FIX])

    def test_fails_closed_when_the_exit_can_execute_conditionally(self):
        conditional = self.source.replace('begin\r\nexit;', 'begin\r\nif dval=0 then exit;',1)
        self.assertNotEqual(conditional,self.source)
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-g2t-load-pg-exit.*unconditional'):
            routine_bounds(conditional, fix=G2T_FIX)


if __name__ == '__main__':
    unittest.main()
