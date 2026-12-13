import unittest

from compat.frontend import translate

TARGET = 'STM32H743VI'
CALL = 'MikroCompat.MikroTruncExtendedToSigned('


class ExtendedLongIntTests(unittest.TestCase):
    def test_longint_result_and_signed_expression(self):
        src = ('program P;function F(X:Extended):LongInt;var Y:LongInt;'
               'begin Y:=(X-0.125)*1000.0;Result:=-X;end;begin end.')
        code, _ = translate(src, target=TARGET)
        self.assertIn(CALL + '(X-0.125)*1000.0)', code)
        self.assertIn(CALL + '-X)', code)
        self.assertEqual(code.count(CALL), 2)

    def test_lexical_binding_is_local_to_routine(self):
        src = ('program P;var X:Extended; Y:LongInt;procedure F;var X:Real;'
               'begin Y:=X;end;begin Y:=X;end.')
        code, _ = translate(src, target=TARGET)
        self.assertIn('begin Y:=X;end;', code)
        self.assertEqual(code.count(CALL), 1)

    def test_result_after_multiple_parameter_groups(self):
        src = ('program P;function F(X:Extended; Bias:LongInt):LongInt;'
               'begin Result:=X-Bias;end;begin end.')
        code, _ = translate(src, target=TARGET)
        self.assertIn(CALL + 'X-Bias)', code)
        real = src.replace('):LongInt;', '):Real;')
        self.assertNotIn(CALL, translate(real, target=TARGET)[0])

    def test_signed_cast_and_mixed_operands(self):
        src = ('program P;var X:Extended; Y:LongInt;begin Y:=longInt(X);'
               'Y:=Y+X;Y:=X-Y;Y:=Y*X;end.')
        code, _ = translate(src, target=TARGET)
        for expr in ('X', 'Y+X', 'X-Y', 'Y*X'):
            self.assertIn(CALL + expr + ')', code)
        self.assertEqual(code.count(CALL), 4)

    def test_shadowed_cast_and_operands(self):
        src = ('program P;var X:Extended; Y:LongInt;procedure F;var X:Real;'
               'begin Y:=LongInt(X);Y:=X-Y;end;begin Y:=LongInt(X);Y:=X-Y;end.')
        self.assertEqual(translate(src, target=TARGET)[0].count(CALL), 2)
        self.assertNotIn(CALL, translate(src, target='STM32F401CC')[0])
        alias = src.replace(';var', ';type LongInt=Byte;var', 1)
        self.assertNotIn(CALL, translate(alias, target=TARGET)[0])
        other = src.replace(';var', ';type DWord=Byte;var', 1)
        self.assertEqual(translate(other, target=TARGET)[0].count(CALL), 2)

    def test_explicit_arithmetic_keeps_order_and_grouping(self):
        for expr in ('X+X', 'X-K', 'K-X', 'X+K', 'K+X', 'X*K', '(X-0.25)*2.0', '-X',
                     '((K)+(X))', '(X-K)', '(K)*X'):
            with self.subTest(expr=expr):
                src = ('program P;function F(X:Extended;K:LongInt):LongInt;'
                       'begin Result:=LongInt('+expr+')+1;end;begin end.')
                code, _ = translate(src, target=TARGET)
                self.assertIn(CALL + expr + ')+1', code)
                self.assertEqual(code.count(CALL), 1)

    def test_unary_sign_after_an_operator(self):
        src = ('program P;var X:Extended; Y:LongInt;'
               'begin Y:=X*-2.0;Y:=LongInt(X- -0.5);end.')
        code, _ = translate(src, target=TARGET)
        self.assertIn(CALL + 'X*-2.0)', code)
        self.assertIn(CALL + 'X- -0.5)', code)

    def test_explicit_mixed_cast_scopes_and_non_target(self):
        src = ('program P;var X:Extended; K,Y:LongInt;procedure F;var K:Real;'
               'begin Y:=LongInt(K+X);end;begin Y:=LongInt(K+X);end.')
        code, _ = translate(src, target=TARGET)
        self.assertIn('begin Y:=LongInt(K+X);end;', code)
        self.assertEqual(code.count(CALL), 1)
        self.assertNotIn(CALL, translate(src, target='STM32F401CC')[0])
        alias = src.replace(';var', ';type LongInt=Byte;var', 1)
        self.assertNotIn(CALL, translate(alias, target=TARGET)[0])

    def test_unproven_cases_unchanged(self):
        prefix = 'program P;var X:Extended; Y:LongInt;begin '
        for expr in ('Y*Y+X', 'X/Y', 'Y+Y', 'LongInt(Y)', 'System.LongInt(X)',
                     'LongInt(X+Y*Y)', 'LongInt(X/Y)', 'LongInt(Y+Y)', 'LongInt(X+Z)',
                     'LongInt(F(X))', 'LongInt(X,Z)', 'LongInt(X[0])', 'LongInt(X+Y',
                     'LongInt(X+)', 'LongInt(X X)', 'LongInt(X())', 'LongInt(((Y*Y)+X))',
                     'LongInt(Z)', 'Unknown(X)', 'Unknown', 'Y'):
            with self.subTest(expr=expr):
                code, _ = translate(prefix+'Y:='+expr+';end.', target=TARGET)
                self.assertNotIn(CALL, code)
        for src, target in [(prefix+'Y:=X;end.', 'STM32F401CC'),
                            (prefix.replace(';var', ';type LongInt=Byte;var')+'Y:=X;end.', TARGET)]:
            self.assertNotIn(CALL, translate(src, target=target)[0])

    def test_shadowed_longint_does_not_disable_unsigned(self):
        src = ('program P;type LongInt=Byte;var X:Extended; Y:LongInt; B:Byte;'
               'begin Y:=X;B:=X;end.')
        code, _ = translate(src, target=TARGET)
        self.assertNotIn(CALL, code)
        self.assertIn('MikroCompat.MikroTruncExtendedToUnsigned(X)', code)


if __name__ == '__main__':
    unittest.main()
