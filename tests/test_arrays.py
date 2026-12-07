import unittest
from compat.frontend import translate,CompatibilityError,original_location


class ScalarArrayTests(unittest.TestCase):
    def test_capacity_fields_constants_aliases_and_maps(self):
        source='program P;const C=4;type T=array[C-1]of byte;R=record w:array[2]of word;end;const a:array[2]of dword=(1,2);var v:array[{keep}C]of integer;begin Missing:=0;end.'
        result,mapping=translate(source)
        for value in ['T=array[0..2]of byte','w:array[0..1]of word','a:array[0..1]of dword','v:array[{keep}0..3]of integer']:
            self.assertIn(value,result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))

    def test_fixed_var_types_and_range_equivalence(self):
        source='unit U;uses V;procedure P(var a:array[3]of byte;b:word);procedure Q(var a:array[0..2]of byte);implementation end.'
        result=translate(source)[0]
        self.assertEqual(result.count('__APCArray_byte_3 ='),1)
        self.assertEqual(result.count('a:__APCArray_byte_3'),2)
        self.assertIn('array[0..2] of System.Byte',result)
        self.assertLess(result.index('uses '),result.index('type __APCArray'))
        self.assertLess(result.index('type __APCArray'),result.index('procedure P'))

    def test_unverified_forms_fail(self):
        for declaration in ['var a:array[0]of byte','var a:array[65535]of word',
                            'var a:array[2*3]of dword','var a:array[2]of array[3]of byte',
                            'procedure P(a:array[3]of byte)',
                            'procedure P(const a:array[3]of byte)',
                            'procedure P(var a:array[1..3]of byte)',
                            'type byte=word;var a:array[3]of byte',
                            'type T=procedure(var a:array[3]of byte)']:
            with self.subTest(declaration=declaration),self.assertRaisesRegex(CompatibilityError,'MP019'):
                translate('program P;'+declaration+';begin end.')
        with self.assertRaisesRegex(CompatibilityError,'MP015'):
            translate('program P;var __APCArray_byte_3:word;begin end.')

    def test_ranged_storage_and_other_types_unchanged(self):
        source='program P;var a:array[2..4]of word;b:array[0..2]of real;begin end.'
        result=translate(source)[0]
        self.assertIn('a:array[2..4]of word;b:array[0..2]of real',result)


if __name__=='__main__':unittest.main()
