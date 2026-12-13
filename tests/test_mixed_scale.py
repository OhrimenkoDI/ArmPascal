import unittest

from compat.frontend import translate


class ScaleLongInt(unittest.TestCase):
    PREFIX = 'program P; var K:DWord; X:Extended; Y:LongInt; begin Y:='
    CALL = 'MikroCompat.MikroTruncExtendedToSigned('

    def test_direct_factor(self):
        for expr in ('X*K+0.5', 'X*K-0.5', '(X*K)+X'):
            code, _ = translate(self.PREFIX+expr+'; end.', target='STM32H743VI')
            self.assertIn(self.CALL+expr+')', code)

    def test_unverified_implicit_conversions(self):
        for expr in ('K*X', 'X+K', 'X*(K*K)', 'X*K+K*K', 'X*K/K', 'X*(-K)'):
            with self.subTest(expr=expr):
                code, _ = translate(self.PREFIX+expr+'; end.', target='STM32H743VI')
                self.assertNotIn(self.CALL, code)
        src = self.PREFIX+'X*K; end.'
        for old, new in (('Y:LongInt', 'Y:Word'), ('var K', 'type DWord=Word; var K'),
                         ('X:Extended', 'X:Real')):
            self.assertNotIn(self.CALL, translate(src.replace(old,new), target='STM32H743VI')[0])
        self.assertNotIn(self.CALL, translate(src, target='STM32F401RC')[0])
