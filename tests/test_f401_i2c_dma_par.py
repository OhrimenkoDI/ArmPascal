"""F401 DMA1 peripheral address binding, names and access rules."""
import unittest
from compat.frontend import translate, CompatibilityError


LIBS = ('i2c1-f401', 'dma1-config-f401')


def convert(source, libs=LIBS, target='STM32F401RC'):
    return translate('program Probe;\n'+source, 'Probe.mpas', target=target, libraries=libs)[0]


class F401I2CDmaParTests(unittest.TestCase):
    def test_address_only(self):
        for stream in (0,5,6,7):
            with self.subTest(stream=stream):
                out=convert(f'begin Dma1_S{stream}pAr := @i2C1_DR; end.')
                base=f'MikroDMA1ConfigF401.APCDMA1Streams[{stream}]'
                self.assertIn(f'MikroCompat.__APCVolatileLoad32(@{base}.CR)',out)
                self.assertIn(f'MikroCompat.__APCVolatileStore32(@{base}.PAR, $40005410)',out)
                self.assertEqual(out.count('$40005410'),1)
                self.assertEqual(out.count('MikroCompat.__APCVolatile'),2)
                self.assertIn('System.Halt(215)',out)

    def test_tim3_unchanged(self):
        for stream,channel in ((2,4),(4,1),(5,2),(7,3)):
            with self.subTest(stream=stream):
                src=f'begin DMA1_S{stream}PAR := @TIM3_CCR{channel}; end.'
                out=convert(src,LIBS+('tim3-registers-f401',))
                self.assertIn(f'APCDMA1BindTimer3Peripheral({stream},',out)
                self.assertNotIn('$40005410',out)

    def test_unselected_names_keep_user_semantics(self):
        src='var DMA1_S7PAR, I2C1_DR: DWord; begin DMA1_S7PAR:=I2C1_DR;end.'
        for libs in ((),('i2c1-f401',)):
            text=convert(src,libs)
            self.assertIn('DMA1_S7PAR:=I2C1_DR',text)
            self.assertNotIn('__APCVolatile',text)

    def test_conflicts_have_original_location(self):
        for name in ('DMA1_S0PAR','DMA1_S5PAR','DMA1_S6PAR','DMA1_S7PAR','I2C1_DR'):
            for decl in (f'var {name}:DWord;', f'procedure P({name}:Word); begin end;',
                         f'procedure P; var {name}:DWord; begin end;', f'type R=record {name}:Word; end;'):
                with self.subTest(decl=decl):
                    with self.assertRaises(CompatibilityError) as err:
                        convert(decl+' begin end.')
                    e=err.exception
                    self.assertEqual((e.code,e.path,e.line,e.column),
                                     ('MP023','Probe.mpas',2,decl.index(name)+1))

    def test_unsupported_access_rejected(self):
        for stmt in ('DMA1_S7PAR:=I2C1_DR','DMA1_S7PAR:=@I2C1_DR+1',
                     'DMA1_S7PAR:=@I2C2_DR','DMA1_S0PAR:=@X','X:=DMA1_S7PAR','X:=@DMA1_S6PAR',
                     'X:=I2C1_DR','X:=@I2C1_DR','I2C1_DR:=X','X.DMA1_S7PAR:=@I2C1_DR',
                     'inc(I2C1_DR)','DMA1_S7PAR:=@X.I2C1_DR',
                     *(f'DMA1_S{s}PAR:=@I2C1_DR' for s in (1,2,3,4,8))):
            with self.subTest(stmt=stmt),self.assertRaisesRegex(CompatibilityError,'MP036'):
                convert('var X:DWord; begin '+stmt+'; end.')

    def test_bit_subfield_is_not_an_address(self):
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert('begin DMA1_S7PAR:=@I2C1_DR.B0; end.')

    def test_target_and_profile(self):
        src='begin DMA1_S7PAR:=@I2C1_DR;end.'
        for target in ('STM32F767ZI','STM32G030F6',None):
            with self.subTest(target=target),self.assertRaisesRegex(ValueError,'LIB001'):
                convert(src,target=target)
        with self.assertRaisesRegex(CompatibilityError,'MP036'):
            convert(src,('dma1-config-f401',))
