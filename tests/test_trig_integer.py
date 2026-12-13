"""Keep signed conversions limited to proved real variables and bounded scales."""
import unittest
from compat.frontend import translate


CALL = 'System.SmallInt(MikroCompat.MikroTruncExtendedToSigned('


class TrigIntegerTests(unittest.TestCase):
    def generate(self, expr, types='var X:Real;', target='STM32H743VI'):
        text = f'program Probe; {types} Y:Integer; begin Y:=Integer({expr}); end.'
        return translate(text, 'Probe.mpas', target=target)[0]

    def test_scales_and_phases(self):
        for expr in ('32767.0*Sin(X)', '5.0*Sin(2.0*X-1.0)',
                     '1.0*Sin(X)+32766.0*Sin(X+1.57)', '2.0*Sin(X)-1.0*Sin(X)'):
            with self.subTest(expr=expr):
                self.assertIn(CALL+expr+'))', self.generate(expr))

    def test_unproven_and_overflow(self):
        for expr in ('32768.0*Sin(X)', '30000.0*Sin(X)-2768.0*Sin(X)',
                     '1.0*Sin(X)*2.0', '1.0*Sin(X+X)', '1.0*Sin(F(X))',
                     '1.0*Cos(X)', '1.0*Sin(Other.X)', '1.0*Other.Sin(X)',
                     '1.0*Sin(X)+X', '1.0*Sin(X,X)', '1.0*Sin(Z)', 'X'):
            with self.subTest(expr=expr):
                self.assertNotIn(CALL, self.generate(expr))

    def test_shadowing_and_other_target(self):
        expr = '5.0*Sin(X)'
        for types in ('var X:Word;', 'type Sin=Byte; var X:Real;',
                      'type T=(Zero,Sin); var X:Real;', 'type Real=Word; var X:Real;'):
            with self.subTest(types=types):
                self.assertNotIn(CALL, self.generate(expr, types))
        self.assertNotIn(CALL, self.generate(expr, target='STM32F401RC'))
