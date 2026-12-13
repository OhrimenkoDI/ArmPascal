"""F401 DMA1 Word buffer ownership must follow PAR, including stream 5."""
import unittest
from compat.frontend import translate, CompatibilityError


LIBS = ['dma1-config-f401','dma1-buffers-f401','i2c1-f401','tim3-registers-f401']


def convert(main, aux=''):
    source=('program P; var Samples:array[0..3] of Word; flag:Boolean;\n'
            'procedure Aux; begin '+aux+' end;\nbegin\n'+main+'\nend.')
    return translate(source,'P.mpas',target='STM32F401RC',libraries=LIBS)[0]


def buffer(stream):
    return f'DMA1_S{stream}M0AR:=@Samples[0]; DMA1_S{stream}NDTR:=4;'


class DMA1OwnershipTests(unittest.TestCase):
    def test_address_mismatch(self):
        for stream,channel in ((5,2),(7,3)):
            with self.subTest(stream=stream):
                with self.assertRaises(CompatibilityError) as err:
                    convert(f'dma1_s{stream}par := @i2c1_dr;\n'+buffer(stream))
                e=err.exception
                self.assertEqual((e.code,e.path,e.line,e.column),('MP037','P.mpas',5,1))
                self.assertIn('I2C1_DR',e.message)
                self.assertIn(f'TIM3_CCR{channel}',e.message)

    def test_explicit_rebind_separate_procedures(self):
        for stream,channel in ((5,2),(7,3)):
            with self.subTest(stream=stream):
                text=convert(f'DMA1_S{stream}PAR := @TIM3_CCR{channel}; '+buffer(stream),
                             f'DMA1_S{stream}PAR := @I2C1_DR;')
                self.assertIn(f'APCDMA1BindTimer3Peripheral({stream},',text)
                self.assertIn(f'APCProgramDMA1Words({stream},',text)

    def test_uncertain_address_is_rejected(self):
        for stream,channel in ((5,2),(7,3)):
            bus=f'DMA1_S{stream}PAR:=@I2C1_DR;'
            timer=f'DMA1_S{stream}PAR:=@TIM3_CCR{channel};'
            for prefix in ('','if flag then '+timer, timer+' Aux;',timer+' '+bus+' nop;'):
                with self.subTest(stream=stream,prefix=prefix),self.assertRaisesRegex(CompatibilityError,'MP037'):
                    convert(prefix+' '+buffer(stream),bus)

    def test_different_streams_and_comments(self):
        for aux in ('DMA1_S7PAR:=@I2C1_DR;', '{ DMA1_S5PAR:=@I2C1_DR; }'):
            with self.subTest(aux=aux):
                self.assertIn('APCProgramDMA1Words(5,',convert(buffer(5),aux))

    def test_start_requires_separate_proof(self):
        for stream in (5,7):
            src=(f'program P; begin DMA1_S{stream}PAR:=@I2C1_DR; '
                 f'EN_DMA1_S{stream}CR_bit:=1; end.')
            with self.subTest(stream=stream),self.assertRaisesRegex(CompatibilityError,'MP038'):
                translate(src,target='STM32F401RC',libraries=LIBS+['dma1-start-f401'])
