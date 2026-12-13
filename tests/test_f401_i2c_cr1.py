"""F401 I2C1 CR1 word reads and constrained configuration writes."""
import unittest
from compat.frontend import translate, CompatibilityError
from compat.f401_i2c_cr1 import HELPER


LIBS = ['i2c1-f401']


def probe(body, declaration='var V:DWord;'):
    return translate('program Probe;\n'+declaration+'\nbegin\n  '+body+'\nend.',
                     'Probe.mpas',target='STM32F401RC',libraries=LIBS)[0]


class F401CR1Tests(unittest.TestCase):
    def test_reads_have_no_helper_or_alias_load(self):
        text=probe('V:=I2C1_CR1;V:=i2c1_cr1;')
        self.assertNotIn(HELPER,text)
        self.assertEqual(text.count('MikroCompat.__APCVolatileLoad32(@System.PLongWord($40005400)^)'),2)

    def test_read_and_dynamic_write(self):
        text=probe('if V<>0 then I2C1_CR1:=V else I2C1_CR1:=1;')
        self.assertEqual(text.count('procedure '+HELPER),1)
        self.assertEqual(text.count('MikroCompat.__APCVolatileStore32('),1)
        self.assertIn('and $1300',text)
        self.assertIn(HELPER+'(V)',text)
        self.assertIn(HELPER+'($1)',text)

    def test_constants(self):
        for v in ('0','1','0X41','$C1','$401','1217'):
            with self.subTest(v=v):
                self.assertIn(HELPER+'(',probe('i2c1_CR1:='+v+';'))
        for value in (4,0x4000,0x10000,0xFFFFFFFF,0x720A6):
            with self.subTest(value=value):
                with self.assertRaises(CompatibilityError) as err:
                    probe('I2C1_CR1:=$%X;'%value)
                e=err.exception
                self.assertEqual((e.code,e.path,e.line,e.column),('MP024','Probe.mpas',4,13))
                self.assertIn('reserved',e.message)

    def test_no_commands_or_rmw(self):
        for stmt in ('I2C1_CR1:=1.0','I2C1_CR1:=-1','I2C1_CR1:=$101','I2C1_CR1:=$201',
                     'I2C1_CR1:=$400','I2C1_CR1:=$1001','I2C1_CR1:=$8000','I2C1_CR1:=3',
                     'I2C1_CR1:=V or 1','I2C1_CR1:=I2C1_CR1','X.I2C1_CR1:=V',
                     'V:=@I2C1_CR1','inc(I2C1_CR1)','V:=I2C1_CR1 and 1',HELPER+'(1)'):
            with self.subTest(stmt=stmt),self.assertRaisesRegex(CompatibilityError,'MP024'):
                probe(stmt+';')

    def test_storage_and_shadowing(self):
        for decl in ('var V:Word;', 'var V:Real;', 'var V:LongInt;', 'const V=1;',
                     'type DWord=Word;var V:DWord;', 'function V:DWord;begin result:=1;end;'):
            with self.subTest(decl=decl),self.assertRaisesRegex(CompatibilityError,'MP024'):
                probe('I2C1_CR1:=V;',decl)
        for decl in ('var I2C1_CR1:DWord;', 'procedure F(I2C1_CR1:Word);begin end;',
                     'procedure G;var I2C1_CR1:DWord;begin end;', 'var '+HELPER+':Word;'):
            with self.subTest(decl=decl),self.assertRaisesRegex(CompatibilityError,'MP023'):
                probe('',decl)

    def test_unselected_identifier_and_unsupported_target(self):
        text=translate('program P;var I2C1_CR1:DWord;begin I2C1_CR1:=1;end.',target='STM32F401RC')[0]
        self.assertIn('I2C1_CR1:=1',text)
        self.assertNotIn(HELPER,text)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            translate('program P;begin I2C1_CR1:=1;end.',target='STM32G030F6',libraries=LIBS)
