import unittest
from compat.frontend import translate,CompatibilityError,original_location


class ConstantStringTests(unittest.TestCase):
    def test_constant_parts_and_mapping(self):
        source="program P; var s:string[8]; begin s:='A' {a}+ #13 {b}+ #10; MissingName:=0; end."
        result,mapping=translate(source)
        self.assertIn('MikroStringAssignLiteral(s,#65#13#10',result)
        self.assertIn('{a}',result);self.assertIn('{b}',result)
        self.assertEqual(original_location(mapping,1,result.index('MissingName')+1),
                         (1,source.index('MissingName')+1))
        for expression,expected in [("''+''","''"),("#65+#66",'#65#66'),("'A'+'B'",'#65#66')]:
            self.assertIn('MikroStringAssignLiteral(s,'+expected,
                          translate('program P; var s:string[8]; begin s:='+expression+'; end.')[0])

    def test_reject_unverified_forms(self):
        for expression in ["'A'+#0", "'A'+#128", "'A'+#$41", "'A'+#0x41", "'A'+#-1",
                           "'A'+#0013", "#13", "'can''t'+'x'", "'A'+'Ж'", "'AB'+other",
                           "'A'+", "'A'#13", "('AB'+'CD')", "'AB'-'CD'", "'A'+'B'+'1234567'",
                           '+'.join(["''"]*33), "'"+'A'*256+"'"]:
            with self.subTest(expression=expression),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; var s:string[8]; begin s:='+expression+'; end.')
        with self.assertRaisesRegex(CompatibilityError,'MP001'):
            translate('program P; var n:byte; begin n:=#256; end.')

    def test_fixed_parameter_and_field_but_not_open_parameter(self):
        result=translate("program P; type T=record s:string[8]; end; var a:T; begin a.s:='OK'+#13+#10; end.")[0]
        self.assertIn('MikroStringAssignLiteral(a.s,#79#75#13#10',result)
        for declaration in ['string[8]','string']:
            source='program P; procedure F(var s:'+declaration+"); begin s:='OK'+#13; end; begin end."
            if declaration=='string':
                with self.assertRaisesRegex(CompatibilityError,'unsized'):translate(source)
            else:self.assertIn('MikroStringAssignLiteral(s,#79#75#13',translate(source)[0])

    def test_string_aggregate_uses_byte_values_and_hidden_terminator(self):
        source=("program P;type HostText=string[6];"
                "const Host:HostText=('A',{keep}0,'B',255); Direct:string[4]=('X',#0,0xFF,$42);"
                "begin N:=Length(Host); N:=SizeOf(Direct); end.")
        generated,mapping=translate(source)
        self.assertIn('Host:HostText=(65,0,66,255,0,0,0)',generated)
        self.assertIn('Direct:array[0..4] of System.Byte=(88,0,255,66,0)',generated)
        self.assertIn('{keep}',generated)
        self.assertIn('MikroStringLength(Host)',generated)
        offset=generated.index('SizeOf(Direct)')+1
        self.assertEqual(original_location(mapping,1,offset),(1,source.index('SizeOf(Direct)')+1))

    def test_string_aggregate_rejects_bad_extent_and_ambiguous_types(self):
        prefix='program P; type HostText=string[2]; const Config:HostText='
        for expression in ("('A','B',0)","('A',256)","('A',-1)","('ABC')","('A',)",
                           "()", "('A'; 0)", "((1),0)", "'A'"):
            with self.subTest(expression=expression),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(prefix+expression+';begin end.')
        source=prefix+"('A');begin Config[0]:=66;end."
        with self.assertRaisesRegex(CompatibilityError,'read-only'):
            translate(source)
        for source in (
            "program P;uses Store;const Config:HostText=('A');begin end.",
            "program P;type HostText=string[2];AliasText=HostText;const Config:AliasText=('A');begin end.",
            "program P;type HostText=string[2];procedure Run;const Config:HostText=('A');begin end;begin end.",
            "program P;type HostText=string[2];const Config:HostText=('A');procedure Run(HostText:word);begin end;begin end.",
        ):
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source,project_string_types={'hosttext':2})


if __name__=='__main__':unittest.main()
