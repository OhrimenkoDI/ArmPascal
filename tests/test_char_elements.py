import unittest
from compat.frontend import translate,CompatibilityError,original_location


class CharElementTests(unittest.TestCase):
    def test_typed_reads_stores_casts_and_maps(self):
        source="program P;var buf:array[4..8]of char;c:char;n:word;begin buf[4]:=char(n);c:=buf[4];buf[5]:=c;c:=char(c);Missing:=0;end."
        result,mapping=translate(source)
        self.assertIn('buf[4]:=System.Byte(char(n))',result)
        self.assertIn('c:=System.AnsiChar(buf[4])',result)
        self.assertIn('buf[5]:=System.Byte(c)',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))

    def test_result_bodies_and_prototype_boundaries(self):
        source="unit U;function F:char;function Other:byte;implementation var buf:array[8]of char;function F:char;begin Result:=#0;if True then begin Result:=buf[0];end;end;function Other:byte;begin Result:=0;end;end."
        result=translate(source)[0]
        self.assertIn('Result:=System.AnsiChar(0)',result)
        self.assertIn('Result:=System.AnsiChar(buf[0])',result)
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate("program P;function F:char;begin Result:=#0;end;function G:byte;begin Result:=#0;end;begin end.")
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate("program P;function F:char;function Nested:byte;begin Result:=0;end;begin Result:=#0;end;begin end.")

    def test_nested_record_char_comparison(self):
        source = ("program P;type Leaf=record C:Char;end; R=record Inner:Leaf;end;"
                  "var V:R;B:Byte;begin if (V.Inner.C='A') and (#128<>V.Inner.C) then B:=1;end.")
        code = translate(source, target='STM32H743VI')[0]
        self.assertIn('V.Inner.C=System.AnsiChar(65)',code)
        self.assertIn('System.AnsiChar(128)<>V.Inner.C',code)
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate(source.replace('C:Char','C:Byte'), target='STM32H743VI')

    def test_unknown_reads_and_arithmetic_stay_blocked(self):
        for statement in ['n:=buf[0]','n:=buf[0]+1','buf[0]:=char(n+1)',
                          'buf[0]:=char(ReadValue())','buf[n+1]:=char(n)',
                          'c:=buf[0]+1','c:=buf[n+1]','n:=SizeOf(char(buf[0])+1)']:
            with self.subTest(statement=statement),self.assertRaises(CompatibilityError):
                translate('program P;var buf:array[8]of char;c:char;n:word;begin '+statement+';end.')
        with self.assertRaisesRegex(CompatibilityError,'MP017'):
            translate('program P;function F:char;begin Result:=Result+1;end;begin end.')
        with self.assertRaisesRegex(CompatibilityError,'MP017'):
            translate('program P;function F:char;begin end;begin with x do y:=1;end.')


if __name__=='__main__':unittest.main()
