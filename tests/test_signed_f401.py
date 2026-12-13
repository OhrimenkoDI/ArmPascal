"""F401CC/RC/RE boundary between proven signed narrowing and unsupported conversions."""
import unittest

from compat.frontend import translate, original_location
from compat.string_project import StringProject

TARGET = 'STM32F401CC'
SIGNED = 'MikroCompat.MikroTruncExtendedToSigned('
UNSIGNED = 'MikroCompat.MikroTruncExtendedToUnsigned('
HEAD = 'program P;var X:Extended;K,Y:LongInt;B:Byte;W:Word;D:DWord;'


def convert(source, target=TARGET):
    return translate(source, target=target)[0]


class SignedF401(unittest.TestCase):
    def test_signed_and_unsigned_assignments_are_distinct(self):
        src = HEAD+'begin B:=X; W:=X; D:=DWord(X); Y:=X; Y:=LongInt((X-K)*2.0);end.'
        text = convert(src)
        self.assertEqual(text.count(UNSIGNED+'X)'), 3)
        self.assertIn(SIGNED+'(X-K)*2.0)', text)
        self.assertEqual(text.count(SIGNED), 2)
        self.assertEqual(convert(src, 'STM32H743VI').count(UNSIGNED), 3)
        for cpu in ('STM32F401RC', 'STM32F401RE'):
            self.assertEqual(convert(src, cpu), text)
        for cpu in ('STM32F401CB', 'STM32F405RG', 'STM32F407VG', 'STM32G030F6'):
            self.assertNotIn(SIGNED, convert(src, cpu))
            self.assertNotIn(UNSIGNED, convert(src, cpu))

    def test_return_type_controls_conversion(self):
        for kind in ('LongInt', 'Byte', 'Word', 'DWord', 'Real', 'Extended'):
            with self.subTest(kind=kind):
                fn = f'function F(V:Extended):{kind};begin Result:=V;end;'
                text = convert(HEAD+fn+'begin end.')
                self.assertEqual(text.count(SIGNED), int(kind == 'LongInt'))
                self.assertEqual(text.count(UNSIGNED), int(kind in ('Byte', 'Word', 'DWord')))

    def test_local_shadow_and_explicit_shadow(self):
        src = HEAD+'procedure F;var X:Real;begin Y:=X;end;begin Y:=X;end.'
        self.assertEqual(convert(src).count(SIGNED), 1)
        self.assertNotIn(SIGNED, convert(src.replace(';var', ';type LongInt=Byte;var', 1)))
        self.assertNotIn(SIGNED, convert(HEAD+'begin Y:=LongInt(K*K+X);end.'))

    def test_reference_parameters_and_unresolved_signatures(self):
        for kind in ('var ', 'out ', 'const ', 'constref '):
            src = HEAD+f'procedure Save({kind}V:LongInt);begin end;begin Save(X);end.'
            self.assertNotIn(SIGNED, convert(src))
        for arg in ('X,K', 'X+K*K', 'Unknown(X)', 'X[1]'):
            src = HEAD+'procedure Save(V:LongInt);begin end;begin Save('+arg+');end.'
            self.assertNotIn(SIGNED, convert(src))

    def test_project_shadow(self):
        main = HEAD.replace(';var', ';uses Other;var')+'begin Y:=X;end.'
        unit = 'unit Other;interface type LongInt=Byte;implementation end.'
        project = StringProject([main, unit], ['main', 'other'])
        text, _ = translate(main, 'main', target=TARGET, project_string_storage=project)
        self.assertNotIn(SIGNED, text)

    def test_nested_call_once_and_column_mapping(self):
        src = HEAD+'function Echo(V:Extended):Extended;begin Result:=V;end;\n'
        src += 'begin Y:=LongInt(Echo(Echo(X))); Y:=K;end.'
        text, mapping = translate(src, target=TARGET)
        self.assertEqual(text.count(SIGNED), 1)
        self.assertEqual(text.count('Echo('), 3)
        for token in ('Echo(Echo', 'X', 'Y:=K'):
            col = text.splitlines()[1].index(token)+1
            self.assertEqual(original_location(mapping, 2, col), (2, src.splitlines()[1].index(token)+1))
