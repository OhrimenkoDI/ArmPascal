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

    def test_explicit_and_unproven_cases_unchanged(self):
        prefix = 'program P;var X:Extended; Y:LongInt;begin '
        for expr in ('Y+X', 'LongInt(X)', 'Unknown(X)', 'Unknown', 'Y'):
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
