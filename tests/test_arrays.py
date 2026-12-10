import unittest
from compat.frontend import translate,CompatibilityError,original_location
from test_string_imports import convert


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

    def test_local_pointer_to_an_explicit_byte_array_range(self):
        source = ("program P; function Peek(Payload:^Byte):Byte; "
                  "var View:^array[3..5] of Byte; "
                  "begin View:=Payload; Result:=View^[4]; end; begin end.")
        code = translate(source)[0]
        self.assertIn('__APCArray_byte_3_5 = array[3..5] of System.Byte;',code)
        self.assertIn('View:=__APCArray_byte_3_5_Ptr(Payload)',code)
        self.assertIn('Result:=View^[4]',code)
        with self.assertRaisesRegex(CompatibilityError,'MP019'):
            translate(source.replace('[3..5]','[5..3]'))
        code = translate(source.replace('Payload:^Byte','Payload:^Word'))[0]
        self.assertIn('View:=Payload',code)

    def test_imported_typed_integer_literal_is_a_scalar_array_count(self):
        sizes='unit FrameSizes;const PacketCount:DWord=1524;implementation end.'
        source=('program P;uses FrameSizes;'
                'type Packet=record Len:dword;Buf:array[PacketCount]of byte;end;begin end.')
        code,_=convert(source,sizes)
        self.assertIn('Buf:array[0..1523]of byte',code)
        code,_=convert(source.replace('type Packet','const PacketCount=4;type Packet'),sizes)
        self.assertIn('Buf:array[0..3]of byte',code)
        implemented='unit Worker;implementation uses FrameSizes;var A:array[PacketCount]of byte;end.'
        self.assertIn('A:array[0..1523]of byte',convert(implemented,sizes)[0])

    def test_imported_count_preserves_literal_type_and_visibility_checks(self):
        sizes='unit FrameSizes;const PacketCount:DWord=1524;implementation end.'
        main='program P;uses FrameSizes;var A:array[PacketCount]of byte;begin end.'
        candidates=(
            (main,[sizes.replace('DWord=1524','Byte=300')]),
            (main,[sizes.replace('DWord=1524','Word=65535')]),
            (main,[sizes.replace('DWord=1524','DWord=1500+24')]),
            (main,[sizes.replace('const PacketCount:DWord=1524;implementation','implementation const PacketCount:DWord=1524;')]),
            (main.replace('uses FrameSizes','uses FrameSizes,Alternate'),
             [sizes,sizes.replace('FrameSizes','Alternate')]),
            (main.replace('uses FrameSizes','uses AliasUnit'),[sizes,'unit AliasUnit;uses FrameSizes;implementation end.']),
            (main.replace('var A:','var PacketCount:word; A:'),[sizes]),
            ('unit Worker;var A:array[PacketCount]of byte;implementation uses FrameSizes;end.',[sizes]),
        )
        for source,units in candidates:
            with self.subTest(source=source,units=units),self.assertRaisesRegex(CompatibilityError,'MP019'):
                convert(source,*units)


if __name__=='__main__':unittest.main()
