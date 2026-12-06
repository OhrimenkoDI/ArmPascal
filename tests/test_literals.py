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
            translate('program P; var n:byte; begin n:=#13; end.')

    def test_fixed_parameter_and_field_but_not_open_parameter(self):
        result=translate("program P; type T=record s:string[8]; end; var a:T; begin a.s:='OK'+#13+#10; end.")[0]
        self.assertIn('MikroStringAssignLiteral(a.s,#79#75#13#10',result)
        for declaration in ['string[8]','string']:
            source='program P; procedure F(var s:'+declaration+"); begin s:='OK'+#13; end; begin end."
            if declaration=='string':
                with self.assertRaisesRegex(CompatibilityError,'unsized'):translate(source)
            else:self.assertIn('MikroStringAssignLiteral(s,#79#75#13',translate(source)[0])


if __name__=='__main__':unittest.main()
