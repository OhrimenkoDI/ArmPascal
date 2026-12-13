"""Regression gates for the FPv4-SP private SysInitFPU patch."""
from pathlib import Path
import unittest

from compat.rtl import fpv4_thumb2

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT/'fpc-arm/source/rtl/arm/thumb2.inc').read_bytes()
MASK = b'  softfloat_exception_mask:=[float_flag_underflow,float_flag_inexact,float_flag_denormal];'


class FPv4MaskTests(unittest.TestCase):
    def test_only_the_embedded_initializer_changes(self):
        for newline in (b'\n', b'\r\n'):
            data = SOURCE.replace(b'\r\n', b'\n').replace(b'\n', newline)
            result = fpv4_thumb2(data)
            self.assertEqual(result.count(MASK), data.count(MASK)+1)
            self.assertEqual(result.replace(MASK+newline, b'', 1), data)
            self.assertLess(result.index(MASK), result.index(b'movw r0, #(0xed88)'))

    def test_source_drift_and_duplicate_anchor_fail(self):
        for bad in (b'', SOURCE+SOURCE, fpv4_thumb2(SOURCE)):
            with self.assertRaisesRegex(ValueError, 'RTL001'):
                fpv4_thumb2(bad)
