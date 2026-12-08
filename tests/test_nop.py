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

if __name__=='__main__':unittest.main()
