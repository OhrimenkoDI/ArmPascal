import unittest
from compat.frontend import translate,CompatibilityError


class StringConstantTests(unittest.TestCase):
    def test_storage_codes_and_read_operations(self):
        source="""program P;const C:string[6]='A'+#$0D+#10;
        var D:string[10];N:dword;P:^byte;
        begin N:=Length(C);N:=SizeOf(C);N:=C[1];P:=@C;
        D:=C;D:=C+'Z';end."""
        result,_=translate(source)
        self.assertIn('C:array[0..6] of System.Byte=(65,13,10,0,0,0,0)',result)
        self.assertIn('MikroStringLength(C)',result)
        self.assertIn('MikroStringCopy(D,C)',result.replace(' ',''))
        self.assertIn('{$J-}',result)
        self.assertIn('P:=@C',result)

    def test_mutation_and_unknown_calls_rejected(self):
        prefix="program P;const C:string[4]='AB';procedure Change(var S:string);begin end;begin "
        for body in ["C:='X'",'C[0]:=65','Inc(C[0])','Dec(C[0])',
                     'Change(C)','WordToStr(1,C)','Ltrim(C)','LongWordToHex(1,C)']:
            with self.subTest(body=body),self.assertRaises(CompatibilityError):
                translate(prefix+body+';end.')

    def test_unsupported_declarations(self):
        for source in [
            "program P;const C:string[1]='AB';begin end.",
            "program P;const C:string[3]=#$00;begin end.",
            "program P;const C:string[3]=#$80;begin end.",
            "program P;const C:string[3]=#0x41;begin end.",
            "program P;const C:string[3]='A'+Other;begin end.",
            "program P;const C:string[3]=;begin end.",
            "program P;type S=string[3];const C:S='A';begin end.",
            "program P;procedure F;const C:string[3]='A';begin end;begin end.",
            "program P;const C:string[3]='A';procedure F;var C:string[3];begin end;begin end.",
            "program P;const C:string[3]='A';C:string[3]='B';begin end.",
        ]:
            with self.subTest(source=source),self.assertRaises(CompatibilityError):translate(source)

    def test_comments_coordinates_and_module_forms(self):
        for header in ['program P;','unit U;','unit U;interface']:
            tail='implementation end.' if header.startswith('unit') else 'begin end.'
            result,_=translate(header+"\nconst C:string[4]='A' {keep} + #$0D;\n"+tail)
            self.assertIn('{keep}',result)
            self.assertIn('(65,13,0,0,0)',result)
        with self.assertRaises(CompatibilityError) as caught:
            translate("program P;\nconst C:string[4]='AB';\nbegin\n C[0]:=65;end.",'legacy.mpas')
        self.assertEqual((caught.exception.line,caught.exception.column),(4,2))


if __name__=='__main__':unittest.main()
