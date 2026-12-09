"""Check the exact source pin and tokens for the GOZ-Window USART divisions."""

from pathlib import Path
import tempfile
import unittest

from compat.fixes import plan_fixes, prepare_fixed_sources
from compat.goz_window_usart_division import FIX, SOURCE_SHA256, source_edits
from compat.project import read_source


HAL = (Path(__file__).resolve().parents[1]
       / 'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas')


@unittest.skipUnless(HAL.is_file(), 'GOZ-Window snapshot is not installed')
class USARTDivisionTests(unittest.TestCase):
    def setUp(self):
        self.source, _ = read_source(HAL)

    def test_scoped_edits_preserve_hal_outside_five_windows(self):
        self.assertEqual(plan_fixes([HAL], [self.source], []), ({}, []))
        (normalized,), pending, applied = prepare_fixed_sources([HAL], [self.source], [FIX])
        edits = source_edits(self.source)
        self.assertEqual(len(edits), 5)
        self.assertEqual(len(normalized), len(self.source))
        self.assertEqual(normalized.count('\n'), self.source.count('\n'))
        previous = 0
        for first, last, rendered in edits:
            self.assertEqual(normalized[previous:first], self.source[previous:first])
            self.assertEqual(normalized[first:last], rendered)
            self.assertEqual(self.source[first:last].count('/'), 1)
            previous = last
        self.assertEqual(normalized[previous:], self.source[previous:])
        self.assertEqual(pending, {})
        self.assertEqual(applied[0]['sha256'], SOURCE_SHA256)

    def test_missing_duplicate_unpinned_or_structurally_changed_sources(self):
        for inputs, texts in (([], []), ([HAL, HAL], [self.source, self.source]),
                              ([HAL], [self.source+' '])):
            with self.subTest(inputs=inputs), self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes(inputs, texts, [FIX])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/HAL.name
            path.write_bytes(HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([path],[read_source(path)[0]],[FIX])
        for old,new in (('(2 * USART_Type.USART_BaudRate)', '(3 * USART_Type.USART_BaudRate)'),
                        ('(IntDiv / 100) shl 4', '(IntDiv / 100) shl 3'),
                        ('(IntDiv / 100) shl', '(IntDiv  / 100) shl')):
            with self.subTest(new=new), self.assertRaisesRegex(ValueError,'FIX001'):
                self.assertIn(old, self.source)
                source_edits(self.source.replace(old,new,1))


if __name__ == '__main__':
    unittest.main()
