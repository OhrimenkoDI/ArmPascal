import unittest
from compat.frontend import translate,CompatibilityError,original_location


class PointerTests(unittest.TestCase):
    def test_declarations_return_var_and_maps(self):
        source='program P;type T=^word;var p:^byte;procedure F(var x:^integer);begin x^:=1;end;function G(x:^ {keep} byte):^dword;begin end;begin Missing:=0;end.'
        result,mapping=translate(source)
        for name in ['PWord','PByte','PSmallInt','PLongWord']:self.assertIn('System.'+name,result)
        self.assertIn('x^:=1',result)
        self.assertIn('{keep}',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))

    def test_unrelated_types_and_operations_unchanged(self):
        result=translate('program P;type R=record n:word;end;var p:^R;r:real;fp:^real;begin p^.n:=1;end.')[0]
        self.assertIn('p:^R',result);self.assertIn('fp:^real',result)
        self.assertIn('p^.n:=1',result)

    def test_callback_with_word_argument_preserves_16_bits(self):
        src='program P;type T=function(p:^byte;n:word):byte;begin end.'
        text,_=translate(src)
        self.assertIn('function(p:System.PByte;n:word):byte',text)

    def test_callback_and_shadowed_types_fail(self):
        for source in [
            'program P;type T=function(p:^byte;n:longint):byte;begin end.',
            'program P;type T=procedure(p:^byte);begin end.',
            'program P;type T=function(n:word):^byte;begin end.',
            'program P;type word=dword;var p:^word;begin end.',
        ]:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP018'):translate(source)


if __name__=='__main__':unittest.main()
