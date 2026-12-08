import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert

class NopTests(unittest.TestCase):
    def test_statement_forms(self):
        src='program P;begin Nop;NOP();if true then Nop else Nop;while true do Nop;repeat Nop;until true;end.'
        code,_=translate(src)
        self.assertEqual(code.count('asm nop end'),6)
    def test_comments_and_coordinates(self):
        code,m=translate('program P;\n  Nop({ preserved });\nend.')
        self.assertIn('{ preserved }',code)
        i=code.index('asm nop end');row=code[:i].count('\n')+1;column=i-code.rfind('\n',0,i)
        self.assertEqual(original_location(m,row,column),(2,3))
    def test_non_call_identifiers_unchanged(self):
        code,_=translate('program P;var Nop:word;begin Nop:=8;end.')
        self.assertNotIn('asm nop end',code);self.assertIn('Nop:=8',code)
    def test_ambiguity_and_arguments_rejected(self):
        for src in [
          'program P;begin Nop(1);end.',
          'program P;procedure Nop;begin end;begin Nop;end.',
          'program P;type E=(Nop,Other);begin Nop;end.',
          'program P;var Nop:word;begin Nop;end.',
          'program P;begin with R do Nop;end.',
          'program P;begin Nop;X:=Nop;end.',
        ]:
            with self.subTest(src=src),self.assertRaises(CompatibilityError) as e:translate(src)
            self.assertEqual(e.exception.code,'MP027')
        with self.assertRaises(CompatibilityError) as e:translate('program P;begin asm nop end;end.')
        self.assertEqual(e.exception.code,'MP009')
    def test_imports(self):
        unit='unit U;procedure Work;implementation procedure Work;begin Nop;end;end.'
        self.assertIn('asm nop end',convert('program P;uses U;begin Nop;Work();end.',unit)[0])
        for unit in ('unit U;procedure Nop;implementation procedure Nop;begin end;end.',
                     'unit U;const Nop=1;implementation end.',
                     'unit U;type E=(Nop,Other);implementation end.'):
            with self.assertRaises(CompatibilityError):convert('program P;uses U;begin Nop;end.',unit)
        with self.assertRaises(CompatibilityError):translate('program P;uses Missing;begin Nop;end.')

    def test_numeric_case_and_unrelated_structured_scopes(self):
        source=('program P;type R=record Field:word;end;var V:R;K:word;'
                'procedure Local;label Jump_Err;begin Jump_Err:;end;'
                'begin with V do begin Field:=1;end;Nop;'
                'case K of 0:V.Field:=2;$FFFF:nop else V.Field:=3;end;end.')
        code,_=translate(source)
        self.assertIn('$FFFF:asm nop end else',code)
        self.assertEqual(code.count('asm nop end'),2)
        self.assertIn('label Jump_Err',code)

    def test_unverified_case_labels_and_with_remain_rejected(self):
        for source in (
            'program P;label 1;begin 1:Nop;end.',
            'program P;begin case K of 1,2:Nop else K:=0;end;end.',
            'program P;begin case K of 1..2:Nop else K:=0;end;end.',
            'program P;begin case K of 1:Nop+1 else K:=0;end;end.',
            'program P;begin with R do begin case K of 1:Nop;end;end;end.',
            'program P;procedure Nop;begin end;begin case K of 1:Nop;end;end.',
        ):
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP027'):
                translate(source)

if __name__=='__main__':unittest.main()
