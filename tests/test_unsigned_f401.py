"""Protect the target and width boundaries of unsigned Extended casts."""
import unittest

from compat.frontend import translate, original_location
from compat.string_project import StringProject

TARGET = 'STM32F401CC'
HELPER = 'MikroCompat.MikroTruncExtendedToUnsigned('
HEADER = 'program P;var X:Extended;K:LongInt;D:DWord;B:Byte;W:Word;'


def convert(body, cpu=TARGET):
    return translate(HEADER+'begin '+body+'end.', target=cpu)[0]


class UnsignedF401(unittest.TestCase):
    def test_width_before_addition_and_columns(self):
        src = HEADER+'\nbegin D:=Byte(X)+Word(X); B:=1;end.'
        text, mapping = translate(src, target=TARGET)
        line = text.splitlines()[1]
        self.assertIn(f'D:=System.Byte({HELPER}X))+System.Word({HELPER}X))', line)
        for token in ('+', 'B:=1'):
            col = line.index(token)+1
            self.assertEqual(original_location(mapping, 2, col), (2, src.splitlines()[1].index(token)+1))

    def test_h743_scope_unchanged(self):
        body = 'D:=X; D:=Byte(X); D:=Word(X); D:=DWord(X);'
        self.assertEqual(convert(body).count(HELPER), 4)
        self.assertEqual(convert(body, 'STM32H743VI').count(HELPER), 1)

    def test_real_shadow(self):
        src = HEADER+'procedure P1;var X:Real;begin W:=Word(X);end;begin D:=Word(X);end.'
        text = translate(src, target=TARGET)[0]
        self.assertEqual(text.count(HELPER), 1)
        self.assertIn('MikroCompat.MikroSingleToWord(X)', text)

    def test_local_and_public_type_names(self):
        for kind in ('Byte', 'Word', 'DWord'):
            with self.subTest(kind=kind):
                src = HEADER+f'begin D:={kind}(X);end.'
                alias = f'type {kind}=Integer;'
                local = src.replace(';var', ';'+alias+'var')
                self.assertNotIn(HELPER, translate(local, target=TARGET)[0])
                main = src.replace(';var', ';uses Other;var')
                unit = 'unit Other;interface '+alias+'implementation end.'
                project = StringProject([main, unit], ['main', 'other'])
                text, _ = translate(main, 'main', target=TARGET, project_string_storage=project)
                self.assertNotIn(HELPER, text)

    def test_unsupported_conversions(self):
        for rhs in ('System.Word(X)', 'Byte(X+1)', 'DWord(X[0])', 'X+K*K', 'Unknown(X)'):
            with self.subTest(rhs=rhs):
                self.assertNotIn(HELPER, convert('D:='+rhs+';'))
        for kind in ('Byte', 'Word', 'DWord'):
            src = HEADER+f'procedure Save(var V:{kind});begin end;begin Save(X);end.'
            self.assertNotIn(HELPER, translate(src, target=TARGET)[0])
