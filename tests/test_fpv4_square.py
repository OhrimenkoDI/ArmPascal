"""Prevent recursive Sqr(Double) lowering in FPv4-SP compact RTL."""
import unittest
from pathlib import Path

from compat.rtl import fpv4_square, fpv4_thumb2

THUMB = Path(__file__).resolve().parents[1]/'fpc-arm/source/rtl/arm/thumb2.inc'


class SquareTests(unittest.TestCase):
    def test_only_the_square_helper_is_inserted(self):
        for newline in (b'\n', b'\r\n'):
            original = fpv4_thumb2(THUMB.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', newline))
            code = fpv4_square(original)
            prefix, suffix = original.split(b'procedure fpc_cpuinit;')
            self.assertTrue(code.startswith(prefix))
            self.assertTrue(code.endswith(b'procedure fpc_cpuinit;'+suffix))
            helper = code[len(prefix):code.index(b'procedure fpc_cpuinit;')]
            self.assertEqual(helper.count(b'function fpc_sqr_real('), 1)
            self.assertIn(b'{$define FPC_SYSTEM_HAS_SQR}', helper)
            self.assertIn(b'factor := d;'+newline+b'  result := d*factor;', helper)
            self.assertNotIn(b'\n', helper.replace(newline, b''))

    def test_unrecognized_or_already_patched_source(self):
        original = THUMB.read_bytes()
        for bad in (b'', original+original, fpv4_square(original)):
            with self.assertRaisesRegex(ValueError, 'RTL001'):
                fpv4_square(bad)
