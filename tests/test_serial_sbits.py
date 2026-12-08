import unittest
from compat.frontend import translate,CompatibilityError
from compat.callback_project import CallbackProject
from compat.sbit_bindings import bind_local_sbits

def convert(body,decl='var Flag:sbit at USART1_CR2.B11;',target='STM32F401CC'):
    return translate('program P;'+decl+'begin '+body+' end.',target=target)

class SerialSBitTests(unittest.TestCase):
    def test_allowed_target_and_policies(self):
        for target in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            code,m=convert('Flag:=1;',target=target)
            self.assertTrue(m['requiresSerialBits']);self.assertFalse(m['requiresGPIO'])
            self.assertIn('APCWriteSerialBit($40011010, 11, $1)',code)
        for target in ('STM32G030F6','STM32F767ZI','STM32H743VI',None):
            with self.assertRaises(CompatibilityError):convert('Flag:=1;',target=target)
        for body,decl in [('X:=Flag;','var Flag:sbit at DMA2_HIFCR.B10;X:dword;'),
          ('Flag:=1;','var Flag:sbit at DMA2_HISR.B10;'),
          ('Flag:=1;','var Flag:sbit at USART1_CR2.B10;')]:
            with self.assertRaises(CompatibilityError):convert(body,decl)

    def test_conditions_and_mixed_gpio(self):
        decl='var Flag:sbit at DMA2_HISR.B10;Clear:sbit at DMA2_HIFCR.B10;Led:sbit at GPIOC_ODR.13;'
        code,m=convert('if Flag then Clear:=1;if not (Flag) then Led:=0;while Flag do Clear:=1;repeat Clear:=1;until Flag;',decl)
        self.assertTrue(m['requiresSerialBits']);self.assertTrue(m['requiresGPIO'])
        self.assertIn('((APCSerialBits.APCDMA2HighStatus shr 10) and 1)',code)
        self.assertIn('APCSerialBits.APCDMA2HighClear := $400',code)
        with self.assertRaises(CompatibilityError):convert('if Led then Led:=0;','var Led:sbit at GPIOC_ODR.13;')

    def test_low_bit_and_constant_rejection(self):
        code,_=convert('Flag:=Value;','var Flag:sbit at USART1_CR2.B11;Value:dword;')
        self.assertIn('APCWriteSerialBit($40011010, 11, Value)',code)
        decl = 'var Flag:sbit at DMA2_HISR.27;Clear:sbit at DMA2_HIFCR.27;Value:dword;'
        code,_ = convert('if Flag then Clear:=0 else Clear:=Value;', decl)
        self.assertIn('then begin end else APCWriteSerialBit($4002640C, 27, Value)', code)
        with self.assertRaises(CompatibilityError):convert('Flag:=2;')

    def test_scope_and_generated_names(self):
        for source in [
          'program P;procedure F;var Flag:sbit at USART1_CR2.B11;begin Flag:=1;end;begin end.',
          'program P;var Flag:sbit at USART1_CR2.B11;USART1_CR2:dword;begin Flag:=1;end.',
          'program P;var Flag:sbit at USART1_CR2.B11;procedure F(Flag:byte);begin end;begin Flag:=1;end.',
          'program P;var Flag:sbit at USART1_CR2.B11;begin Sink(@Flag);end.',
          'program P;var Flag:sbit at USART1_CR2.B11;begin with R do Flag:=1;end.',
          'program P;var APCReadSerialBit:dword;begin end.',
          'unit ArmSerialBitsF401;implementation end.',
        ]:
            with self.subTest(source=source),self.assertRaises(CompatibilityError):translate(source,target='STM32F401CC')

    def test_imported_shadow_and_coordinates(self):
        source='unit M;uses U;var Flag:sbit at USART1_CR2.B11;implementation end.'
        for declaration in ('var USART1_CR2:dword;','const Flag=1;','type E=(DMA2_HIFCR,Other);'):
            project=CallbackProject([source,'unit U;'+declaration+'implementation end.'],['main','unit'])
            with self.assertRaises(CompatibilityError):bind_local_sbits(project.modules[0].tokens,'main','STM32F401CC',project)
        with self.assertRaises(CompatibilityError) as c:
            translate('program P;\nvar Flag:sbit at DMA2_HIFCR.B10;X:dword;\nbegin X:=Flag;end.',target='STM32F401CC')
        self.assertEqual((c.exception.code,c.exception.line),('MP022',3))

if __name__=='__main__':unittest.main()
