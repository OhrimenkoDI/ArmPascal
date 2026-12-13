"""Proof boundaries for H743 Extended results narrowed to LongInt."""
import unittest
from compat.frontend import translate, original_location
from compat.string_project import StringProject

TARGET = 'STM32H743VI'
CALL = 'MikroCompat.MikroTruncExtendedToSigned('
HEAD = 'program P;var X:Extended;K,Y:LongInt;'
ECHO = 'function Echo(V:Extended):Extended;begin Result:=V;end;'
SINK = 'procedure Keep(V:LongInt);begin end;'


def convert(src, target=TARGET):
    return translate(src, target=target)[0]


class ExtendedReturnsTests(unittest.TestCase):
    def test_return_assignment_cast_and_argument(self):
        src = (HEAD+ECHO+SINK+'function F(T:Extended):LongInt;begin Result:=Echo(T);end;'
               'begin Y:=Echo(X);Y:=longInt(Echo(X));Keep(Echo(X));end.')
        out = convert(src)
        self.assertIn('Result:=System.LongInt('+CALL+'Echo(T)))', out)
        self.assertEqual(out.count(CALL+'Echo(X))'), 3)
        self.assertEqual(out.count('Echo(X)'), 3)

    def test_multiple_arguments_and_source_columns(self):
        fn = 'function Add(A,B:Extended;Delta:LongInt):Extended;begin Result:=A+B+Delta;end;'
        src = HEAD+fn+'\nbegin Y:=Add(X, X, K); Y:=K;end.'
        text, mapping = translate(src, target=TARGET)
        self.assertIn(CALL+'Add(X, X, K))', text)
        for key in ('Add(', 'X, K', 'Y:=K'):
            column = text.splitlines()[1].index(key)+1
            self.assertEqual(original_location(mapping, 2, column), (2, src.splitlines()[1].index(key)+1))

    def test_no_guessing_from_expression_or_arity(self):
        for expr in ('Echo(K)', 'Echo(X)+K', 'Echo(X*(K*K))', 'Echo()', 'Echo(X,Y)', 'U.Echo(X)',
                     'Echo(F(X))', 'Echo(Echo(X))', 'Echo(Unknown)', 'Echo(X[0])', 'Echo(X'):
            with self.subTest(expr=expr):
                self.assertNotIn(CALL, convert(HEAD+ECHO+'begin Y:='+expr+';end.'))

    def test_promoted_arguments_and_one_result_in_arithmetic(self):
        for expr in ('Echo(X*X)', 'Echo(X+K)', 'Echo((K+X)*K)', 'Echo(X)+K',
                     'K+Echo(X)', '(Echo(X)-K)*K', 'K-Echo(X*K)', 'Echo(X+0.25)-K'):
            with self.subTest(expr=expr):
                src = ('program P;'+ECHO+SINK+'procedure R(X:Extended;K:LongInt);var Y:LongInt;'
                       'begin Y:='+expr+';Keep('+expr+');Y:=LongInt('+expr+');end;begin end.')
                code = convert(src)
                self.assertEqual(code.count(CALL+expr+')'), 3)
                self.assertEqual(code.count('Echo('), 4)  # declaration and one call per expression
                self.assertNotIn(CALL, convert(src, 'STM32F401CC'))

    def test_no_second_call_or_integer_intermediate(self):
        for expr in ('Echo(X)+Echo(X)', 'Echo(Echo(X)+K)', 'Echo(X+K*K)', 'Echo(X)+K*K',
                     'Echo(X+(K*K))', 'Echo(K*K+X)', 'K*K+Echo(X)', 'Echo(X/K)',
                     'Echo(-X)', 'Echo(X)/K', 'Echo(X+)', 'Echo(X+Unknown)', 'Echo(K+K)'):
            with self.subTest(expr=expr):
                src = ('program P;'+ECHO+'procedure R(X:Extended;K:LongInt);var Y:LongInt;'
                       'begin Y:='+expr+';end;begin end.')
                self.assertNotIn(CALL, convert(src))

    def test_shared_operand_and_shadowing(self):
        for header in ('procedure R(var K:LongInt);', 'procedure R;', 'procedure R;var K:Word;',
                       'procedure R;var Echo:Extended;K:LongInt;'):
            with self.subTest(header=header):
                src = HEAD+ECHO+header+'begin Y:=Echo(X)+K;end;begin end.'
                self.assertNotIn(CALL, convert(src))

    def test_address_exposed_in_same_procedure(self):
        src = ('program P;var Saved:^LongInt;'+ECHO+'procedure R(X:Extended;K:LongInt);'
               'var Y:LongInt;begin Saved:=@K;Y:=Echo(X)+K;end;begin end.')
        self.assertNotIn(CALL, convert(src))

    def test_call_expression_source_positions(self):
        src = (HEAD+ECHO+SINK+'procedure R(X:Extended;K:LongInt);\n'
               'begin Keep(Echo(X + K) - K); Y:=K;end;begin end.')
        text, mapping = translate(src, target=TARGET)
        self.assertIn(CALL+'Echo(X + K) - K)', text)
        for key in ('Echo(', 'X + K', '- K', 'Y:=K'):
            column = text.splitlines()[1].index(key)+1
            self.assertEqual(original_location(mapping, 2, column), (2, src.splitlines()[1].index(key)+1))

    def test_unproven_declarations(self):
        for fn in (ECHO+ECHO, ECHO.replace('V:Extended', 'var V:Extended'),
                   ECHO.replace('V:Extended', 'const V:Extended'),
                   ECHO.replace('):Extended', '):Real'), ECHO.replace('):Extended', '):LongInt').replace(':=V', ':=1')):
            with self.subTest(fn=fn):
                self.assertNotIn(CALL, convert(HEAD+fn+'begin Y:=Echo(X);end.'))
        src = HEAD+ECHO+'begin Y:=Echo(X);end.'
        self.assertNotIn(CALL, convert(src.replace(';var', ';type LongInt=Byte;var')))
        self.assertNotIn(CALL, convert(src, 'STM32F401CC'))

    def test_shadowed_function_and_arguments(self):
        for decl in ('Echo:LongInt', 'X:LongInt'):
            src = (HEAD+ECHO+'procedure Run;var '+decl+';begin Y:=Echo(X);end;'
                   'begin Y:=Echo(X);end.')
            self.assertEqual(convert(src).count(CALL), 1)
        src = HEAD+ECHO+SINK.replace('V:LongInt', 'var V:LongInt')+'begin Keep(Echo(X));end.'
        self.assertNotIn(CALL, convert(src))

    def test_prototype_and_import_resolution(self):
        src = ('unit U;function Echo(A:Extended):Extended;implementation var X:Extended;Y:LongInt;'
               +ECHO+'procedure Run;begin Y:=Echo(X);end;end.')
        self.assertIn(CALL, convert(src))
        self.assertNotIn(CALL, convert(src.replace('A:Extended', 'A:Real')))
        self.assertNotIn(CALL, convert(src.replace('):Extended', '):Real', 1)))
        src = HEAD.replace(';var', ';uses Other;var')+ECHO+'begin Y:=Echo(X);end.'
        unit = 'unit Other;function Echo(A:Extended):Real;implementation end.'
        project = StringProject([src, unit], ['main', 'other'])
        out = translate(src, 'main', target=TARGET, project_string_storage=project)[0]
        self.assertNotIn(CALL, out)


if __name__ == '__main__':
    unittest.main()
