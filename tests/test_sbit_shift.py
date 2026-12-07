import unittest
from compat.frontend import translate,CompatibilityError


def convert(body,kind='longint',extra=''):
    return translate('program P;var Bit:sbit at GPIOA_IDR.1;Acc,Other:'+kind+';'+extra+'begin '+body+' end.',target='STM32F401RC')


class SBitShiftTests(unittest.TestCase):
    def test_exact_signed_accumulators(self):
        for kind,cast in [('integer','SmallInt'),('longint','LongInt')]:
            code,_=convert('Acc := (Acc shl 1) or Bit;',kind)
            self.assertIn('System.'+cast+'(',code)
            self.assertIn(' shl 1)',code)
            self.assertIn('APCReadGPIOBit($40020010, 1)',code)
        code,_=convert('Acc := (((Acc) shl (1))) or (Bit);')
        self.assertIn('System.LongInt',code)

    def test_scope_and_reference_forms(self):
        source='program P;var Bit:sbit at GPIOA_IDR.1;Acc:longint;procedure Fold(var Value:longint);begin Value:=(Value shl 1)or Bit;end;procedure Local;var Acc:longint;begin Acc:=(Acc shl 1)or Bit;end;begin Acc:=(Acc shl 1)or Bit;end.'
        code,_=translate(source,target='STM32F401RC')
        self.assertEqual(code.count('System.LongInt('),3)
        with self.assertRaises(CompatibilityError):translate(source.replace('var Acc:longint;begin','var Acc:integer;begin'),target='STM32F401RC')

    def test_unverified_signed_forms_fail_closed(self):
        cases=['Other:=(Acc shl 1)or Bit;','Acc:=(Acc shl 2)or Bit;',
            'Acc:=(Acc shl 0)or Bit;','Acc:=(Acc shl Other)or Bit;','Acc:=(Acc shl byte(1))or Bit;',
            'Acc:=(Acc shl 1)and Bit;','Acc:=Bit or(Acc shl 1);',
            'Acc:=((Acc shl 1)or Bit)or Bit;','Acc:=dword((Acc shl 1)or Bit);',
            'Acc:=Acc or Bit;','Acc:=Bit+Acc;','if Bit=Acc then Other:=1;',
            'Acc:=word(Acc)or Bit;']
        for body in cases:
            with self.subTest(body=body),self.assertRaises(CompatibilityError) as c:convert(body)
            self.assertEqual(c.exception.code,'MP022')
        with self.assertRaises(CompatibilityError):convert('Acc:=(Acc shl 1)or Bit;','word')
        with self.assertRaises(CompatibilityError):translate('program P;var Bit:sbit at GPIOA_ODR.1;Acc:longint;begin Bit:=Acc;end.',target='STM32F401RC')


if __name__=='__main__':unittest.main()
