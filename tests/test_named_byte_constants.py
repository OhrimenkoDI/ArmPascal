import unittest
from compat.frontend import translate,CompatibilityError,compiler_location
from compat.string_project import StringProject

class NamedByteConstantTests(unittest.TestCase):
    def test_direct_chars_capacity_and_range_keep_char_type(self):
        source="program P;const Cap=4;LowCode:char=#0;HighCode:char=255;CopyCode:char=HighCode;Packet:array[Cap]of byte=(LowCode,CopyCode,'A',128);Other:array[2..3]of byte=(HighCode,LowCode);begin end."
        code,_=translate(source)
        self.assertIn('HighCode:char=System.AnsiChar(255)',code)
        self.assertIn('CopyCode:char=System.AnsiChar(255)',code)
        self.assertIn('(System.Byte(0),System.Byte(255),System.Byte(65),128)',code)
        self.assertIn('(System.Byte(255),System.Byte(0))',code)

    def test_literal_capacity_and_exact_counts(self):
        self.assertIn('System.Byte(65)',translate("program P;const B:array[1]of byte=('A');begin end.")[0])
        for size,values in [('0',"'A'"),('2',"'A'"),('1','C,C'),('1','C,'),('1','C+1'),('1','(C)'),('1','Unknown,C')]:
            with self.subTest(size=size,values=values),self.assertRaises(CompatibilityError):
                translate('program P;const C:char=1;B:array['+size+']of byte=('+values+');begin end.')

    def test_scope_and_order_rejections(self):
        for source in [
            'program P;const B:array[1]of byte=(C);C:char=1;begin end.',
            'program P;const C:char=1;B:array[1]of byte=(C);procedure F(C:word);begin end;begin end.',
            'program P;type Byte=word;const C:char=1;B:array[1]of byte=(C);begin end.',
            'program P;uses Missing;const C:char=1;B:array[1]of byte=(C);begin end.',
            'program P;type E=(C,Other);const C:char=1;B:array[1]of byte=(C);begin end.',
        ]:
            with self.subTest(source=source),self.assertRaises(CompatibilityError):translate(source)

    def test_imported_or_unrelated_names_are_not_substituted(self):
        unit='unit U;const C:char=99;implementation end.'
        for uses in ('','uses U;'):
            source='program P;'+uses+'const B:array[1]of byte=(C);begin end.'
            project=StringProject([unit,source],['U.mpas','P.mpas'])
            code,_=translate(source,project_string_storage=project)
            self.assertNotIn('System.Byte(99)',code)
            self.assertIn('=(C)',code)

    def test_private_unit_constants(self):
        code,_=translate('unit U;procedure Run;implementation const C:char=128;B:array[1]of byte=(C);procedure Run;begin end;end.')
        self.assertIn('=(System.Byte(128))',code)

    def test_operator_local_constant_is_not_treated_as_module_constant(self):
        source='program P;type T=record X:word;end;const C:char=128;operator +(Left,Right:T) Value:T;const B:array[1]of byte=(C);begin Value.X:=Left.X;end;begin end.'
        code,_=translate(source)
        self.assertIn('=(C)',code)
        self.assertNotIn('System.Byte(128)',code)

    def test_every_char_code_is_encoded_without_truncation(self):
        declarations=''.join('C'+str(i)+':char='+str(i)+';' for i in range(256))
        code,_=translate('program P;const '+declarations+'B:array[256]of byte=('+','.join('C'+str(i) for i in range(256))+');begin end.')
        for i in range(256):self.assertIn('System.Byte('+str(i)+')',code)
        for value in ('256','-1','65535'):
            with self.subTest(value=value),self.assertRaisesRegex(CompatibilityError,'MP025'):
                translate('program P;const C:char='+value+';B:array[1]of byte=(C);begin end.')

    def test_mapping_and_comments_remain_original(self):
        code,mapping=translate('program P;\nconst C:char=128;B:array[1]of byte=({saved} C);\nbegin Missing:=0;end.')
        self.assertIn('{saved}',code)
        prefix=code[:code.index('Missing')]
        self.assertEqual(compiler_location(mapping,prefix.count('\n')+1,len(prefix.rsplit('\n',1)[-1])+1),(3,7))

if __name__=='__main__':unittest.main()
