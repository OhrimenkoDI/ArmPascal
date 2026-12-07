import unittest
from compat.frontend import translate,CompatibilityError,original_location


class AsciiByteTests(unittest.TestCase):
    def test_explicit_byte_cast_and_source_maps(self):
        source="program P; begin n:=byte({a}'0'); n:=byte(#255); MissingName:=0; end."
        result,mapping=translate(source)
        self.assertIn('byte({a}System.Byte(48))',result)
        self.assertIn('byte(System.Byte(255))',result)
        self.assertEqual(original_location(mapping,1,result.index('MissingName')+1),
                         (1,source.index('MissingName')+1))

    def test_string_elements_known_types_only(self):
        source="program P; var s:string[5]; begin s[0]:=#0; if (s[i]<'0') or ('9'<s[i]) then n:=0; end."
        result=translate(source)[0]
        for value in [0,48,57]:self.assertIn(f'System.Byte({value})',result)
        field="program P; type T=record s:string[5]; end; var a:T; begin a.s[0]:='A'; end."
        self.assertIn('a.s[0]:=System.Byte(65)',translate(field)[0])
        param="program P; procedure F(var s:string); begin if s[0]=#0 then exit; end; begin end."
        self.assertIn('s[0]=System.Byte(0)',translate(param)[0])

    def test_unverified_encoding_scope_and_arithmetic_fail(self):
        for expression in ["byte('''')","byte('Ж')","byte('AB')","byte('')",
                           'byte(#256)','byte(#-1)','byte(#0013)','byte(# 13)',
                           'byte(#$41)','byte(#²)','byte(#'+'9'*5000+')',"byte('A'+1)","ord('A')"]:
            with self.subTest(expression=expression),self.assertRaises(CompatibilityError):
                translate('program P; begin n:='+expression+'; end.')
        for statement in ["s[0]:='A'+1", "if s[0]='A'+1 then n:=0",
                          "if 1+s[0]='A' then n:=0", "if s[i+1]='A' then n:=0",
                          "if other[0]='A' then n:=0", "c:='A'", "s:=#0"]:
            with self.subTest(statement=statement),self.assertRaises(CompatibilityError):
                translate('program P; var s:string[5];c:char; begin '+statement+'; end.')


if __name__=='__main__':unittest.main()
