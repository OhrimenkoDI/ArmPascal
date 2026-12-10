import unittest
from compat.frontend import translate,CompatibilityError,compiler_location
from compat.libraries import resolve_libraries

class SysTickTests(unittest.TestCase):
    def translate(self,body):return translate('program P;var X:dword;begin '+body+' end.',target='STM32F401CC',libraries=['systick-f401'])
    def test_literal_writes_and_fields(self):
        code,_=self.translate('STK_LOAD:=0xFFFFFF;STK_VAL:=0;STK_CTRL.B0:=1;STK_CTRL.TICKINT:=1;CLKSOURCE_bit:=0;')
        for expected in ('APCSysTickWriteLoad($FFFFFF)','APCSysTickWriteVal($0)','APCSysTickWriteField(0, 1)','APCSysTickWriteField(1, 1)','APCSysTickWriteField(2, 0)'):self.assertIn(expected,code)
    def test_read_forms(self):
        for source,expected in [('STK_CTRL','APCSysTickReadCtrl'),('STK_VAL','APCSysTickReadVal'),('STK_LOAD','APCSysTickReadLoad'),('STK_CTRL.COUNTFLAG','APCSysTickReadField(16)'),('COUNTFLAG_bit','APCSysTickReadField(16)')]:
            code,_=self.translate('X:='+source+';');self.assertIn('X:='+expected,code)
    def test_unsupported_accesses_fail(self):
        for body in ('STK_LOAD:=$FFFFFFFF;','STK_CTRL:=8;','STK_VAL:=$1000000;','STK_CTRL.B16:=0;',
            'STK_CTRL.COUNTFLAG:=1;','COUNTFLAG_bit:=0;','ENABLE_bit:=2;','STK_LOAD:=X;',
            'STK_LOAD:=1+1;','X:=STK_VAL+1;','Call(STK_CTRL);','Call(@STK_CTRL);','Inc(STK_LOAD);',
            'X:=STK_LOAD.B1;','X:=STK_CTRL.B3;','X:=U.STK_CTRL;','for STK_LOAD:=1 to 7 do X:=0;'):
            with self.subTest(body=body),self.assertRaises(CompatibilityError) as err:self.translate(body)
            self.assertEqual(err.exception.code,'MP024')
    def test_f767_elapsed_counter_read_is_narrow(self):
        src='program P;var X:dword; HiTimer:byte;begin '+(
            'X:=(HiTimer shl 24) or ((-STK_VAL) and 0x00FFFFFF);')+' end.'
        code,_=translate(src,target='STM32F767ZI',libraries=['systick-f767'])
        self.assertIn('X:=APCSysTickReadElapsed(HiTimer)',code)
        for body in ('X:=(HiTimer shl 24) or ((-STK_VAL) and 0xFF);','X:=STK_VAL+1;','Call(STK_VAL);'):
            with self.subTest(body=body),self.assertRaisesRegex(CompatibilityError,'MP024'):
                translate('program P;var X:dword; HiTimer:byte;begin '+body+' end.',
                          target='STM32F767ZI',libraries=['systick-f767'])
        with self.assertRaisesRegex(ValueError,'LIB001'):resolve_libraries(['systick-f767'],'STM32F401RC')

    def test_h7_register_names_use_the_verified_h7_profile(self):
        source = 'program P;var X:dword;begin STK_CSR:=0;STK_RVR:=399999;STK_CVR:=0;X:=STK_CVR;end.'
        for target in ('STM32H743VI','STM32H723ZG'):
            code, _ = translate(source, target=target, libraries=['systick-h7'])
            self.assertIn('APCSysTickWriteCtrl($0)', code)
            self.assertIn('APCSysTickWriteLoad($61A7F)', code)
            self.assertIn('APCSysTickWriteVal($0)', code)
            self.assertIn('X:=APCSysTickReadVal', code)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            resolve_libraries(['systick-h7'],'STM32F767ZI')

    def test_h7_xor_requires_a_proven_unsigned_call_and_destination(self):
        source = ('program P;var X:DWord;function Sample:DWord;begin Result:=13;end;'
                  'begin X:=STK_CVR xor (Sample()*0x9E3779B9);end.')
        code, _ = translate(source, target='STM32H743VI', libraries=['systick-h7'])
        self.assertIn('APCSysTickXorVal  (Sample()*$9E3779B9)', code)
        for changed in (
            source.replace('Sample:DWord', 'Sample:Int64'),
            source.replace('X:DWord', 'X:UInt64'),
            source.replace('0x9E3779B9', '0x100000000'),
        ):
            with self.assertRaisesRegex(CompatibilityError, 'MP024'):
                translate(changed, target='STM32H743VI', libraries=['systick-h7'])

    def test_selection_and_shadowing(self):
        for target in (None,'STM32G030F6','STM32F767ZI','STM32H743VI'):
            with self.assertRaisesRegex(ValueError,'LIB001'):resolve_libraries(['systick-f401'],target)
        for declaration in ('var STK_CTRL:dword;','const ENABLE_bit=1;','type E=(TICKINT_bit,Other);','procedure APCSysTickWriteLoad;begin end;'):
            with self.subTest(declaration=declaration),self.assertRaises(CompatibilityError) as err:
                translate('program P;'+declaration+'begin end.',target='STM32F401CC',libraries=['systick-f401'])
            self.assertEqual(err.exception.code,'MP023')
    def test_mixed_ram_bits_and_interrupts(self):
        source='program P;var X:word;procedure H;iv IVT_INT_SysTick;ics ICS_AUTO;begin STK_CTRL:=0;end;begin X:=0;X.B0:=1;STK_CTRL.B0:=1;end.'
        code,m=translate(source,target='STM32F401CC',libraries=['systick-f401','nvic-f401'])
        self.assertIn('APCWriteRAMBit',code);self.assertIn('APCSysTickWriteField(0, 1)',code)
        self.assertEqual(m['interrupts'][0]['vectorIndex'],15)
    def test_source_mapping(self):
        source='program P;\nbegin\nSTK_LOAD:=0xFFFFFF;\nend.'
        code,m=translate(source,target='STM32F401CC',libraries=['systick-f401'])
        p=code.index('APCSysTickWriteLoad');prefix=code[:p]
        self.assertEqual(compiler_location(m,prefix.count('\n')+1,len(prefix.rsplit('\n',1)[-1])+1),(3,1))

if __name__=='__main__':unittest.main()
