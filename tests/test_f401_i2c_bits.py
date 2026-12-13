"""Named I2C1 bit aliases must not capture user declarations or other targets."""
import unittest
from compat.frontend import translate, CompatibilityError
from compat.f401_i2c_bits import LIBRARY


def convert(source):
    return translate('program Probe;\n'+source,'Probe.mpas',target='STM32F401RC',libraries=[LIBRARY])[0]


class F401I2CBitsTests(unittest.TestCase):
    def test_reads_loop_and_writes_are_volatile_word_accesses(self):
        text = convert('begin Pe_I2C1_CR1_bit:=0; while PE_I2C1_CR1_bit<>0 do nop; pe_i2c1_cr1_bit:=1;end.')
        self.assertEqual(text.count('__APCVolatileStore32('),2)
        self.assertEqual(text.count('__APCVolatileLoad32('),1)
        self.assertEqual(text.count('$420A8000'),3)
        self.assertNotIn('$40005400',text)

    def test_enable_fields_use_distinct_alias_words(self):
        for name, addr in [('iterren','A0'),('itevten','A4'),('itbufen','A8'),('dmaen','AC')]:
            with self.subTest(name=name):
                out=convert(f'begin {name}_i2c1_cr2_bit:=1;end.')
                self.assertIn(f'__APCVolatileStore32(@System.PLongWord($420A80{addr})^, $1)',out)
                self.assertNotIn('__APCVolatileLoad',out)

    def test_unselected_names_are_ordinary_identifiers(self):
        src='program Probe;var PE_I2C1_CR1_bit:Byte;begin PE_I2C1_CR1_bit:=1;end.'
        text=translate(src,target='STM32F401RC')[0]
        self.assertIn('PE_I2C1_CR1_bit:=1',text)
        self.assertNotIn('__APCVolatile',text)

    def test_reject_other_targets(self):
        for target in ('STM32F767ZI','STM32G030F6',None):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,'LIB001'):
                translate('program P;begin PE_I2C1_CR1_bit:=1;end.',target=target,libraries=[LIBRARY])

    def test_declaration_collisions_report_original_location(self):
        for decl in ('var PE_I2C1_CR1_bit:Byte;', 'const PE_I2C1_CR1_bit=1;',
                     'procedure Run(PE_I2C1_CR1_bit:Byte);begin end;',
                     'procedure Run;var PE_I2C1_CR1_bit:DWord;begin end;',
                     'function PE_I2C1_CR1_bit:Byte;begin result:=0;end;',
                     'type T=record PE_I2C1_CR1_bit:Word;end;'):
            with self.subTest(decl=decl):
                with self.assertRaises(CompatibilityError) as err:
                    convert(decl+'begin end.')
                e=err.exception
                self.assertEqual((e.code,e.path,e.line,e.column),
                                 ('MP023','Probe.mpas',2,decl.index('PE_I2C1_CR1_bit')+1))

    def test_reject_unsafe_forms(self):
        for stmt in ('PE_I2C1_CR1_bit:=2', 'PE_I2C1_CR1_bit:=V',
                     'Y.PE_I2C1_CR1_bit:=1','V:=Y.PE_I2C1_CR1_bit',
                     'V:=@PE_I2C1_CR1_bit','inc(PE_I2C1_CR1_bit)'):
            with self.subTest(stmt=stmt),self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert('var V:DWord; begin '+stmt+';end.')
