"""Scope and signature guards for implicit H743 value-argument narrowing."""
import unittest
from compat.frontend import translate, original_location
from compat.string_project import StringProject

TARGET = 'STM32H743VI'
CALL = 'MikroCompat.MikroTruncExtendedToSigned('
HEAD = 'program P;var X:Extended;K:LongInt;'
SAVE = 'procedure Save(Y:LongInt);begin end;'


def convert(src, *units):
    project = StringProject([src, *units], ['main']+[f'u{i}' for i in range(len(units))])
    return translate(src, 'main', target=TARGET, project_string_storage=project)[0]


class ExtendedArgumentTests(unittest.TestCase):
    def test_grouped_parameters_and_source_columns(self):
        src = (HEAD+'procedure Save(A,B:LongInt;Tag:Word;C:LongInt);begin end;\n'
               'begin Save(X, (X+K)*2.0, 7, K);end.')
        code, mapping = translate(src, target=TARGET)
        self.assertIn('Save('+CALL+'X), '+CALL+'(X+K)*2.0), 7, K)', code)
        for marker in ('X+K', '7, K', 'K);end.'):
            column = code.splitlines()[1].index(marker)+1
            self.assertEqual(original_location(mapping, 2, column), (2, src.splitlines()[1].index(marker)+1))

    def test_function_and_nested_calls(self):
        src = (HEAD+SAVE+'function Echo(N:LongInt):LongInt;begin Result:=N;end;'
               'begin Save(Echo(X));Save(LongInt(X));Save(Echo(X+K));end.')
        code = translate(src, target=TARGET)[0]
        self.assertEqual(code.count(CALL), 3)
        self.assertIn('Save(Echo('+CALL+'X)))', code)
        self.assertIn('Save(Echo('+CALL+'X+K)))', code)

    def test_value_only(self):
        for param in ('var Y:LongInt', 'const Y:LongInt', 'out Y:LongInt',
                      'Y:Word', 'Y:Real', 'Y:LongInt=1', 'Y:LongInt;var A:LongInt'):
            with self.subTest(param=param):
                src = HEAD+SAVE.replace('Y:LongInt', param)+'begin Save(X);end.'
                self.assertNotIn(CALL, translate(src, target=TARGET)[0])

    def test_no_guessing_from_call_shape(self):
        for arg in ('X,K', 'K', 'X+K*K', 'Z', 'T.X', 'X/K', 'F(X)', 'X[1]'):
            with self.subTest(arg=arg):
                src = HEAD+SAVE+'begin Save('+arg+');end.'
                self.assertNotIn(CALL, translate(src, target=TARGET)[0])
        src = HEAD+SAVE+'begin U.Save(X);end.'
        self.assertNotIn(CALL, translate(src, target=TARGET)[0])
        for cpu in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
            self.assertIn(CALL, translate(HEAD+SAVE+'begin Save(X);end.', target=cpu)[0])
        self.assertNotIn(CALL, translate(HEAD+SAVE+'begin Save(X);end.', target='STM32F405RG')[0])

    def test_local_shadow_and_overloads(self):
        for declaration in ('X:Real', 'Save:LongInt'):
            src = (HEAD+SAVE+'procedure Sub;var '+declaration+';begin Save(X);end;'
                   'begin Save(X);end.')
            self.assertEqual(translate(src, target=TARGET)[0].count(CALL), 1)
        for src in (HEAD+SAVE+SAVE.replace('LongInt','Real')+'begin Save(X);end.',
                    HEAD.replace(';var', ';type LongInt=Byte;var')+SAVE+'begin Save(X);end.'):
            self.assertNotIn(CALL, translate(src, target=TARGET)[0])

    def test_imports_require_no_conflict(self):
        src = 'program P;uses Other;var X:Extended;'+SAVE+'begin Save(X);end.'
        for unit in ('unit Other;procedure Save(Y:Real);implementation end.',
                     'unit Other;type LongInt=Word;implementation end.'):
            self.assertNotIn(CALL, convert(src, unit))
        self.assertIn(CALL, convert(src, 'unit Other;var Z:Byte;implementation end.'))

    def test_agreeing_unit_prototype(self):
        src = ('unit U;procedure Save(A:LongInt);implementation var X:Extended;'
               +SAVE+'procedure Run;begin Save(X);end;end.')
        self.assertIn(CALL, translate(src, target=TARGET)[0])
        self.assertNotIn(CALL, translate(src.replace('A:LongInt','A:Real'), target=TARGET)[0])


if __name__ == '__main__':
    unittest.main()
